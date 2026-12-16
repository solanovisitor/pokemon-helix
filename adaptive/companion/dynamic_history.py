"""HER1 native observations and HHR1 archive-before-retire acknowledgements.

Every action comes from a native handler record. Snapshot differences never
become choices. The archive is durable, but it is not independent flash proof.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from collections import OrderedDict
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
import struct
import zlib

from game_agents.trainer_context import ObservedEvent, Provenance, canonical, digest, require
from companion.archive_chain import (ArchiveProjection, install_schema, retain_link,
                                     project_instance_id, project_archives)

RING_BYTES = 1088
MAILBOX_BYTES = 256
UNKNOWN = 0xffffffff
KINDS = {1: ("choice", "completed"), 2: ("action", "attempted"),
         3: ("action", "completed"), 4: ("cancellation", "cancelled"),
         5: ("save", "completed"), 6: ("load", "observed"),
         7: ("acceptance", "completed"), 8: ("retirement", "completed"),
         9: ("presentation", "observed"), 10: ("suspension", "completed"),
         11: ("restoration", "completed"),12:("segment_sealed","observed"),13:("segment_accepted","observed")}
SOURCES = {0: "save_system", 1: "dynamic", 2: "expedition", 3: "recovery", 4: "lab"}


@dataclass(frozen=True)
class NativeEvent:
    sequence: int
    frame: int
    mutation_revision: int
    save_generation: int
    serial: int
    node: int
    kind: int
    result: int
    choice: int
    instance_id: str
    source: int
    effect_index: int
    observation_sha256: str
    segment_ordinal: int = 0


@dataclass(frozen=True)
class NativeRing:
    publication: int
    last_sequence: int
    epoch: int
    dropped: int
    saved_generation: int
    store_id: str
    events: tuple[NativeEvent, ...]
    observation_sha256: str
    version: int = 1


def decode_ring(raw):
    require(type(raw) is bytes and len(raw) == RING_BYTES, "native_ring_size")
    magic, version, size, begin, count, last, epoch, dropped, generation = struct.unpack_from("<9I", raw)
    end, = struct.unpack_from("<I", raw, 52)
    require((magic,size)==(0x31524548,RING_BYTES) and version in (1,2)
            and begin == end and begin % 2 == 0 and count <= 16 and epoch > 0
            and any(raw[36:52]) and not any(raw[56:64]), "invalid_native_ring")
    events = []
    for index in range(16):
        record = raw[64 + index * 64:128 + index * 64]
        if index >= count:
            require(not any(record), "nonzero_unused_native_event")
            continue
        seq, frame, mutation, saved, serial, node, kind, result, choice = struct.unpack_from("<9I", record)
        source, effect, reserved = struct.unpack_from("<3I", record, 52)
        require(0 < seq <= last and mutation > 0 and kind in KINDS and source in SOURCES
                and node in {*range(32), UNKNOWN} and choice in {*range(32 if version==2 else 4), UNKNOWN}
                and effect in {*range(32), UNKNOWN} and (version==2 or reserved==0)
                and (version==2 or kind<=11)
                and (seq - 1) % 16 == index, "invalid_native_event")
        require((serial == 0) == (not any(record[36:52])), "native_event_instance_binding")
        require(kind == 1 or choice == UNKNOWN, "unexpected_native_choice")
        events.append(NativeEvent(seq,frame,mutation,saved,serial,node,kind,result,choice,
            record[36:52].hex(),source,effect,sha256(record).hexdigest(),reserved if version==2 else 0))
    events.sort(key=lambda event:event.sequence)
    require((not events and last == 0) or bool(events) and
            [e.sequence for e in events] == list(range(last-count+1,last+1)),
            "native_event_sequence_mismatch")
    return NativeRing(begin,last,epoch,dropped,generation,raw[36:52].hex(),tuple(events),sha256(raw).hexdigest(),version)


def observed_events(ring, provenance):
    """Public, bounded exact handler records; no invented pre/post-state hashes."""
    require(isinstance(ring, NativeRing) and isinstance(provenance, Provenance)
            and ring.store_id == provenance.save_history_id.removeprefix("native-")
            and ring.epoch == provenance.native_epoch, "native_event_context_binding")
    result=[]
    for event in ring.events:
        kind,phase=KINDS[event.kind]
        saved=next((e for e in reversed(ring.events) if e.kind==5 and e.sequence>=event.sequence
            and e.mutation_revision>=event.mutation_revision),None)
        session_tag=sha256(provenance.session_id.encode()).hexdigest()[:16]
        result.append(ObservedEvent(event_id=f"native:{session_tag}:{ring.epoch}:{event.sequence}",
            provenance=provenance,native_sequence=event.sequence,kind=kind,phase=phase,
            subject_id=SOURCES[event.source],
            action_id=((f"{project_instance_id(event)}:node:{event.node}" if ring.version==1 else
                        f"{project_instance_id(event)}:segment:{event.segment_ordinal}:node:{event.node}") if
                       event.kind in (2,3) and event.serial and event.node!=UNKNOWN else None),
            quest_instance_id=None if not event.serial else project_instance_id(event),
            occurred_at_frame=event.frame,native_receipt_id=f"mutation:{event.mutation_revision}",
            before_state_sha256=None,after_state_sha256=None,observation_sha256=event.observation_sha256,
            result_code=event.result,choice_index=None if event.choice==UNKNOWN else event.choice,
            node_index=None if event.node==UNKNOWN else event.node,
            effect_index=None if event.effect_index==UNKNOWN else event.effect_index,segment_ordinal=event.segment_ordinal,source="native_handler"))
        if saved is not None:
            result[-1]=ObservedEvent.model_validate(result[-1].model_dump() | {
                "native_save_acknowledged":True,"native_save_generation":saved.save_generation})
    return tuple(result)


def retire_request(*, sequence, storage, slot):
    require(type(sequence) is int and 0 < sequence < UNKNOWN and type(slot) is int and slot in (0,1), "retirement_identity")
    selected=storage.slots[slot]
    require(selected.status == 2 and storage.saved_generation > 0
            and selected.receipt_revision <= storage.saved_mutation_revision, "retirement_not_saved")
    if storage.version in (4,5):
        from companion.inactive_projects import request_for, operation_proof
        return request_for(sequence=sequence, storage=storage, slot=slot, checkpoint=selected,
                           command=1, proof=operation_proof(storage, selected, 1))
    raw=bytearray(MAILBOX_BYTES)
    struct.pack_into("<12I",raw,0,0x31524848,1,MAILBOX_BYTES,1,sequence,1,
        storage.mutation_revision,storage.saved_generation,slot,selected.serial,selected.receipt_revision,1)
    raw[48:64]=bytes.fromhex(storage.store_id)
    raw[64:80]=bytes.fromhex(selected.instance_id)
    raw[80:112]=bytes.fromhex(selected.package_sha256)
    struct.pack_into("<I",raw,112,zlib.crc32(raw[:116]) & UNKNOWN)
    return bytes(raw)


def decode_retirement_response(raw, request):
    require(type(raw) is bytes and len(raw)==MAILBOX_BYTES and type(request) is bytes and len(request)==MAILBOX_BYTES,
            "retirement_response_size")
    normalized=bytearray(raw);struct.pack_into("<I",normalized,12,1);normalized[116:128]=b"\0"*12
    require(bytes(normalized)==request and struct.unpack_from("<I",raw,12)[0]==2,
            "retirement_response_binding")
    result,mutation,generation=struct.unpack_from("<3I",raw,116)
    require(result<=7 and mutation>0 and generation>0,"retirement_response_fields")
    return {"result":result,"mutation_revision":mutation,"saved_generation":generation,
            "ordinary_save_required":result in (0,1),"observation_sha256":sha256(raw).hexdigest()}


class NativeHistoryStore:
    """Immutable event/archive history with bounded per-session public context.

    Old epochs remain audit evidence; none is projected after a load/reset without
    a separately verified ordinary-save ancestry binding.
    """
    def __init__(self,path,*,build_sha256,capability_mask=0x01fe,ring_cache_size=32):
        require(type(build_sha256) is str and re.fullmatch(r"[a-f0-9]{64}",build_sha256),"invalid_native_history_build")
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        self.build_sha256=build_sha256
        require(type(capability_mask) is int and capability_mask in (0x01fe,0x03fe,0x1bfe),"native_history_capability_mask")
        self.capability_mask=capability_mask
        self.db=sqlite3.connect(path)
        self.db.execute('PRAGMA temp_store=FILE')
        path.chmod(0o600)
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS native_event_rows(scope TEXT,epoch INTEGER,sequence INTEGER,body TEXT,sha TEXT,
            PRIMARY KEY(scope,epoch,sequence));
          CREATE TABLE IF NOT EXISTS native_event_heads(scope TEXT PRIMARY KEY,epoch INTEGER,sequence INTEGER);
          CREATE TABLE IF NOT EXISTS native_observation_heads(build TEXT,branch TEXT,session TEXT,store_id TEXT,
            epoch INTEGER,sequence INTEGER,PRIMARY KEY(build,branch));
          CREATE TABLE IF NOT EXISTS native_archives(identity TEXT PRIMARY KEY,body TEXT,sha TEXT);
          CREATE TABLE IF NOT EXISTS native_retirements(sequence INTEGER PRIMARY KEY,scope TEXT,identity TEXT,request BLOB,response TEXT);
        """)
        require(type(ring_cache_size) is int and 1<=ring_cache_size<=256,"native_ring_cache_bound")
        self.ring_cache_size=ring_cache_size
        self.rings=OrderedDict()
        install_schema(self.db)
        from companion.inactive_projects import install_schema as inactive_schema
        inactive_schema(self.db)

    def scope_key(self,*,branch,session,store_id):
        require(all(type(s) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}",s)
                    for s in (branch,session,store_id)),"invalid_native_history_scope")
        return digest([self.build_sha256,branch,session,store_id])

    def observe(self,raw,*,branch,session):
        ring=decode_ring(raw)
        scope=self.scope_key(branch=branch,session=session,store_id=ring.store_id)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old=self.db.execute("SELECT epoch,sequence FROM native_event_heads WHERE scope=?",(scope,)).fetchone()
            require(old is None or ring.epoch>old[0] or ring.epoch==old[0] and ring.last_sequence>=old[1],"stale_native_ring")
            for event in ring.events:
                event_data=asdict(event)
                if ring.version==1:event_data.pop("segment_ordinal")
                body=canonical(event_data);key=(scope,ring.epoch,event.sequence)
                existing=self.db.execute("SELECT sha FROM native_event_rows WHERE scope=? AND epoch=? AND sequence=?",key).fetchone()
                require(existing is None or existing[0]==digest(event_data),"native_event_changed")
                self.db.execute("INSERT OR IGNORE INTO native_event_rows VALUES(?,?,?,?,?)",(*key,body,digest(event_data)))
            self.db.execute("INSERT OR REPLACE INTO native_event_heads VALUES(?,?,?)",(scope,ring.epoch,ring.last_sequence))
            self.db.execute("INSERT OR REPLACE INTO native_observation_heads VALUES(?,?,?,?,?,?)",
                (self.build_sha256,branch,session,ring.store_id,ring.epoch,ring.last_sequence))
        cache_key=(branch,session,ring.store_id)
        self.rings[cache_key]=ring
        self.rings.move_to_end(cache_key)
        while len(self.rings)>self.ring_cache_size:self.rings.popitem(last=False)
        return ring

    def current_ring(self,*,branch,session,store_id):
        key=(branch,session,store_id)
        value=self.rings.get(key)
        if value is not None:self.rings.move_to_end(key)
        return value

    def project(self,snapshot):
        try:
            require(snapshot.build_sha256==self.build_sha256,"native_archive_build_scope")
            return project_archives(self.db,storage=snapshot.storage,branch=snapshot.branch_id,build_sha256=self.build_sha256)
        except (sqlite3.Error,ValueError,TypeError,KeyError,IndexError,struct.error):
            return ArchiveProjection()

    def archive_completed(self,raw_storage,*,ring,branch,session,payload_lookup):
        """Commit the immutable payload and completed receipt before any ACK.

        Native Save/Load handler observations and storage CRC ground the saved
        generation. This operation does not call it independent flash proof.
        """
        from companion.quest_program_service import decode_storage,validate_payload
        storage=decode_storage(raw_storage)
        require(isinstance(ring,NativeRing) and storage.store_id==ring.store_id
                and storage.saved_generation==ring.saved_generation,"retirement_ring_storage_mismatch")
        scope=self.scope_key(branch=branch,session=session,store_id=storage.store_id)
        saved=any(e.kind in (5,6) and e.save_generation==storage.saved_generation
                  and e.mutation_revision>=storage.saved_mutation_revision for e in ring.events)
        if not saved:return None
        for index,slot in enumerate(storage.slots):
            if slot.status!=2 or slot.receipt_revision>storage.saved_mutation_revision:continue
            payloads=tuple(payload_lookup(branch,storage.store_id,slot.serial,slot.package_sha256))
            require(1<=len(payloads)<=2,"retirement_payload_missing")
            for raw in payloads:
                meta=validate_payload(raw,capabilities=self.capability_mask)
                require((meta["instance_id"],meta["package_sha256"],meta["serial"],meta["revision"],meta["segment_ordinal"])
                        ==(slot.instance_id,slot.package_sha256,slot.serial,slot.revision,slot.segment_ordinal),"retirement_payload_mismatch")
            identity_parts=[self.build_sha256,branch,storage.store_id,slot.serial,slot.instance_id,slot.package_sha256]
            if storage.version in (3,4,5):
                identity_parts.extend((storage.archive_head, storage.archive_count))
            identity=digest(identity_parts)
            retirement_identity=digest([identity,ring.epoch])
            body=canonical({"build_sha256":self.build_sha256,"branch":branch,"session":session,
                "storage_wire_hex":raw_storage.hex(),"slot":index,"payloads_hex":[r.hex() for r in payloads],
                "native_ring_sha256":ring.observation_sha256,"native_save_observation":True,"independent_flash_verified":False})
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                existing=self.db.execute("SELECT sequence,request,response FROM native_retirements WHERE scope=? AND identity=? ORDER BY sequence DESC LIMIT 1",(scope,retirement_identity)).fetchone()
                if existing:return None  # pending/unknown/failed never causes automatic re-dispatch
                self.db.execute("INSERT OR IGNORE INTO native_archives VALUES(?,?,?)",(identity,body,sha256(body.encode()).hexdigest()))
                row=self.db.execute("SELECT sha,body FROM native_archives WHERE identity=?",(identity,)).fetchone()
                require(row[0]==sha256(row[1].encode()).hexdigest(),"native_archive_corrupt")
                retain_link(self.db,storage=storage,slot=slot,branch=branch,identity=identity)
                sequence=self.db.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM native_retirements").fetchone()[0]
                request=retire_request(sequence=sequence,storage=storage,slot=index)
                self.db.execute("INSERT INTO native_retirements VALUES(?,?,?,?,NULL)",(sequence,scope,retirement_identity,request))
            return request
        return None

    def record_response(self,raw,*,branch,session):
        require(type(raw) is bytes and len(raw)==MAILBOX_BYTES,"retirement_response_size")
        if struct.unpack_from('<II',raw,4)[0] in (2,3) and struct.unpack_from('<I',raw,20)[0] in (2,3):
            from companion.inactive_projects import record_response
            return record_response(self,raw,branch=branch,session=session)
        sequence=struct.unpack_from("<I",raw,16)[0]
        row=self.db.execute("SELECT scope,request,response FROM native_retirements WHERE sequence=?",(sequence,)).fetchone()
        require(row is not None,"unknown_retirement_response")
        expected_scope=self.scope_key(branch=branch,session=session,store_id=raw[48:64].hex())
        require(row[0]==expected_scope,"retirement_response_scope")
        result=canonical(decode_retirement_response(raw,row[1]))
        require(row[2] is None or row[2]==result,"retirement_response_changed")
        with self.db:self.db.execute("UPDATE native_retirements SET response=? WHERE sequence=?",(result,sequence))
        return json.loads(result)

    def close(self):self.db.close()
