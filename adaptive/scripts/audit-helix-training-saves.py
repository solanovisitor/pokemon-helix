#!/usr/bin/env python3
"""Audit receipt-free training saves against the exact expansion08 predecessor.

Templates establish decoded facts and leave operator checks false. Finalization
requires an explicitly reviewed ordinary Continue/visual record. No save writes,
emulator actions, projection, automatic visual approval or legacy gate changes.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import importlib.util
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents import expansion_pipeline_v2 as pipeline
from game_agents.expansion_pipeline import read_json, require

CHECKS = (
    "ordinary_save_continue", "identity_preserved", "quests_preserved", "coral_blocked",
    "inventory_money_preserved", "source_seeds_unchanged", "full_party_restored",
    "old_trial_preserved", "equipment_preserved",
)


@lru_cache(None)
def save_tools():
    spec = importlib.util.spec_from_file_location("training_save_tools", ROOT / "scripts/package-content-expansion-evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require_seed(predecessor, seed, snapshot, founder):
    """A source save must belong to the final predecessor's played report."""
    require(founder in ("nautil", "ferro"), "Unknown founder")
    require(predecessor.get("suite") == "helix-content-expansion-v1"
            and predecessor.get("status") == "passed-state-assertions-for-listed-stages"
            and predecessor.get("rom_sha256") == pipeline.PREDECESSOR_ROM
            and predecessor.get("elf_sha256") == pipeline.PREDECESSOR_ELF,
            "Seed report is not the exact final expansion08 route")
    matching = [item for item in predecessor.get("ordinary_saves", [])
                if Path(item["path"]).resolve() == Path(seed["path"]).resolve()
                and item.get("sha256") == seed["sha256"]]
    require(len(matching) == 1, "Seed is absent or duplicated in final08 report")
    state = snapshot["reservation"]
    require(state["trial"] in (0xA3, 0xA7) and state["field"] in (0xB5, 0xB6),
            "Continuation seed needs installed and used equipment plus retained trial")
    require(matching[0].get("expansion_receipt") == [state["trial"], state["field"]],
            "Final08 receipt disagrees with independently decoded seed")
    require(snapshot["genesis"]["recipe"] == (1 if founder == "nautil" else 2),
            "Founder label disagrees with decoded seed")
    return "hp" if state["field"] == 0xB5 else "pp"


def require_migration(pair, seed, binding):
    require(pair.get("effect") == "migration" and pair.get("before_rom_sha256") == pipeline.PREDECESSOR_ROM
            and pair.get("rom_sha256") == binding["rom_sha256"]
            and pair.get("elf_sha256") == binding["elf_sha256"], "Migration uses another ROM or effect")
    require(pair["before"]["file"]["sha256"] == seed["sha256"]
            and Path(pair["before"]["file"]["path"]).resolve() == Path(seed["path"]).resolve(),
            "Migration does not begin at the original final08 seed")
    require(pair["before"]["reservation"] == pair["after"]["reservation"]
            and pair["before"]["practice"] == pair["after"]["practice"],
            "Migration changed the old trial or installed equipment")


def require_training_restoration(pair):
    require(pair.get("effect") in ("migration", "walking", "language", "language+walking"),
            "Training cannot grant a trial, field effect or encounter")
    before, after = pair["before"], pair["after"]
    require(before["reservation"] == after["reservation"] and before["practice"] == after["practice"],
            "Receipt-free training changed prior progress")
    require(before["inventory"] == after["inventory"], "Training changed bag or money")
    require(before["mons"].keys() == after["mons"].keys(), "Training changed party or PC ownership")
    for key, old in before["mons"].items():
        new = after["mons"][key]
        require(old["identity"] == new["identity"] and old["moves"] == new["moves"]
                and old["pp"] == new["pp"] and old["hp"] == new["hp"],
                "Training did not restore owned identity, move kit, HP or PP")
    # The full legacy pair auditor separately checks every protected byte,
    # including stats, dates, genotype, friendship and any authorized walking.


def require_review(review, expected):
    require(review.get("status") == "passed-operator-save-review" and review.get("passed") is True,
            "Explicit operator Save/Continue review required")
    require(isinstance(review.get("inspection_method"), str) and review["inspection_method"].strip(),
            "Operator review must state what was inspected")
    for key in ("run_id", "rom_sha256", "elf_sha256", "seed", "source_report", "predecessor_report",
                "reports", "ordinary_saves", "pair_audits", "training_pair_audits", "migration_pair"):
        require(review.get(key) == expected[key], "Operator review binds different " + key)
    require(all(review.get("checks", {}).get(key) is True for key in CHECKS), "Incomplete operator save checks")


def training_reports(selection):
    paths = [Path(selection["report"]), *map(Path, selection.get("support_reports", []))]
    require(1 <= len(paths) <= 2 and len({p.resolve() for p in paths}) == len(paths),
            "One primary and at most one bilingual support report required")
    reports = [read_json(path, 32 * 1024 * 1024) for path in paths]
    first = reports[0]
    for path, report in zip(paths, reports, strict=True):
        require(path.resolve().parent == paths[0].resolve().parent,
                "Support report is from another isolated session")
        require(report.get("suite") == "helix-tactical-training-v1"
                and report.get("status") == "passed-state-assertions-for-listed-stages",
                "Native report is partial or not a training run")
        require(all(report.get(key) == first.get(key) for key in ("rom_sha256", "elf_sha256", "seed")),
                "Support report belongs to another ROM or source history")
    attempts = [attempt for report in reports for attempt in report.get("training_attempts", [])]
    require(attempts and all(a.get("restored") is True and a.get("receipts_unchanged") is True
                            and isinstance(a.get("turns"), list) and a["turns"] for a in attempts),
            "Native history lacks played/restored receipt-free training")
    return paths, reports


def audit_run(entry, binding, *, final):
    package = save_tools()
    primary = Path(entry["report"])
    paths, reports = training_reports({"report": primary,
                                      "support_reports": entry.get("support_reports", [])})
    report = reports[0]
    require(report["rom_sha256"] == binding["rom_sha256"] and report["elf_sha256"] == binding["elf_sha256"],
            "Training report differs from candidate ROM/ELF")
    require(report.get("language") == (0 if entry["language"] == "en" else 1)
            and entry["language"] in ("en", "pt"), "Primary report has the wrong language")
    seed = package.pin(report["seed"]["path"])
    require(seed["sha256"] == report["seed"]["sha256"], "Original source seed changed")
    saves = package.actual_saves(reports)
    pair_paths = entry["pair_audits"]
    pair_pins = package.pair_chain(pair_paths, reports, saves)
    pairs = {str(Path(path).resolve()): read_json(path, 2 * 1024 * 1024) for path in pair_paths}
    migration_path = str(Path(entry["migration_pair"]).resolve())
    require(migration_path in pairs, "Migration is outside the audited chain")
    migration = pairs[migration_path]
    require_migration(migration, seed, binding)
    native = package.independent_save_auditor().load_build(migration["builds"]["before"]["path"])
    require(native.build["elf_sha256"] == pipeline.PREDECESSOR_ELF, "Migration uses another predecessor ELF")
    predecessor_path = Path(entry["predecessor_report"])
    resolution = require_seed(read_json(predecessor_path, 32 * 1024 * 1024),
                              report["seed"], migration["before"], entry["founder"])
    training_paths = entry["training_pair_audits"]
    require(isinstance(training_paths, list) and training_paths and len(training_paths) <= 32,
            "Explicit bounded training restoration edges required")
    require(len({str(Path(path).resolve()) for path in training_paths}) == len(training_paths),
            "Duplicate training restoration edge")
    for path in training_paths:
        key = str(Path(path).resolve())
        require(key in pairs, "Training restoration is outside audited chain")
        require_training_restoration(pairs[key])
    result = {"schema_version": 2, "status": "pending-operator-save-review", "passed": False,
        **binding, "run_id": entry["run_id"], "founder": entry["founder"], "language": entry["language"],
        "field_resolution": resolution, "seed": seed, "source_report": package.pin(primary),
        "predecessor_report": package.pin(predecessor_path), "reports": [package.pin(p) for p in paths],
        "ordinary_saves": saves, "pair_audits": pair_pins,
        "training_pair_audits": [package.pin(p) for p in training_paths],
        "migration_pair": package.pin(entry["migration_pair"]),
        "initial_trial": migration["before"]["reservation"]["trial"],
        "individual_id": migration["before"]["mons"][migration["before"]["founder"]]["identity"]["individual_id"],
        "checks": {key: False for key in CHECKS}, "inspection_method": None,
        "auditor": package.pin(__file__)}
    if final:
        review_path = Path(entry["operator_review"])
        review = read_json(review_path, 4 * 1024 * 1024)
        require_review(review, result)
        result.update(status="passed-combined-save-audit", passed=True, checks=review["checks"],
                      inspection_method=review["inspection_method"], operator_review=package.pin(review_path))
    return result


def audit(plan, output, *, final=False):
    package = save_tools()
    require(plan.get("schema_version") == 1, "Unknown training save plan")
    runs = plan.get("runs")
    require(isinstance(runs, list) and len(runs) == 4
            and {(r["founder"], r["language"]) for r in runs} ==
                {(f, l) for f in ("nautil", "ferro") for l in ("en", "pt")}
            and len({r["run_id"] for r in runs}) == 4, "Four distinct founder/language cells required")
    manifest = pipeline.ExpansionManifest.read(plan["manifest"])
    capabilities = pipeline.Capabilities.read(plan["capabilities"])
    catalog = pipeline.load_catalog(plan["catalog"])
    validation = pipeline.validate_manifest(manifest, capabilities, catalog)
    build = pipeline.verify_build(plan["build"], manifest, validation)
    binding = {"rom_sha256": build["rom"]["sha256"], "elf_sha256": build["elf"]["sha256"]}
    results = [audit_run(entry, binding, final=final) for entry in runs]
    require({r["field_resolution"] for r in results} == {"hp", "pp"}
            and {r["initial_trial"] for r in results} == {0xA3, 0xA7},
            "Migration must cover both equipment and pending/completed old trial states")
    for founder in ("nautil", "ferro"):
        a, b = [r for r in results if r["founder"] == founder]
        require(a["seed"] == b["seed"] and a["individual_id"] == b["individual_id"],
                "Languages must share one declared founder history")
    require(len({r["individual_id"] for r in results}) == 2, "Both founders must be distinct individuals")
    output = Path(output)
    pins = [package.emit(output / (r["founder"] + "-" + r["language"] + ".json"), r) for r in results]
    continuity = {"schema_version": 2, "status": "passed-predecessor-continuity" if final else "pending-operator-save-review",
        "passed": final, **binding, "manifest_sha256": manifest.sha256,
        "predecessor": manifest.predecessor.model_dump(), "predecessor_build": manifest.predecessor_build.model_dump(),
        "content_definitions": pipeline.LEGACY_DEFINITIONS,
        "definition_preserved": True, "state_preserved": True, "result_preserved": True,
        "ordinary_save_continue": final, "runs": pins,
        "inputs": {key: package.pin(plan[key]) for key in ("manifest", "capabilities", "build")},
        "auditor": package.pin(__file__),
        "scope": "Exact compiled definitions and independently decoded ordinary save chains; final mode additionally requires operator-reviewed Save/Continue. No emulator writes or automatic visual certification."}
    return package.emit(output / "continuity.json", continuity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("template", "finalize"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(audit(read_json(args.input), args.output, final=args.command == "finalize"))


if __name__ == "__main__":
    main()
