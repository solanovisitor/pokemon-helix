"""Text revision of the frozen r5 composition, with unchanged v2 gameplay gates.

The native predecessor remains expansion08. Candidate11 is an explicit source
derivation, not a silently substituted predecessor or transferred acceptance.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

from game_agents import expansion_pipeline as legacy
from game_agents import expansion_pipeline_v2 as v2
from game_agents.expansion_pipeline import (
    ROOT, STAGES, FilePin, canonical, digest, publish, read_json, require,
    verify_file, candidate_result,
)

# Gameplay schemas, installed definitions and all exact-ROM evidence gates are
# deliberately the original implementations. This adapter adds restrictions.
ExpansionManifest = v2.ExpansionManifest
Capabilities = v2.Capabilities
NativeEvidence = v2.NativeEvidence
NativeRun = v2.NativeRun
load_catalog = v2.load_catalog
verify_evidence = v2.verify_evidence
compilable_package = v2.compilable_package

SOURCE_MANIFEST = "data/expansions/catalog-r5c/tactical-03.json"
SOURCE_CAPABILITIES = "data/expansions/capabilities-r5c.json"
SOURCE_CATALOG = "data/expansions/catalog-r5c"
SOURCE_BUILD = "artifacts/helix-expansion/candidate-11/build.json"
SOURCE_MANIFEST_SHA256 = "4a8c84301fc703e6077d86e90b6e1df3ae6af71f4a3dfa4b12dfb55d8753bac1"
SOURCE_ROM = "234ebd335a2a9fde04d7b7b40e4923c16d565b7ce1db4d6d6e7a3c1bc56585d4"
SOURCE_ELF = "657a4aaed55cb6661bb4e0b745c5f61388e65526dc51d7c23810b4638bccce82"
SOURCE_PINS = {
    SOURCE_MANIFEST: "5d00c899b0fd838da345c74a3df2b65f8986be22ab7a457eee5085ff380b52c6",
    SOURCE_CAPABILITIES: "24d87c88b928bb42d21cbd7f59bb62cfa5b8aacdd2938d47d6e48642c95b44ff",
    SOURCE_BUILD: "b3aebd35711343b3826b0cad1b6a5adb72ff4956bd5028798ab17ddc1557db2e",
}
OVERRIDES = (
    ("expansion/r5/native/helix_tactical_training.c",
     "expansion/r6/native/helix_tactical_training.c", "src/helix_tactical_training.c"),
    ("jev/r5/native/helix_tactics.c", "jev/r6/native/helix_tactics.c", "src/helix_tactics.c"),
)
ADAPTER_FILES = (
    "game_agents/expansion_pipeline_v4.py", "scripts/helix-expansion-v4.py",
    "scripts/prepare-helix-expansion-v4.py", "scripts/build-helix-expansion-v4.py",
)
DISPLAY_BEFORE = "StringAppend(sTacticsText, MoveName(move, portuguese));"
DISPLAY_AFTER = ("StringAppend(sTacticsText, snapshot->knowledgePolicy == "
                 "HELIX_DECISION_TRAINING_POLICY ? GetMoveName(move) : MoveName(move, portuguese));")
C_STRING = r'"(?:[^"\\\n]|\\[^\n])*"'


def pin(name, *, root=ROOT):
    path = Path(root) / name
    return {"path": name, "sha256": sha256(path.read_bytes()).hexdigest()}


def verify_text_only(source, replacement, target):
    """Admit literals and one exact policy3 display expression, no other bytes."""
    require(source != replacement, "Text override must make an actual change")
    if target == "src/helix_tactical_training.c":
        pattern = r"(static const u8 \*const sPages\[\]\[2\] = \{\n)(.*?)(\n\};)"
        def normalized(text):
            matches = list(re.finditer(pattern, text, re.S))
            require(len(matches) == 1, "Expected one training page table")
            match = matches[0]
            body, count = re.subn(C_STRING, '"TEXT"', match.group(2))
            require(count == 14, "Training page count or literal grammar changed")
            return text[:match.start(2)] + body + text[match.end(2):]
    elif target == "src/helix_tactics.c":
        require(source.count(DISPLAY_BEFORE) == 1 and source.count(DISPLAY_AFTER) == 0,
                "Original move display expression differs")
        require(replacement.count(DISPLAY_AFTER) == 1 and replacement.count(DISPLAY_BEFORE) == 0,
                "Only the exact policy3 display expression is admitted")
        replacement = replacement.replace(DISPLAY_AFTER, DISPLAY_BEFORE)
        def normalized(text):
            for name in ("sTrainingGuardPt", "sTrainingReturnEn", "sTrainingReturnPt"):
                pattern = r'(static const u8 ' + name + r'\[\] = _\()' + C_STRING + r'(\);)'
                text, count = re.subn(pattern, r'\1"TEXT"\2', text)
                require(count == 1, "Expected one allowed training string: " + name)
            return text
    else:
        raise ValueError("Unreviewed native text override target")
    require(normalized(source) == normalized(replacement),
            "Native override changes bytes outside the reviewed text/display allowlist")


def source_derivation(validation):
    paths = [name for name in validation["files"]
             if re.fullmatch(r"data/expansions/training-clarity-r6[a-z0-9-]{0,12}\.json", name)]
    require(len(paths) == 1, "One explicit candidate11 text derivation is required")
    name = paths[0]
    return {"path": name, "sha256": validation["files"][name]}


def source_contracts(*, root=ROOT):
    root = Path(root)
    for name, checksum in SOURCE_PINS.items():
        verify_file(FilePin(path=name, sha256=checksum), root)
    manifest = ExpansionManifest.read(root / SOURCE_MANIFEST)
    caps = Capabilities.read(root / SOURCE_CAPABILITIES)
    require(manifest.sha256 == SOURCE_MANIFEST_SHA256, "Candidate11 canonical identity differs")
    validation = v2.validate_manifest(manifest, caps, load_catalog(root / SOURCE_CATALOG), root=root)
    build = v2.verify_build(root / SOURCE_BUILD, manifest, validation)
    require(build["rom"]["sha256"] == SOURCE_ROM and build["elf"]["sha256"] == SOURCE_ELF,
            "Text derivation requires the exact candidate11 ROM/ELF")
    return manifest, caps, validation


def verify_text_revision(validation, *, root=ROOT):
    root = Path(root)
    path = verify_file(FilePin.model_validate(source_derivation(validation)), root)
    value = read_json(path)
    required = {"schema", "source_manifest", "source_manifest_sha256", "source_build",
                "source_rom_sha256", "source_elf_sha256", "preserved_definitions", "overrides"}
    require(set(value) == required and value["schema"] == "helix-training-text-derivation-v1",
            "Unknown text derivation contract")
    for key, name in (("source_manifest", SOURCE_MANIFEST), ("source_build", SOURCE_BUILD)):
        require(value[key] == {"path": name, "sha256": SOURCE_PINS[name]},
                "Text derivation source pin differs: " + key)
        verify_file(FilePin.model_validate(value[key]), root)
    require(value["source_manifest_sha256"] == SOURCE_MANIFEST_SHA256
            and value["source_rom_sha256"] == SOURCE_ROM and value["source_elf_sha256"] == SOURCE_ELF,
            "Text derivation must name exact candidate11")
    require(value["preserved_definitions"] == validation["content_definitions"],
            "Text revision cannot change gameplay definitions")
    source = ExpansionManifest.read(root / SOURCE_MANIFEST)
    require(source.sha256 == SOURCE_MANIFEST_SHA256, "Candidate11 canonical identity differs")
    old_files = {p.path: p.sha256 for p in source.files}
    overrides = value["overrides"]
    require(isinstance(overrides, list) and len(overrides) == len(OVERRIDES),
            "Exactly two reviewed native text overrides required")
    for entry, (before, after, target) in zip(overrides, OVERRIDES, strict=True):
        require(set(entry) == {"source", "replacement", "target"} and entry["target"] == target,
                "Unknown or reordered native override")
        require(entry["source"] == {"path": before, "sha256": old_files[before]},
                "Native override source differs from candidate11")
        require(entry["replacement"] == {"path": after, "sha256": validation["files"].get(after)},
                "Native text replacement lacks exact manifest pin")
        original = verify_file(FilePin.model_validate(entry["source"]), root)
        replacement = verify_file(FilePin.model_validate(entry["replacement"]), root)
        verify_text_only(original.read_text(), replacement.read_text(), target)
    return value


def verify_adapter_pins(validation, *, root=ROOT):
    v2.verify_adapter_pins(validation, root=root)
    for name in ADAPTER_FILES:
        require(validation["files"].get(name) == pin(name, root=root)["sha256"],
                "Unpinned or changed text adapter input: " + name)
    verify_text_revision(validation, root=root)


def validate_manifest(manifest, capabilities, catalog=None, *, root=ROOT, check_files=True):
    # No bypass: the complete prior validator runs before this stricter revision.
    manifest = ExpansionManifest.model_validate(manifest)
    capabilities = Capabilities.model_validate(capabilities)
    validation = v2.validate_manifest(manifest, capabilities, catalog, root=root, check_files=check_files)
    require(check_files, "Text revisions require actual source files")
    original, old_caps, old_validation = source_contracts(root=root)
    require(capabilities.audit != old_caps.audit, "Text revision requires a new preservation baseline")
    require(re.fullmatch(r"helix:tactical-03-r6[a-z0-9-]{0,12}", manifest.expansion_id),
            "Text revision needs a new r6 expansion identity")
    before, after = original.model_dump(mode="json"), manifest.model_dump(mode="json")
    for value in (before, after):
        value.pop("expansion_id")
        value.pop("files")
    require(before == after, "Text revision cannot change gameplay composition or reservations")
    before, after = old_caps.model_dump(mode="json"), capabilities.model_dump(mode="json")
    for value in (before, after):
        value.pop("audit")
    require(before == after, "Text revision cannot add capabilities or free reservations")
    expected = {p.path: p.sha256 for p in original.files}
    actual = {p.path: p.sha256 for p in manifest.files}
    extras = {*ADAPTER_FILES, *(entry[1] for entry in OVERRIDES), source_derivation(validation)["path"]}
    require(set(actual) == set(expected) | extras and all(actual[name] == checksum for name, checksum in expected.items()),
            "Frozen r5 source closure must remain intact with only reviewed additions")
    require(validation["content_definitions"] == old_validation["content_definitions"],
            "Text revision must preserve all four installed definition hashes")
    verify_adapter_pins(validation, root=root)
    return validation


def verify_build(path, manifest, validation):
    result = v2.verify_build(path, manifest, validation)
    require(type(result.get("text_adapter_version")) is int and result["text_adapter_version"] == 1
            and result.get("source_derivation") == source_derivation(validation),
            "Build lacks the exact text adapter/derivation binding")
    require(result["rom"]["sha256"] != SOURCE_ROM and result["elf"]["sha256"] != SOURCE_ELF,
            "Text revision requires new native binaries, not relabelled candidate11")
    native = read_json(Path(path).resolve().parent / "build/build.json", 8 * 1024 * 1024)
    require(native.get("text_adapter_version") == 1
            and native.get("source_derivation") == result["source_derivation"]
            and native.get("rom_sha256") == result["rom"]["sha256"]
            and native.get("elf_sha256") == result["elf"]["sha256"],
            "Native build receipt differs from text revision receipt")
    revision = verify_text_revision(validation)
    for entry in revision["overrides"]:
        installed = Path(path).resolve().parent / "game" / entry["target"]
        require(installed.is_file() and sha256(installed.read_bytes()).hexdigest() == entry["replacement"]["sha256"],
                "Built native source differs from the declared text override")
    return result


class ExpansionQueue(v2.ExpansionQueue):
    def _check_stage_result(self, row, result):
        # The original checks still run for every stage, including full evidence.
        super()._check_stage_result(row, result)
        if row["stage"] in ("build", "verify"):
            inputs = self.inputs(legacy.unique_json(row["payload"]))
            manifest = ExpansionManifest.model_validate_json(canonical(inputs["manifest"]))
            verify_build(Path(inputs["output"]) / "build.json", manifest, inputs["validation"])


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
        claim = queue.claim("expansion-v4-text-cli", stage=stage, expansion_id=manifest.expansion_id, lease_seconds=60)
        require(claim is not None, "Stage leased, unknown or blocked; inspect/reconcile queue")
        started = time.monotonic()
        try:
            if stage == "validate":
                result = validation
            elif stage == "convert":
                result = compilable_package(manifest, validation)
                publish(queue.path / "packages" / (manifest.sha256 + ".json"), canonical(result))
            elif stage == "build":
                adapter = Path(root) / "scripts/build-helix-expansion-v4.py"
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
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/expansions/catalog-r6b/tactical-03.json")
    parser.add_argument("--capabilities", type=Path, default=ROOT / "data/expansions/capabilities-r6b.json")
    parser.add_argument("--catalog", type=Path, default=ROOT / "data/expansions/catalog-r6b")
    parser.add_argument("--queue", type=Path, default=ROOT / ".local/helix-expansion-pipeline-r6b")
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
