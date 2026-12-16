"""Local release gates and complete native pins; no installation or gameplay writes.

This is an operator API, deliberately absent from director/model tools. Hashes
bind retained local declarations and evidence; they do not authenticate players,
the emulator, visual review, or an external service.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from .world_planner import _digest, _json, _unique_object

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Identifier = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_-]{0,95}$")]
Effect = Literal["utility_wall_saved", "utility_hedge_saved"]
MAX_RECORDS = 1024
NATIVE_STATUS = "complete-native-regional-utility-nautil-ferro-coral-blocked"
BINDING_KEYS = ("rom_sha256", "elf_sha256", "source_identity_sha256",
                "region_package_sha256", "individual_package_sha256")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              revalidate_instances="always")


class NativeMapPin(Contract):
    group: int = Field(ge=0, le=255)
    number: int = Field(ge=0, le=255)
    layout: int = Field(ge=1, le=65535)
    content_sha256: Digest


class NativeDependencyPin(Contract):
    """Exact compiled content plus commitments to complete dependency inventories.

    The inventories are selected/validated by the trusted package adapter. Their
    hashes are not a claim that this library traversed all native dependencies.
    ROM and complete compiled-source identity also bind transitive content.
    """
    rom_sha256: Digest
    elf_sha256: Digest
    source_identity_sha256: Digest
    region_package_sha256: Digest
    individual_package_sha256: Digest
    geography_sha256: Digest
    scripts_sha256: Digest
    assets_sha256: Digest
    maps: tuple[NativeMapPin, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def permanent_maps(self):
        ids = [(item.group, item.number) for item in self.maps]
        if len(ids) != len(set(ids)) or ids != sorted(ids):
            raise ValueError("native map pins must be unique and sorted")
        return self

    @property
    def sha256(self):
        return _digest(self.model_dump(mode="json"))

    def binding(self):
        return {key: getattr(self, key) for key in BINDING_KEYS}


class ContentProposal(Contract):
    proposal_id: Digest
    content_id: Identifier
    world_id: Identifier
    plan_sha256: Digest
    origin: Literal["director_proposal", "synthetic_fixture"]
    runtime_action: Literal["none"] = "none"


class PackageValidation(Contract):
    proposal_id: Digest
    package_sha256: Digest
    validator_id: Identifier
    validation_evidence_sha256: Digest
    pin: NativeDependencyPin
    effects: tuple[Effect, ...] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def exact_native_package(self):
        if self.package_sha256 != self.pin.region_package_sha256:
            raise ValueError("validated package must be the pinned native region package")
        if len(self.effects) != len(set(self.effects)):
            raise ValueError("duplicate supported effect")
        return self


class LocalNativeAcceptance(Contract):
    pin_sha256: Digest
    acceptance_sha256: Digest
    state_evidence_sha256: Digest
    visual_evidence_sha256: Digest
    evidence_mode: Literal["retained_local", "synthetic_fixture"]

    @classmethod
    def read_verified(cls, path: str | Path, *, expected_sha256: str,
                      pin: NativeDependencyPin, evidence_root: str | Path,
                      state_evidence: str, visual_evidence: str,
                      evidence_mode: Literal["retained_local", "synthetic_fixture"] = "retained_local"):
        """Read an externally pinned v13 acceptance and its two evidence files.

        This checks retained file bindings, not screenshot content or gameplay.
        General native acceptances/migration require their own reviewed adapter.
        """
        pin = NativeDependencyPin.model_validate(pin)
        expected_sha256 = TypeAdapter(Digest).validate_python(expected_sha256, strict=True)
        raw = _bounded_bytes(Path(path), 2 * 1024 * 1024)
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError("native acceptance checksum mismatch")
        value = json.loads(raw, object_pairs_hook=_unique_object)
        if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
                or value["schema_version"] != 1 or value.get("status") != NATIVE_STATUS):
            raise ValueError("unsupported or unaccepted native evidence")
        expected = pin.binding()
        for key, digest in expected.items():
            source_key = "helix_package_sha256" if key == "individual_package_sha256" else key
            if value.get(source_key) != digest:
                raise ValueError("native acceptance does not bind the complete runtime")
        listed_maps = [[item.group, item.number, item.layout] for item in pin.maps]
        if value.get("native_contract", {}).get("maps") != listed_maps:
            raise ValueError("native acceptance map addresses differ from pin")
        inventory = value.get("source_and_evidence_sha256")
        if not isinstance(inventory, dict) or len(inventory) > 2048:
            raise ValueError("native acceptance needs bounded retained evidence references")
        if state_evidence == visual_evidence:
            raise ValueError("state and visual evidence must be distinct")
        evidence, documents = [], []
        for name in (state_evidence, visual_evidence):
            relative = Path(name)
            if (not isinstance(name, str) or len(name) > 256 or relative.is_absolute()
                    or ".." in relative.parts):
                raise ValueError("evidence reference must be a bounded relative path")
            digest = TypeAdapter(Digest).validate_python(inventory.get(name), strict=True)
            root = Path(evidence_root).resolve()
            target = (root / relative).resolve()
            if not target.is_relative_to(root):
                raise ValueError("evidence reference escaped evidence root")
            evidence_raw = _bounded_bytes(target, 2 * 1024 * 1024)
            if hashlib.sha256(evidence_raw).hexdigest() != digest:
                raise ValueError("retained evidence checksum mismatch")
            evidence.append(digest)
            documents.append(json.loads(evidence_raw, object_pairs_hook=_unique_object))
        state, visual = documents
        if (not isinstance(state, dict) or state.get("passed") is not True
                or not isinstance(visual, dict)
                or visual.get("status") != "passed-complete-visual-coverage"
                or visual.get("missing_captures") != []):
            raise ValueError("native gate requires accepted state and complete visual evidence")
        for document, is_state in ((state, True), (visual, False)):
            runs = document.get("runs")
            if not isinstance(runs, list) or not 1 <= len(runs) <= 16:
                raise ValueError("native evidence needs bounded retained runs")
            for run in runs:
                if (not isinstance(run, dict) or run.get("rom_sha256") != pin.rom_sha256
                        or run.get("elf_sha256") != pin.elf_sha256
                        or (is_state and (run.get("passed") is not True
                                         or run.get("package_sha256") != pin.individual_package_sha256))
                        or (not is_state and run.get("all_captures_covered") is not True)):
                    raise ValueError("native evidence run does not bind accepted runtime")
        return cls(pin_sha256=pin.sha256, acceptance_sha256=expected_sha256,
                   state_evidence_sha256=evidence[0], visual_evidence_sha256=evidence[1],
                   evidence_mode=evidence_mode)


class CompatibilityDeclaration(Contract):
    declaration_id: Digest
    proposal_id: Digest
    pin_sha256: Digest
    evidence_sha256: Digest
    policy: Literal["exact_native_pin"] = "exact_native_pin"


class AdventurePin(Contract):
    adventure_id: Identifier
    content_id: Identifier
    proposal_id: Digest
    world_id: Identifier
    history_id: Identifier
    baseline_receipt_id: Digest
    baseline_receipt_sha256: Digest
    expected_effect: Effect
    consent_mode: Literal["host_opt_in", "synthetic_fixture"]
    native_acceptance_sha256: Digest
    compatibility_sha256: Digest
    pin: NativeDependencyPin


class ObservedEffect(Contract):
    adventure_id: Identifier
    receipt_id: Digest
    receipt_sha256: Digest
    effect: Effect
    history_id: Identifier
    before_state_sha256: Digest
    after_state_sha256: Digest
    authority: Literal["local_saved_state_observation"] = "local_saved_state_observation"


def _bounded_bytes(path, ceiling):
    with path.open("rb") as handle:
        raw = handle.read(ceiling + 1)
    if len(raw) > ceiling:
        raise ValueError("release evidence exceeds byte budget")
    return raw


RECORD_TYPES = {"proposal": ContentProposal, "package": PackageValidation,
                "native": LocalNativeAcceptance, "compatibility": CompatibilityDeclaration,
                "adventure": AdventurePin, "effect": ObservedEffect}


class ContentReleaseStore:
    """Bounded local operator ledger, separate from native saves and director.

    No direct mutation API accepts an observed effect. Confirmation always looks
    up the concrete ObservationStore and checks its admitted receipt ancestry.
    Availability never means the player accepted or a native installation ran.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS content_release_world(
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), world_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS content_release_records(
                    kind TEXT NOT NULL, identity TEXT NOT NULL,
                    payload TEXT NOT NULL, digest TEXT NOT NULL,
                    PRIMARY KEY(kind,identity));
                CREATE TABLE IF NOT EXISTS content_release_available(
                    content_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL,
                    declaration_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS content_release_consumed(
                    receipt_id TEXT NOT NULL, effect TEXT NOT NULL,
                    adventure_id TEXT NOT NULL, PRIMARY KEY(receipt_id,effect));
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _get(self, db, kind, identity, *, required=True):
        row = db.execute("SELECT * FROM content_release_records WHERE kind=? AND identity=?",
                         (kind, identity)).fetchone()
        if row is None:
            if required:
                raise ValueError("missing required release stage: " + kind)
            return None
        item = RECORD_TYPES[kind].model_validate_json(row["payload"])
        identity_field = {"proposal": "proposal_id", "package": "proposal_id",
                          "compatibility": "declaration_id", "adventure": "adventure_id",
                          "effect": "adventure_id"}.get(kind)
        if (_digest(item.model_dump(mode="json")) != row["digest"]
                or (identity_field is not None and getattr(item, identity_field) != identity)):
            raise ValueError("release record integrity check failed")
        return item

    def _put(self, db, kind, identity, item):
        item = RECORD_TYPES[kind].model_validate(item)
        existing = self._get(db, kind, identity, required=False)
        if existing is not None:
            if existing != item:
                raise ValueError("immutable release record conflict")
            return existing
        count = db.execute("SELECT COUNT(*) FROM content_release_records").fetchone()[0]
        if count >= MAX_RECORDS:
            raise ValueError("release ledger budget exhausted")
        value = item.model_dump(mode="json")
        db.execute("INSERT INTO content_release_records VALUES(?,?,?,?)",
                   (kind, identity, _json(value), _digest(value)))
        return item

    def submit_proposal(self, proposal: ContentProposal | dict):
        proposal = ContentProposal.model_validate(proposal)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            world = db.execute("SELECT world_id FROM content_release_world WHERE singleton=1").fetchone()
            if world is not None and world[0] != proposal.world_id:
                raise ValueError("release store is bound to one world")
            db.execute("INSERT OR IGNORE INTO content_release_world VALUES(1,?)", (proposal.world_id,))
            return self._put(db, "proposal", proposal.proposal_id, proposal)

    def validate_package(self, package: PackageValidation | dict):
        """Record trusted validator output; this is not a model-callable validator."""
        package = PackageValidation.model_validate(package)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._get(db, "proposal", package.proposal_id)
            return self._put(db, "package", package.proposal_id, package)

    def accept_native(self, proposal_id: str, *, path: str | Path, expected_sha256: str,
                      evidence_root: str | Path, state_evidence: str, visual_evidence: str,
                      evidence_mode: Literal["retained_local", "synthetic_fixture"] = "retained_local"):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            package = self._get(db, "package", proposal_id)
            native = LocalNativeAcceptance.read_verified(
                path, expected_sha256=expected_sha256, pin=package.pin,
                evidence_root=evidence_root, state_evidence=state_evidence,
                visual_evidence=visual_evidence, evidence_mode=evidence_mode)
            return self._put(db, "native", proposal_id, native)

    def make_available(self, declaration: CompatibilityDeclaration | dict):
        declaration = CompatibilityDeclaration.model_validate(declaration)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            proposal = self._get(db, "proposal", declaration.proposal_id)
            package = self._get(db, "package", declaration.proposal_id)
            native = self._get(db, "native", declaration.proposal_id)
            if declaration.pin_sha256 != package.pin.sha256 or native.pin_sha256 != package.pin.sha256:
                raise ValueError("compatibility requires the exact accepted native pin")
            self._put(db, "compatibility", declaration.declaration_id, declaration)
            db.execute("INSERT INTO content_release_available VALUES(?,?,?) "
                       "ON CONFLICT(content_id) DO UPDATE SET proposal_id=excluded.proposal_id, "
                       "declaration_id=excluded.declaration_id",
                       (proposal.content_id, proposal.proposal_id, declaration.declaration_id))
            return self._available(db, proposal.content_id)

    def _available(self, db, content_id):
        row = db.execute("SELECT * FROM content_release_available WHERE content_id=?", (content_id,)).fetchone()
        if row is None:
            raise ValueError("content is not available")
        proposal = self._get(db, "proposal", row["proposal_id"])
        package = self._get(db, "package", row["proposal_id"])
        native = self._get(db, "native", row["proposal_id"])
        compatibility = self._get(db, "compatibility", row["declaration_id"])
        if (proposal.content_id != content_id or compatibility.proposal_id != proposal.proposal_id
                or compatibility.pin_sha256 != package.pin.sha256 or native.pin_sha256 != package.pin.sha256):
            raise ValueError("availability integrity check failed")
        return {"proposal": proposal, "package": package, "native": native, "compatibility": compatibility}

    def available(self, content_id: str):
        with self._connect() as db:
            return self._available(db, content_id)

    @staticmethod
    def _receipt(observations, receipt_id):
        # Import lazily: host release declarations do not need the save adapter.
        from .world_observation import ObservationStore
        if type(observations) is not ObservationStore:
            raise ValueError("confirmation requires the concrete local ObservationStore")
        receipt = observations.receipt(receipt_id)
        if receipt.get("status") != "admitted" or receipt.get("receipt_id") != receipt_id:
            raise ValueError("observation receipt is not admitted")
        return receipt

    def start_adventure(self, adventure_id: str, *, content_id: str,
                        baseline_receipt_id: str, expected_effect: Effect,
                        consent_mode: Literal["host_opt_in", "synthetic_fixture"], observations):
        """Record a host opt-in/reference, never infer a native player choice."""
        # Validate the concrete store before using its internal transaction guard.
        # The guard takes a SQLite writer reservation without modifying any
        # observation. Ingest cannot race between the current-head check and the
        # durable start. Lock order is observation then release; confirm only
        # performs read-only observation lookups while holding the release lock.
        self._receipt(observations, baseline_receipt_id)
        if observations.path.resolve() == self.path.resolve():
            raise ValueError("release and observation ledgers require separate databases")
        with observations._connect() as observation_guard:
            observation_guard.execute("BEGIN IMMEDIATE")
            return self._start_adventure(
                adventure_id, content_id=content_id, baseline_receipt_id=baseline_receipt_id,
                expected_effect=expected_effect, consent_mode=consent_mode, observations=observations)

    def _start_adventure(self, adventure_id, *, content_id, baseline_receipt_id,
                         expected_effect, consent_mode, observations):
        receipt = self._receipt(observations, baseline_receipt_id)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = self._get(db, "adventure", adventure_id, required=False)
            if existing is not None:
                if (existing.content_id != content_id or existing.baseline_receipt_id != baseline_receipt_id
                        or existing.expected_effect != expected_effect or existing.consent_mode != consent_mode
                        or existing.baseline_receipt_sha256 != receipt["receipt_sha256"]):
                    raise ValueError("immutable adventure start conflict")
                return existing
            current = observations.head(receipt["world_id"], receipt["history_id"])
            if current["receipt_id"] != baseline_receipt_id:
                raise ValueError("new adventure baseline must be the current observation head")
            available = self._available(db, content_id)
            proposal, package, native, compatibility = (available[k] for k in
                                                       ("proposal", "package", "native", "compatibility"))
            if (receipt["binding"] != package.pin.binding() or receipt["world_id"] != proposal.world_id):
                raise ValueError("baseline is incompatible with available content")
            if expected_effect not in package.effects:
                raise ValueError("effect is not supported by accepted package")
            if native.evidence_mode == "synthetic_fixture" and consent_mode != "synthetic_fixture":
                raise ValueError("synthetic acceptance cannot authorize real host availability")
            started = AdventurePin(
                adventure_id=adventure_id, content_id=content_id, proposal_id=proposal.proposal_id,
                world_id=proposal.world_id, history_id=receipt["history_id"],
                baseline_receipt_id=baseline_receipt_id, baseline_receipt_sha256=receipt["receipt_sha256"],
                expected_effect=expected_effect, consent_mode=consent_mode,
                native_acceptance_sha256=native.acceptance_sha256,
                compatibility_sha256=_digest(compatibility.model_dump(mode="json")), pin=package.pin)
            return self._put(db, "adventure", adventure_id, started)

    def adventure(self, adventure_id: str):
        with self._connect() as db:
            return self._get(db, "adventure", adventure_id)

    def confirm_effect(self, adventure_id: str, *, receipt_id: str, observations):
        receipt = self._receipt(observations, receipt_id)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            started = self._get(db, "adventure", adventure_id)
            baseline = self._receipt(observations, started.baseline_receipt_id)
            if (baseline["receipt_sha256"] != started.baseline_receipt_sha256
                    or receipt["binding"] != started.pin.binding()
                    or receipt["world_id"] != started.world_id or receipt["history_id"] != started.history_id):
                raise ValueError("observed effect does not match pinned world/history/runtime")
            if (receipt_id == started.baseline_receipt_id
                    or not observations.is_descendant(receipt_id, started.baseline_receipt_id)):
                raise ValueError("observed effect must descend from adventure baseline")
            if (started.expected_effect not in receipt["effects"]
                    or receipt.get("before_state_sha256") is None
                    or receipt["before_state_sha256"] == receipt["after_state_sha256"]):
                raise ValueError("receipt does not observe the expected saved-state transition")
            effect = ObservedEffect(
                adventure_id=adventure_id, receipt_id=receipt_id,
                receipt_sha256=receipt["receipt_sha256"], effect=started.expected_effect,
                history_id=started.history_id, before_state_sha256=receipt["before_state_sha256"],
                after_state_sha256=receipt["after_state_sha256"])
            prior = db.execute("SELECT adventure_id FROM content_release_consumed WHERE receipt_id=? AND effect=?",
                               (receipt_id, effect.effect)).fetchone()
            if prior is not None and prior[0] != adventure_id:
                raise ValueError("saved-state effect receipt already consumed by another adventure")
            effect = self._put(db, "effect", adventure_id, effect)
            db.execute("INSERT OR IGNORE INTO content_release_consumed VALUES(?,?,?)",
                       (receipt_id, effect.effect, adventure_id))
            return effect

    def observed_effect(self, adventure_id: str):
        with self._connect() as db:
            return self._get(db, "effect", adventure_id, required=False)
