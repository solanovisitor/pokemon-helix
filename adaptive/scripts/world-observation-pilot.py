#!/usr/bin/env python3
"""Retrospective read-only v13 observations and local release gates, offline."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game_agents.content_release import (ContentReleaseStore, ContentProposal, PackageValidation,
    CompatibilityDeclaration, NativeDependencyPin, NativeMapPin)
from game_agents.native_observation import V13SaveAdapter, ACCEPTANCE_SHA256, file_hash
from game_agents.world_observation import ObservationStore, digest

SOURCES = ("game_agents/world_observation.py", "game_agents/native_observation.py",
    "game_agents/content_release.py", "scripts/world-observation-pilot.py",
    "game_agents/world_planner.py", "genetics/primers.py", "uv.lock", "pyproject.toml",
    "genetics/genesis_snapshot.py", "genetics/genesis_package.py", "genetics/birth_dates.py",
    "scripts/verify-helix-coral-evidence.py", "scripts/verify-helix-birth-evidence.py",
    "scripts/verify-adventure-evidence.py", "scripts/reconcile-combat-progress.py")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write_once(path, value):
    with path.open("x") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")


def refusal(call):
    try:
        call()
    except ValueError as error:
        return str(error)
    raise ValueError("expected refusal did not occur")


def native_pin(adapter):
    """Selected regional inventories; full ROM/source also bind dependencies."""
    accepted = adapter.acceptance
    region = ROOT / accepted["region_package"]
    manifest = json.loads((region / "manifest.json").read_bytes())
    geography = {k: v for k, v in manifest["files"].items() if k.startswith("data/") and not k.endswith("scripts.inc")}
    scripts = {k: v for k, v in manifest["files"].items() if k.endswith("scripts.inc")}
    for path in ("game/src/helix_region.c", "game/data/scripts/helix_region.inc"):
        require(file_hash(ROOT / path) == accepted["current_source_sha256"][path], "native authored script changed")
        scripts[path] = file_hash(ROOT / path)
    assets = {k: v for k, v in adapter.package["files"].items() if k.startswith("slot-") or k == "icon-palette.pal"}
    require(bool(assets), "no pinned native assets")
    names = ("HelixFieldVillage", "HelixShelterTrail", "HelixResearchPost")
    maps = tuple(NativeMapPin(group=75, number=i, layout=786+i,
        content_sha256=digest({k: v for k, v in manifest["files"].items() if name in k}))
        for i, name in enumerate(names))
    pin = NativeDependencyPin(**adapter.binding.model_dump(), geography_sha256=digest(geography),
        scripts_sha256=digest(scripts), assets_sha256=digest(assets), maps=maps)
    return pin, {"scope": "selected_v13_region_and_individual_assets; full_ROM_and_source_bind_transitive_content",
                 "geography": geography, "scripts": scripts, "assets": assets}


def run(output):
    require(not output.exists(), "output must be a new directory")
    sources = {name: file_hash(ROOT / name) for name in SOURCES}
    adapter = V13SaveAdapter()
    accepted = adapter.acceptance
    output.mkdir(parents=True)
    (output / "copies").mkdir()
    pin, inventories = native_pin(adapter)
    write_once(output / "native-inventories.json", inventories)
    observations = ObservationStore(output / "observations.sqlite3")
    releases = ContentReleaseStore(output / "releases.sqlite3")
    world = "helix-local-retrospective"
    proposal = ContentProposal(proposal_id=digest({"fixture": "v13-bench-retrospective"}),
        content_id="retained-v13-bench", world_id=world, plan_sha256=digest({"fixture": "no_new_plan"}),
        origin="synthetic_fixture")
    releases.submit_proposal(proposal)
    premature = refusal(lambda: releases.available(proposal.content_id))
    releases.validate_package(PackageValidation(proposal_id=proposal.proposal_id,
        package_sha256=pin.region_package_sha256, validator_id="retained-v13-adapter",
        validation_evidence_sha256=accepted["source_and_evidence_sha256"]["artifacts/helix-utility/compiled-audit-v13-final.json"],
        pin=pin, effects=("utility_wall_saved", "utility_hedge_saved")))
    releases.accept_native(proposal.proposal_id, path=ROOT / "artifacts/helix-utility/acceptance-v13.json",
        expected_sha256=ACCEPTANCE_SHA256, evidence_root=ROOT,
        state_evidence="artifacts/helix-utility/evidence-v13.json",
        visual_evidence="artifacts/helix-utility/visual-coverage-v13.json", evidence_mode="retained_local")
    declaration = CompatibilityDeclaration(declaration_id=digest({"v13_pin": pin.sha256}),
        proposal_id=proposal.proposal_id, pin_sha256=pin.sha256,
        evidence_sha256=accepted["source_and_evidence_sha256"]["artifacts/helix-utility/compiled-audit-v13-final.json"])
    releases.make_available(declaration)
    # Observation times are actual host reads; save event occurrence is unknown.
    # This reconstructs retained evidence, never new player actions or opt-ins.
    routes, originals = [], {"artifacts/helix-utility/acceptance-v13.json": ACCEPTANCE_SHA256}
    for game_run in accepted["mGBA"]["runs"]:
        history = game_run["founder"].lower()
        receipts, decoded, effects = [], [], []
        frozen = None
        for index, entry in enumerate(game_run["ordinary_saves"]):
            source = Path(entry["path"])
            require(file_hash(source) == entry["sha256"], "accepted source save changed")
            originals[str(source.relative_to(ROOT))] = entry["sha256"]
            copied = output / "copies" / (history + "-" + entry["label"] + ".sav")
            shutil.copyfile(source, copied)
            observation = adapter.observe(copied)
            require(observation.save_sha256 == entry["sha256"] and observation.save_counter == entry["save_counter"],
                    "copied save identity/counter mismatch")
            require((observation.facts.research, observation.facts.utility) == (entry["research"], entry["utility"]),
                    "observed state differs from accepted ordinary save")
            require(observation.facts.founder_xp == game_run["founder_xp"]
                    and observation.facts.founder_birth_date is None, "accepted founder facts differ")
            when = datetime.now(timezone.utc)
            if not receipts:
                receipt = observations.create_history(world, history, observation, observed_at=when)
                frozen = observations.projection(receipt["receipt_id"])
            else:
                receipt = observations.ingest(world, history, observation,
                    expected_parent=receipts[-1]["receipt_id"], observed_at=when)
            require(receipt["status"] == "admitted", "ordinary accepted sequence was quarantined")
            receipts.append(receipt)
            decoded.append(observation)
            if entry["label"] == "utility-offered-offline":
                for effect in ("utility_wall_saved", "utility_hedge_saved"):
                    releases.start_adventure(history + "-" + effect, content_id=proposal.content_id,
                        baseline_receipt_id=receipt["receipt_id"], expected_effect=effect,
                        consent_mode="synthetic_fixture", observations=observations)
            for effect in receipt["effects"]:
                value = releases.confirm_effect(history + "-" + effect, receipt_id=receipt["receipt_id"], observations=observations)
                require(releases.confirm_effect(history + "-" + effect, receipt_id=receipt["receipt_id"], observations=observations) == value,
                        "effect replay changed receipt")
                effects.append(value.model_dump(mode="json"))
        require(len(effects) == 2, "expected two observed bench state changes per route")
        require(observations.projection(receipts[0]["receipt_id"]) == frozen, "later facts rewrote pinned projection")
        clone = observations.ingest(world, history, decoded[-1], expected_parent=receipts[-1]["receipt_id"])
        require(clone == receipts[-1], "copy duplicated observation")
        copy_refusal = refusal(lambda: observations.create_history(world, history + "-copy", decoded[-1]))
        replay = observations.ingest(world, history, decoded[0], expected_parent=receipts[-1]["receipt_id"])
        require(replay == receipts[0] and observations.head(world, history) == receipts[-1], "old replay rewound history")
        fork = observations.fork_history(world, history + "-branch", receipts[1]["receipt_id"])
        require(fork["effects"] == [] and not observations.is_descendant(fork["receipt_id"], receipts[1]["receipt_id"]),
                "branch fabricated an effect or joined histories")
        delayed_store = ObservationStore(output / (history + "-late.sqlite3"))
        late_head = delayed_store.create_history(world, history, decoded[-1])
        delayed = delayed_store.ingest(world, history, decoded[0], expected_parent=late_head["receipt_id"])
        require(delayed["status"] == "quarantined" and not delayed["effects"]
                and delayed_store.head(world, history) == late_head, "late old save changed current facts")
        routes.append({"founder": game_run["founder"], "ordinary_saves": len(receipts),
            "receipts": receipts, "effects": effects, "frozen_projection": frozen,
            "copy_refusal": copy_refusal, "old_replay_receipt": replay["receipt_id"],
            "explicit_fork": fork, "late_quarantine": delayed})
    require(all(file_hash(ROOT / path) == expected for path, expected in originals.items()), "source save changed")
    require({name: file_hash(ROOT / name) for name in SOURCES} == sources, "sources changed during pilot; retain diagnostic and rerun")
    report = {"schema_version": 1, "status": "passed_retrospective_local_host_only",
        "recorded_at": datetime.now(timezone.utc).isoformat(), "source_sha256": sources,
        "original_sha256": originals, "native_pin": pin.model_dump(mode="json"),
        "native_pin_sha256": pin.sha256, "premature_availability_refusal": premature,
        "routes": routes, "ordinary_saves": sum(r["ordinary_saves"] for r in routes),
        "observed_bench_changes": sum(len(r["effects"]) for r in routes),
        "boundaries": {"retrospective": True, "new_player_actions": False, "new_native_acceptance": False,
            "rom_modified": False, "save_modified": False, "director_consumes_real_observations": False,
            "inference_requests": 0, "cron_enabled": False, "installation": False, "published": False,
            "authenticated_telemetry": False, "coral": "prepared_blocked"}}
    report["files"] = {p.relative_to(output).as_posix(): file_hash(p) for p in sorted(output.rglob("*")) if p.is_file()}
    write_once(output / "report.json", report)
    return {"status": report["status"], "ordinary_saves": report["ordinary_saves"],
            "observed_bench_changes": report["observed_bench_changes"], "report_sha256": file_hash(output / "report.json")}


def verify(output):
    report = json.loads((output / "report.json").read_bytes())
    require(isinstance(report, dict) and report.get("status") == "passed_retrospective_local_host_only", "pilot not passed")
    require(isinstance(report.get("source_sha256"), dict)
            and set(report["source_sha256"]) == set(SOURCES), "source inventory differs")
    require(isinstance(report.get("files"), dict), "evidence inventory missing")
    require(not any(p.is_symlink() for p in output.rglob("*")), "symlinked evidence refused")
    for path in output.rglob("*"):
        if path.is_file() and path.name.endswith("-wal"):
            require(path.stat().st_size == 0, "nonempty SQLite WAL refused; verifier does not checkpoint")
    actual = {p.relative_to(output).as_posix() for p in output.rglob("*")
              if p.is_file() and p.relative_to(output).as_posix() != "report.json"}
    require(actual == set(report["files"]), "evidence inventory differs")
    for relative, expected in report["files"].items():
        path = (output / relative).resolve()
        require(path.is_relative_to(output.resolve()) and file_hash(path) == expected, "evidence changed: " + relative)
    for name, expected in report["source_sha256"].items():
        require(file_hash(ROOT / name) == expected, "pilot source changed: " + name)
    adapter = V13SaveAdapter()
    originals = {"artifacts/helix-utility/acceptance-v13.json": ACCEPTANCE_SHA256}
    for game_run in adapter.acceptance["mGBA"]["runs"]:
        for entry in game_run["ordinary_saves"]:
            originals[str(Path(entry["path"]).relative_to(ROOT))] = entry["sha256"]
    require(report.get("original_sha256") == originals, "accepted source inventory differs")
    for name, expected in originals.items():
        require(file_hash(ROOT / name) == expected, "accepted source changed: " + name)
    require(NativeDependencyPin.model_validate_json(json.dumps(report["native_pin"])).sha256 == report["native_pin_sha256"], "pin differs")
    require(adapter.binding.model_dump() == {k: report["native_pin"][k] for k in type(adapter.binding).model_fields}, "retained ROM binding differs")
    return {"status": "verified_read_only", "files": len(actual), "report_sha256": file_hash(output / "report.json")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.output.resolve()) if args.verify else run(args.output.resolve()), indent=2))


if __name__ == "__main__":
    main()
