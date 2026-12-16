"""Immutable expansion plans and bounded build jobs; no save or reward authority.

Reuses BatchQueue's WAL transactions, fencing, expiry and explicit reconciliation.
The old content_release v13 observer is deliberately not relabelled: new native
proofs bind exact builds, ordinary saves and independently reviewed screenshots.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import subprocess
import sys
import time
from typing import Annotated, Literal, get_origin

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from genetics.adventure_package import publish
from genetics.batches import BatchQueue
from genetics.primers import canonical, digest, identifier
from game_agents.public_lore import validate_public_value

ROOT = Path(__file__).resolve().parents[1]
BASE_ROM = "e686fcb517de2f551dfa14ca2e89baf53fb96f98ea3fef3e280da4f896feceb9"
BASE_ELF = "1e335deda999df44f9e206fd9e07098f4bda40bcef1e5244f9059413313e3caa"
UPSTREAM = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
STAGES = ("validate", "convert", "build", "verify", "candidate")
CORE_RESOURCES = ("rom_bytes", "ewram_bytes", "iwram_bytes", "saveblock3_bytes")
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Id = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_-]{0,95}$")]
Amount = Annotated[int, Field(ge=0, le=2**31-1)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_json(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def read_json(path, limit=1048576):
    path = Path(path)
    require(path.stat().st_size <= limit, "JSON byte budget exceeded")
    return unique_json(path.read_bytes())


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              revalidate_instances="always")

    @model_validator(mode="before")
    @classmethod
    def exact_literals(cls, value):
        if isinstance(value, dict):
            value = dict(value)
            # A before-validator makes Pydantic treat JSON arrays as Python
            # lists; normalize only declared immutable sequence fields.
            for name, field in cls.model_fields.items():
                if get_origin(field.annotation) is tuple and isinstance(value.get(name), list):
                    value[name] = tuple(value[name])
            for name in ("schema_version", "provider_requests"):
                if name in value:
                    require(type(value[name]) is int, "Integer literal required: " + name)
        return value

    @property
    def sha256(self):
        return digest(self.model_dump(mode="json"))

    @classmethod
    def read(cls, path):
        # JSON mode intentionally accepts JSON arrays as immutable tuples.
        return cls.model_validate_json(canonical(read_json(path)))


class Localized(Contract):
    en: str = Field(min_length=1, max_length=160)
    pt: str = Field(min_length=1, max_length=160)

    @model_validator(mode="after")
    def public_only(self):
        validate_public_value(self.model_dump())
        require(all("\x00" not in text and "{" not in text for text in (self.en, self.pt)),
                "Unsupported text control")
        return self


class FilePin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    path: str = Field(min_length=1, max_length=256)
    sha256: Digest

    @model_validator(mode="after")
    def relative(self):
        path = Path(self.path)
        require(not path.is_absolute() and ".." not in path.parts and "\\" not in self.path,
                "File pins must stay inside the workspace")
        return self


class BuildPin(Contract):
    rom_sha256: Digest
    elf_sha256: Digest


class Dependency(Contract):
    expansion_id: Id
    manifest_sha256: Digest


class Requirement(Contract):
    capability_id: Id
    version: int = Field(ge=1, le=65535)


class Handler(Contract):
    handler_id: Id
    version: int = Field(ge=1, le=65535)
    source: FilePin


class Reservation(Contract):
    namespace: Literal["map", "event", "trainer", "flag", "var", "species", "profile",
                       "palette", "tile", "quest", "receipt"]
    key: Id

    @property
    def identity(self):
        return (self.namespace, self.key)


class Resource(Contract):
    name: Id
    amount: Amount


class ResourceLimit(Contract):
    name: Id
    used: Amount
    limit: Amount

    @model_validator(mode="after")
    def fits(self):
        require(self.used <= self.limit, "Baseline exceeds resource limit")
        return self


class Content(Contract):
    content_id: Id
    handler_id: Id
    handler_version: int = Field(ge=1, le=65535)
    definition: FilePin
    title: Localized
    # References establish authored composition, never permissions to execute text.
    references: tuple[Id, ...] = Field(default=(), max_length=32)


class Migration(Contract):
    from_layout_sha256: Digest
    to_layout_sha256: Digest
    handler_id: Id
    handler_version: int = Field(ge=1, le=65535)
    evidence: FilePin


class ExpansionManifest(Contract):
    schema_version: Literal[1]
    expansion_id: Id
    kind: Literal["battle_kits", "field_equipment", "catalog_fixture"]
    title: Localized
    base: BuildPin
    upstream_revision: Literal[UPSTREAM] = UPSTREAM
    predecessor: Dependency | None = None
    dependencies: tuple[Dependency, ...] = Field(default=(), max_length=16)
    requires: tuple[Requirement, ...] = Field(min_length=1, max_length=32)
    contents: tuple[Content, ...] = Field(min_length=1, max_length=64)
    files: tuple[FilePin, ...] = Field(min_length=1, max_length=256)
    reservations: tuple[Reservation, ...] = Field(default=(), max_length=256)
    resources: tuple[Resource, ...] = Field(min_length=4, max_length=32)
    save_layout_sha256: Digest
    migration: Migration | None = None
    mode: Literal["fixture"] = "fixture"
    provider_requests: Literal[0] = 0
    runtime_installation: Literal["compiled_only"] = "compiled_only"
    acquisition_policy: Literal["no_new_individuals"] = "no_new_individuals"
    coral: Literal["prepared_blocked"] = "prepared_blocked"

    @model_validator(mode="after")
    def coherent(self):
        require(self.base.rom_sha256 == BASE_ROM and self.base.elf_sha256 == BASE_ELF,
                "Expansion root must be exact retained Jev candidate08")
        for values, label in (([c.content_id for c in self.contents], "content"),
                              ([p.path for p in self.files], "file"),
                              ([r.identity for r in self.reservations], "reservation"),
                              ([r.name for r in self.resources], "resource"),
                              ([r.capability_id for r in self.requires], "capability"),
                              ([d.expansion_id for d in self.dependencies], "dependency")):
            require(len(values) == len(set(values)), "Duplicate " + label)
        require(set(CORE_RESOURCES) <= {r.name for r in self.resources}, "Missing core resource budget")
        if self.predecessor is not None:
            require(self.predecessor.expansion_id not in {d.expansion_id for d in self.dependencies},
                    "Predecessor already supplies this dependency")
        return self


class Capabilities(Contract):
    schema_version: Literal[1]
    base: BuildPin
    save_layout_sha256: Digest
    capabilities: tuple[Requirement, ...] = Field(min_length=1, max_length=64)
    handlers: tuple[Handler, ...] = Field(min_length=1, max_length=64)
    resources: tuple[ResourceLimit, ...] = Field(min_length=4, max_length=32)
    occupied: tuple[Reservation, ...] = Field(default=(), max_length=4096)
    available: tuple[Reservation, ...] = Field(default=(), max_length=4096)
    audit: FilePin

    @model_validator(mode="after")
    def coherent(self):
        require(self.base.rom_sha256 == BASE_ROM and self.base.elf_sha256 == BASE_ELF,
                "Capability inventory is not the exact expansion base")
        for keys in ([c.capability_id for c in self.capabilities],
                     [(h.handler_id, h.version) for h in self.handlers],
                     [r.name for r in self.resources], [r.identity for r in self.occupied],
                     [r.identity for r in self.available]):
            require(len(keys) == len(set(keys)), "Duplicate capability inventory key")
        require(set(CORE_RESOURCES) <= {r.name for r in self.resources}, "Missing core resource inventory")
        require(not {r.identity for r in self.occupied} & {r.identity for r in self.available},
                "Occupied resource cannot be available")
        return self


def verify_file(pin, root=ROOT, max_bytes=64 * 1024 * 1024):
    root = Path(root).resolve()
    path = (root / pin.path).resolve()
    require(path.is_relative_to(root) and path.is_file(), "Pinned file missing or escaped workspace: " + pin.path)
    require(path.stat().st_size <= max_bytes, "Pinned file exceeds byte budget")
    require(sha256(path.read_bytes()).hexdigest() == pin.sha256, "Pinned file checksum mismatch: " + pin.path)
    return path


def load_catalog(directory):
    paths = sorted(Path(directory).glob("*.json"))
    require(len(paths) <= 128, "Catalog exceeds 128 manifests; partition it")
    result = {}
    for path in paths:
        manifest = ExpansionManifest.read(path)
        require(manifest.expansion_id not in result, "Duplicate immutable expansion ID")
        result[manifest.expansion_id] = manifest
    return result


def validate_manifest(manifest, capabilities, catalog=None, *, root=ROOT, check_files=True):
    """Validate complete exact dependency closure; estimates are not binary audits."""
    manifest = ExpansionManifest.model_validate(manifest)
    capabilities = Capabilities.model_validate(capabilities)
    catalog = dict(catalog or {})
    existing = catalog.get(manifest.expansion_id)
    require(existing is None or existing.sha256 == manifest.sha256, "Immutable expansion ID collision")
    catalog[manifest.expansion_id] = manifest
    require(len(catalog) <= 128, "Catalog exceeds 128 manifests")
    visiting, done, ordered = set(), set(), []

    def visit(item):
        require(item.expansion_id not in visiting, "Cyclic expansion dependencies")
        if item.expansion_id in done:
            return
        visiting.add(item.expansion_id)
        for pin in ((*item.dependencies, item.predecessor) if item.predecessor else item.dependencies):
            dep = catalog.get(pin.expansion_id)
            require(dep is not None, "Missing exact dependency: " + pin.expansion_id)
            # Check cycles before hashes so invalid cyclic fixtures diagnose the cause.
            visit(dep)
            require(dep.sha256 == pin.manifest_sha256, "Dependency content hash differs: " + pin.expansion_id)
        visiting.remove(item.expansion_id)
        done.add(item.expansion_id)
        ordered.append(item)
    visit(manifest)
    handlers = {(h.handler_id, h.version): h for h in capabilities.handlers}
    available = {r.identity for r in capabilities.available}
    claimed = {r.identity for r in capabilities.occupied}
    allowed = {r.capability_id: r.version for r in capabilities.capabilities}
    totals = {r.name: r.used for r in capabilities.resources}
    limits = {r.name: r.limit for r in capabilities.resources}
    contents, files, verified = {}, {}, {}
    if check_files:
        verify_file(capabilities.audit, root)
    layout = capabilities.save_layout_sha256
    for item in ordered:
        require(item.base == capabilities.base, "Incompatible native base")
        for request in item.requires:
            require(allowed.get(request.capability_id) == request.version,
                    "Missing exact capability version: " + request.capability_id)
        if item.save_layout_sha256 != layout:
            migration = item.migration
            require(migration is not None and migration.from_layout_sha256 == layout
                    and migration.to_layout_sha256 == item.save_layout_sha256,
                    "Save layout change requires an explicit versioned migration")
            require((migration.handler_id, migration.handler_version) in handlers,
                    "Migration handler is not admitted")
            if check_files:
                verify_file(migration.evidence, root)
            layout = item.save_layout_sha256
        else:
            require(item.migration is None, "Unnecessary or incompatible save migration")
        for reservation in item.reservations:
            require(reservation.identity in available, "Reservation lacks audited availability: " + str(reservation.identity))
            require(reservation.identity not in claimed, "Native reservation collision: " + str(reservation.identity))
            claimed.add(reservation.identity)
        for resource in item.resources:
            require(resource.name in totals, "Unknown resource budget: " + resource.name)
            totals[resource.name] += resource.amount
            require(totals[resource.name] <= limits[resource.name], "Resource budget exceeded: " + resource.name)
        for content in item.contents:
            require(content.content_id not in contents, "Content ID collision: " + content.content_id)
            require((content.handler_id, content.handler_version) in handlers,
                    "Unsupported trusted native handler version: " + content.handler_id)
            handler = handlers[(content.handler_id, content.handler_version)]
            if check_files:
                require(handler.source.path not in verified or verified[handler.source.path] == handler.source.sha256,
                        "Conflicting handler/source pin: " + handler.source.path)
                if handler.source.path not in verified:
                    verify_file(handler.source, root)
                    verified[handler.source.path] = handler.source.sha256
            contents[content.content_id] = content
        item_files = {pin.path: pin.sha256 for pin in item.files}
        for content in item.contents:
            require(item_files.get(content.definition.path) == content.definition.sha256,
                    "Content definition absent from pinned file inventory")
        for pin in item.files:
            require(pin.path not in files or files[pin.path] == pin.sha256, "Dependency file changed: " + pin.path)
            files[pin.path] = pin.sha256
            if check_files:
                require(pin.path not in verified or verified[pin.path] == pin.sha256,
                        "Conflicting pinned file: " + pin.path)
                if pin.path not in verified:
                    verify_file(pin, root)
                    verified[pin.path] = pin.sha256
    for content in contents.values():
        require(set(content.references) <= contents.keys(), "Missing referenced content")
    return {"schema_version": 1, "status": "validated", "expansion_id": manifest.expansion_id,
            "manifest_sha256": manifest.sha256, "capabilities_sha256": capabilities.sha256,
            "closure": [{"expansion_id": item.expansion_id, "manifest_sha256": item.sha256} for item in ordered],
            "content_definitions": {key: value.definition.sha256 for key, value in sorted(contents.items())},
            "resources": {key: {"planned": totals[key], "limit": limits[key], "remaining": limits[key]-totals[key]}
                          for key in sorted(totals)}, "files": files,
            "save_layout_sha256": layout, "installed": False, "gameplay_verified": False,
            "accepted": False, "provider_requests": 0}


class QueueBudget(Contract):
    max_jobs: int = Field(default=640, ge=5, le=640)
    max_claims_per_job: int = Field(default=4, ge=1, le=8)
    max_events: int = Field(default=8192, ge=16, le=16384)
    max_result_bytes: int = Field(default=1048576, ge=1024, le=2097152)
    max_total_result_bytes: int = Field(default=16777216, ge=1024, le=33554432)


class ExpansionQueue(BatchQueue):
    """One partition, max 128 manifests; no inference adapter or runtime loader."""

    def __init__(self, directory, *, max_workers=2, budget=None):
        require(type(max_workers) is int and 1 <= max_workers <= 2, "Expansion worker bound is 1..2")
        self.budget = QueueBudget() if budget is None else QueueBudget.model_validate(budget)
        super().__init__(directory, max_workers=max_workers)
        try:
            with self.transaction():
                raw = canonical(self.budget.model_dump(mode="json")).decode()
                prior = self.db.execute("SELECT value FROM settings WHERE key='expansion_budget'").fetchone()
                require(prior is None or prior[0] == raw, "Reopen with original durable queue budget")
                require(all(row[0] in STAGES for row in self.db.execute("SELECT DISTINCT stage FROM jobs")),
                        "Expansion queue cannot reuse another queue's database")
                self.db.execute("INSERT OR IGNORE INTO settings VALUES('expansion_budget',?)", (raw,))
                self.db.execute("CREATE TABLE IF NOT EXISTS expansions(id TEXT PRIMARY KEY,manifest_sha256 TEXT NOT NULL,payload TEXT NOT NULL)")
        except BaseException:
            self.close()
            raise

    def _event(self, identity, kind, detail, now):
        require(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0] < self.budget.max_events,
                "Event budget exhausted; retain and partition queue")
        super()._event(identity, kind, detail, now)

    def plan(self, manifest, validation, output, *, root=ROOT):
        require(validation.get("manifest_sha256") == manifest.sha256 and validation.get("status") == "validated",
                "Plan requires matching validated immutable manifest")
        payload = {"manifest": manifest.model_dump(mode="json"), "validation": validation,
                   "output": str(Path(output).resolve()), "root": str(Path(root).resolve())}
        raw = canonical(payload).decode()
        identities = {stage: digest(["helix-expansion-pipeline-v1", manifest.sha256, stage]) for stage in STAGES}
        with self.transaction():
            previous = self.db.execute("SELECT * FROM expansions WHERE id=?", (manifest.expansion_id,)).fetchone()
            require(previous is None or (previous["manifest_sha256"] == manifest.sha256 and previous["payload"] == raw),
                    "Immutable expansion ID/input/output collision")
            count = self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            require(count + (0 if previous else len(STAGES)) <= self.budget.max_jobs, "Expansion queue full")
            self.db.execute("INSERT OR IGNORE INTO expansions VALUES(?,?,?)", (manifest.expansion_id, manifest.sha256, raw))
            publish(self.path / "manifests" / (manifest.sha256 + ".json"), canonical(payload["manifest"]))
            for index, stage in enumerate(STAGES):
                value = {"expansion_id": manifest.expansion_id, "manifest_sha256": manifest.sha256,
                         "stage": stage, "input_sha256": digest(payload), "external_generation": False}
                job = identities[stage]
                self.db.execute("INSERT OR IGNORE INTO jobs(id,adventure_id,owner_id,stage,payload,payload_sha256) VALUES(?,?,?,?,?,?)",
                                (job, manifest.sha256, manifest.sha256, stage, canonical(value).decode(), digest(value)))
                if previous is None:
                    self._event(job, "planned", {"manifest_sha256": manifest.sha256}, time.time())
                if index:
                    self.db.execute("INSERT OR IGNORE INTO dependencies VALUES(?,?)", (job, identities[STAGES[index-1]]))
        return {"expansion_id": manifest.expansion_id, "manifest_sha256": manifest.sha256, "jobs": identities}

    def inputs(self, payload):
        row = self.db.execute("SELECT * FROM expansions WHERE id=?", (payload["expansion_id"],)).fetchone()
        require(row is not None, "Missing expansion input")
        value = unique_json(row["payload"])
        require(digest(value) == payload["input_sha256"] and row["manifest_sha256"] == payload["manifest_sha256"],
                "Expansion input checksum mismatch")
        require(digest(value["manifest"]) == row["manifest_sha256"], "Manifest checksum mismatch")
        return value

    def claim(self, worker, *, stage=None, expansion_id=None, lease_seconds=60, now=None):
        identifier(worker, "worker")
        require(stage is None or stage in STAGES, "Unsupported expansion stage")
        require(type(lease_seconds) is int and 10 <= lease_seconds <= 3600, "Lease must be 10..3600 seconds")
        now = self._time(now)
        with self.transaction():
            self._expire(now)
            if self.db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('leased','running')").fetchone()[0] >= self.max_workers:
                return None
            rows = self.db.execute("""SELECT j.* FROM jobs j WHERE j.status='pending'
                AND (? IS NULL OR j.stage=?) AND NOT EXISTS(
                SELECT 1 FROM dependencies d JOIN jobs p ON p.id=d.depends_on
                WHERE d.job_id=j.id AND p.status!='complete') ORDER BY j.id""", (stage, stage)).fetchall()
            row = next((r for r in rows if expansion_id is None or unique_json(r["payload"])["expansion_id"] == expansion_id), None)
            if row is None:
                return None
            require(row["attempt"] < self.budget.max_claims_per_job, "Job claim budget exhausted")
            self.inputs(unique_json(row["payload"]))
            for dep in self.db.execute("SELECT p.* FROM dependencies d JOIN jobs p ON p.id=d.depends_on WHERE d.job_id=?", (row["id"],)):
                self._verify_result(dep, dep["result_sha256"])
            token = secrets.token_hex(16)
            self.db.execute("UPDATE jobs SET status='leased',worker=?,token=?,lease_until=?,attempt=attempt+1 WHERE id=?",
                            (worker, token, now + lease_seconds, row["id"]))
            self._event(row["id"], "claimed", {"worker": worker, "attempt": row["attempt"]+1}, now)
            return {"job_id": row["id"], "token": token, "payload": unique_json(row["payload"]),
                    "lease_until": now+lease_seconds, "attempt": row["attempt"]+1}

    def begin_external(self, identity, token, request_sha256, *, now=None):
        """Ledger boundary for operator-controlled work; this method invokes nothing.

        The pipeline has no live provider. Calling twice, expiring or crashing
        after this boundary requires reconciliation and never authorizes retry.
        """
        from genetics.primers import hash_id
        hash_id(request_sha256)
        now = self._time(now)
        with self.transaction():
            row = self._owned(identity, token, now)
            if row["status"] == "running":
                require(row["request_sha256"] == request_sha256, "Changed durable request")
                return {"should_invoke": False, "status": "outcome_unknown"}
            self.db.execute("UPDATE jobs SET status='running',request_sha256=? WHERE id=?", (request_sha256, identity))
            self._event(identity, "external_started", {"request_sha256": request_sha256}, now)
            return {"should_invoke": True, "status": "outcome_unknown", "idempotency_key": identity}

    def release(self, claim, *, now=None):
        now = self._time(now)
        with self.transaction():
            self._owned(claim["job_id"], claim["token"], now, ("leased",))
            self.db.execute("UPDATE jobs SET status='pending',worker=NULL,token=NULL,lease_until=NULL WHERE id=?", (claim["job_id"],))
            self._event(claim["job_id"], "released", {"reason": "interrupted_before_external_boundary"}, now)

    def _verify_result(self, row, checksum):
        value = read_json(self.path / "results" / (checksum + ".json"), self.budget.max_result_bytes)
        require(digest(value) == checksum and value.get("input_sha256") == row["payload_sha256"]
                and value.get("stage") == row["stage"], "Job result checksum/binding mismatch")
        self._check_stage_result(row, value["result"])
        return value

    def _check_stage_result(self, row, result):
        inputs = self.inputs(unique_json(row["payload"]))
        manifest = ExpansionManifest.model_validate_json(canonical(inputs["manifest"]))
        validation, output, root = inputs["validation"], Path(inputs["output"]), Path(inputs["root"])
        stage = row["stage"]
        if stage == "validate":
            expected = validation
        elif stage == "convert":
            expected = compilable_package(manifest, validation)
        elif stage == "build":
            expected = verify_build(output / "build.json", manifest, validation)
        elif stage == "verify":
            pin = FilePin.model_validate(result.get("evidence_file"))
            path = verify_file(pin, root)
            expected = verify_evidence(path, manifest, verify_build(output / "build.json", manifest, validation), root=root)
        else:
            verified = _retained_stage(self, manifest.expansion_id, "verify")
            expected = candidate_result(manifest, verified)
        require(result == expected, "Stage result differs from its checked native/host inputs")

    def complete_result(self, claim, result, *, now=None):
        now = self._time(now)
        with self.transaction():
            row = self._owned(claim["job_id"], claim["token"], now)
            self._check_stage_result(row, result)
            envelope = {"schema_version": 1, "input_sha256": row["payload_sha256"], "stage": row["stage"], "result": result}
            raw, checksum = canonical(envelope), digest(envelope)
            require(len(raw) <= self.budget.max_result_bytes, "Result byte budget exceeded")
            paths = list((self.path / "results").glob("*.json"))
            used = sum(p.stat().st_size for p in paths if p.name != checksum + ".json")
            require(used + len(raw) <= self.budget.max_total_result_bytes, "Queue storage budget exceeded")
            publish(self.path / "results" / (checksum + ".json"), raw)
            self.db.execute("UPDATE jobs SET status='complete',result_sha256=?,worker=NULL,token=NULL,lease_until=NULL WHERE id=?", (checksum, row["id"]))
            self._event(row["id"], "completed", {"result_sha256": checksum}, now)
        return envelope

    def state(self, expansion_id):
        rows = self.db.execute("SELECT * FROM jobs WHERE json_extract(payload,'$.expansion_id')=? ORDER BY stage", (expansion_id,)).fetchall()
        complete = {r["stage"] for r in rows if r["status"] == "complete"}
        return {"expansion_id": expansion_id, "built": "build" in complete,
                "verified": "verify" in complete, "candidate": "candidate" in complete,
                "accepted": False, "stages": {r["stage"]: r["status"] for r in rows},
                "attempts": sum(r["attempt"] for r in rows), "provider_requests": 0}


def verify_build(path, manifest, validation):
    """Verify the adapter receipt and retained native bytes, not gameplay."""
    path = Path(path).resolve()
    value = read_json(path)
    require(value.get("schema_version") == 1 and type(value.get("schema_version")) is int
            and value.get("status") == "built", "Unsupported build receipt")
    require(value.get("expansion_id") == manifest.expansion_id and value.get("manifest_sha256") == manifest.sha256,
            "Build does not bind exact expansion")
    require(value.get("capabilities_sha256") == validation["capabilities_sha256"],
            "Build does not bind exact audited capabilities")
    require(value.get("content_definitions") == validation["content_definitions"],
            "Build must retain every predecessor content definition")
    for kind in ("rom", "elf"):
        pin = value.get(kind)
        require(isinstance(pin, dict) and set(pin) == {"path", "sha256"}, "Missing native artifact pin")
        target = (path.parent / pin["path"]).resolve()
        require(target.is_relative_to(path.parent) and target.is_file(), "Build artifact outside isolated output")
        require(target.stat().st_size <= 128 * 1024 * 1024, "Build artifact exceeds storage bound")
        require(sha256(target.read_bytes()).hexdigest() == pin["sha256"], "Native artifact checksum mismatch")
    measured = value.get("resources")
    require(isinstance(measured, dict) and set(CORE_RESOURCES) <= measured.keys(), "Missing compiled resource measurements")
    for name, amount in measured.items():
        require(name in validation["resources"] and type(amount) is int and amount >= 0, "Unknown compiled resource")
        require(amount <= validation["resources"][name]["planned"], "Compiled resources exceed reservation: " + name)
    return value


class InstalledCatalog(Contract):
    """A native byte-bound inventory for proposals, with no reward authority."""
    manifest_sha256: Digest
    rom_sha256: Digest
    elf_sha256: Digest
    build_receipt_sha256: Digest
    descriptor_sha256: Digest
    build_path: str = Field(min_length=1, max_length=1024)
    definitions: tuple[Dependency, ...] = Field(min_length=1, max_length=128)

    @classmethod
    def read_build(cls, path, manifest, validation):
        path = Path(path).resolve()
        build = verify_build(path, manifest, validation)
        descriptor = build.get("catalog_descriptor")
        require(isinstance(descriptor, dict) and set(descriptor) == {"rom_offset", "size", "sha256"},
                "Compiled catalog descriptor is required for installed opportunities")
        offset, size = descriptor["rom_offset"], descriptor["size"]
        require(type(offset) is int and offset >= 0 and type(size) is int and size == 32,
                "Unsupported compiled catalog descriptor")
        rom = (path.parent / build["rom"]["path"]).resolve().read_bytes()
        require(offset + size <= len(rom), "Compiled catalog descriptor outside ROM")
        raw = rom[offset:offset+size]
        require(sha256(raw).hexdigest() == descriptor["sha256"]
                and raw.hex() == digest(build["content_definitions"]),
                "ROM catalog digest differs from installed definitions")
        return cls(manifest_sha256=manifest.sha256, rom_sha256=build["rom"]["sha256"],
                   elf_sha256=build["elf"]["sha256"], build_receipt_sha256=sha256(path.read_bytes()).hexdigest(),
                   descriptor_sha256=descriptor["sha256"], build_path=str(path),
                   definitions=tuple(Dependency(expansion_id=key, manifest_sha256=value)
                                     for key, value in sorted(build["content_definitions"].items())))

    def definition(self, content_id):
        value = next((pin.manifest_sha256 for pin in self.definitions if pin.expansion_id == content_id), None)
        require(value is not None, "Director cannot offer content absent from the compiled ROM")
        return value

    def recheck(self):
        """Recheck retained bytes on every new offer, including manually passed objects."""
        path = Path(self.build_path).resolve()
        build = read_json(path)
        require(sha256(path.read_bytes()).hexdigest() == self.build_receipt_sha256
                and build.get("status") == "built" and build.get("manifest_sha256") == self.manifest_sha256,
                "Installed catalog receipt changed")
        expected = {pin.expansion_id: pin.manifest_sha256 for pin in self.definitions}
        require(build.get("content_definitions") == expected, "Installed definition inventory changed")
        for kind, expected_sha in (("rom", self.rom_sha256), ("elf", self.elf_sha256)):
            pin = build[kind]
            target = (path.parent / pin["path"]).resolve()
            require(target.is_relative_to(path.parent) and target.stat().st_size <= 128*1024*1024,
                    "Installed artifact escaped output or exceeds size limit")
            raw = target.read_bytes()
            require(pin["sha256"] == expected_sha and sha256(raw).hexdigest() == expected_sha,
                    "Installed native bytes changed")
            if kind == "rom":
                descriptor = build["catalog_descriptor"]
                offset, size = descriptor["rom_offset"], descriptor["size"]
                require(type(offset) is int and offset >= 0 and size == 32 and offset+size <= len(raw),
                        "Invalid installed descriptor range")
                data = raw[offset:offset+size]
                require(sha256(data).hexdigest() == self.descriptor_sha256 == descriptor["sha256"]
                        and data.hex() == digest(expected), "Installed descriptor binding changed")


class InstalledOpportunityStore:
    """Host proposal/cooldown ledger; never observes or grants native progress.

    InstalledCatalog replaces neither gameplay acceptance nor player consent.
    Adventure pins are explicit host references and survive subsequent catalogs.
    No scheduler, native telemetry, automatic quest offer or reward API exists.
    """

    def __init__(self, path, *, world_id="helix-local"):
        identifier(world_id, "world")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS installed_world(world TEXT PRIMARY KEY);
          CREATE TABLE IF NOT EXISTS installed_offers(request_id TEXT PRIMARY KEY,history TEXT NOT NULL,
            content_id TEXT NOT NULL,offered_at INTEGER NOT NULL,cooldown_until INTEGER NOT NULL,
            payload TEXT NOT NULL,payload_sha256 TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS installed_adventures(adventure_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,history TEXT NOT NULL,content_id TEXT NOT NULL,
            payload TEXT NOT NULL,payload_sha256 TEXT NOT NULL);
        """)
        with self.db:
            row = self.db.execute("SELECT world FROM installed_world").fetchone()
            require(row is None or row[0] == world_id, "Installed ledger belongs to another world")
            self.db.execute("INSERT OR IGNORE INTO installed_world VALUES(?)", (world_id,))
        self.world_id = world_id

    def close(self):
        self.db.close()

    @staticmethod
    def _checked(row):
        value = unique_json(row["payload"])
        require(digest(value) == row["payload_sha256"], "Installed ledger checksum mismatch")
        return value

    def offer(self, catalog, *, request_id, history_id, content_id, now, cooldown_seconds=86400):
        catalog = InstalledCatalog.model_validate(catalog)
        catalog.recheck()
        for value in (request_id, history_id):
            identifier(value, "offer scope")
        content_id = TypeAdapter(Id).validate_python(content_id, strict=True)
        require(type(now) is int and now >= 0 and type(cooldown_seconds) is int and 1 <= cooldown_seconds <= 604800,
                "Offer time/cooldown outside bounds")
        definition = catalog.definition(content_id)
        value = {"schema_version": 1, "world_id": self.world_id, "request_id": request_id,
                 "history_id": history_id, "content_id": content_id, "definition_sha256": definition,
                 "catalog": catalog.model_dump(mode="json"), "offered_at": now,
                 "cooldown_until": now+cooldown_seconds, "authority": "host_proposal_only", "runtime_action": "none"}
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT * FROM installed_offers WHERE request_id=?", (request_id,)).fetchone()
            if row:
                old = self._checked(row)
                require(all(old[key] == value[key] for key in value if key not in ("offered_at", "cooldown_until")),
                        "Immutable opportunity request changed")
                self.db.commit()
                return old
            require(self.db.execute("SELECT COUNT(*) FROM installed_offers").fetchone()[0] < 256,
                    "Installed opportunity ledger full; retain and partition")
            last = self.db.execute("SELECT * FROM installed_offers WHERE history=? AND content_id=? ORDER BY offered_at DESC LIMIT 1",
                                   (history_id, content_id)).fetchone()
            if last:
                require(now >= self._checked(last)["cooldown_until"], "Installed opportunity cooldown is active")
            active = self.db.execute("SELECT * FROM installed_adventures WHERE history=? AND content_id=?", (history_id, content_id)).fetchone()
            if active:
                self._checked(active)
                raise ValueError("Existing host adventure retains its original definition; resume its pin")
            self.db.execute("INSERT INTO installed_offers VALUES(?,?,?,?,?,?,?)", (request_id, history_id, content_id, now,
                now+cooldown_seconds, canonical(value).decode(), digest(value)))
            self.db.commit()
            return value
        except BaseException:
            self.db.rollback()
            raise

    def start(self, *, request_id, adventure_id):
        """Explicit host opt-in, not an assertion that a native player accepted."""
        identifier(request_id, "request"); identifier(adventure_id, "adventure")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            previous = self.db.execute("SELECT * FROM installed_adventures WHERE adventure_id=?", (adventure_id,)).fetchone()
            if previous:
                value = self._checked(previous)
                require(value["request_id"] == request_id, "Adventure ID already binds another offer")
                self.db.commit()
                return value
            row = self.db.execute("SELECT * FROM installed_offers WHERE request_id=?", (request_id,)).fetchone()
            require(row is not None, "Cannot pin a missing installed opportunity")
            require(self.db.execute("SELECT COUNT(*) FROM installed_adventures").fetchone()[0] < 128,
                    "Host adventure pin ledger full")
            require(self.db.execute("SELECT 1 FROM installed_adventures WHERE request_id=?", (request_id,)).fetchone() is None,
                    "Opportunity already has an immutable adventure pin")
            offer = self._checked(row)
            value = {**offer, "adventure_id": adventure_id, "consent_mode": "explicit_host_reference",
                     "native_acceptance_observed": False, "native_effect_observed": False}
            self.db.execute("INSERT INTO installed_adventures VALUES(?,?,?,?,?,?)", (adventure_id, request_id,
                offer["history_id"], offer["content_id"], canonical(value).decode(), digest(value)))
            self.db.commit()
            return value
        except BaseException:
            self.db.rollback()
            raise

    def adventure(self, adventure_id):
        identifier(adventure_id, "adventure")
        row = self.db.execute("SELECT * FROM installed_adventures WHERE adventure_id=?", (adventure_id,)).fetchone()
        require(row is not None, "Unknown host adventure pin")
        return self._checked(row)


class NativeRun(Contract):
    run_id: Id
    founder: Literal["nautil", "ferro"]
    language: Literal["en", "pt"]
    state_assertions: FilePin
    visual_review: FilePin
    screenshots: tuple[FilePin, ...] = Field(min_length=1, max_length=512)
    ordinary_saves: tuple[FilePin, ...] = Field(min_length=2, max_length=64)
    coverage: tuple[Id, ...] = Field(min_length=1, max_length=64)
    resolution: Literal["hp", "pp"] | None = None


class NativeEvidence(Contract):
    schema_version: Literal[1]
    mode: Literal["mgba_exact_rom"]
    status: Literal["verified"]
    manifest_sha256: Digest
    rom_sha256: Digest
    elf_sha256: Digest
    runs: tuple[NativeRun, ...] = Field(min_length=4, max_length=16)
    predecessor_continuity: FilePin | None = None
    engine_evidence: FilePin | None = None


ENGINE_CHANGED = frozenset((
    "src/main.c", "src/battle_setup.c", "src/battle_main.c", "src/battle_controller_player.c",
    "src/battle_script_commands.c", "include/constants/opponents.h", "src/data/trainers.party",
    "data/maps/HelixLaboratory/map.json", "data/specials.inc", "data/event_scripts.s"))
ENGINE_ADDED = frozenset(("src/helix_engine_fixture.c", "include/helix_engine_fixture.h",
    "include/constants/helix_engine_fixture_config.h", "data/scripts/helix_engine_fixture.inc"))
ENGINE_REQUIRED = ENGINE_CHANGED | frozenset(("src/battle_util.c", "src/battle_ai_main.c",
    "src/data/moves_info.h", "include/config/battle.h", "include/constants/moves.h"))
ENGINE_CASES = frozenset(("priority_ko", "priority_tie", "accuracy_drop", "accuracy_floor",
    "ground_immunity", "later_hit_or_miss", "normal_resistance", "pp_exhaustion"))


def engine_coverage(pin, evidence, root):
    """Exact build evidence or separately labelled, audited derived test ROM."""
    engine = read_json(verify_file(pin, root))
    require(engine.get("passed") is True and isinstance(engine.get("coverage"), list)
            and all(isinstance(x, str) for x in engine["coverage"]), "Incomplete native engine report")
    if engine.get("mode") == "exact_native_engine":
        require(engine.get("rom_sha256") == evidence.rom_sha256 and engine.get("elf_sha256") == evidence.elf_sha256,
                "Engine evidence belongs to another native build")
        return set(engine["coverage"])
    require(engine.get("mode") == "derived_native_fixture", "Unsupported engine evidence mode")
    require(engine.get("target_rom_sha256") == evidence.rom_sha256
            and engine.get("target_elf_sha256") == evidence.elf_sha256,
            "Derived engine proof targets another candidate")
    def document(key, limit=1048576):
        file = FilePin.model_validate(engine.get(key))
        return file, read_json(verify_file(file, root, max_bytes=limit), limit)
    target_pin, target = document("target_build")
    proof_pin, proof = document("proof_build")
    require(target.get("rom_sha256") == evidence.rom_sha256 and target.get("elf_sha256") == evidence.elf_sha256,
            "Target build metadata differs from candidate")
    require(proof.get("test_only") is True and proof.get("rom_sha256") != evidence.rom_sha256
            and proof.get("base_rom_sha256") == evidence.rom_sha256,
            "Proof must retain its own test-only ROM identity and exact candidate base")
    for build in (target, proof):
        for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
            artifact = build.get("artifacts", {}).get(name, {})
            path = Path(artifact.get("path", "")).resolve()
            require(path.is_relative_to(Path(root).resolve()) and path.is_file() and path.stat().st_size <= 128*1024*1024,
                    "Engine native artifact outside retained workspace")
            require(sha256(path.read_bytes()).hexdigest() == artifact.get("sha256") == build.get(key),
                    "Engine native artifact checksum differs")
    fixture_pin, fixture = document("fixture_manifest")
    require(fixture.get("test_only") is True and fixture.get("catalog") is True
            and fixture.get("base_source_sha256") == target.get("source_identity_sha256")
            and fixture.get("fixture_source_sha256") == proof.get("source_identity_sha256")
            and set(fixture.get("cases", [])) == ENGINE_CASES,
            "Derived fixture source/case lineage differs")
    source_maps = []
    source_pins = []
    for key, build in (("target_source_inventory", target), ("proof_source_inventory", proof)):
        inventory_pin, inventory = document(key, 4*1024*1024)
        require(inventory.get("source_identity_sha256") == build.get("source_identity_sha256"),
                "Engine source inventory is not bound to its compiled source")
        files = inventory.get("files")
        require(isinstance(files, dict) and ENGINE_REQUIRED <= files.keys() and len(files) <= 16384,
                "Engine source/config inventory is incomplete or unbounded")
        checked = {}
        for name, value in files.items():
            require(isinstance(name, str) and not Path(name).is_absolute() and ".." not in Path(name).parts,
                    "Invalid engine source name")
            source = FilePin.model_validate(value)
            verify_file(source, root)
            checked[name] = source.sha256
        source_maps.append(checked); source_pins.append(inventory_pin)
    before, after = source_maps
    changed = {name for name in before.keys() & after.keys() if before[name] != after[name]}
    added, removed = after.keys()-before.keys(), before.keys()-after.keys()
    require(not removed and changed == ENGINE_CHANGED and added == ENGINE_ADDED,
            "Engine fixture changed source outside the reviewed instrumentation allowlist")
    _, review = document("instrumentation_review")
    require(review.get("passed") is True and review.get("scope") == "construct-record-suppress-fixture-rewards-only"
            and set(review.get("changed_files", [])) == changed and set(review.get("added_files", [])) == added
            and review.get("target_source_inventory_sha256") == source_pins[0].sha256
            and review.get("proof_source_inventory_sha256") == source_pins[1].sha256,
            "Derived instrumentation review is missing or has different source pins")
    verify_file(FilePin.model_validate(review.get("patch")), root)
    _, state = document("state_assertions")
    _, visual = document("visual_review")
    for record in (state, visual):
        require(record.get("rom_sha256") == proof.get("rom_sha256") and record.get("elf_sha256") == proof.get("elf_sha256"),
                "Derived proof report relabels its ROM or ELF")
    require(state.get("passed") is True and set(state.get("passed_cases", [])) == ENGINE_CASES,
            "Not all eight native fixture cases passed")
    require(visual.get("status") == "passed-complete-visual-coverage" and visual.get("missing_captures") == [],
            "Derived engine proof visual review incomplete")
    screenshots = visual.get("screenshots")
    require(isinstance(screenshots, list) and 8 <= len(screenshots) <= 1024, "Derived engine proof needs retained screenshots")
    for screenshot in screenshots:
        require(verify_file(FilePin.model_validate(screenshot), root).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
                "Derived proof screenshot is not a PNG")
    return set(engine["coverage"])


def verify_evidence(path, manifest, build, *, root=ROOT):
    """Check retained operator-reviewed evidence; hashes are not attestation.

    Does not launch an emulator or perform visual inspection. Synthetic results
    cannot pass this gate. An operator must inspect and pin the screenshots.
    """
    path, root = Path(path).resolve(), Path(root).resolve()
    require(path.is_relative_to(root), "Evidence must be retained inside the workspace")
    evidence = NativeEvidence.read(path)
    require(evidence.manifest_sha256 == manifest.sha256 and evidence.rom_sha256 == build["rom"]["sha256"]
            and evidence.elf_sha256 == build["elf"]["sha256"], "Evidence belongs to another native build")
    require(len({run.run_id for run in evidence.runs}) == len(evidence.runs), "Duplicate native run")
    require({(r.founder, r.language) for r in evidence.runs} == {(f, l) for f in ("nautil", "ferro") for l in ("en", "pt")},
            "EN/PT and both founders require native coverage")
    common = {"cancel", "resume", "replay", "ordinary-save-continue", "identity-preserved", "coral-blocked"}
    required = common | (set() if manifest.kind == "battle_kits" else {"equipment-choice", "world-effect"})
    if manifest.kind == "field_equipment":
        require({run.resolution for run in evidence.runs} == {"hp", "pp"},
                "Native field evidence needs both useful resolutions across isolated histories")
    else:
        require(all(run.resolution is None for run in evidence.runs), "Battle run cannot claim a field resolution")
    for run in evidence.runs:
        require(required <= set(run.coverage), "Missing native coverage for " + run.run_id)
        state = read_json(verify_file(run.state_assertions, root))
        visual = read_json(verify_file(run.visual_review, root))
        for record in (state, visual):
            require(record.get("rom_sha256") == evidence.rom_sha256 and record.get("elf_sha256") == evidence.elf_sha256
                    and record.get("run_id") == run.run_id, "Retained report belongs to another run/build")
        require(state.get("passed") is True and state.get("ordinary_save_continue") is True,
                "State report lacks passed ordinary Save/Continue")
        if run.resolution:
            require(state.get("field_resolution") == run.resolution, "State report resolution differs from run")
        require(visual.get("status") == "passed-complete-visual-coverage" and visual.get("missing_captures") == [],
                "Visual inspection is incomplete")
        require(visual.get("screenshots") == [pin.model_dump() for pin in run.screenshots],
                "Visual report must cover every pinned screenshot")
        require(state.get("ordinary_saves") == [pin.model_dump() for pin in run.ordinary_saves],
                "State report must bind ordinary saved bytes")
        require(len({pin.path for pin in run.screenshots}) == len(run.screenshots)
                and len({pin.path for pin in run.ordinary_saves}) == len(run.ordinary_saves),
                "Duplicate capture/save paths")
        for pin in run.screenshots:
            screenshot = verify_file(pin, root)
            require(screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "Native screenshot is not a PNG")
        for pin in run.ordinary_saves:
            saved = verify_file(pin, root)
            require(saved.suffix == ".sav" and saved.stat().st_size in (65536, 131072), "Expected ordinary GBA save bytes")
    if manifest.kind == "battle_kits":
        covered = set().union(*(set(run.coverage) for run in evidence.runs))
        if evidence.engine_evidence:
            covered.update(engine_coverage(evidence.engine_evidence, evidence, root))
        require({"priority", "accuracy-stages", "pp", "immunity", "ko-order", "later-turn"} <= covered,
                "Battle routes and exact engine evidence leave required mechanics uncovered")
    else:
        require(evidence.engine_evidence is None, "Field release cannot inherit unrelated engine evidence")
    if manifest.predecessor:
        require(evidence.predecessor_continuity is not None, "Missing predecessor quest/save continuity")
        continuity = read_json(verify_file(evidence.predecessor_continuity, root))
        require(continuity.get("passed") is True and continuity.get("predecessor") == manifest.predecessor.model_dump()
                and continuity.get("manifest_sha256") == manifest.sha256 and continuity.get("rom_sha256") == evidence.rom_sha256
                and continuity.get("definition_preserved") is True and continuity.get("state_preserved") is True
                and continuity.get("result_preserved") is True and continuity.get("ordinary_save_continue") is True,
                "Predecessor continuity report is incomplete")
    else:
        require(evidence.predecessor_continuity is None, "Unexpected predecessor continuity report")
    return {"status": "verified", "evidence_sha256": evidence.sha256,
            "evidence_file": {"path": str(path.relative_to(root)), "sha256": sha256(path.read_bytes()).hexdigest()},
            "rom_sha256": evidence.rom_sha256,
            "elf_sha256": evidence.elf_sha256, "runs": len(evidence.runs),
            "screenshots": sum(len(run.screenshots) for run in evidence.runs),
            "ordinary_saves": sum(len(run.ordinary_saves) for run in evidence.runs),
            "accepted": False, "live_measured": False,
            "boundary": "retained exact-build operator inspection and state assertions; not remote attestation"}


def _retained_stage(queue, expansion_id, stage):
    row = queue.db.execute("SELECT * FROM jobs WHERE stage=? AND json_extract(payload,'$.expansion_id')=?", (stage, expansion_id)).fetchone()
    require(row is not None and row["status"] == "complete", "Required stage not complete: " + stage)
    return queue._verify_result(row, row["result_sha256"])["result"]


def compilable_package(manifest, validation):
    return {"status": "compilable-package", "manifest_sha256": manifest.sha256,
            "files": validation["files"], "content_definitions": validation["content_definitions"],
            "converter": "reviewed-source-overlay-v1", "installed": False}


def candidate_result(manifest, verified):
    return {"status": "candidate", "manifest_sha256": manifest.sha256,
            "verification_sha256": digest(verified), "accepted": False,
            "default_promoted": False, "live_measured": False}


def _run_adapter(command, *, root, timeout, queue, claim):
    deadline = time.monotonic() + timeout
    process = subprocess.Popen(command, cwd=root, start_new_session=True)
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Bounded native build deadline exhausted")
            try:
                code = process.wait(timeout=min(20, remaining))
                if code:
                    raise subprocess.CalledProcessError(code, command)
                return
            except subprocess.TimeoutExpired:
                queue.heartbeat(claim["job_id"], claim["token"], lease_seconds=60)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


def run_pipeline(queue, manifest, validation, *, through, evidence=None, root=ROOT, build_timeout=1800):
    require(through in ("build", "candidate"), "Unsupported pipeline target")
    require(type(build_timeout) is int and 1 <= build_timeout <= 3600, "Build timeout must be 1..3600 seconds")
    jobs = queue.db.execute("SELECT payload FROM jobs WHERE json_extract(payload,'$.expansion_id')=?", (manifest.expansion_id,)).fetchall()
    require(jobs, "Expansion must be planned before execution")
    inputs = queue.inputs(unique_json(jobs[0]["payload"]))
    output = Path(inputs["output"])
    for stage in STAGES[:STAGES.index(through)+1]:
        state = queue.state(manifest.expansion_id)
        if state["stages"][stage] == "complete":
            retained = _retained_stage(queue, manifest.expansion_id, stage)
            if stage == "build":
                require(verify_build(output / "build.json", manifest, validation) == retained,
                        "Retained build receipt changed")
            if stage == "verify":
                require(evidence is not None and verify_evidence(evidence, manifest,
                    _retained_stage(queue, manifest.expansion_id, "build"), root=root) == retained,
                    "Retained native evidence changed")
            continue
        claim = queue.claim("expansion-cli", stage=stage, expansion_id=manifest.expansion_id,
                            lease_seconds=60)
        require(claim is not None, "Stage leased, unknown, failed or dependency blocked; inspect/reconcile queue")
        started = time.monotonic()
        try:
            if stage == "validate":
                result = validation
            elif stage == "convert":
                # Inputs already are reviewed native data/source; no arbitrary compiler.
                result = compilable_package(manifest, validation)
                publish(queue.path / "packages" / (manifest.sha256 + ".json"), canonical(result))
            elif stage == "build":
                adapter = Path(root) / "scripts/build-helix-expansion.py"
                require(adapter.is_file(), "Trusted native adapter has not been implemented")
                pinned = validation["files"].get("scripts/build-helix-expansion.py")
                require(pinned is not None and sha256(adapter.read_bytes()).hexdigest() == pinned,
                        "Build adapter must be pinned in manifest files")
                # A completed receipt can reconcile a prior local build before invocation.
                if (output / "build.json").exists():
                    result = verify_build(output / "build.json", manifest, validation)
                else:
                    command = [sys.executable, str(adapter), "--manifest", str(queue.path.resolve() / "manifests" / (manifest.sha256 + ".json")),
                               "--output", str(output)]
                    queue.begin_external(claim["job_id"], claim["token"], digest(command))
                    # No captured unbounded compiler output; adapter owns its bounded log.
                    _run_adapter(command, root=root, timeout=build_timeout, queue=queue, claim=claim)
                    result = verify_build(output / "build.json", manifest, validation)
            elif stage == "verify":
                require(evidence is not None, "Native evidence is required; built is not verified")
                result = verify_evidence(evidence, manifest, _retained_stage(queue, manifest.expansion_id, "build"), root=root)
            else:
                verified = _retained_stage(queue, manifest.expansion_id, "verify")
                result = candidate_result(manifest, verified)
                publish(output / "candidate.json", canonical(result))
            queue.complete_result(claim, result)
            with queue.transaction():
                queue._event(claim["job_id"], "metrics", {"elapsed_ms": round((time.monotonic()-started)*1000),
                             "provider_requests": 0, "cost_microusd": 0}, time.time())
        except BaseException:
            # Before durable work begins, interruption is safely resumable. Once
            # marked running, retain uncertainty; no blind local/remote retry.
            row = queue.db.execute("SELECT status FROM jobs WHERE id=?", (claim["job_id"],)).fetchone()
            if row and row[0] == "leased":
                queue.release(claim)
            elif row and row[0] == "running":
                with queue.transaction():
                    queue._owned(claim["job_id"], claim["token"], time.time())
                    queue.db.execute("UPDATE jobs SET status='unknown',worker=NULL,token=NULL,lease_until=NULL WHERE id=?", (claim["job_id"],))
                    queue._event(claim["job_id"], "interrupted", {"no_automatic_retry": True}, time.time())
            raise
    return queue.state(manifest.expansion_id)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("budget", "validate", "build", "verify", "status", "reconcile", "schema", "host-batch"))
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--capabilities", type=Path)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--queue", type=Path, default=ROOT / ".local/helix-expansion-queue")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--build-timeout", type=int, default=1800)
    parser.add_argument("--stage", choices=STAGES, default="build")
    parser.add_argument("--outcome", choices=("accepted", "no_result", "failed"))
    parser.add_argument("--note")
    parser.add_argument("--count", type=int, default=32)
    args = parser.parse_args(argv)
    if args.command == "host-batch":
        require(args.output is not None, "--output is required")
        result = host_batch(args.output, count=args.count)
    elif args.command == "schema":
        result = {"manifest": ExpansionManifest.model_json_schema(), "capabilities": Capabilities.model_json_schema(),
                  "evidence": NativeEvidence.model_json_schema()}
    else:
        require(args.manifest is not None, "--manifest is required")
        manifest = ExpansionManifest.read(args.manifest)
        if args.command in ("status", "reconcile"):
            queue = ExpansionQueue(args.queue)
            try:
                if args.command == "reconcile":
                    require(args.outcome is not None and args.note is not None, "Explicit --outcome and --note required")
                    row = queue.db.execute("SELECT * FROM jobs WHERE stage=? AND json_extract(payload,'$.expansion_id')=?", (args.stage, manifest.expansion_id)).fetchone()
                    require(row is not None, "Unknown expansion job")
                    checksum = None
                    if args.outcome == "accepted":
                        require(args.stage == "build", "CLI accepts only an existing checked native build")
                        inputs = queue.inputs(unique_json(row["payload"]))
                        value = verify_build(Path(inputs["output"]) / "build.json", manifest, inputs["validation"])
                        envelope = {"schema_version": 1, "input_sha256": row["payload_sha256"], "stage": "build", "result": value}
                        raw, checksum = canonical(envelope), digest(envelope)
                        require(len(raw) <= queue.budget.max_result_bytes, "Result byte budget exceeded")
                        publish(queue.path / "results" / (checksum + ".json"), raw)
                    queue.reconcile(row["id"], outcome=args.outcome, note=args.note, result_sha256=checksum)
                result = queue.state(manifest.expansion_id)
            finally:
                queue.close()
        else:
            require(args.capabilities is not None, "--capabilities is required")
            capabilities = Capabilities.read(args.capabilities)
            validation = validate_manifest(manifest, capabilities, load_catalog(args.catalog) if args.catalog else {})
            if args.command in ("budget", "validate"):
                result = validation
            else:
                require(args.output is not None, "--output is required")
                queue = ExpansionQueue(args.queue)
                try:
                    queue.plan(manifest, validation, args.output)
                    result = run_pipeline(queue, manifest, validation, through="build" if args.command == "build" else "candidate",
                                          evidence=args.evidence, build_timeout=args.build_timeout)
                finally:
                    queue.close()
    print(json.dumps(result, indent=2, sort_keys=True))
    return result


def host_batch(directory, *, count=32):
    """Retained, bounded synthetic scale exercise; creates zero native builds."""
    require(type(count) is int and 2 <= count <= 128, "Host batch count must be 2..128")
    directory = Path(directory).resolve()
    if (directory / "metrics.json").exists():
        existing = read_json(directory / "metrics.json")
        require(existing.get("drafts") == count and existing.get("mode") == "synthetic_host_only",
                "Immutable host batch input changed")
        return existing
    directory.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    fixture = {"mode": "synthetic_host_only", "native_installation": False, "accepted": False}
    pins = {}
    for name in ("definition.json", "audit.json", "handler.json"):
        raw = canonical(fixture)
        publish(directory / name, raw)
        pins[name] = {"path": name, "sha256": sha256(raw).hexdigest()}
    cap = Capabilities.model_validate_json(canonical({
        "schema_version": 1, "base": {"rom_sha256": BASE_ROM, "elf_sha256": BASE_ELF},
        "save_layout_sha256": digest(["synthetic-layout-does-not-admit-saves"]),
        "capabilities": [{"capability_id": "synthetic-host-catalog", "version": 1}],
        "handlers": [{"handler_id": "synthetic-host-only", "version": 1, "source": pins["handler.json"]}],
        "resources": [{"name": name, "used": 0, "limit": 0} for name in CORE_RESOURCES]
                     + [{"name": "host_catalog_slots", "used": 0, "limit": count}],
        "available": [{"namespace": "quest", "key": f"synthetic-{i:03}"} for i in range(count)],
        "audit": pins["audit.json"]}))
    publish(directory / "capabilities.json", canonical(cap.model_dump(mode="json")))
    catalog, validations = {}, {}
    queue = ExpansionQueue(directory / "queue")
    stage_times = {"draft_ms": 0, "validate_ms": 0, "convert_ms": 0}
    resumptions = 0
    try:
        previous = None
        for index in range(count):
            step = time.monotonic()
            identity = f"synthetic-{index:03}"
            value = {"schema_version": 1, "expansion_id": identity, "kind": "catalog_fixture",
                     "title": {"en": "Host catalog fixture", "pt": "Exemplo de catálogo host"},
                     "base": cap.base.model_dump(), "save_layout_sha256": cap.save_layout_sha256,
                     "requires": [{"capability_id": "synthetic-host-catalog", "version": 1}],
                     "contents": [{"content_id": identity, "handler_id": "synthetic-host-only", "handler_version": 1,
                         "title": {"en": "Bounded draft", "pt": "Rascunho limitado"}, "definition": pins["definition.json"],
                         "references": [previous.expansion_id] if previous else []}],
                     "files": [pins["definition.json"]],
                     "reservations": [{"namespace": "quest", "key": identity}],
                     "resources": [{"name": name, "amount": 0} for name in CORE_RESOURCES]
                                   + [{"name": "host_catalog_slots", "amount": 1}],
                     "predecessor": {"expansion_id": previous.expansion_id, "manifest_sha256": previous.sha256} if previous else None}
            manifest = ExpansionManifest.model_validate_json(canonical(value))
            publish(directory / "catalog" / (identity + ".json"), canonical(manifest.model_dump(mode="json")))
            stage_times["draft_ms"] += (time.monotonic()-step)*1000
            step = time.monotonic()
            validated = validate_manifest(manifest, cap, catalog, root=directory)
            validations[identity] = validated
            catalog[identity] = manifest
            queue.plan(manifest, validated, directory / "not-built" / identity, root=directory)
            stage_times["validate_ms"] += (time.monotonic()-step)*1000
            previous = manifest
        # One safe interruption and one durable uncertain request, with explicit
        # operator reconciliation after verifying no provider exists or ran.
        first = queue.claim("host-batch-one", stage="validate")
        queue.release(first)
        resumptions += 1
        uncertain = queue.claim("host-batch-two", stage="validate", lease_seconds=10, now=100)
        queue.begin_external(uncertain["job_id"], uncertain["token"], digest(["synthetic-no-provider"]), now=101)
        with queue.transaction():
            queue._expire(111)
        queue.reconcile(uncertain["job_id"], outcome="no_result", note="Synthetic simulation; no provider adapter or request exists", now=112)
        resumptions += 1
        # Both independent worker names alternate bounded fenced claims. The
        # separate concurrency test actually races two SQLite connections.
        for stage in ("validate", "convert"):
            for index in range(count):
                claim = queue.claim("host-batch-" + ("one" if index % 2 else "two"), stage=stage)
                require(claim is not None, "Host fixture job unexpectedly blocked")
                identity = claim["payload"]["expansion_id"]
                step = time.monotonic()
                result = validations[identity] if stage == "validate" else compilable_package(catalog[identity], validations[identity])
                queue.complete_result(claim, result)
                if stage == "convert":
                    stage_times["convert_ms"] += (time.monotonic()-step)*1000
        last = catalog[previous.expansion_id]
        rejected = 0
        for change in ({"resources": [*last.resources[:-1], Resource(name="host_catalog_slots", amount=count+1)]},
                       {"predecessor": Dependency(expansion_id="missing", manifest_sha256="0"*64)}):
            invalid = last.model_copy(update=change)
            try:
                validate_manifest(invalid, cap, {k: v for k, v in catalog.items() if k != last.expansion_id}, root=directory)
            except ValueError:
                rejected += 1
        result = {"schema_version": 1, "mode": "synthetic_host_only", "drafts": count,
                  "validated_manifests": count, "compilable_descriptors": count, "generated_assets": 0,
                  "native_builds": 0, "played_packages": 0, "provider_requests": 0, "cost_microusd": 0,
                  "resumptions": resumptions, "rejections": rejected, "worker_bound": 2,
                  "concurrency_evidence": "separate two-connection unit test; host batch alternates workers",
                  "resources": validations[last.expansion_id]["resources"],
                  "stage_time_ms": {key: round(value, 3) for key, value in stage_times.items()},
                  "elapsed_ms": round((time.monotonic()-started)*1000, 3),
                  "queue_counts": queue.summary()["counts"], "accepted": False,
                  "manual_work_remaining": "native handler authoring, actual assets, compilation, mGBA routes and visual review"}
        publish(directory / "metrics.json", canonical(result))
        return result
    finally:
        queue.close()
