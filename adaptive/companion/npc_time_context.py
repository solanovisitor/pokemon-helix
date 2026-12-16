"""Durable host observations of native NPC contacts, with no gameplay authority.

Only a fresh request capture creates a contact. A request can be observed even
when inference or delivery later fails. UTC intervals do not measure time spent
away from the game, native RTC, played time, or events during that interval.
"""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from game_agents.trainer_context import NpcTimeContext, digest, require


def _session(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{16,64}-[0-9]{1,10}", value) is not None,
            "contact_session_shape")
    base, generation = value.rsplit("-", 1)
    return base, int(generation)


class NpcTimeStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS contact_heads(
                    scope TEXT PRIMARY KEY, world_utc INTEGER NOT NULL, session TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS contact_npcs(
                    scope TEXT NOT NULL,npc TEXT NOT NULL,utc INTEGER NOT NULL,PRIMARY KEY(scope,npc));
                CREATE TABLE IF NOT EXISTS contact_sessions(
                    scope TEXT NOT NULL,session TEXT NOT NULL,epoch INTEGER NOT NULL,sequence INTEGER NOT NULL,
                    native_epoch INTEGER NOT NULL,
                    PRIMARY KEY(scope,session));
                CREATE TABLE IF NOT EXISTS contact_receipts(
                    id TEXT PRIMARY KEY,binding TEXT NOT NULL,body TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS contact_generations(
                    scope TEXT NOT NULL,session_base TEXT NOT NULL,generation INTEGER NOT NULL,
                    PRIMARY KEY(scope,session_base));
            """)
            if "native_epoch" not in {row[1] for row in db.execute("PRAGMA table_info(contact_sessions)")}:
                db.execute("ALTER TABLE contact_sessions ADD COLUMN native_epoch INTEGER NOT NULL DEFAULT 0")
            # Preserve existing observed generations on journal upgrade. An
            # unseen lower generation must not masquerade as a new session.
            for scope, session in db.execute("SELECT scope,session FROM contact_sessions").fetchall():
                base, generation = _session(session)
                db.execute("INSERT INTO contact_generations VALUES(?,?,?) ON CONFLICT(scope,session_base) "
                           "DO UPDATE SET generation=max(generation,excluded.generation)", (scope, base, generation))

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=2)
        self.path.chmod(0o600)
        db.execute("PRAGMA trusted_schema=OFF")
        return db

    def observe(self, observation, *, npc_id, now):
        from game_agents.player_context import NativeGameObservation
        from game_agents.personas import NPC_IDS
        observation = NativeGameObservation.model_validate(observation)
        p = observation.context.provenance
        require(observation.kind == "fresh_native_request" and p.source == "native_live"
                and p.native_epoch > 0 and npc_id in NPC_IDS.values()
                and observation.native_capture_sha256 is not None
                and observation.request_session == p.session_id
                and observation.request_epoch is not None and observation.request_sequence is not None,
                "contact_fresh_native_required")
        require(type(now) is int and 0 <= now <= 0x7fffffffffffffff
                and 0 <= now - p.observed_at <= 30, "contact_fresh_time_required")
        scope = digest(p.history_scope)
        session, epoch, sequence = observation.request_session, observation.request_epoch, observation.request_sequence
        identifier = digest([scope, npc_id, session, epoch, sequence])
        session_base, generation = _session(session)
        session = f"{session_base}-{generation}"
        context = observation.context.local_record()
        context["provenance"].pop("observed_at")
        for event in context["recent_events"]:
            event["provenance"].pop("observed_at")
        context["npc_time"] = None
        binding = digest([observation.native_capture_sha256, context])
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            head = db.execute("SELECT world_utc,session FROM contact_heads WHERE scope=?", (scope,)).fetchone()
            high = db.execute("SELECT generation FROM contact_generations WHERE scope=? AND session_base=?",
                              (scope, session_base)).fetchone()
            if high is not None:
                require(generation >= high[0] and head is not None
                        and _session(head[1])[0] == session_base, "contact_stale_request")
            transport = db.execute("SELECT epoch,sequence,native_epoch FROM contact_sessions WHERE scope=? AND session=?",
                                   (scope, session)).fetchone()
            if transport is not None:
                require(head is not None and head[1] == session and epoch == transport[0]
                        and p.native_epoch >= transport[2], "contact_stale_request")
            row = db.execute("SELECT binding,body,sha FROM contact_receipts WHERE id=?", (identifier,)).fetchone()
            if row is not None:
                require(row[0] == binding and digest(row[1]) == row[2], "contact_replay_conflict")
                return NpcTimeContext.model_validate_json(row[1])
            if transport is not None:
                require(sequence > transport[1], "contact_stale_request")
            prior = db.execute("SELECT utc FROM contact_npcs WHERE scope=? AND npc=?", (scope, npc_id)).fetchone()
            previous_npc = None if prior is None else prior[0]
            previous_world = None if head is None else head[0]
            rollback = previous_world is not None and now < previous_world
            values = dict(npc_id=npc_id, observed_at=now, previous_npc_contact_at=previous_npc,
                          previous_world_contact_at=previous_world,
                          status="clock_rollback" if rollback else "first_contact" if prior is None else "elapsed",
                          native_epoch_changed=transport is not None and transport[2] > 0 and p.native_epoch > transport[2],
                          seconds_since_npc_contact=None if rollback or prior is None else now - previous_npc,
                          seconds_since_world_contact=None if rollback or head is None else now - previous_world)
            result = NpcTimeContext(**values, receipt_sha256=digest([identifier, binding, values]))
            body = result.model_dump_json()
            db.execute("INSERT INTO contact_receipts VALUES(?,?,?,?)", (identifier, binding, body, digest(body)))
            db.execute("INSERT OR REPLACE INTO contact_heads VALUES(?,?,?)",
                       (scope, max(now, previous_world or 0), session))
            db.execute("INSERT OR REPLACE INTO contact_npcs VALUES(?,?,?)", (scope, npc_id, max(now, previous_npc or 0)))
            db.execute("INSERT OR REPLACE INTO contact_sessions VALUES(?,?,?,?,?)", (scope, session, epoch, sequence, p.native_epoch))
            db.execute("INSERT OR REPLACE INTO contact_generations VALUES(?,?,?)", (scope, session_base, generation))
            return result
