#!/usr/bin/env python3
"""Package reviewed training evidence; never infer visual or operator approval."""
from __future__ import annotations

import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from game_agents import expansion_pipeline_v2 as pipeline
from game_agents.expansion_pipeline import TypeAdapter, Id, canonical, read_json, require


def helper(filename):
    spec = importlib.util.spec_from_file_location("training_package_" + filename.replace("-", "_"), ROOT / "scripts" / (filename + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


base = helper("package-content-expansion-evidence")
save_auditor = helper("audit-helix-training-saves")


def require_plan(plan):
    allowed = {"schema_version", "manifest", "capabilities", "catalog", "candidate", "runs",
               "engine_evidence", "policy_comparison", "predecessor_continuity"}
    require(set(plan) == allowed and type(plan["schema_version"]) is int and plan["schema_version"] == 1,
            "Unknown training packaging plan")
    base.validate_plan(plan)
    require(len(plan["runs"]) == 4, "Exactly four founder/language cells required")
    for run in plan["runs"]:
        require(set(run) == {"run_id", "report", "support_reports", "visual_review", "save_audit"},
                "Unknown native run selection")


def identity(report):
    language = report.get("language")
    require(type(language) is int and language in (0, 1), "Unknown native report language")
    checkpoints = report.get("checkpoints")
    require(isinstance(checkpoints, list) and checkpoints, "No native checkpoints")
    states = [checkpoint["state"] for checkpoint in checkpoints]
    require(any(state.get("settings", {}).get("language") == language for state in states),
            "No actual checkpoint in declared language")
    founders = {state.get("helix", {}).get("recipe") for state in states}
    require(len(founders) == 1 and founders <= {1, 2}, "Unknown or changed founder")
    return ("nautil" if next(iter(founders)) == 1 else "ferro", "en" if language == 0 else "pt")


def stage_coverage(reports):
    stages = Counter(stage for report in reports for stage in report.get("completed_stages", []))
    required = {"boot", "cancel", "lesson", "repeat", "reopen", "use-cancel", "use", "replay"}
    require(required <= stages.keys(), "Missing actual training/continuity stages: " + ",".join(sorted(required-stages.keys())))
    require(all(report.get("host_absent") is True for report in reports), "Native training must be observed without host advice")
    cancellations = {value for report in reports for value in report.get("cancellations", [])}
    require({"menu", "kit", "start"} <= cancellations, "All three native cancellation points required")
    attempts = [attempt for report in reports for attempt in report.get("training_attempts", [])]
    require(len(attempts) >= 2 and all(a.get("restored") is True and a.get("receipts_unchanged") is True
            and a.get("turns") for a in attempts), "Need played lesson and repeated restored attempt")
    chosen = set()
    for attempt in attempts:
        for turn in attempt["turns"]:
            before, slot = turn.get("before", {}), turn.get("slot")
            require(type(slot) is int and 0 <= slot < 4 and before.get("legal_mask", 0) & (1 << slot),
                    "Training record chose an illegal move")
            require(before.get("knowledge_policy_id") == 3 and len(before.get("battlers", [])) == 2,
                    "Training turn used another public contract")
            player, opponent = before["battlers"]
            require(player.get("moves") == [33, 55, 106, 182] and opponent.get("resolved") == 6
                    and opponent.get("moves") == [55, 98, 189, 182], "Training did not use the admitted temporary kits")
            chosen.add(player["moves"][slot])
    require({106, 182} <= chosen and chosen & {33, 55}, "Native route must choose attack, Harden and Protect")
    reopens = [entry for report in reports for entry in report.get("previous_quest_reopened", [])]
    require(reopens and all(r.get("before") == r.get("after") and r.get("practice_before") == r.get("practice_after")
                           and r.get("before") is not None for r in reopens), "Old trial must reopen without changed receipts")
    effects = [entry for report in reports for entry in report.get("device_effects", [])]
    kinds = {entry.get("kind") for entry in effects}
    require(len(kinds) == 1 and kinds <= {"hp", "pp"}, "One retained equipment branch per history")
    resolution = next(iter(kinds))
    cancelled = [entry for entry in effects if entry.get("cancelled") is True]
    applied = [entry for entry in effects if entry.get("cancelled") is False]
    require(cancelled and len(applied) >= 2, "Equipment requires cancellation, useful recovery and replay")
    require(all(e["before"] == e["after"] and e["receipt_before"] == e["receipt_after"] for e in cancelled),
            "Cancelled equipment use changed state")
    require(any(e["after"]["hp"] > e["before"]["hp"] if resolution == "hp" else
                any(a > b for a, b in zip(e["after"]["pp"], e["before"]["pp"])) for e in applied),
            "Selected recovery never produced a useful effect")
    require(all(e["after"]["pp"] == e["before"]["pp"] if resolution == "hp" else
                e["after"]["hp"] == e["before"]["hp"] for e in applied), "Unselected resource changed")
    require(any(e["receipt_before"] == e["receipt_after"] for e in applied), "Equipment replay was not observed")
    return sorted(pipeline.RUN_COVERAGE), resolution


def make_plan(args):
    paths = [path.resolve() for path in args.report]
    require(len(paths) == 4 and len(set(paths)) == 4, "Supply four distinct completed primary reports")
    reports = [read_json(path, 32*1024*1024) for path in paths]
    runs = []
    for path, report in zip(paths, reports, strict=True):
        founder, language = identity(report)
        run_id = "training-" + founder + "-" + language
        support = [str(other) for other in paths if other != path and other.parent == path.parent]
        runs.append({"run_id": run_id, "report": str(path), "support_reports": support,
            "visual_review": str((args.review_directory / (founder + "-" + language + ".json")).resolve()),
            "save_audit": str((args.save_audit_directory / (founder + "-" + language + ".json")).resolve())})
    plan = {"schema_version": 1, "runs": runs,
        **{key: str(getattr(args, key).resolve()) for key in ("manifest", "capabilities", "catalog", "candidate",
            "engine_evidence", "policy_comparison", "predecessor_continuity")}}
    require_plan(plan)
    return base.emit(args.output, plan)


def package(plan, output):
    require_plan(plan)
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / "artifacts") and output != ROOT / "artifacts", "Retained artifact output required")
    manifest = pipeline.ExpansionManifest.read(plan["manifest"])
    caps = pipeline.Capabilities.read(plan["capabilities"])
    validation = pipeline.validate_manifest(manifest, caps, pipeline.load_catalog(plan["catalog"]))
    build = pipeline.verify_build(Path(plan["candidate"]) / "build.json", manifest, validation)
    binding = {"rom_sha256": build["rom"]["sha256"], "elf_sha256": build["elf"]["sha256"]}
    runs = []
    for selection in plan["runs"]:
        paths, reports = save_auditor.training_reports(selection)
        primary = reports[0]
        require(all(primary[key] == value for key, value in binding.items()), "Native report belongs to another candidate")
        founder, language = identity(primary)
        captures = base.screenshots(primary)
        ordinary_saves = base.actual_saves(reports)
        coverage, resolution = stage_coverage(reports)
        run_id = selection["run_id"]
        visual_pin = base.pin(selection["visual_review"])
        visual = read_json(selection["visual_review"], 4*1024*1024)
        require(visual.get("report") == base.pin(paths[0]) and visual.get("screenshots") == captures,
                "Visual review does not bind every exact primary capture")
        pipeline._visual(visual, type("Binding", (), binding)(), ROOT)
        audit_pin = base.pin(selection["save_audit"])
        audit = read_json(selection["save_audit"], 4*1024*1024)
        report_pins = [base.pin(path) for path in paths]
        require(audit.get("passed") is True and audit.get("status") == "passed-combined-save-audit"
                and audit.get("run_id") == run_id and audit.get("reports") == report_pins
                and audit.get("ordinary_saves") == ordinary_saves and audit.get("field_resolution") == resolution,
                "Independent save audit does not bind these exact run reports/saves")
        if any(report.get("diagnostics") for report in reports):
            review = pipeline._document(audit.get("operator_review"), ROOT)
            require(review.get("diagnostics_resolved") is True, "Native diagnostics require explicit resolved review")
        bound = {**binding, "run_id": run_id}
        state = {**bound, "passed": True, "ordinary_save_continue": True,
            "ordinary_saves": ordinary_saves, "source_report": base.pin(paths[0]), "reports": report_pins,
            "independent_save_audit": audit_pin, "field_resolution": resolution, "coverage": coverage,
            "coverage_scope": "Shared immutable founder history; primary language screenshots reviewed separately.",
            "save_scope": "Original complete .sav bytes, including parsed RTC trailers; no FLASH-only projection."}
        visual_wrapper = {**bound, "status": visual["status"], "missing_captures": [],
            "screenshots": captures, "inspection_method": visual["inspection_method"], "explicit_inspection": visual_pin}
        runs.append({"run_id": run_id, "founder": founder, "language": language,
            "state_assertions": base.emit(output / (run_id + "-state.json"), state),
            "visual_review": base.emit(output / (run_id + "-visual.json"), visual_wrapper),
            "save_audit": audit_pin, "screenshots": captures, "ordinary_saves": ordinary_saves,
            "coverage": coverage, "resolution": resolution})
    raw = {"schema_version": 2, "mode": "mgba_exact_rom", "status": "verified",
        "manifest_sha256": manifest.sha256, **binding, "runs": runs,
        **{key: base.pin(plan[key]) for key in ("predecessor_continuity", "engine_evidence", "policy_comparison")}}
    evidence = pipeline.NativeEvidence.model_validate_json(canonical(raw))
    candidate_input = output / "evidence-validation-input.json"
    base.emit(candidate_input, evidence.model_dump(mode="json"))
    # Keep a refused input as diagnostic evidence; never silently repair a
    # failed attempt, approve its screenshots or publish a candidate envelope.
    try:
        pipeline.verify_evidence(candidate_input, manifest, build)
    except (ValueError, OSError) as error:
        base.emit(output / "verification-refused.json", {"status": "refused", "accepted": False,
            "evidence_input": base.pin(candidate_input), "error": str(error)})
        raise
    final_path = output / "evidence.json"
    base.emit(final_path, evidence.model_dump(mode="json"))
    verification = pipeline.verify_evidence(final_path, manifest, build)
    base.emit(output / "packaging-verification.json", verification)
    return {"evidence": base.pin(final_path), "verification": verification}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("review-template")
    review.add_argument("--report", type=Path, required=True)
    review.add_argument("--output", type=Path, required=True)
    plan = commands.add_parser("plan")
    for name in ("manifest", "capabilities", "catalog", "candidate", "review-directory", "save-audit-directory",
                 "engine-evidence", "policy-comparison", "predecessor-continuity", "output"):
        plan.add_argument("--" + name, type=Path, required=True)
    plan.add_argument("--report", type=Path, action="append", required=True)
    command = commands.add_parser("package")
    command.add_argument("--plan", type=Path, required=True)
    command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "review-template":
        result = base.review_template(args.report, args.output)
    elif args.command == "plan":
        result = make_plan(args)
    else:
        result = package(read_json(args.plan), args.output)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
