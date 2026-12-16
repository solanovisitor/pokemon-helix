"""Explicit, read-only native observations for the shared dialogue worker.

Project observations can enrich recollection for thirty seconds. They are never
represented as fresh dialogue captures or current resources. Missing journals,
changed native epochs and launch identities yield unknown context.
"""
from hashlib import sha256
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
import struct
import time

from game_agents.player_context import NativeGameObservation
from game_agents.trainer_context import TrainerGameContext, digest, require
from companion.archive_chain import ArchiveProjection, project_archives

NPC_CONTEXT_BYTES=3244
NPC_CONTEXT_DESCRIPTOR=(1,3244,64,2912,2976,268,12,60,16,20,36,40,44,0x31434e48,1,0)
MAX_NATIVE_DIALOGUE_WIRE=14336


@dataclass(frozen=True)
class NativeDialogueCapture:
    capture: bytes
    history: bytes | None
    supplement: bytes | None

    @property
    def sha256(self):
        return sha256(self.capture+(self.history or b"")+(self.supplement or b"")).hexdigest()


def parse_native_request(line):
    from companion.protocol import parse_request, ProtocolError
    if type(line) is not bytes or len(line)>MAX_NATIVE_DIALOGUE_WIRE or not line.endswith(b"\n"):
        raise ProtocolError("native dialogue frame bounds")
    fields=line[:-1].split(b"|")
    if len(fields)!=11 or fields[:2]!=[b"GBC1",b"REQ"]:
        raise ProtocolError("native dialogue frame shape")
    _,request=parse_request(b"GBA1|REQ|"+b"|".join(fields[2:8])+b"\n")
    def raw(value,size,optional=False):
        if optional and value==b"-":return None
        if len(value)!=size*2 or re.fullmatch(b"[a-f0-9]+",value) is None:
            raise ProtocolError("native dialogue capture bounds")
        return bytes.fromhex(value.decode("ascii"))
    return request,NativeDialogueCapture(raw(fields[8],3244),raw(fields[9],1088,True),raw(fields[10],2244,True))


class RecentNativeContextReader:
    def __init__(self, contexts, history, *, build_sha256, branch, launcher_session, clock=None, programs=None):
        require(re.fullmatch(r"[a-f0-9]{64}", build_sha256) is not None, "native_dialogue_build")
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", branch) is not None, "native_dialogue_branch")
        require(re.fullmatch(r"[a-f0-9]{16,64}", launcher_session) is not None, "native_dialogue_session")
        self.contexts, self.history = Path(contexts), Path(history)
        self.programs = None if programs is None else Path(programs)
        if self.programs is None:
            self.project_reader = None
        else:
            from companion.project_context import PublicProjectReader
            self.project_reader = PublicProjectReader(self.programs, build_sha256=build_sha256, history=self.history)
        self.build, self.branch, self.launcher_session = build_sha256, branch, launcher_session
        self.clock = clock or (lambda: int(time.time()))
        self._anchor=None

    @staticmethod
    def _read(path):
        # Read-only connections are opened, used and closed on the NPC worker.
        db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.1)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        return db

    def read(self, request):
        if not request.session.startswith(self.launcher_session[:32]):
            return None
        # GBA1 and HER epochs have different meanings. A recent journal alone
        # cannot establish that GBA1 has not just loaded an older save. Reuse is
        # possible only after one actual HNC capture binds this transport epoch.
        if self._anchor is None or self._anchor[:2]!=(request.session,request.epoch):
            return None
        try:
            with closing(self._read(self.history)) as history:
                head = history.execute("SELECT session,store_id,epoch,sequence FROM native_observation_heads "
                    "WHERE build=? AND branch=?", (self.build, self.branch)).fetchone()
            if head is None or not head[0].startswith(self.launcher_session+"-"):
                return None
            if (head[1],head[2])!=self._anchor[2:]:return None
            with closing(self._read(self.contexts)) as contexts:
                rows = contexts.execute("SELECT body,sha FROM native_contexts ORDER BY id DESC LIMIT 128").fetchall()
                for body, expected in rows:
                    if len(body.encode()) > 131072 or sha256(body.encode()).hexdigest() != expected:
                        continue
                    context = TrainerGameContext.model_validate_json(body)
                    p = context.provenance
                    if (p.build_sha256 != self.build or p.branch_id != self.branch
                        or p.session_id != head[0] or p.save_history_id != "native-"+head[1]
                        or p.native_epoch != head[2] or not 0 <= self.clock()-p.observed_at <= 30):
                        continue
                    scope = digest(p.history_scope+(p.session_id,))
                    bound = contexts.execute("SELECT epoch,sequence FROM native_context_heads WHERE scope=?", (scope,)).fetchone()
                    if bound != (p.native_epoch,p.revision):
                        continue
                    return NativeGameObservation(kind="recent_native_observation", context=context,
                        context_sha256=digest(context.local_record()))
        except (OSError, sqlite3.Error, ValueError, TypeError):
            return None
        return None

    def fresh(self, request, capture):
        """Decode the dedicated HNC1 buffer captured at this GBA1 request."""
        from companion.quest_program_service import decode_snapshot
        from companion.native_trainer_context import NativeContextScope,trainer_context_from_snapshot
        from companion.dynamic_history import decode_ring,observed_events
        from companion.trainer_supplement import decode_extras,decode_supplement,apply_supplement,TrainerSupplement
        require(isinstance(capture,NativeDialogueCapture) and len(capture.capture)==3244,"native_dialogue_capture")
        require(request.session.startswith(self.launcher_session[:32]),"native_dialogue_launch_binding")
        h=struct.unpack_from("<16I",capture.capture)
        require(h[:3]==(0x31434e48,1,3244) and h[3]>0 and h[3]%2==0 and h[3]==h[15]
            and h[4:9]==(request.epoch,request.request,request.npc,request.motivation,request.quest)
            and h[13] in (0,1) and h[14]==0,"native_dialogue_request_binding")
        if h[13]==0:
            require(not any(capture.capture[64:]) and capture.history is None and capture.supplement is None,
                    "native_dialogue_unavailable_bytes")
            return None
        require(h[9]>0,"native_dialogue_snapshot_sequence")
        snapshot=decode_snapshot(capture.capture[64:2976],self.build,self.branch)
        require(snapshot.sequence==h[9],"native_dialogue_snapshot_binding")
        archived = ArchiveProjection()
        try:
            with closing(self._read(self.history)) as history:
                archived = project_archives(history,storage=snapshot.storage,branch=self.branch,build_sha256=self.build)
        except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,IndexError,struct.error):
            # A missing/corrupt archive never becomes invented completion and
            # cannot remove the current native party/resources observation.
            pass
        context=trainer_context_from_snapshot(snapshot,scope=NativeContextScope(
            session_id=request.session,native_epoch=h[10]),observed_at=self.clock(),archived_projects=archived,
            public_projects=() if self.project_reader is None else self.project_reader(snapshot))
        history_compatible=(capture.history is None or capture.history[36:52].hex()==snapshot.storage.store_id)
        if capture.history is not None and history_compatible:
            ring=decode_ring(capture.history)
            require((ring.epoch,struct.unpack_from('<I',capture.history,12)[0])==(h[10],h[11])
                and ring.store_id==snapshot.storage.store_id and ring.saved_generation==snapshot.storage.saved_generation
                and all(e.mutation_revision<=snapshot.storage.mutation_revision for e in ring.events),"native_dialogue_history_binding")
            context=TrainerGameContext.model_validate(context.model_dump()|{
                "recent_events":observed_events(ring,context.provenance),
                "unavailable_domains":tuple(v for v in context.unavailable_domains if v!="events"),
                "unavailable_fields":context.unavailable_fields+("saved_event_ancestry",)})
        extras=decode_extras(capture.capture[2976:],snapshot)
        if capture.supplement is not None and history_compatible:
            supplement=decode_supplement(capture.supplement,snapshot,native_epoch=h[10])
            require(supplement.extras==extras,"native_dialogue_extras_binding")
        else:
            supplement=TrainerSupplement(extras,None,("jev.snapshot_unavailable","jev.replay_unavailable",
                "jev.current_battle_state","jev.forecast_report"),sha256(capture.capture[2976:]).hexdigest(),h[12])
        context=apply_supplement(context,supplement)
        self._anchor=(request.session,request.epoch,snapshot.storage.store_id,h[10])
        return NativeGameObservation(kind="fresh_native_request",context=context,context_sha256=digest(context.local_record()),
            native_capture_sha256=sha256(capture.capture).hexdigest(),
            request_session=request.session,request_epoch=request.epoch,request_sequence=request.request)
