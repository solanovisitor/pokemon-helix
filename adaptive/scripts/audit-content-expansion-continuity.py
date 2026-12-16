#!/usr/bin/env python3
"""Bind predecessor definitions and ordinary-save continuity to both founders.

Read-only inputs. A pending review can establish decoded save facts, but final
Save/Continue certification also requires the separately reviewed save audit.
No emulator, save rewriting or automatic visual approval occurs here.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from game_agents.expansion_pipeline import (
    Capabilities, ExpansionManifest, InstalledCatalog, read_json, require, validate_manifest,
)


@lru_cache(None)
def packager():
    spec = importlib.util.spec_from_file_location("continuity_package", ROOT / "scripts/package-content-expansion-evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_snapshots(founder, migration, reopened, pairs):
    """Only the first won trial plus pending second trial establishes this route."""
    require(founder in ("nautil", "ferro"), "Unknown founder")
    require(migration["effect"] == "migration", "Migration requires an unchanged-content save pair")
    require(reopened["effect"] in ("migration", "walking"), "Reopening cannot grant another result")
    initial = migration["before"]
    require(initial["genesis"]["recipe"] == (1 if founder == "nautil" else 2), "Founder label differs from decoded recipe")
    require(initial["reservation"] == {"trial": 0xA3, "field": 0}
            and migration["after"]["reservation"] == initial["reservation"],
            "Predecessor must retain one completed trial and one pending trial")
    prior = initial["practice"]
    require(prior["version"] == 1 and prior["style"] == 2 and prior["outcome"] == 1,
            "Predecessor lacks the completed TALO result")
    final = reopened["after"]
    require(reopened["before"]["reservation"] == final["reservation"]
            and final["reservation"]["trial"] == 0xA3 and final["reservation"]["field"] in (0xB5, 0xB6),
            "Reopened quest must retain TALO, pending BRISA and a used field aid")
    require(initial["mons"][initial["founder"]]["identity"] == final["mons"][final["founder"]]["identity"],
            "Founder identity/genome differs across the complete route")
    for pair in pairs:
        for side in ("before", "after"):
            snapshot = pair[side]
            require(snapshot["reservation"]["trial"] == 0xA3 and snapshot["practice"] == prior,
                    "Field route changed the previous trial state/result")
    return {"founder": founder, "recipe": initial["genesis"]["recipe"],
            "individual_id": initial["mons"][initial["founder"]]["identity"]["individual_id"],
            "trial": 0xA3, "completed_kit": 4, "pending_kit": 5,
            "field": final["reservation"]["field"], "practice_raw": prior["raw"]}


def validate_reopen_report(reports, migration, reopened, result):
    def recorded(save, suffix):
        return any(item.get("label", "").endswith(suffix)
                   and Path(item["path"]).resolve() == Path(save["path"]).resolve()
                   and item["sha256"] == save["sha256"]
                   for report in reports for item in report.get("ordinary_saves", []))
    require(recorded(migration["after"]["file"], "migration-loaded"), "Migration save is absent from native reports")
    require(recorded(reopened["after"]["file"], "previous-quest-reopened"), "Reopened save is absent from native reports")
    matches = []
    for report in reports:
        if "reopen-previous" not in report.get("completed_stages", []):
            continue
        for entry in report.get("previous_quest_reopened", []):
            require(entry.get("before") == entry.get("after") == [0xA3, result["field"]]
                    and entry.get("practice_before") == entry.get("practice_after") == result["practice_raw"]
                    and entry.get("completed_kit") == 4 and entry.get("pending_kit") == 5,
                    "Native previous-quest assertion differs from decoded saves")
            matches.append(entry)
    require(len(matches) == 1, "Exactly one explicit native previous-quest reopening is required")
    return matches[0]


def reviewed_save_audit(path, report_pins, saves, pair_pins):
    package = packager()
    actual = read_json(path)
    require(actual.get("status") == "passed-combined-save-audit" and actual.get("passed") is True,
            "Final continuity requires a completed independent/operator save review")
    review_path = package.checked_pin(actual["operator_review"])
    review = read_json(review_path)
    require(review.get("status") == "passed-operator-save-review" and review.get("passed") is True
            and isinstance(review.get("inspection_method"), str) and review["inspection_method"].strip(),
            "Ordinary Save/Continue has no explicit operator review")
    expected = dict(review, status="passed-combined-save-audit", operator_review=package.pin(review_path))
    expected.pop("instruction", None)
    require(actual == expected and actual.get("reports") == report_pins and actual.get("ordinary_saves") == saves
            and actual.get("pair_audits") == pair_pins, "Reviewed save audit covers different evidence")
    require(all(actual.get("checks", {}).get(key) is True for key in package.SAVE_CHECKS)
            and actual.get("checks", {}).get("selected_effect_only") is True,
            "Operator save review is incomplete")
    reports = [read_json(package.checked_pin(item), 32*1024*1024) for item in report_pins]
    require(reports and actual.get("rom_sha256") == reports[0]["rom_sha256"]
            and actual.get("elf_sha256") == reports[0]["elf_sha256"], "Operator review differs from native build")
    require(not any(report.get("diagnostics") for report in reports) or actual.get("diagnostics_resolved") is True,
            "Unresolved diagnostics cannot certify continuity")
    resolutions = {item.get("kind") for report in reports for item in report.get("device_effects", [])}
    require(len(resolutions) == 1 and resolutions <= {"hp", "pp"}
            and actual.get("field_resolution") == next(iter(resolutions)), "Operator review differs from the used field aid")
    return {"audit": package.pin(path), "operator_review": package.pin(review_path)}


def audit(plan, *, pending=False):
    package = packager()
    require(plan.get("schema_version") == 1, "Unsupported continuity plan")
    require(isinstance(plan.get("founders"), list) and len(plan["founders"]) == 2
            and {entry.get("founder") for entry in plan["founders"]} == {"nautil", "ferro"},
            "Both distinct historical founders are required")
    old = ExpansionManifest.read(plan["predecessor_manifest"])
    new = ExpansionManifest.read(plan["manifest"])
    require(new.predecessor is not None and new.predecessor.expansion_id == old.expansion_id
            and new.predecessor.manifest_sha256 == old.sha256, "Exact predecessor manifest differs")
    capabilities = Capabilities.model_validate(read_json(plan["capabilities"]))
    catalog = {old.expansion_id: old, new.expansion_id: new}
    old_installed = InstalledCatalog.read_build(plan["predecessor_build"], old, validate_manifest(old, capabilities, catalog))
    new_installed = InstalledCatalog.read_build(plan["build"], new, validate_manifest(new, capabilities, catalog))
    for item in old_installed.definitions:
        require(new_installed.definition(item.expansion_id) == item.manifest_sha256,
                "Compiled predecessor definition changed")
    require(new_installed.rom_sha256 != old_installed.rom_sha256, "Continuity must cross distinct expansion ROMs")
    retained = {key: package.pin(plan[key]) for key in
                ("predecessor_manifest", "manifest", "capabilities", "predecessor_build", "build")}
    results = []
    for entry in plan["founders"]:
        names = entry.get("reports", [])
        require(len(names) == 2, "Both language reports are required for each founder")
        paths, reports = package.reports_for({"report": names[0], "support_reports": names[1:]})
        require({report.get("language") for report in reports} == {0, 1}
                and reports[0]["rom_sha256"] == new_installed.rom_sha256
                and reports[0]["elf_sha256"] == new_installed.elf_sha256, "Reports differ from the new native build")
        report_pins = [package.pin(path) for path in paths]
        saves = package.actual_saves(reports)
        pair_paths = entry["pair_audits"]
        pair_pins = package.pair_chain(pair_paths, reports, saves)
        pairs = [read_json(path, 2*1024*1024) for path in pair_paths]
        by_path = {str(Path(path).resolve()): pair for path, pair in zip(pair_paths, pairs, strict=True)}
        require(str(Path(entry["migration_pair"]).resolve()) in by_path
                and str(Path(entry["reopen_pair"]).resolve()) in by_path, "Selected continuity pairs are outside the audited chain")
        migration, reopened = (by_path[str(Path(entry[key]).resolve())] for key in ("migration_pair", "reopen_pair"))
        require(migration["before_rom_sha256"] == old_installed.rom_sha256
                and migration["rom_sha256"] == new_installed.rom_sha256,
                "Migration pair differs from predecessor/new ROM")
        require(Path(migration["builds"]["before"]["path"]).resolve()
                == Path(old_installed.build_path).parent / "build/build.json", "Migration used another predecessor native build")
        seed = reports[0]["seed"]
        require(Path(seed["path"]).resolve() == Path(migration["before"]["file"]["path"]).resolve()
                and seed["sha256"] == migration["before"]["file"]["sha256"], "Native route did not start from the audited predecessor save")
        previous_path = Path(entry["predecessor_report"])
        previous = read_json(previous_path, 32*1024*1024)
        require(previous.get("suite") == "helix-content-expansion-v1"
                and previous.get("status") == "passed-state-assertions-for-listed-stages"
                and previous.get("rom_sha256") == old_installed.rom_sha256
                and previous.get("elf_sha256") == old_installed.elf_sha256,
                "Predecessor native report differs from old ROM")
        require(any(item.get("label", "").endswith("trial-4") and item["sha256"] == seed["sha256"]
                    and Path(item["path"]).resolve() == Path(seed["path"]).resolve()
                    and item.get("expansion_receipt") == [0xA3, 0]
                    for item in previous.get("ordinary_saves", [])), "Predecessor save is not the original pending BRISA checkpoint")
        require(pairs[0] == migration, "Audited chain must begin at the migration pair")
        for before_pair, after_pair in zip(pairs, pairs[1:]):
            require(before_pair["after"]["file"] == after_pair["before"]["file"],
                    "Continuity requires one chronological ordinary-save chain")
        # Completing BRISA after reopening is legitimate later progress; its own
        # strict pair remains in the full save audit, outside this preserved prefix.
        prefix = pairs[:pairs.index(reopened)+1]
        result = validate_snapshots(entry["founder"], migration, reopened, prefix)
        result["native_reopening"] = validate_reopen_report(reports, migration, reopened, result)
        result.update(reports=report_pins, predecessor_report=package.pin(previous_path), pair_audits=pair_pins,
                      migration_pair=package.pin(entry["migration_pair"]), reopen_pair=package.pin(entry["reopen_pair"]))
        if not pending:
            result["save_review"] = reviewed_save_audit(entry["save_audit"], report_pins, saves, pair_pins)
        results.append(result)
    require(len({result["individual_id"] for result in results}) == 2, "Two labels refer to the same individual")
    # Reports may be written by another task: reject if an input changed while read.
    for item in [*retained.values(), *(item for result in results for item in
                  [*result["reports"], result["predecessor_report"], *result["pair_audits"]])]:
        package.checked_pin(item)
    return {"schema_version": 1, "status": "pending-operator-save-review" if pending else "passed-predecessor-continuity",
            "passed": not pending, "predecessor": new.predecessor.model_dump(), "manifest_sha256": new.sha256,
            "rom_sha256": new_installed.rom_sha256, "elf_sha256": new_installed.elf_sha256,
            "definition_preserved": True, "state_preserved": True, "result_preserved": True,
            "ordinary_save_continue": not pending, "inputs": retained,
            "installed_predecessor": old_installed.model_dump(mode="json"), "installed_successor": new_installed.model_dump(mode="json"),
            "founders": results, "auditor": package.pin(__file__),
            "scope": "Exact compiled definitions and decoded local ordinary saves, plus explicit operator review in final mode; local provenance is not cryptographic authentication."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pending-review", action="store_true")
    args = parser.parse_args()
    result = audit(read_json(args.input), pending=args.pending_review)
    result["plan"] = packager().pin(args.input)
    print(json.dumps(packager().emit(args.output, result), sort_keys=True))


if __name__ == "__main__":
    main()
