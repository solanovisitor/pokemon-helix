"""Explicit third-lot adapter over the immutable expansion-v1 pipeline.

The v1 predecessor is validated by its original code and capabilities. Only
the new, receipt-free tactical training uses this version. No default promotion,
provider invocation, native save write or inferred gameplay acceptance exists.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from functools import lru_cache
import importlib.util
import json
from pathlib import Path
import sys
import time
from typing import Annotated, Literal

from pydantic import Field, model_validator

from game_agents import expansion_pipeline as legacy
from game_agents.expansion_pipeline import (
    BASE_ELF, BASE_ROM, CORE_RESOURCES, ROOT, STAGES, UPSTREAM, Contract,
    FilePin, BuildPin, Dependency, Digest, Id, canonical, digest, publish,
    read_json, require, verify_file, candidate_result,
)

PREDECESSOR_ID = "helix:field-02-r4"
PREDECESSOR_MANIFEST = "a25daba95946f0e14c735fe50bf8033bf9b708afb6b195f4e5660b0a20f25d8a"
PREDECESSOR_ROM = "5bf74dad19d9ff42a768cbbd80f3af5f4dc02e7e41fabb3785bc9d9ee693eb4d"
PREDECESSOR_ELF = "2473eb593315a6567f8f645aa30126787beede9c5eeab0e70652e4727fb30056"
LEGACY_DEFINITIONS = {
    "helix:trial-kits:v1": "177b42b92ee1b37be474ed908d2db4ace4e33ff9e2c6633c20df184466e32407",
    "helix:recovery-station:v1": "cb1cbeef11469bed973413f1131b13581f0de92d45f9af81b93d4f34be5c88c6",
}
NEW_DEFINITIONS = {
    "helix:brisa-strategy:v2": "data/expansions/brisa-strategy-v2.json",
    "helix:protect-training:v1": "data/expansions/protect-training-v1.json",
}
BRISA_DEFINITION = {
    "schema_version": 1, "handler": "helix.tactical-training.v1", "role": "opponent_policy",
    "policy": "helix-brisa-public-pressure-v3", "public_context": "helix-brisa-protect-open-training-v3",
    "opponent": {"id": 6, "name": "BRISA", "species": 1580,
        "personality": 1213740038, "ot_id": 1213741123,
        "stats": [42, 36, 38, 65, 50, 40], "types": [12, 1], "moves": [55, 98, 189, 182],
        "art_reuse": "helix_founder_two"},
    "pattern": "protect_even_turn_when_legal_then_public_pressure",
    "accuracy_objective": "refuse_illuminate_or_flying_or_stage_floor",
    "legacy_policy": "preserve_profile_4_and_5_and_trial_v1",
    "acquisition": "npc_only", "rewards": "none", "persistent_bytes": 0,
}
PROTECT_DEFINITION = {
    "schema_version": 1, "handler": "helix.tactical-training.v1", "role": "optional_training",
    "opponent_id": 6, "coach": "helix-protect-training-tutor-v3",
    "entry": "explicit_native_consent", "cancellation": "before_battle_or_forfeit",
    "temporary_player_kit": {"nautil": [33, 55, 106, 182], "ferro": [33, 55, 106, 182]},
    "restoration": "full_party_before_return_to_field", "persistent_bytes": 0,
    "receipt": "none", "rewards": "no_xp_no_items_no_births",
    "decision": "attack_or_harden_during_public_guard_then_attack_or_protect_during_pressure",
    "forecast": "unavailable_without_exact_policy3_corpus",
}
DEFINITION_VALUES = {
    NEW_DEFINITIONS["helix:brisa-strategy:v2"]: BRISA_DEFINITION,
    NEW_DEFINITIONS["helix:protect-training:v1"]: PROTECT_DEFINITION,
}


class PredecessorBuild(BuildPin):
    receipt: FilePin


class ExpansionManifest(legacy.ExpansionManifest):
    schema_version: Literal[2]
    kind: Literal["tactical_training"]
    predecessor: Dependency
    predecessor_build: PredecessorBuild

    @model_validator(mode="after")
    def third_lot(self):
        require(self.predecessor == Dependency(expansion_id=PREDECESSOR_ID,
                manifest_sha256=PREDECESSOR_MANIFEST), "Third lot requires exact expansion08 predecessor")
        require((self.predecessor_build.rom_sha256, self.predecessor_build.elf_sha256) ==
                (PREDECESSOR_ROM, PREDECESSOR_ELF), "Third lot requires exact expansion08 native bytes")
        require(not self.dependencies and self.migration is None, "Training admits no new dependency or save migration")
        require(all(r.namespace == "profile" and r.key == "brisa-v2" for r in self.reservations),
                "Training cannot allocate flags, receipts or other persistent state")
        require(next(r.amount for r in self.resources if r.name == "saveblock3_bytes") == 0,
                "Training cannot grow SaveBlock3")
        require({c.content_id: c.definition.path for c in self.contents} == NEW_DEFINITIONS
                and all((c.handler_id, c.handler_version) == ("tactical-training", 1) for c in self.contents),
                "Unsupported tactical training composition")
        return self


class Capabilities(legacy.Capabilities):
    schema_version: Literal[2]
    predecessor_capabilities: FilePin


def read_manifest(path):
    raw = read_json(path)
    cls = ExpansionManifest if raw.get("schema_version") == 2 else legacy.ExpansionManifest
    return cls.model_validate_json(canonical(raw))


def load_catalog(directory):
    paths = sorted(Path(directory).glob("*.json"))
    require(len(paths) <= 128, "Catalog exceeds 128 manifests; partition it")
    result = {}
    for path in paths:
        value = read_manifest(path)
        require(value.expansion_id not in result, "Duplicate immutable expansion ID")
        result[value.expansion_id] = value
    return result


def validate_definitions(*, root=ROOT):
    for path, expected in DEFINITION_VALUES.items():
        actual = read_json(Path(root) / path)
        require(canonical(actual) == canonical(expected), "Unknown tactical definition grammar: " + path)
        legacy.validate_public_value(actual)


def validate_manifest(manifest, capabilities, catalog=None, *, root=ROOT, check_files=True):
    """Delegate unchanged closure to v1, then validate only the explicit addition."""
    manifest = ExpansionManifest.model_validate(manifest)
    capabilities = Capabilities.model_validate(capabilities)
    root, catalog = Path(root).resolve(), dict(catalog or {})
    require(len(catalog) <= 128, "Catalog exceeds 128 manifests")
    same = catalog.get(manifest.expansion_id)
    require(same is None or same.sha256 == manifest.sha256, "Immutable expansion ID collision")
    predecessor = catalog.get(PREDECESSOR_ID)
    require(type(predecessor) is legacy.ExpansionManifest and predecessor.sha256 == PREDECESSOR_MANIFEST,
            "Missing exact expansion08 manifest")
    old_caps_path = verify_file(capabilities.predecessor_capabilities, root)
    old_caps = legacy.Capabilities.read(old_caps_path)
    old_catalog = {key: value for key, value in catalog.items() if type(value) is legacy.ExpansionManifest}
    previous = legacy.validate_manifest(predecessor, old_caps, old_catalog, root=root, check_files=check_files)
    require(previous["content_definitions"] == LEGACY_DEFINITIONS, "Predecessor content closure differs")
    require(capabilities.base == old_caps.base == manifest.base and
            capabilities.save_layout_sha256 == old_caps.save_layout_sha256 == manifest.save_layout_sha256,
            "Incompatible native base/save layout")
    # Keep the same measured root and hardware ceilings. Added reservations are
    # cumulative on the original closure, never a fresh budget at expansion08.
    require(capabilities.resources == old_caps.resources, "Resource baseline/limits cannot be increased")
    require(set(old_caps.available) <= set(capabilities.available) and capabilities.occupied == old_caps.occupied,
            "Earlier reservations cannot be freed or rewritten")
    require(set(old_caps.handlers) <= set(capabilities.handlers) and set(old_caps.capabilities) <= set(capabilities.capabilities),
            "Earlier native handlers/capabilities must retain exact pins")
    if check_files:
        verify_file(capabilities.audit, root)
        receipt = verify_file(manifest.predecessor_build.receipt, root)
        installed = legacy.InstalledCatalog.read_build(receipt, predecessor, previous)
        require((installed.rom_sha256, installed.elf_sha256) == (PREDECESSOR_ROM, PREDECESSOR_ELF),
                "Installed predecessor differs from expansion08")
        validate_definitions(root=root)
    allowed = {r.capability_id: r.version for r in capabilities.capabilities}
    require(all(allowed.get(r.capability_id) == r.version for r in manifest.requires), "Missing exact capability version")
    require(("tactical-training", 1) in {(r.capability_id, r.version) for r in manifest.requires},
            "Tactical training requires explicit capability version")
    claimed = {r.identity for r in capabilities.occupied}
    for item in old_catalog.values():
        if item.expansion_id in {v["expansion_id"] for v in previous["closure"]}:
            claimed.update(r.identity for r in item.reservations)
    available = {r.identity for r in capabilities.available}
    for reservation in manifest.reservations:
        require(reservation.identity in available and reservation.identity not in claimed,
                "Reservation lacks audited availability or collides")
    resources = {key: dict(value) for key, value in previous["resources"].items()}
    for reservation in manifest.resources:
        require(reservation.name in resources, "Unknown resource budget")
        entry = resources[reservation.name]
        entry["planned"] += reservation.amount
        entry["remaining"] = entry["limit"] - entry["planned"]
        require(entry["remaining"] >= 0, "Resource budget exceeded: " + reservation.name)
    files, definitions = dict(previous["files"]), dict(previous["content_definitions"])
    handlers = {(h.handler_id, h.version): h for h in capabilities.handlers}
    item_files = {pin.path: pin.sha256 for pin in manifest.files}
    for content in manifest.contents:
        require(content.content_id not in definitions, "Content ID collision")
        require((content.handler_id, content.handler_version) in handlers, "Unsupported trusted native handler version")
        handler = handlers[content.handler_id, content.handler_version]
        require(item_files.get(handler.source.path) == handler.source.sha256, "Handler source must be pinned by new manifest")
        require(item_files.get(content.definition.path) == content.definition.sha256, "Content definition absent from pinned files")
        definitions[content.content_id] = content.definition.sha256
    for pin in manifest.files:
        require(pin.path not in files or files[pin.path] == pin.sha256, "Dependency file changed: " + pin.path)
        files[pin.path] = pin.sha256
        if check_files:
            verify_file(pin, root)
    require(all(set(c.references) <= definitions.keys() for c in manifest.contents), "Missing referenced content")
    return {**previous, "schema_version": 2, "expansion_id": manifest.expansion_id,
        "manifest_sha256": manifest.sha256, "capabilities_sha256": capabilities.sha256,
        "predecessor_build": manifest.predecessor_build.model_dump(mode="json"),
        "closure": previous["closure"] + [{"expansion_id": manifest.expansion_id, "manifest_sha256": manifest.sha256}],
        "content_definitions": dict(sorted(definitions.items())), "resources": resources, "files": files}


def verify_adapter_pins(validation, *, root=ROOT):
    root = Path(root)
    names = ["game_agents/expansion_pipeline_v2.py", "game_agents/expansion_budget_v2.py", "scripts/build-helix-expansion-v2.py",
             "scripts/helix-expansion-v2.py", "scripts/prepare-helix-expansion-v2.py",
             "scripts/package-content-expansion-evidence.py", *DEFINITION_VALUES]
    for folder in ("expansion/r5/native", "jev/r5/native"):
        sources = sorted((root / folder).glob("*"))
        require(sources, "Missing versioned native overlay: " + folder)
        names += [str(p.relative_to(root)) for p in sources if p.suffix in (".c", ".h", ".inc")]
    names += [str(p.relative_to(root)) for p in sorted((root / "companion").glob("jev_r5_*.py"))]
    for name in names:
        require(validation["files"].get(name) == sha256((root / name).read_bytes()).hexdigest(),
                "Unpinned or changed v2 input: " + name)
    validate_definitions(root=root)


def verify_build(path, manifest, validation):
    result = legacy.verify_build(path, manifest, validation)
    require(result.get("adapter_version") == 2 and result.get("predecessor_build") == manifest.predecessor_build.model_dump(mode="json"),
            "Build must bind versioned adapter and exact expansion08 predecessor")
    legacy.InstalledCatalog.read_build(path, manifest, validation)
    return result


class NativeRun(legacy.NativeRun):
    save_audit: FilePin


class NativeEvidence(legacy.NativeEvidence):
    schema_version: Literal[2]
    runs: tuple[NativeRun, ...] = Field(min_length=4, max_length=16)
    predecessor_continuity: FilePin
    engine_evidence: FilePin
    policy_comparison: FilePin


ENGINE_CASES = frozenset(("protect-priority", "blocked-damage", "self-setup-through-protect",
    "consecutive-success-failure", "pp-consumption-and-exhaustion", "unsupported-exceptions-refused"))
ENGINE_INPUTS = frozenset(("src/battle_util.c", "src/battle_script_commands.c", "src/battle_main.c",
    "src/data/moves_info.h", "include/config/battle.h", "include/constants/moves.h"))
RUN_COVERAGE = frozenset(("consent", "cancel", "retry", "replay", "ordinary-save-continue",
    "identity-preserved", "party-restored", "old-trial-preserved", "field-equipment-preserved",
    "host-absent", "coral-blocked"))

Seed = Annotated[int, Field(ge=0, le=2**32-1)]


class EngineCase(Contract):
    case_id: Literal["protect-priority", "blocked-damage", "self-setup-through-protect",
        "consecutive-success-failure", "pp-consumption-and-exhaustion", "unsupported-exceptions-refused"]
    seeds: tuple[Seed, ...] = Field(min_length=1, max_length=64)
    passed: bool
    trace: FilePin


class EngineEvidence(Contract):
    schema_version: Literal[1]
    mode: Literal["exact_native_engine_clone"]
    passed: bool
    persistence_evidence: bool
    rom_sha256: Digest
    elf_sha256: Digest
    build: FilePin
    source_identity_sha256: Digest
    source_inputs: dict[str, FilePin] = Field(min_length=6, max_length=128)
    instrumentation: tuple[FilePin, ...] = Field(min_length=1, max_length=32)
    instrumentation_review: FilePin
    state_assertions: FilePin
    visual_review: FilePin
    cases: tuple[EngineCase, ...] = Field(min_length=6, max_length=6)


class ComparisonState(Contract):
    state_id: Id
    family: Id
    split: Literal["development", "evaluation"]
    seeds: tuple[Seed, ...] = Field(min_length=4, max_length=64)
    opponent_assumptions: tuple[str, ...] = Field(min_length=1, max_length=16)
    source: FilePin
    observations: FilePin


class PolicyComparison(Contract):
    schema_version: Literal[1]
    mode: Literal["paired_exact_native_clones"]
    passed: bool
    live_measured: bool
    win_rate_claim: bool
    rom_sha256: Digest
    elf_sha256: Digest
    seeds: tuple[Seed, ...] = Field(min_length=4, max_length=64)
    horizon_turns: int = Field(ge=1, le=3)
    metrics: dict[str, object] = Field(min_length=3, max_length=3)
    retained_negative_r4: FilePin
    visual_review: FilePin
    states: tuple[ComparisonState, ...] = Field(min_length=8, max_length=64)


def _document(pin, root, limit=4 * 1024 * 1024):
    pin = FilePin.model_validate(pin)
    return read_json(verify_file(pin, root, max_bytes=limit), limit)


def _binding(record, evidence):
    require(record.get("rom_sha256") == evidence.rom_sha256 and record.get("elf_sha256") == evidence.elf_sha256,
            "Evidence record belongs to another exact ROM/ELF")


def _visual(record, evidence, root):
    _binding(record, evidence)
    require(record.get("status") == "passed-complete-visual-coverage" and record.get("missing_captures") == []
            and isinstance(record.get("inspection_method"), str) and record["inspection_method"].strip(),
            "Visual inspection is incomplete")
    captures = record.get("screenshots")
    require(isinstance(captures, list) and 1 <= len(captures) <= 4096, "Bounded retained screenshots required")
    require(len({p["path"] for p in captures}) == len(captures), "Duplicate screenshot paths")
    for pin in captures:
        require(verify_file(FilePin.model_validate(pin), root).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
                "Screenshot is not a PNG")


def verify_engine(pin, evidence, root):
    report = _document(pin, root)
    _binding(report, evidence)
    require(report.get("schema_version") == 1 and report.get("mode") == "exact_native_engine_clone"
            and report.get("passed") is True and report.get("persistence_evidence") is False,
            "Engine proof must be explicitly labelled exact-ROM clone evidence")
    EngineEvidence.model_validate_json(canonical(report))
    build = _document(report.get("build"), root, 8 * 1024 * 1024)
    _binding(build, evidence)
    build_path = verify_file(FilePin.model_validate(report["build"]), root)
    for filename, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        native = build_path.parent / filename
        require(native.is_file() and sha256(native.read_bytes()).hexdigest() == build[key], "Engine proof native bytes changed")
    sources = report.get("source_inputs")
    require(isinstance(sources, dict) and ENGINE_INPUTS <= sources.keys() and len(sources) <= 128,
            "Engine/config source inventory incomplete")
    for name, value in sources.items():
        source = verify_file(FilePin.model_validate(value), root)
        require(source == (build_path.parent.parent / "game" / name).resolve(), "Engine source is not candidate source")
    require(report.get("source_identity_sha256") == build.get("source_identity_sha256"), "Engine source identity differs")
    instrumentation = report.get("instrumentation")
    require(isinstance(instrumentation, list) and 1 <= len(instrumentation) <= 32, "Clone instrumentation must be retained")
    for item in instrumentation:
        verify_file(FilePin.model_validate(item), root)
    review = _document(report.get("instrumentation_review"), root)
    _binding(review, evidence)
    require(review.get("passed") is True and review.get("evaluation_only") is True
            and review.get("candidate_source_unchanged") is True and review.get("instrumentation") == instrumentation,
            "Clone instrumentation review missing or mismatched")
    state, visual = _document(report.get("state_assertions"), root), _document(report.get("visual_review"), root)
    _binding(state, evidence)
    _visual(visual, evidence, root)
    cases = report.get("cases")
    require(isinstance(cases, list) and len(cases) == len(ENGINE_CASES)
            and {c.get("case_id") for c in cases} == ENGINE_CASES, "Protect engine case coverage incomplete")
    require(state.get("passed") is True and state.get("cases") == cases, "Engine state audit differs from retained cases")
    for case in cases:
        require(case.get("passed") is True and isinstance(case.get("seeds"), list) and 1 <= len(case["seeds"]) <= 64
                and all(type(s) is int and 0 <= s < 2**32 for s in case["seeds"]), "Engine cases require explicit bounded seeds")
        trace = _document(case.get("trace"), root)
        _binding(trace, evidence)
        require(trace.get("case_id") == case["case_id"] and trace.get("seeds") == case["seeds"]
                and trace.get("passed") is True and isinstance(trace.get("observations"), list) and trace["observations"],
                "Engine case lacks matching actual observations")
    return report


def verify_comparison(pin, evidence, root):
    report = _document(pin, root, 16 * 1024 * 1024)
    _binding(report, evidence)
    require(report.get("schema_version") == 1 and report.get("mode") == "paired_exact_native_clones"
            and report.get("passed") is True and report.get("live_measured") is False
            and report.get("win_rate_claim") is False, "Unsupported tactical comparison claims")
    seeds, states = report.get("seeds"), report.get("states")
    require(isinstance(seeds, list) and 4 <= len(seeds) <= 64 and len(set(seeds)) == len(seeds)
            and all(type(s) is int and 0 <= s < 2**32 for s in seeds), "Paired comparison needs four or more declared seeds")
    require(isinstance(states, list) and 8 <= len(states) <= 64 and len({s.get("state_id") for s in states}) == len(states),
            "Comparison needs eight or more distinct states")
    PolicyComparison.model_validate_json(canonical(report))
    require(report.get("horizon_turns") in (1, 2, 3) and type(report.get("horizon_turns")) is int,
            "Comparison horizon must be explicit and bounded")
    require(set(report.get("metrics", {})) == {"style_alignment", "effect_obtained", "observed_utility"},
            "Style, actual effect and utility must be separate metrics")
    negative = _document(report.get("retained_negative_r4"), root, 16 * 1024 * 1024)
    require(negative, "Retained r4 negative evidence required")
    families = {}
    for state in states:
        require(state.get("split") in ("development", "evaluation") and isinstance(state.get("family"), str),
                "Each state requires an explicit family/split")
        family = state["family"]
        require(family not in families or families[family] == state["split"], "Adjacent family leaks between splits")
        families[family] = state["split"]
        require(state.get("seeds") == seeds and isinstance(state.get("opponent_assumptions"), list)
                and state["opponent_assumptions"], "Each comparison state must retain paired seeds and conditional assumptions")
        verify_file(FilePin.model_validate(state.get("source")), root)
        observations = _document(state.get("observations"), root, 16 * 1024 * 1024)
        require(observations.get("state_id") == state["state_id"] and observations.get("seeds") == seeds
                and observations.get("opponent_assumptions") == state["opponent_assumptions"]
                and observations.get("complete") is True and observations.get("rows"), "Incomplete paired state observations")
    require(len(families) >= 2 and set(families.values()) == {"development", "evaluation"},
            "Separate development/evaluation families required")
    _visual(_document(report.get("visual_review"), root), evidence, root)
    return report


@lru_cache(maxsize=1)
def _save_tools():
    # Keep the audited full-file RTC interpretation; do not mutate or project
    # an ordinary save merely to fit the old v1 gate's FLASH geometry.
    spec = importlib.util.spec_from_file_location("expansion_v2_save_container", ROOT / "scripts/package-content-expansion-evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_evidence(path, manifest, build, *, root=ROOT):
    path, root = Path(path).resolve(), Path(root).resolve()
    require(path.is_relative_to(root), "Evidence must stay inside workspace")
    evidence = NativeEvidence.read(path)
    require(evidence.manifest_sha256 == manifest.sha256 and evidence.rom_sha256 == build["rom"]["sha256"]
            and evidence.elf_sha256 == build["elf"]["sha256"], "Evidence belongs to another candidate")
    require(len({r.run_id for r in evidence.runs}) == len(evidence.runs), "Duplicate native run")
    require({(r.founder, r.language) for r in evidence.runs} == {(f, l) for f in ("nautil", "ferro") for l in ("en", "pt")},
            "EN/PT and both founders require native coverage")
    require({r.resolution for r in evidence.runs} == {"hp", "pp"}, "Both predecessor equipment branches require continuation")
    for run in evidence.runs:
        require(RUN_COVERAGE <= set(run.coverage), "Missing native training/continuation coverage: " + run.run_id)
        state, visual, saves = (_document(getattr(run, name), root) for name in ("state_assertions", "visual_review", "save_audit"))
        for record in (state, visual, saves):
            _binding(record, evidence)
            require(record.get("run_id") == run.run_id, "Evidence record belongs to another native run")
        require(state.get("passed") is True and state.get("ordinary_save_continue") is True
                and state.get("field_resolution") == run.resolution, "State lacks ordinary continuation and installed equipment")
        require(state.get("ordinary_saves") == [p.model_dump() for p in run.ordinary_saves]
                and saves.get("ordinary_saves") == state["ordinary_saves"], "Save audit must bind complete ordinary files")
        require(saves.get("passed") is True and isinstance(saves.get("pair_audits"), list) and saves["pair_audits"],
                "Independent save audit chain missing")
        needed = {"ordinary_save_continue", "identity_preserved", "quests_preserved", "coral_blocked",
                  "inventory_money_preserved", "source_seeds_unchanged", "full_party_restored", "old_trial_preserved", "equipment_preserved"}
        require(needed <= saves.get("checks", {}).keys() and all(saves["checks"][k] is True for k in needed),
                "Independent save checks incomplete")
        seed = FilePin.model_validate(saves.get("seed"))
        verify_file(seed, root)
        source_report = _document(saves.get("source_report"), root)
        _binding(source_report, evidence)
        source_seed = source_report.get("seed", {})
        require(source_report.get("suite") == "helix-tactical-training-v1"
                and source_report.get("status") == "passed-state-assertions-for-listed-stages"
                and source_report.get("language") == (0 if run.language == "en" else 1)
                and source_seed.get("sha256") == seed.sha256
                and isinstance(source_seed.get("path"), str)
                and (root / source_seed["path"]).resolve() == verify_file(seed, root)
                and state.get("source_report") == saves.get("source_report"),
                "Save audit source report/seed differs")
        operator = _document(saves.get("operator_review"), root)
        _binding(operator, evidence)
        require(operator.get("run_id") == run.run_id and operator.get("passed") is True
                and operator.get("status") == "passed-operator-save-review"
                and operator.get("ordinary_saves") == saves["ordinary_saves"]
                and operator.get("checks") == saves["checks"]
                and isinstance(operator.get("inspection_method"), str) and operator["inspection_method"].strip(),
                "Ordinary Continue requires its bound explicit operator review")
        # Re-decode original complete bytes and demand a connected seed→save
        # history. JSON booleans alone cannot establish persistent restoration.
        _save_tools().pair_chain([verify_file(FilePin.model_validate(p), root) for p in saves["pair_audits"]],
            [{"seed": {"path": str(verify_file(seed, root)), "sha256": seed.sha256},
              "rom_sha256": evidence.rom_sha256, "elf_sha256": evidence.elf_sha256}], saves["ordinary_saves"])
        _visual(visual, evidence, root)
        require(visual.get("screenshots") == [p.model_dump() for p in run.screenshots], "Visual audit must cover every capture")
        require(len({p.path for p in run.ordinary_saves}) == len(run.ordinary_saves), "Duplicate ordinary saves")
        for pin in run.ordinary_saves:
            saved = verify_file(pin, root)
            require(saved.suffix == ".sav", "Expected ordinary .sav file")
            _save_tools().save_container(saved)
    continuity = _document(evidence.predecessor_continuity, root)
    _binding(continuity, evidence)
    require(continuity.get("passed") is True and continuity.get("predecessor") == manifest.predecessor.model_dump()
            and continuity.get("manifest_sha256") == manifest.sha256
            and continuity.get("predecessor_build") == manifest.predecessor_build.model_dump()
            and continuity.get("content_definitions") == LEGACY_DEFINITIONS
            and all(continuity.get(k) is True for k in ("definition_preserved", "state_preserved", "result_preserved", "ordinary_save_continue")),
            "Exact predecessor quest/save continuity incomplete")
    verify_engine(evidence.engine_evidence, evidence, root)
    verify_comparison(evidence.policy_comparison, evidence, root)
    return {"status": "verified", "evidence_sha256": evidence.sha256,
        "evidence_file": {"path": str(path.relative_to(root)), "sha256": sha256(path.read_bytes()).hexdigest()},
        "rom_sha256": evidence.rom_sha256, "elf_sha256": evidence.elf_sha256,
        "runs": len(evidence.runs), "screenshots": sum(len(r.screenshots) for r in evidence.runs),
        "ordinary_saves": sum(len(r.ordinary_saves) for r in evidence.runs),
        "accepted": False, "live_measured": False,
        "boundary": "operator-reviewed exact-ROM routes; separate clone mechanics/comparison; no hardware or live claim"}


def compilable_package(manifest, validation):
    return {**legacy.compilable_package(manifest, validation), "converter": "reviewed-source-overlay-v2",
            "predecessor_build": manifest.predecessor_build.model_dump(mode="json")}


class ExpansionQueue(legacy.ExpansionQueue):
    def _check_stage_result(self, row, result):
        inputs = self.inputs(legacy.unique_json(row["payload"]))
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
            expected = verify_evidence(verify_file(FilePin.model_validate(result.get("evidence_file")), root),
                manifest, verify_build(output / "build.json", manifest, validation), root=root)
        else:
            expected = candidate_result(manifest, legacy._retained_stage(self, manifest.expansion_id, "verify"))
        require(result == expected, "Stage result differs from checked inputs")


def run_pipeline(queue, manifest, validation, *, through, evidence=None, root=ROOT, build_timeout=1800):
    require(through in ("convert", "build", "candidate"), "Unsupported pipeline target")
    require(type(build_timeout) is int and 1 <= build_timeout <= 3600, "Build timeout must be 1..3600 seconds")
    rows = queue.db.execute("SELECT payload FROM jobs WHERE json_extract(payload,'$.expansion_id')=?", (manifest.expansion_id,)).fetchall()
    require(rows, "Expansion must be reserved before execution")
    inputs = queue.inputs(legacy.unique_json(rows[0]["payload"]))
    output = Path(inputs["output"])
    for stage in STAGES[:STAGES.index(through)+1]:
        if queue.state(manifest.expansion_id)["stages"][stage] == "complete":
            retained = legacy._retained_stage(queue, manifest.expansion_id, stage)
            if stage == "verify":
                require(evidence is not None and verify_evidence(evidence, manifest,
                    legacy._retained_stage(queue, manifest.expansion_id, "build"), root=root) == retained, "Retained evidence changed")
            continue
        claim = queue.claim("expansion-v2-cli", stage=stage, expansion_id=manifest.expansion_id, lease_seconds=60)
        require(claim is not None, "Stage leased, unknown or blocked; inspect/reconcile queue")
        started = time.monotonic()
        try:
            if stage == "validate":
                result = validation
            elif stage == "convert":
                result = compilable_package(manifest, validation)
                publish(queue.path / "packages" / (manifest.sha256 + ".json"), canonical(result))
            elif stage == "build":
                adapter = Path(root) / "scripts/build-helix-expansion-v2.py"
                verify_adapter_pins(validation, root=root)
                if not (output / "build.json").exists():
                    command = [sys.executable, str(adapter), "--manifest", str(queue.path.resolve() / "manifests" / (manifest.sha256 + ".json")),
                        "--output", str(output), "--capabilities", validation["capabilities_path"], "--catalog", validation["catalog_path"]]
                    queue.begin_external(claim["job_id"], claim["token"], digest(command))
                    legacy._run_adapter(command, root=root, timeout=build_timeout, queue=queue, claim=claim)
                result = verify_build(output / "build.json", manifest, validation)
            elif stage == "verify":
                require(evidence is not None, "Native evidence required; built is not verified")
                result = verify_evidence(evidence, manifest, legacy._retained_stage(queue, manifest.expansion_id, "build"), root=root)
            else:
                result = candidate_result(manifest, legacy._retained_stage(queue, manifest.expansion_id, "verify"))
                publish(output / "candidate.json", canonical(result))
            queue.complete_result(claim, result)
            with queue.transaction():
                queue._event(claim["job_id"], "metrics", {"elapsed_ms": round((time.monotonic()-started)*1000),
                    "provider_requests": 0, "cost_microusd": 0}, time.time())
        except BaseException:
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
    parser.add_argument("command", choices=("budget", "validate", "reserve", "convert", "build", "verify", "candidate", "status", "reconcile"))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--capabilities", type=Path)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--queue", type=Path, default=ROOT / ".local/helix-expansion-pipeline-r5")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--build-timeout", type=int, default=1800)
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--outcome", choices=("accepted", "no_result"))
    parser.add_argument("--note")
    args = parser.parse_args(argv)
    manifest = ExpansionManifest.read(args.manifest)
    if args.command in ("status", "reconcile"):
        queue = ExpansionQueue(args.queue)
        try:
            if args.command == "reconcile":
                require(args.stage and args.outcome and args.note, "Reconciliation requires stage, outcome and investigation note")
                row = queue.db.execute("SELECT * FROM jobs WHERE stage=? AND json_extract(payload,'$.expansion_id')=?", (args.stage, manifest.expansion_id)).fetchone()
                require(row is not None, "Unknown expansion job")
                checksum = None
                if args.outcome == "accepted":
                    require(args.stage == "build", "Only checked native build may reconcile accepted")
                    inputs = queue.inputs(legacy.unique_json(row["payload"]))
                    result = verify_build(Path(inputs["output"]) / "build.json", manifest, inputs["validation"])
                    envelope = {"schema_version": 1, "input_sha256": row["payload_sha256"], "stage": "build", "result": result}
                    checksum = digest(envelope)
                    publish(queue.path / "results" / (checksum + ".json"), canonical(envelope))
                queue.reconcile(row["id"], outcome=args.outcome, note=args.note, result_sha256=checksum)
            result = queue.state(manifest.expansion_id)
        finally:
            queue.close()
    else:
        require(args.capabilities and args.catalog, "Exact --capabilities and --catalog are required")
        validation = validate_manifest(manifest, Capabilities.read(args.capabilities), load_catalog(args.catalog))
        validation.update(capabilities_path=str(args.capabilities.resolve()), catalog_path=str(args.catalog.resolve()))
        if args.command in ("validate", "budget"):
            result = validation
        else:
            require(args.output, "--output required")
            queue = ExpansionQueue(args.queue)
            try:
                result = queue.plan(manifest, validation, args.output)
                if args.command != "reserve":
                    result = run_pipeline(queue, manifest, validation,
                        through=args.command if args.command in ("convert", "build") else "candidate",
                        evidence=args.evidence, build_timeout=args.build_timeout)
            finally:
                queue.close()
    print(json.dumps(result, indent=2, sort_keys=True))
    return result
