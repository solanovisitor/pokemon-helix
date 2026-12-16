#!/usr/bin/env python3
"""Run a finite expansion route in an already prepared, operator-owned session.

No emulator is launched. Each existing ExpansionRun.stage executes sequentially.
The append-only ledger records attempts; it is not an acceptance/visual review.
After interruption use --from-step explicitly. A failed mutating stage cannot be
repeated here: finish/reconcile it with the single-stage harness, then resume the
next step with --resume-note. Never infer whether a partial effect committed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from game_agents.expansion_budget import digest, require, write_immutable

SCHEMA = "helix-content-expansion-route-v1"
REPEATABLE = frozenset(("boot", "compare-cancel", "install-cancel", "use-cancel", "replay"))
SAVE_LABELS = {"pending": "trial-pending", "trial-talo": "trial-4", "trial-brisa": "trial-5",
               "field-pending": "field-choice-pending", "install": "field-installed",
               "injure": "natural-hp-pp-loss", "use": "field-used", "replay": "field-replay", "save": "migration-loaded"}
SAVE_LABELS["return-lab"] = "field-return-laboratory"


def now():
    return datetime.now(timezone.utc).isoformat()


def pin(path):
    path = Path(path).resolve()
    return {"path": str(path), "sha256": digest(path)}


def read(path):
    return json.loads(Path(path).read_text())


def route_steps(kind, primary):
    require(kind in ("battle", "field") and primary in ("en", "pt"), "unsupported route")
    other = "pt" if primary == "en" else "en"
    groups = ([(primary, ("boot", "pending", "trial-talo", "trial-brisa")),
               (other, ("boot", "trial-talo", "trial-brisa"))] if kind == "battle" else
              [(primary, ("boot", "save", "compare-cancel", "field-pending", "install-cancel")),
               (other, ("boot", "install-cancel", "install", "injure", "use-cancel", "use")),
               (primary, ("boot", "use-cancel", "replay", "return-lab"))])
    steps = [{"language": language, "stage": stage, "label": "migration-loaded" if stage == "save" else "manual"}
             for language, stages in groups for stage in stages]
    for index, step in enumerate(steps, 1):
        step["step"] = index
    return steps


def reports(directory):
    return {language: read(directory / f"content-expansion-{language}-report.json")
            if (directory / f"content-expansion-{language}-report.json").exists() else None
            for language in ("en", "pt")}


def expected_stages(steps, count):
    return {language: [step["stage"] for step in steps[:count] if step["language"] == language]
            for language in ("en", "pt")}


def validate_prefix(current, plan, count):
    """Exact per-language canonical order; extra unreviewed effects refuse."""
    for language, expected in expected_stages(plan["steps"], count).items():
        report = current[language]
        actual = report.get("completed_stages", []) if report else []
        require(actual == expected, f"{language} stages differ from complete canonical prefix for step {count+1}: {actual!r} != {expected!r}")
        if report:
            require(report.get("suite") == "helix-content-expansion-v1"
                    and report.get("rom_sha256") == plan["rom_sha256"]
                    and report.get("elf_sha256") == plan["elf_sha256"]
                    and report.get("seed") == plan["seed"] and report.get("language") == int(language == "pt"),
                    "report binding differs: " + language)
            if expected:
                require(report.get("status") == "passed-state-assertions-for-listed-stages", "completed stage lacks passed assertions")
            for save in report.get("ordinary_saves", []):
                require(pin(save["path"])["sha256"] == save["sha256"], "retained ordinary checkpoint changed")
            for checkpoint in report.get("checkpoints", []):
                require(pin(checkpoint["screenshot"])["sha256"] == checkpoint["screenshot_sha256"], "retained screenshot changed")
            saved_paths = [Path(entry["path"]).resolve() for entry in report.get("ordinary_saves", [])]
            require(len(set(saved_paths)) == len(saved_paths), "duplicate retained save filename")
            for step in plan["steps"][:count]:
                if step["language"] == language and step["stage"] in SAVE_LABELS:
                    expected_save = Path(plan["directory"]) / "save-checkpoints" / f"expansion-{language}-{SAVE_LABELS[step['stage']]}.sav"
                    require(expected_save.resolve() in saved_paths, "completed stage lacks its retained ordinary save: " + str(expected_save))


def snapshot_reports(directory, ledger, event_id):
    snapshots = {}
    for language, value in reports(directory).items():
        if value is not None:
            target = ledger / (event_id + "-report-" + language + ".json")
            write_immutable(target, value)
            snapshots[language] = pin(target)
    return snapshots


def verify_prior_reports(current, events):
    for event in events:
        for language, entry in event.get("reports", {}).items():
            require(pin(entry["path"]) == entry, "immutable prior report snapshot changed")
            old, new = read(entry["path"]), current[language]
            require(new is not None, "a previous report disappeared")
            for key in ("checkpoints", "ordinary_saves", "completed_stages", "trial_results", "natural_encounters", "diagnostics"):
                prior = old.get(key, [])
                require(new.get(key, [])[:len(prior)] == prior, "prior report history changed: " + language + "/" + key)


def create_plan(directory, kind, primary, solution, opening_slot):
    require(directory.is_relative_to(ROOT / "artifacts/e2e"), "use a prepared isolated artifacts/e2e session")
    build, session, seed = (read(directory / name) for name in ("build.json", "run.json", "seed.json"))
    observer = read(directory / "content-expansion-observer.json")
    require(build.get("exit_code") == 0 and session.get("rom_sha256") == build["rom_sha256"], "session/build binding differs")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        require(pin(build["artifacts"][name]["path"])["sha256"] == build[key], "exact native artifact changed")
    require(pin(seed["path"])["sha256"] == seed["sha256"], "source seed changed")
    require(observer.get("rom_sha256") == build["rom_sha256"] and observer.get("elf_sha256") == build["elf_sha256"]
            and pin(observer["observer"])["sha256"] == observer["observer_sha256"]
            and observer.get("field_enabled") == int(kind == "field"), "prepared observer/candidate kind differs")
    return {"schema": SCHEMA, "directory": str(directory), "kind": kind, "primary_language": primary,
            "solution": solution, "opening_slot": opening_slot, "steps": route_steps(kind, primary),
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"], "seed": seed,
            "inputs": {name: pin(directory / name) for name in ("build.json", "run.json", "seed.json", "content-expansion-observer.json")}}


def load_events(ledger):
    events = []
    for path in sorted(ledger.glob("event-*.json")):
        event = read(path)
        require(event.get("schema") == SCHEMA and event.get("sequence") == len(events)+1, "ledger event order is unknown")
        require(event.get("status") in ("started", "completed", "failed", "adopted_prefix"), "unknown ledger status")
        if event["status"] in ("completed", "failed"):
            require(events and events[-1]["status"] == "started"
                    and all(event.get(key) == events[-1].get(key) for key in ("step", "attempt", "stage", "language")),
                    "ledger terminal event lacks its exact started attempt")
        expected = pin(ledger / f"event-{len(events):06d}.json") if events else None
        require(event.get("previous_event") == expected, "immutable event chain changed")
        events.append(event)
    return events


def emit_event(ledger, plan, **data):
    events = load_events(ledger)
    index = len(events)+1
    value = {"schema": SCHEMA, "sequence": index, "timestamp": now(), "plan": pin(ledger / "plan.json"),
             "previous_event": pin(ledger / f"event-{index-1:06d}.json") if index > 1 else None,
             "rom_sha256": plan["rom_sha256"], "elf_sha256": plan["elf_sha256"], **data}
    path = ledger / f"event-{index:06d}.json"
    write_immutable(path, value)
    return value


def completed_count(events):
    count = 0
    for event in events:
        if event["status"] == "adopted_prefix":
            require(event["through_step"] >= count, "adopted prefix regressed")
            count = event["through_step"]
        elif event["status"] == "completed":
            require(event["step"] == count+1, "completed route step skipped/repeated")
            count += 1
    return count


def preflight(directory, ledger, plan, from_step, resume_note):
    events = load_events(ledger)
    require(all(event["plan"] == pin(ledger / "plan.json") for event in events), "ledger plan changed")
    current = reports(directory)
    verify_prior_reports(current, events)
    completed = completed_count(events)
    if from_step is None:
        require(not events, "existing route needs explicit --from-step; inspect ledger before resuming")
        start = 1
    else:
        start = from_step
        require(1 <= start <= len(plan["steps"])+1, "from-step outside canonical route")
    validate_prefix(current, plan, start-1)
    require(start-1 >= completed, "cannot rerun a completed step")
    if start-1 > completed:
        require(bool(resume_note and resume_note.strip()), "adopting manually completed stages requires --resume-note")
        event_id = "adopt-" + uuid.uuid4().hex
        emit_event(ledger, plan, status="adopted_prefix", through_step=start-1, resume_note=resume_note,
                   reports=snapshot_reports(directory, ledger, event_id))
    pending = [e for e in events if e.get("step") == start and e["status"] == "started"]
    if pending:
        require(plan["steps"][start-1]["stage"] in REPEATABLE,
                "failed/interrupted mutating stage cannot repeat automatically; reconcile with single-stage harness, then resume next step")
        require(bool(resume_note and resume_note.strip()), "retrying a nonmutating stage requires --resume-note")
    return start


def expansion_class():
    spec = importlib.util.spec_from_file_location("content_route_stages", ROOT / "scripts/run-content-expansion-e2e.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ExpansionRun


def execute(directory, ledger, plan, start, *, runner_factory=None, through_step=None):
    factory = runner_factory or expansion_class()
    end = through_step if through_step is not None else len(plan["steps"])
    require(start-1 <= end <= len(plan["steps"]), "through-step outside pending route")
    for step in plan["steps"][start-1:end]:
        validate_prefix(reports(directory), plan, step["step"]-1)
        label = SAVE_LABELS.get(step["stage"])
        if label:
            saved = directory / "save-checkpoints" / f"expansion-{step['language']}-{label}.sav"
            require(not saved.exists(), "refusing to overwrite existing stage save: " + str(saved))
        attempt = uuid.uuid4().hex
        sources = {name: pin(ROOT / "scripts" / name) for name in ("run-content-expansion-route.py", "run-content-expansion-e2e.py")}
        emit_event(ledger, plan, status="started", **step, attempt=attempt, sources=sources,
                   reports=snapshot_reports(directory, ledger, attempt+"-before"))
        runner, failure = None, None
        try:
            runner = factory(directory, step["language"])
            runner.prefix += f"-route-{step['step']:02d}-{attempt[:8]}"
            if step["stage"] == "return-lab":
                runner.ready()
                runner.to_lab()
                runner.checkpoint("expansion-return-to-laboratory-after-world-effect")
                runner.save_reload("field-return-laboratory")
                runner.report.setdefault("completed_stages", []).append("return-lab")
                runner.report.update(status="passed-state-assertions-for-listed-stages", visual_review="pending")
                runner.write_report()
            else:
                runner.stage(step["stage"], plan["solution"], plan["opening_slot"], step["label"])
            validate_prefix(reports(directory), plan, step["step"])
        except BaseException as error:
            failure = error
            if runner is not None:
                runner.report.setdefault("diagnostics", []).append("route step " + str(step["step"]) + ": " + str(error))
        finally:
            if runner is not None:
                try:
                    runner.emu.command("release")
                except BaseException as error:
                    failure = failure or error
                try:
                    runner.write_report()
                except BaseException as error:
                    failure = failure or error
            try:
                snapshots = snapshot_reports(directory, ledger, attempt+"-after")
            except BaseException as error:
                failure = failure or error
                snapshots = {}
            emit_event(ledger, plan, status="failed" if failure else "completed", **step, attempt=attempt,
                       error=None if failure is None else type(failure).__name__ + ": " + str(failure),
                       reports=snapshots)
        print(json.dumps({"step": step["step"], "language": step["language"], "stage": step["stage"],
                          "status": "failed" if failure else "completed"}), flush=True)
        if failure:
            raise failure
    return {"status": "route-stages-completed" if end == len(plan["steps"]) else "paused-at-explicit-bound",
            "completed_through": end, "ledger": str(ledger), "visual_review": "pending"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--kind", choices=("battle", "field"), required=True)
    parser.add_argument("--primary-language", choices=("en", "pt"), required=True)
    parser.add_argument("--solution", type=int, choices=(1, 2), default=1)
    parser.add_argument("--opening-slot", type=int, choices=range(4))
    parser.add_argument("--from-step", type=int, help="Explicit 1-based resume point; all prior canonical stages must be complete")
    parser.add_argument("--through-step", type=int, help="Optional bounded stop after this 1-based step")
    parser.add_argument("--resume-note", help="Operator explanation for reconciled manual stages or failed harmless-stage retry")
    parser.add_argument("--plan-only", action="store_true", help="Read-only preflight and print steps; never import the stage runner")
    args = parser.parse_args()
    directory = args.directory.resolve()
    plan = create_plan(directory, args.kind, args.primary_language, args.solution, args.opening_slot)
    if args.plan_only:
        print(json.dumps(plan, indent=2))
        return
    ledger = directory / "content-expansion-route"
    ledger.mkdir(exist_ok=True)
    with (ledger / "owner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_immutable(ledger / "plan.json", plan)
        start = preflight(directory, ledger, plan, args.from_step, args.resume_note)
        result = execute(directory, ledger, plan, start, through_step=args.through_step)
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
