"""A bounded, local candidate factory; never installs or admits game content.

The six deterministic specialist jobs reuse BatchQueue fencing and receipts.
Maps reuse the accepted RegionQueue and native converter in a separate queue.
There is deliberately no model, shell, network, save, or publication adapter.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import secrets
import tempfile
import time

from genetics.adventure_package import publish
from genetics.batches import BatchQueue
from genetics.primers import canonical, digest, hash_id, identifier
from genetics.region_package import RegionQueue, export_region, native_files, require, validate

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "helix-content-factory-fixture-v1"
ROLES = ("world", "maps", "quests", "items", "assets", "validation")
REGION_CONTENT = "eb8d1d4f97636f0ea7b5b47146063dd0bdcf7230a543985251e4111d08da56df"
REGION_PACKAGE = "719aca9d6d78f3e4bdbdd349759d5215b893518721facd8e582dbcfeffa92c51"


class BudgetExceeded(ValueError):
    """A durable bound was reached; reopening never resets usage."""


@dataclass(frozen=True)
class FactoryBudget:
    max_claims: int = 12
    max_claims_per_job: int = 3
    max_result_bytes: int = 32768
    max_total_result_bytes: int = 131072
    max_native_claims: int = 18
    run_seconds: int = 30
    requests: int = 0
    tokens: int = 0
    cost_microusd: int = 0

    def validate(self):
        limits = {"max_claims": (1, 24), "max_claims_per_job": (1, 4),
                  "max_result_bytes": (128, 131072), "max_total_result_bytes": (128, 524288),
                  "max_native_claims": (6, 24), "run_seconds": (1, 60)}
        for field, (low, high) in limits.items():
            value = getattr(self, field)
            require(type(value) is int and low <= value <= high, "Invalid factory budget: " + field)
        require(all(type(getattr(self, k)) is int and getattr(self, k) == 0
                    for k in ("requests", "tokens", "cost_microusd")), "Fixture external budget must be zero")


def _region():
    value = json.loads((ROOT / "data/regions/helix-field-v2.json").read_bytes())
    require(digest(value) == REGION_CONTENT, "Pinned factory region changed")
    validate(value)
    return value


def _request(value):
    if value is None:
        return None
    require(isinstance(value, dict) and set(value) == {"request_id", "plan_sha256"},
            "Factory request must contain only proposal IDs")
    hash_id(value["request_id"]); hash_id(value["plan_sha256"])
    return dict(value)


class ContentFactory(BatchQueue):
    """One immutable batch per directory, six jobs, independently retained results."""

    def __init__(self, directory, *, max_workers=4, budget=None):
        self.budget = FactoryBudget() if budget is None else budget
        self.budget.validate()
        super().__init__(directory, max_workers=max_workers)
        try:
            require(all(row[0] in ROLES for row in self.db.execute("SELECT DISTINCT stage FROM jobs")),
                    "Content factory needs a factory-only queue")
            with self.transaction():
                raw = canonical(asdict(self.budget)).decode()
                prior = self.db.execute("SELECT value FROM settings WHERE key='factory_budget'").fetchone()
                require(prior is None or prior[0] == raw, "Reopen with the original factory budget")
                self.db.execute("INSERT OR IGNORE INTO settings VALUES('factory_budget',?)", (raw,))
        except BaseException:
            self.close()
            raise

    def plan(self, adventure):
        raise ValueError("Factory accepts plan_fixture only")

    def begin_external(self, *args, **kwargs):
        raise ValueError("Factory fixture cannot invoke external inference")

    def plan_fixture(self, request=None):
        region = _region()
        source = {"schema": SCHEMA, "mode": "deterministic_fixture", "model": "none",
                  "region_content_sha256": REGION_CONTENT, "request": _request(request),
                  "request_authority": "proposal_only", "runtime_action": "none",
                  "acquisition_policy": "no_new_individuals", "coral": "prepared_blocked"}
        batch = digest(source)
        ids = {role: digest([SCHEMA, batch, role]) for role in ROLES}
        with self.transaction():
            prior = self.db.execute("SELECT value FROM settings WHERE key='factory_batch'").fetchone()
            require(prior is None or prior[0] == batch, "Changed batch requires a new factory directory")
            self.db.execute("INSERT OR IGNORE INTO settings VALUES('factory_batch',?)", (batch,))
            publish(self.path / "inputs" / "batch.json", canonical(source))
            publish(self.path / "inputs" / "region.json", canonical(region))
            for role, job in ids.items():
                payload = {"schema": SCHEMA, "batch_id": batch, "role": role,
                           "model": "none", "external_generation": False}
                raw = canonical(payload).decode()
                before = self.db.execute("SELECT payload FROM jobs WHERE id=?", (job,)).fetchone()
                require(before is None or before[0] == raw, "Factory job input changed")
                self.db.execute("INSERT OR IGNORE INTO jobs(id,adventure_id,owner_id,stage,payload,payload_sha256) VALUES(?,?,?,?,?,?)",
                                (job, batch, digest([batch, role]), role, raw, digest(payload)))
                if before is None:
                    self._event(job, "planned", {"input_sha256": digest(payload)}, time.time())
            for role in ROLES:
                deps = [] if role == "world" else (list(ROLES[1:-1]) if role == "validation" else ["world"])
                self.db.executemany("INSERT OR IGNORE INTO dependencies VALUES(?,?)", [(ids[role], ids[d]) for d in deps])
        return {"batch_id": batch, "job_ids": ids, "jobs": len(ids), "request": source["request"]}

    def _inputs(self):
        source = json.loads((self.path / "inputs/batch.json").read_bytes())
        row = self.db.execute("SELECT value FROM settings WHERE key='factory_batch'").fetchone()
        require(row is not None and digest(source) == row[0], "Factory input checksum mismatch")
        region = json.loads((self.path / "inputs/region.json").read_bytes())
        require(digest(region) == REGION_CONTENT and region == _region(), "Factory region input changed")
        return source, region

    def claim(self, worker, *, stage=None, lease_seconds=30, now=None):
        """BatchQueue's claim protocol with atomic per-batch/per-specialist budgets."""
        identifier(worker, "worker")
        require(stage is None or stage in ROLES, "Unsupported factory role")
        require(type(lease_seconds) is int and 10 <= lease_seconds <= 60, "Factory lease must be 10..60 seconds")
        now = self._time(now)
        with self.transaction():
            self._expire(now)
            if self.db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('leased','running')").fetchone()[0] >= self.max_workers:
                return None
            row = self.db.execute("""SELECT j.* FROM jobs j WHERE j.status='pending'
                AND (? IS NULL OR j.stage=?) AND NOT EXISTS(
                SELECT 1 FROM dependencies d JOIN jobs p ON p.id=d.depends_on
                WHERE d.job_id=j.id AND p.status!='complete') ORDER BY j.id LIMIT 1""", (stage, stage)).fetchone()
            if row is None:
                return None
            if sum(r[0] for r in self.db.execute("SELECT attempt FROM jobs")) >= self.budget.max_claims:
                raise BudgetExceeded("Factory claim budget exhausted")
            if row["attempt"] >= self.budget.max_claims_per_job:
                raise BudgetExceeded("Specialist claim budget exhausted")
            self._inputs()
            for dep in self.db.execute("SELECT p.* FROM dependencies d JOIN jobs p ON p.id=d.depends_on WHERE d.job_id=?", (row["id"],)):
                self._verify_result(dep, dep["result_sha256"])
            token = secrets.token_hex(16)
            self.db.execute("UPDATE jobs SET status='leased',worker=?,token=?,lease_until=?,attempt=attempt+1 WHERE id=?",
                            (worker, token, now + lease_seconds, row["id"]))
            self._event(row["id"], "claimed", {"worker": worker, "attempt": row["attempt"] + 1}, now)
            return {"job_id": row["id"], "token": token, "lease_until": now + lease_seconds,
                    "attempt": row["attempt"] + 1, "payload": json.loads(row["payload"])}

    def release(self, claim, *, reason="fixture-interruption", now=None):
        require(reason in ("fixture-interruption", "deadline", "invalid-output"), "Unsupported release reason")
        now = self._time(now)
        with self.transaction():
            self._owned(claim["job_id"], claim["token"], now, ("leased",))
            self.db.execute("UPDATE jobs SET status='pending',worker=NULL,token=NULL,lease_until=NULL WHERE id=?", (claim["job_id"],))
            self._event(claim["job_id"], "released", {"reason": reason}, now)

    def heartbeat(self, identity, token, *, lease_seconds=30, now=None):
        require(type(lease_seconds) is int and 10 <= lease_seconds <= 60, "Factory lease must be 10..60 seconds")
        return super().heartbeat(identity, token, lease_seconds=lease_seconds, now=now)

    def result(self, payload):
        source, region = self._inputs()
        batch = digest(source)
        require(isinstance(payload, dict) and payload == {"schema": SCHEMA, "batch_id": batch, "role": payload.get("role"),
                            "model": "none", "external_generation": False} and payload["role"] in ROLES,
                "Unsupported factory payload or action")
        role = payload["role"]
        identity = lambda kind: digest([SCHEMA, batch, kind])
        if role == "world":
            value = {"world_id": identity("candidate-world"), "status": "candidate",
                     "region_id": region["region_id"], "theme": "synthetic water observation",
                     "established_events": [], "player_choices": [], "request": source["request"]}
        elif role == "maps":
            files, _ = native_files(region)
            value = {"region_content_sha256": REGION_CONTENT, "region_package_sha256": REGION_PACKAGE,
                     "map_ids": [m["map_json"]["id"] for m in region["maps"]],
                     "files": {key: sha256(raw).hexdigest() for key, raw in sorted(files.items())},
                     "generation": "accepted_fixture_reconversion", "installed": False}
        elif role == "quests":
            value = {"quest_id": identity("candidate-quest"), "status": "proposal",
                     "title": {"en": "Observe the water marker", "pt": "Observe o marcador de agua"},
                     "map_id": region["maps"][0]["map_json"]["id"],
                     "item_id": identity("candidate-item"), "asset_id": identity("candidate-asset"),
                     "actions": [], "effects": [], "rewards": [], "receipts": [],
                     "activation": "requires_separate_review", "player_choice": "unassigned"}
        elif role == "items":
            value = {"item_id": identity("candidate-item"), "name": "synthetic water marker",
                     "kind": "catalog_only", "native_item_id": None, "grant_count": 0,
                     "effects": [], "asset_id": identity("candidate-asset")}
        elif role == "assets":
            value = {"asset_id": identity("candidate-asset"), "kind": "synthetic-indexed-tile",
                     "width": 8, "height": 8, "palette": ["#FFFFFF", "#5B358B"],
                     "pixels": [[int(x == y or x + y == 7) for x in range(8)] for y in range(8)],
                     "native_installation": False, "source": "deterministic-public-fixture"}
        else:
            rows = list(self.db.execute("SELECT * FROM jobs WHERE stage!='validation' ORDER BY stage"))
            require(len(rows) == 5 and all(r["status"] == "complete" for r in rows), "Incomplete specialist dependencies")
            for row in rows:
                self._verify_result(row, row["result_sha256"])
            value = {"candidates": {r["stage"]: r["result_sha256"] for r in rows},
                     "stable_references_verified": True, "native_map_validation": validate(region),
                     "status": "candidate_only", "installation": "not_attempted",
                     "playability": "not_established_by_factory"}
        return {"schema": SCHEMA, "batch_id": batch, "role": role, "input_sha256": digest(payload),
                "runtime_action": "none", "acquisition_policy": "no_new_individuals", "candidate": value}

    def _verify_result(self, row, result_sha256):
        payload = json.loads(row["payload"])
        require(digest(payload) == row["payload_sha256"], "Factory payload checksum mismatch")
        expected = self.result(payload)
        raw = (self.path / "results" / (result_sha256 + ".json")).read_bytes()
        require(raw == canonical(expected) and digest(expected) == result_sha256, "Factory result differs from validated candidate")
        self._check_result_budget(result_sha256, raw)
        if row["stage"] == "maps":
            self._verify_native()

    def _result_paths(self):
        return [*sorted((self.path / "results").glob("*.json")),
                *sorted((self.path / "native-queue/results").glob("*.json"))]

    def _check_result_budget(self, checksum, raw, *, directory=None):
        if len(raw) > self.budget.max_result_bytes:
            raise BudgetExceeded("Specialist result byte budget exhausted")
        destination = (self.path / "results" if directory is None else directory) / (checksum + ".json")
        used = sum(p.stat().st_size for p in self._result_paths() if p != destination)
        if used + len(raw) > self.budget.max_total_result_bytes:
            raise BudgetExceeded("Factory result byte budget exhausted")

    def _run_native(self, deadline):
        _, region = self._inputs()
        queue = RegionQueue(self.path / "native-queue", max_workers=1)
        try:
            queue.plan_region(region)
            while queue.summary()["counts"].get("complete", 0) != 6:
                if time.monotonic() >= deadline:
                    raise BudgetExceeded("Factory run deadline exhausted")
                # Separate processes coordinate this budget reservation using
                # the parent WAL lock as well as the child's claim fencing.
                with self.transaction():
                    if sum(r[0] for r in queue.db.execute("SELECT attempt FROM jobs")) >= self.budget.max_native_claims:
                        raise BudgetExceeded("Native conversion claim budget exhausted")
                    claim = queue.claim("factory-native", lease_seconds=10)
                require(claim is not None, "Native fixture is leased or blocked; resume after reconciliation/expiry")
                try:
                    value = queue.result(claim["payload"])
                    checksum = digest(value)
                    raw = canonical(value)
                    with self.transaction():
                        self._check_result_budget(checksum, raw, directory=queue.path / "results")
                        publish(queue.path / "results" / (checksum + ".json"), raw)
                    queue.complete(claim["job_id"], claim["token"], checksum)
                except BaseException:
                    with queue.transaction():
                        row = queue.db.execute("SELECT * FROM jobs WHERE id=?", (claim["job_id"],)).fetchone()
                        if row["status"] == "leased" and row["token"] == claim["token"]:
                            queue.db.execute("UPDATE jobs SET status='pending',worker=NULL,token=NULL,lease_until=NULL WHERE id=?", (row["id"],))
                            queue._event(row["id"], "released", {"reason": "fixture-interruption"}, time.time())
                    raise
            for row in queue.db.execute("SELECT * FROM jobs"):
                queue._verify_result(row, row["result_sha256"])
        finally:
            queue.close()

    def _verify_native(self):
        require((self.path / "native-queue/batch.sqlite3").is_file(), "Native conversion receipts missing")
        queue = RegionQueue(self.path / "native-queue", max_workers=1)
        try:
            rows = list(queue.db.execute("SELECT * FROM jobs"))
            require(len(rows) == 6 and all(r["status"] == "complete" for r in rows), "Native conversion receipts incomplete")
            for row in rows:
                queue._verify_result(row, row["result_sha256"])
        finally:
            queue.close()

    def finish_fixture(self, claim, *, now=None, _deadline=None):
        """Persist before completion; loss of the caller is safe to resume."""
        self._owned(claim["job_id"], claim["token"], self._time(now), ("leased",))
        deadline = time.monotonic() + self.budget.run_seconds if _deadline is None else _deadline
        value = self.result(claim["payload"])
        raw = canonical(value)
        checksum = digest(value)
        with self.transaction():
            self._check_result_budget(checksum, raw)
        if claim["payload"]["role"] == "maps":
            self._run_native(deadline)
        if time.monotonic() >= deadline:
            raise BudgetExceeded("Factory run deadline exhausted")
        with self.transaction():
            self._owned(claim["job_id"], claim["token"], self._time(now), ("leased",))
            self._check_result_budget(checksum, raw)
            publish(self.path / "results" / (checksum + ".json"), raw)
        self.complete(claim["job_id"], claim["token"], checksum, now=now)
        return checksum

    def run_fixture(self, worker="factory-fixture", *, max_jobs=None):
        require(max_jobs is None or type(max_jobs) is int and 0 <= max_jobs <= 6, "max_jobs must be 0..6")
        deadline = time.monotonic() + self.budget.run_seconds
        count = 0
        while max_jobs is None or count < max_jobs:
            if time.monotonic() >= deadline:
                raise BudgetExceeded("Factory run deadline exhausted")
            claim = self.claim(worker)
            if claim is None:
                break
            try:
                self.finish_fixture(claim, _deadline=deadline)
            except BaseException:
                # The runner owns cancellation cleanup. Abrupt process death
                # instead recovers through the existing lease-expiry protocol.
                row = self.db.execute("SELECT status,token FROM jobs WHERE id=?", (claim["job_id"],)).fetchone()
                if row["status"] == "leased" and row["token"] == claim["token"]:
                    try:
                        self.release(claim)
                    except ValueError:
                        pass  # An expired/reassigned lease belongs to recovery.
                raise
            count += 1
        return count

    def status(self):
        usage = {"claims": sum(r[0] for r in self.db.execute("SELECT attempt FROM jobs")),
                 "result_bytes": sum(p.stat().st_size for p in self._result_paths()),
                 "requests": 0, "tokens": 0, "cost_microusd": 0}
        native = None
        if (self.path / "native-queue/batch.sqlite3").exists():
            child = RegionQueue(self.path / "native-queue", max_workers=1)
            try:
                native = {**child.summary(), "claims": sum(r[0] for r in child.db.execute("SELECT attempt FROM jobs"))}
            finally:
                child.close()
        return {**self.summary(), "budget": asdict(self.budget), "usage": usage,
                "jobs": self.page()["items"], "native_queue": native, "runtime_action": "none"}

    def export_candidate(self, output):
        """Manifest-last immutable local export; incomplete identical retries resume."""
        output = Path(output)
        require(not output.is_symlink(), "Symlinked factory output refused")
        source, region = self._inputs()
        rows = list(self.db.execute("SELECT * FROM jobs ORDER BY stage"))
        require(len(rows) == 6 and all(r["status"] == "complete" for r in rows), "All factory jobs must be complete")
        files = {"input.json": canonical(source)}
        for row in rows:
            self._verify_result(row, row["result_sha256"])
            files["candidates/" + row["stage"] + ".json"] = canonical(self.result(json.loads(row["payload"])))
        self._run_native(time.monotonic() + self.budget.run_seconds)
        with tempfile.TemporaryDirectory() as temporary:
            native = Path(temporary) / "native"
            manifest = export_region(region, native)
            require(manifest["package_sha256"] == REGION_PACKAGE, "Native fixture export identity changed")
            files.update({"native/" + p.relative_to(native).as_posix(): p.read_bytes() for p in native.rglob("*") if p.is_file()})
        manifest = {"schema": SCHEMA, "batch_id": digest(source), "status": "candidate_only",
                    "request": source["request"], "runtime_action": "none", "coral": "prepared_blocked",
                    "acquisition_policy": "no_new_individuals", "source_mode": "deterministic_fixture",
                    "native_region_package_sha256": REGION_PACKAGE,
                    "files": {k: sha256(v).hexdigest() for k, v in sorted(files.items())}}
        manifest["package_sha256"] = digest(manifest)
        if output.exists():
            actual = {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file() or p.is_symlink()}
            require(actual <= set(files) | {"manifest.json"}, "Unlisted factory export files")
            require(not any(p.is_symlink() for p in output.rglob("*")), "Symlinked factory export refused")
            if "manifest.json" in actual:
                require(actual == set(files) | {"manifest.json"}, "Committed factory export inventory changed")
        for name, raw in sorted(files.items()):
            publish(output / name, raw)
        publish(output / "manifest.json", canonical(manifest))
        return manifest
