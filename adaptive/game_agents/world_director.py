"""Fixture-only global direction from confirmed synthetic receipts.

The director owns no gameplay authority. Its durable outbox contains proposals,
not facts, rewards, installations, or choices on behalf of a player. It shares
WorldPlannerStore's plan lineage and its existing LangGraph adventure pins.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .world_planner import WorldObservations, WorldPlan, WorldPlannerStore, _digest, _json, _time

MAX_EVENTS_PER_CALL = 64
MAX_RETAINED_EVENTS = 4096
MAX_BATCH_REQUESTS_PER_CYCLE = 1


class ConfirmedWorldEvent(BaseModel):
    """A local synthetic receipt, explicitly not authenticated player telemetry."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              revalidate_instances="always")
    schema_version: Literal[1] = 1
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    event_id: str = Field(pattern=r"^synthetic:[a-z0-9:_-]{1,96}$")
    kind: Literal["adventure_started", "adventure_completed", "encounter_observed", "locus_discovered"]
    adventure_id: str | None = Field(default=None, pattern=r"^synthetic:[a-z0-9:_-]{1,96}$")
    occurred_at: str = Field(max_length=40)
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("unsupported schema version")
        return value

    @field_validator("occurred_at")
    @classmethod
    def aware_timestamp(cls, value):
        return _time(datetime.fromisoformat(value)).isoformat()

    @model_validator(mode="after")
    def adventure_scope(self):
        if self.kind.startswith("adventure_") != (self.adventure_id is not None):
            raise ValueError("adventure receipts require exactly one synthetic adventure ID")
        return self


class WorldDirector:
    """A manually ticked, bounded fixture pilot. No provider or canon input exists.

    Use a dedicated database/world for this director. Existing planner callers
    keep UTC calendar days; this new pilot defaults to rolling 24-hour claims.
    Its planner attribute can be passed to LangGraphRuntime for projections.
    """

    def __init__(self, path: str | Path, world_id: str = "synthetic-world", *,
                 cadence: Literal["utc_calendar_day", "rolling_24h"] = "rolling_24h"):
        self.planner = WorldPlannerStore(path, world_id, cadence=cadence)
        self.world_id = world_id
        self.cadence = cadence
        with self.planner._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS director_events(
                  world TEXT NOT NULL, event_id TEXT NOT NULL, event_digest TEXT NOT NULL,
                  occurred_at TEXT NOT NULL, received_at TEXT NOT NULL, event_json TEXT NOT NULL,
                  PRIMARY KEY(world,event_id));
                CREATE TABLE IF NOT EXISTS director_cycles(
                  world TEXT NOT NULL, cycle TEXT NOT NULL, claimed_at TEXT NOT NULL,
                  status TEXT NOT NULL, claim_token TEXT NOT NULL, error_code TEXT,
                  snapshot_json TEXT NOT NULL, snapshot_digest TEXT NOT NULL,
                  request_json TEXT, request_digest TEXT,
                  PRIMARY KEY(world,cycle));
            """)
            if db.execute("SELECT 1 FROM world_cycles WHERE world=? LIMIT 1", (world_id,)).fetchone() and not db.execute(
                    "SELECT 1 FROM director_cycles WHERE world=? LIMIT 1", (world_id,)).fetchone():
                raise ValueError("director requires its own confirmed-input history")

    def record_events(self, events: list[dict | ConfirmedWorldEvent], *,
                      received_at: datetime | None = None) -> dict:
        received = _time(received_at)
        if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS_PER_CALL:
            raise ValueError("admit 1..64 synthetic events at a time")
        validated = [ConfirmedWorldEvent.model_validate(event) for event in events]
        added = 0
        with self.planner._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            history = [self._checked_event_row(row) for row in db.execute(
                "SELECT * FROM director_events WHERE world=?", (self.world_id,))]
            count = len(history)
            for event in validated:
                data = event.model_dump()
                envelope = {"world_id": self.world_id, "event": data, "received_at": received.isoformat()}
                digest = _digest(envelope)
                existing = next((item for item in history if item["event"]["event_id"] == event.event_id), None)
                if existing:
                    if existing["event"] != data:
                        raise ValueError("confirmed event ID cannot change")
                    continue
                if _time(datetime.fromisoformat(event.occurred_at)) > received:
                    raise ValueError("future events are not confirmed")
                if count + added >= MAX_RETAINED_EVENTS:
                    raise ValueError("synthetic ledger budget exhausted")
                if event.adventure_id is not None:
                    adventure = [item for item in history if item["event"]["adventure_id"] == event.adventure_id]
                    if any(item["event"]["kind"] == event.kind for item in adventure):
                        raise ValueError("adventure transition already confirmed under another receipt")
                    if event.kind == "adventure_completed":
                        started = next((item for item in adventure if item["event"]["kind"] == "adventure_started"), None)
                        if (started is None or datetime.fromisoformat(started["event"]["occurred_at"]) > datetime.fromisoformat(event.occurred_at)
                                or datetime.fromisoformat(started["received_at"]) > received):
                            raise ValueError("completion requires an earlier confirmed adventure start")
                db.execute("INSERT INTO director_events VALUES(?,?,?,?,?,?)", (
                    self.world_id, event.event_id, digest, event.occurred_at, received.isoformat(), _json(data)))
                history.append(envelope)
                added += 1
        return {"status": "recorded", "added": added, "duplicates": len(events) - added}

    @staticmethod
    def _checked_event_row(row):
        event = ConfirmedWorldEvent.model_validate_json(row["event_json"])
        received = _time(datetime.fromisoformat(row["received_at"])).isoformat()
        envelope = {"world_id": row["world"], "event": event.model_dump(), "received_at": received}
        if (event.event_id != row["event_id"] or event.occurred_at != row["occurred_at"]
                or received != row["received_at"] or event.occurred_at > received
                or _digest(envelope) != row["event_digest"]):
            raise ValueError("confirmed event integrity check failed")
        return envelope

    def _snapshot(self, db, timestamp: datetime) -> dict:
        entries, started, completed = [], set(), set()
        encounters = loci = 0
        for row in db.execute("SELECT * FROM director_events WHERE world=? ORDER BY event_id", (self.world_id,)):
            envelope = self._checked_event_row(row)
            event = ConfirmedWorldEvent.model_validate(envelope["event"])
            if datetime.fromisoformat(row["received_at"]) > timestamp or datetime.fromisoformat(event.occurred_at) > timestamp:
                continue
            entries.append({"event_id": event.event_id, "event_sha256": row["event_digest"],
                            "received_at": row["received_at"]})
            if event.kind == "adventure_started":
                started.add(event.adventure_id)
            elif event.kind == "adventure_completed":
                completed.add(event.adventure_id)
            elif event.kind == "encounter_observed":
                encounters += 1
            else:
                loci += 1
        if not completed.issubset(started):
            raise ValueError("confirmed adventure history integrity check failed")
        counts = WorldObservations(active_adventures=len(started - completed),
                                   completed_adventures=len(completed), encounters=encounters,
                                   discovered_loci=loci).model_dump()
        return {"schema_version": 1, "source": "synthetic_fixture", "cutoff_at": timestamp.isoformat(),
                "confirmed_events": entries, "observations": counts}

    def _cycle_at(self, db, timestamp: datetime) -> str:
        if self.cadence == "utc_calendar_day":
            return timestamp.date().isoformat()
        last = db.execute("SELECT cycle,claimed_at FROM director_cycles WHERE world=? ORDER BY claimed_at DESC LIMIT 1",
                          (self.world_id,)).fetchone()
        if last is not None and timestamp < datetime.fromisoformat(last["claimed_at"]) + timedelta(hours=24):
            return last["cycle"]
        return timestamp.isoformat()

    def tick(self, *, now: datetime | None = None) -> dict:
        timestamp = _time(now)
        token = uuid.uuid4().hex
        with self.planner._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cycle = self._cycle_at(db, timestamp)
            existing = db.execute("SELECT * FROM director_cycles WHERE world=? AND cycle=?", (self.world_id, cycle)).fetchone()
            if existing is not None:
                return self._result(db, existing)
            latest = db.execute("SELECT cycle FROM director_cycles WHERE world=? ORDER BY cycle DESC LIMIT 1",
                                (self.world_id,)).fetchone()
            if latest is not None and cycle <= latest["cycle"]:
                return {"cycle": cycle, "status": "outdated", "batch_requests": [],
                        "latest_plan": self.planner._record(self.planner._latest_row(db))}
            snapshot = self._snapshot(db, timestamp)
            db.execute("INSERT INTO director_cycles(world,cycle,claimed_at,status,claim_token,snapshot_json,snapshot_digest) "
                       "VALUES(?,?,?,'running',?,?,?)", (self.world_id, cycle, timestamp.isoformat(), token, _json(snapshot), _digest(snapshot)))
        # The planner owns bounded enum validation, fenced acceptance and lineage.
        # No provider callback or private canon is exposed by this fixture surface.
        result = self.planner.tick(now=timestamp, observations=snapshot["observations"],
                                   fixture_policy="confirmed_events")
        if result["cycle"] != cycle:
            self._close(cycle, token, "rejected", "planner_window_mismatch")
        elif result["status"] == "accepted":
            self._finalize(cycle, token)
        elif result["status"] != "running":
            self._close(cycle, token, result["status"], result["error_code"])
        return self.cycle_status(cycle)

    def _close(self, cycle, token, status, error_code):
        with self.planner._connect() as db:
            db.execute("UPDATE director_cycles SET status=?,error_code=? WHERE world=? AND cycle=? AND claim_token=? AND status='running'",
                       (status, error_code, self.world_id, cycle, token))

    def _finalize(self, cycle: str, token: str):
        with self.planner._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM director_cycles WHERE world=? AND cycle=?", (self.world_id, cycle)).fetchone()
            if row is None or row["status"] != "running" or row["claim_token"] != token:
                return
            snapshot = self._checked_snapshot(row)
            plan = self.planner._record(db.execute("SELECT * FROM world_plans WHERE world=? AND cycle=?",
                                                   (self.world_id, cycle)).fetchone())
            if plan is None:
                raise ValueError("accepted cycle requires an accepted planner revision")
            claim = db.execute("SELECT * FROM world_cycles WHERE world=? AND cycle=?", (self.world_id, cycle)).fetchone()
            previous = (None if claim["previous_plan_id"] is None else self.planner._record(db.execute(
                "SELECT * FROM world_plans WHERE world=? AND id=?", (self.world_id, claim["previous_plan_id"])).fetchone()))
            expected_input = {"schema_version": 1, "cycle": cycle, "observations": snapshot["observations"],
                              "previous_plan": None if previous is None else previous["plan"],
                              "output_schema": WorldPlan.model_json_schema(), "private_canon": None,
                              "fixture_policy": "confirmed_events"}
            if claim["mode"] != "fixture" or claim["input_digest"] != _digest(expected_input):
                db.execute("UPDATE director_cycles SET status='rejected',error_code='planner_input_mismatch' "
                           "WHERE world=? AND cycle=? AND claim_token=? AND status='running'", (self.world_id, cycle, token))
                return
            counts = snapshot["observations"]
            # Authored proposal categories use confirmed observations; these do
            # not become new events or mutate ongoing adventure scope.
            opportunity = ("habitat_observation" if counts["completed_adventures"] else
                           "shelter_care" if counts["active_adventures"] else "shared_discovery")
            request = {"schema_version": 1, "world_id": self.world_id, "cycle": cycle,
                       "plan_revision": plan["revision"], "plan_sha256": plan["plan_digest"],
                       "confirmed_input_sha256": row["snapshot_digest"],
                       "opportunity": opportunity, "status": "draft", "runtime_action": "none",
                       "content_kinds": ["world", "map", "quest", "item", "asset"],
                       "max_catalog_entries": 5, "max_paid_requests": 0,
                       "acquisition_policy": "no_pokemon_or_rewards"}
            request["request_id"] = _digest(request)
            db.execute("UPDATE director_cycles SET status='accepted',request_json=?,request_digest=? "
                       "WHERE world=? AND cycle=? AND claim_token=? AND status='running'",
                       (_json(request), _digest(request), self.world_id, cycle, token))
            return True

    @staticmethod
    def _checked_snapshot(row):
        snapshot = json.loads(row["snapshot_json"])
        if _digest(snapshot) != row["snapshot_digest"]:
            raise ValueError("director input snapshot integrity check failed")
        WorldObservations.model_validate(snapshot["observations"])
        return snapshot

    def _result(self, db, row):
        snapshot = self._checked_snapshot(row)
        requests = []
        if row["request_json"] is not None:
            request = json.loads(row["request_json"])
            if _digest(request) != row["request_digest"] or _digest({key: value for key, value in request.items() if key != "request_id"}) != request["request_id"]:
                raise ValueError("director outbox integrity check failed")
            requests.append(request)
        return {"schema_version": 1, "mode": "fixture", "cadence": self.cadence,
                "cycle": row["cycle"], "status": row["status"], "error_code": row["error_code"],
                "confirmed_input_sha256": row["snapshot_digest"], "cutoff_at": snapshot["cutoff_at"],
                "confirmed_event_count": len(snapshot["confirmed_events"]),
                "observations": snapshot["observations"], "batch_requests": requests,
                "paid_requests": 0, "latest_plan": self.planner._record(self.planner._latest_row(db))}

    def cycle_status(self, cycle: str) -> dict:
        with self.planner._connect() as db:
            row = db.execute("SELECT * FROM director_cycles WHERE world=? AND cycle=?", (self.world_id, cycle)).fetchone()
            if row is None:
                raise ValueError("unknown director cycle")
            return self._result(db, row)

    def recover(self, *, now: datetime | None = None, max_age_seconds: int = 300) -> dict:
        """Recover accepted outboxes; uncertain calls close without being retried."""
        timestamp = _time(now)
        self.planner.mark_stale_unknown(now=timestamp, max_age_seconds=max_age_seconds)
        with self.planner._connect() as db:
            pending = db.execute("SELECT * FROM director_cycles WHERE world=? AND status='running'",
                                 (self.world_id,)).fetchall()
        recovered = unknown = 0
        for row in pending:
            state = self.planner.cycle_status(row["cycle"])
            if state["status"] == "accepted":
                recovered += bool(self._finalize(row["cycle"], row["claim_token"]))
            elif state["status"] in {"unknown", "rejected", "superseded"}:
                self._close(row["cycle"], row["claim_token"], state["status"], state["error_code"])
                unknown += 1
            elif datetime.fromisoformat(row["claimed_at"]) <= timestamp - timedelta(seconds=max_age_seconds):
                self._close(row["cycle"], row["claim_token"], "unknown", "interrupted_director_claim")
                unknown += 1
        return {"recovered_outboxes": recovered, "closed_uncertain_cycles": unknown,
                "paid_requests": 0, "latest_plan": self.planner.latest_plan()}

    def status(self) -> dict:
        with self.planner._connect() as db:
            rows = db.execute("SELECT * FROM director_cycles WHERE world=? ORDER BY claimed_at", (self.world_id,)).fetchall()
            return {"schema_version": 1, "mode": "fixture", "cadence": self.cadence,
                    "confirmed_events": db.execute("SELECT count(*) FROM director_events WHERE world=?", (self.world_id,)).fetchone()[0],
                    "cycles": [self._result(db, row) for row in rows],
                    "paid_requests": 0, "max_batch_requests_per_cycle": MAX_BATCH_REQUESTS_PER_CYCLE}
