"""Bounded local save histories, never authenticated world/player telemetry.

Only the explicitly selected native adapter should supply observations. This
module is not exposed as a model tool. A checksum/OT/host declaration cannot
establish ownership, ancestry between independently played copies, or wall time.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
VALID_PROGRESS = {0: (0, 0), 0x5201: (1, 0), 0x5203: (3, 0),
                  0x5205: (5, 0), 0x5207: (7, 0), 0x520F: (15, 0),
                  0x521F: (15, 1), 0x523F: (15, 2), 0x525F: (15, 3)}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9:_-]{0,95}", value):
        raise ValueError("bounded local identifier required")
    return value


def timestamp(value=None):
    value = datetime.now(timezone.utc) if value is None else value
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("aware observation time required")
    return value.astimezone(timezone.utc).isoformat()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")


class NativeBinding(StrictModel):
    rom_sha256: Hash
    elf_sha256: Hash
    source_identity_sha256: Hash
    region_package_sha256: Hash
    individual_package_sha256: Hash


class SavedFacts(StrictModel):
    raw_progress: int = Field(ge=0, le=65535)
    research: int = Field(ge=0, le=15)
    utility: int = Field(ge=0, le=3)
    founder_id: Hash
    founder_recipe: int = Field(ge=1, le=2)
    founder_location: Literal["party", "boxed", "absent"]
    founder_xp: int | None = Field(default=None, ge=0, le=1000000)
    founder_birth_date: str | None = None
    coral: Literal["prepared_blocked"] = "prepared_blocked"

    @model_validator(mode="after")
    def consistent(self):
        if VALID_PROGRESS.get(self.raw_progress) != (self.research, self.utility):
            raise ValueError("unknown or inconsistent regional word")
        if self.founder_location == "absent":
            if self.founder_xp is not None or self.founder_birth_date is not None:
                raise ValueError("absent founder has no observed XP/date")
        elif self.founder_xp is None:
            raise ValueError("present founder needs saved XP")
        if self.founder_birth_date is not None:
            from genetics.birth_dates import validate_birth_date
            validate_birth_date(self.founder_birth_date)
        return self


class SaveObservation(StrictModel):
    source: Literal["local_save_v13"] = "local_save_v13"
    lineage_key: Hash
    save_sha256: Hash
    state_sha256: Hash
    save_counter: int = Field(ge=0, le=0xffffffff)
    binding: NativeBinding
    facts: SavedFacts


class ObservationStore:
    """Explicit local histories; snapshots advance only with a matching head.

    Root duplication within a world is refused. Forks are explicit, separate
    histories and cannot be merged or aggregated into authority/reward counts.
    Unknown old/divergent snapshots remain quarantined; replay never moves head.
    """

    def __init__(self, path: str | Path, *, max_receipts: int = 4096, max_histories: int = 64):
        if type(max_receipts) is not int or not 1 <= max_receipts <= 4096:
            raise ValueError("receipt budget must be 1..4096")
        if type(max_histories) is not int or not 1 <= max_histories <= 64:
            raise ValueError("history budget must be 1..64")
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS observation_limits(singleton INTEGER PRIMARY KEY CHECK(singleton=1), receipts INTEGER, histories INTEGER);
                CREATE TABLE IF NOT EXISTS observation_histories(world TEXT, history TEXT, lineage TEXT, head TEXT, forked_from TEXT, PRIMARY KEY(world,history));
                CREATE TABLE IF NOT EXISTS observation_receipts(id TEXT PRIMARY KEY, world TEXT, history TEXT, observation_key TEXT, body TEXT, digest TEXT, UNIQUE(world,history,observation_key));
            """)
            db.execute("BEGIN IMMEDIATE")
            if (db.execute("SELECT 1 FROM observation_limits").fetchone() is None
                    and (db.execute("SELECT 1 FROM observation_histories LIMIT 1").fetchone()
                         or db.execute("SELECT 1 FROM observation_receipts LIMIT 1").fetchone())):
                raise ValueError("missing persisted observation limits")
            db.execute("INSERT OR IGNORE INTO observation_limits VALUES(1,?,?)", (max_receipts, max_histories))
            limits = db.execute("SELECT receipts,histories FROM observation_limits").fetchone()
            if tuple(limits) != (max_receipts, max_histories):
                raise ValueError("persisted observation limits cannot change")
        self.max_receipts, self.max_histories = max_receipts, max_histories

    @contextmanager
    def _connect(self, *, readonly=False):
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True) if readonly else sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            yield db
            if not readonly:
                db.commit()
        except BaseException:
            if not readonly:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _checked(row):
        if row is None:
            raise ValueError("unknown observation receipt")
        body = json.loads(row["body"])
        if (digest(body) != row["digest"] or body["receipt_id"] != row["id"]
                or body["world_id"] != row["world"] or body["history_id"] != row["history"]):
            raise ValueError("observation receipt integrity mismatch")
        observation = SaveObservation.model_validate(body["observation"])
        key = ObservationStore._observation_key(observation)
        if (key != row["observation_key"] or digest({"world": row["world"], "history": row["history"],
                "observation": key}) != row["id"]):
            raise ValueError("observation identity mismatch")
        if (body["binding"] != observation.binding.model_dump() or body["after"] != observation.facts.model_dump()
                or body["after_state_sha256"] != observation.state_sha256
                or body["snapshot_sha256"] != digest(observation.model_dump())):
            raise ValueError("observation projection mismatch")
        return {**body, "receipt_sha256": row["digest"]}

    @staticmethod
    def _observation_key(observation):
        # Ignore source path, file mtime, inactive sectors and first-seen time.
        return digest({key: value for key, value in observation.model_dump().items() if key != "save_sha256"})

    def _insert(self, db, world, history, observation, observed, *, parent=None,
                status="admitted", reason=None, forked_from=None):
        if db.execute("SELECT count(*) FROM observation_receipts").fetchone()[0] >= self.max_receipts:
            raise ValueError("observation receipt budget exhausted")
        key = self._observation_key(observation)
        receipt_id = digest({"world": world, "history": history, "observation": key})
        effects = []
        before = None if parent is None else parent["after_state_sha256"]
        if status == "admitted" and parent is not None:
            old, new = parent["after"]["utility"], observation.facts.utility
            if old in (1, 2, 3) and old != new and new in (2, 3):
                effects = ["utility_wall_saved" if new == 2 else "utility_hedge_saved"]
        body = {"receipt_id": receipt_id, "world_id": world, "history_id": history,
                "status": status, "reason": reason, "observed_at": observed, "occurred_at": None,
                "trust": "selected_local_observation", "parent_receipt_id": None if parent is None else parent["receipt_id"],
                "forked_from": forked_from, "before_state_sha256": before,
                "after_state_sha256": observation.state_sha256, "binding": observation.binding.model_dump(),
                "after": observation.facts.model_dump(), "effects": effects,
                "snapshot_sha256": digest(observation.model_dump()), "observation": observation.model_dump()}
        db.execute("INSERT INTO observation_receipts VALUES(?,?,?,?,?,?)",
                   (receipt_id, world, history, key, canonical(body), digest(body)))
        return {**body, "receipt_sha256": digest(body)}

    def create_history(self, world_id, history_id, observation: SaveObservation, *, observed_at=None):
        world, history = identifier(world_id), identifier(history_id)
        observation = SaveObservation.model_validate(observation)
        observed = timestamp(observed_at)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM observation_histories WHERE world=? AND history=?", (world, history)).fetchone()
            if existing is not None:
                raise ValueError("history already exists; ingest the copy into its original history")
            if db.execute("SELECT 1 FROM observation_histories WHERE world=? AND lineage=?", (world, observation.lineage_key)).fetchone():
                raise ValueError("copied lineage requires its existing history or explicit fork")
            self._history_budget(db)
            receipt = self._insert(db, world, history, observation, observed)
            db.execute("INSERT INTO observation_histories VALUES(?,?,?,?,NULL)",
                       (world, history, observation.lineage_key, receipt["receipt_id"]))
            return receipt

    def _history_budget(self, db):
        if db.execute("SELECT count(*) FROM observation_histories").fetchone()[0] >= self.max_histories:
            raise ValueError("observation history budget exhausted")

    def fork_history(self, world_id, history_id, parent_receipt_id, *, observed_at=None):
        world, history = identifier(world_id), identifier(history_id)
        observed = timestamp(observed_at)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            parent = self._checked(db.execute("SELECT * FROM observation_receipts WHERE id=?", (parent_receipt_id,)).fetchone())
            if parent["world_id"] != world or parent["status"] != "admitted":
                raise ValueError("fork needs an admitted checkpoint in the same world")
            if observed < parent["observed_at"]:
                raise ValueError("observation clock rollback")
            self._history_budget(db)
            observation = SaveObservation.model_validate(parent["observation"])
            receipt = self._insert(db, world, history, observation, observed, forked_from=parent_receipt_id)
            db.execute("INSERT INTO observation_histories VALUES(?,?,?,?,?)",
                       (world, history, observation.lineage_key, receipt["receipt_id"], parent_receipt_id))
            return receipt

    def ingest(self, world_id, history_id, observation: SaveObservation, *, expected_parent, observed_at=None):
        world, history = identifier(world_id), identifier(history_id)
        observation = SaveObservation.model_validate(observation)
        observed = timestamp(observed_at)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            scope = db.execute("SELECT * FROM observation_histories WHERE world=? AND history=?", (world, history)).fetchone()
            if scope is None or scope["lineage"] != observation.lineage_key:
                raise ValueError("observation does not belong to selected local history")
            duplicate = db.execute("SELECT * FROM observation_receipts WHERE world=? AND history=? AND observation_key=?",
                                   (world, history, self._observation_key(observation))).fetchone()
            if duplicate is not None:
                return self._checked(duplicate)
            head = self._checked(db.execute("SELECT * FROM observation_receipts WHERE id=?", (scope["head"],)).fetchone())
            if (head["world_id"], head["history_id"], head["observation"]["lineage_key"], head["status"]) != (world, history, scope["lineage"], "admitted"):
                raise ValueError("history head integrity mismatch")
            if observed < head["observed_at"]:
                raise ValueError("observation clock rollback")
            reason = None
            if expected_parent != head["receipt_id"]:
                reason = "parent_mismatch"
            elif observation.binding.model_dump() != head["binding"]:
                reason = "native_binding_changed"
            elif (observation.facts.founder_id != head["after"]["founder_id"]
                  or observation.facts.founder_recipe != head["after"]["founder_recipe"]):
                reason = "founder_identity_changed"
            else:
                delta = (observation.save_counter - head["observation"]["save_counter"]) & 0xffffffff
                if not 0 < delta < 0x80000000:
                    reason = "old_or_divergent_counter"
                elif head["after"]["research"] | observation.facts.research != observation.facts.research:
                    reason = "research_regression"
                elif (head["after"]["utility"] >= 2 and observation.facts.utility < 2
                      or head["after"]["utility"] == 1 and observation.facts.utility == 0):
                    reason = "utility_regression"
                if reason is None and observation.facts.founder_location != "absent":
                    known = head
                    for _ in range(self.max_receipts):
                        if known["after"]["founder_location"] != "absent":
                            if known["after"]["founder_birth_date"] != observation.facts.founder_birth_date:
                                reason = "founder_birth_date_changed"
                            elif observation.facts.founder_xp < known["after"]["founder_xp"]:
                                reason = "founder_xp_regression"
                            break
                        predecessor = known["parent_receipt_id"] or known["forked_from"]
                        if predecessor is None:
                            break
                        known = self._checked(db.execute("SELECT * FROM observation_receipts WHERE id=?", (predecessor,)).fetchone())
                    else:
                        raise ValueError("cyclic observation history")
            receipt = self._insert(db, world, history, observation, observed, parent=head,
                                   status="admitted" if reason is None else "quarantined", reason=reason)
            if reason is None:
                db.execute("UPDATE observation_histories SET head=? WHERE world=? AND history=?", (receipt["receipt_id"], world, history))
            return receipt

    def receipt(self, receipt_id):
        with self._connect(readonly=True) as db:
            return self._checked(db.execute("SELECT * FROM observation_receipts WHERE id=?", (receipt_id,)).fetchone())

    def head(self, world_id, history_id):
        with self._connect(readonly=True) as db:
            world, history = identifier(world_id), identifier(history_id)
            row = db.execute("SELECT * FROM observation_histories WHERE world=? AND history=?", (world, history)).fetchone()
            if row is None:
                raise ValueError("unknown observation history")
            receipt = self._checked(db.execute("SELECT * FROM observation_receipts WHERE id=?", (row["head"],)).fetchone())
            if (receipt["world_id"], receipt["history_id"], receipt["observation"]["lineage_key"], receipt["status"]) != (world, history, row["lineage"], "admitted"):
                raise ValueError("history head integrity mismatch")
            return receipt

    def is_descendant(self, receipt_id, ancestor_id):
        """Strict admitted chain in one history; a fork is not a continuation."""
        target = self.receipt(ancestor_id)
        current = self.receipt(receipt_id)
        if target["status"] != "admitted" or target["receipt_id"] == current["receipt_id"]:
            return False
        for _ in range(self.max_receipts):
            if (current["status"] != "admitted" or current["world_id"] != target["world_id"]
                    or current["history_id"] != target["history_id"] or current["parent_receipt_id"] is None):
                return False
            current = self.receipt(current["parent_receipt_id"])
            if current["receipt_id"] == ancestor_id:
                return True
        raise ValueError("cyclic observation history")

    def projection(self, receipt_id):
        receipt = self.receipt(receipt_id)
        if receipt["status"] != "admitted":
            raise ValueError("quarantined observations cannot guide a plan")
        return {key: receipt[key] for key in ("receipt_id", "receipt_sha256", "world_id", "history_id",
                "observed_at", "occurred_at", "trust", "binding", "after")}
