#!/usr/bin/env python3
"""Run a finite bilingual route in an already prepared, exclusively owned mGBA.

Never launches an emulator. Resume is explicit, uncertain mutations are never
replayed, each stage releases inputs and all attempts remain in a hashed ledger.
"""
from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
from pathlib import Path
import re
import signal
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from game_agents.expansion_budget import require, write_immutable

spec = importlib.util.spec_from_file_location("training_route_ledger_helpers", ROOT / "scripts/run-content-expansion-route.py")
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)
pin, read, now = legacy.pin, legacy.read, legacy.now
completed_count = legacy.completed_count
SCHEMA = "helix-training-route-v1"
SAVE_LABELS = {"save": "migration-loaded", "cancel": "training-cancelled", "lesson": "training-completed",
    "repeat": "training-completed", "reopen": "old-trial-reopened", "trial-brisa": "trial-5",
    "injure": "natural-hp-pp-loss", "use": "field-used", "replay": "field-replay",
    "return-lab": "field-return-laboratory"}
SOURCE_NAMES = ("run-helix-training-route.py", "run-helix-training-e2e.py", "run-content-expansion-e2e.py")
HISTORY_FIELDS = ("checkpoints", "ordinary_saves", "completed_stages", "training_attempts", "cancellations",
    "player_choices", "opponent_turns", "advice_audits", "previous_quest_reopened", "device_effects",
    "trial_results", "natural_encounters", "diagnostics")


def route_steps(primary):
    require(primary in ("en", "pt"), "Unsupported primary language")
    other = "pt" if primary == "en" else "en"
    sequence = [(primary, "boot"), (primary, "save"), (primary, "cancel"), (primary, "lesson"),
        (other, "boot"), (other, "cancel"), (other, "repeat"), (other, "reopen"),
        (primary, "trial-brisa"), (primary, "injure"), (primary, "use-cancel"), (primary, "use"),
        (other, "replay"), (other, "return-lab")]
    return [{"step": i, "language": language, "stage": stage,
             "label": "migration-loaded" if stage == "save" else "manual"}
            for i, (language, stage) in enumerate(sequence, 1)]


def reports(directory):
    return {language: read(directory / ("training-" + language + "-report.json"))
            if (directory / ("training-" + language + "-report.json")).exists() else None for language in ("en", "pt")}


def saved_path(directory, step):
    label = SAVE_LABELS.get(step["stage"])
    return directory / "save-checkpoints" / ("expansion-" + step["language"] + "-" + label + ".sav") if label else None


def validate_prefix(current, plan, count):
    for language, expected in legacy.expected_stages(plan["steps"], count).items():
        report = current[language]
        actual = report.get("completed_stages", []) if report else []
        require(actual == expected, f"{language} completed stages differ from exact canonical prefix at {count}: {actual!r} != {expected!r}")
        if not report:
            continue
        require(report.get("suite") == "helix-tactical-training-v1" and report.get("host_absent") is True
                and report.get("rom_sha256") == plan["rom_sha256"] and report.get("elf_sha256") == plan["elf_sha256"]
                and report.get("seed") == plan["seed"] and report.get("language") == int(language == "pt"),
                "Native report binding differs")
        require(not expected or report.get("status") == "passed-state-assertions-for-listed-stages",
                "Completed stage lacks native assertions")
        paths = []
        for save in report.get("ordinary_saves", []):
            require(pin(save["path"])["sha256"] == save["sha256"], "Retained ordinary save changed")
            paths.append(Path(save["path"]).resolve())
        require(len(paths) == len(set(paths)), "Duplicate ordinary save paths")
        for checkpoint in report.get("checkpoints", []):
            require(pin(checkpoint["screenshot"])["sha256"] == checkpoint["screenshot_sha256"], "Retained screenshot changed")
        for step in plan["steps"][:count]:
            expected_save = saved_path(Path(plan["directory"]), step)
            if step["language"] == language and expected_save is not None:
                require(expected_save.resolve() in paths, "Completed stage lacks its retained ordinary save: " + str(expected_save))


def create_plan(directory, primary, opening_slot=2, stage_budget=900):
    require(directory.is_relative_to(ROOT / "artifacts/e2e"), "Use prepared isolated artifacts/e2e session")
    require(type(stage_budget) is int and 10 <= stage_budget <= 1800, "Stage budget must be 10..1800 seconds")
    require(type(opening_slot) is int and 0 <= opening_slot < 4, "Opening slot outside four-slot kit")
    build, session, seed, observer = (read(directory / name) for name in
        ("build.json", "run.json", "seed.json", "training-observer.json"))
    require(build.get("exit_code") == 0 and session.get("rom_sha256") == build["rom_sha256"], "Session/build binding differs")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        require(pin(build["artifacts"][name]["path"])["sha256"] == build[key], "Native artifact changed")
    require(pin(seed["path"])["sha256"] == seed["sha256"], "Source seed changed")
    require(observer.get("external_transport_loaded") is False and observer.get("field_enabled") == 1
            and observer.get("rom_sha256") == build["rom_sha256"] and observer.get("elf_sha256") == build["elf_sha256"]
            and pin(observer["observer"])["sha256"] == observer["observer_sha256"], "Prepared offline observer differs")
    return {"schema": SCHEMA, "directory": str(directory), "primary_language": primary,
        "opening_slot": opening_slot, "stage_budget_seconds": stage_budget, "steps": route_steps(primary),
        "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"], "seed": seed,
        "inputs": {name: pin(directory / name) for name in ("build.json", "run.json", "seed.json", "training-observer.json")},
        "sources": {name: pin(ROOT / "scripts" / name) for name in SOURCE_NAMES},
        "provider_requests": 0, "launches_emulator": False}


def snapshot_reports(directory, ledger, event_id):
    snapshots = {}
    for language, value in reports(directory).items():
        if value is not None:
            target = ledger / (event_id + "-report-" + language + ".json")
            write_immutable(target, value)
            snapshots[language] = pin(target)
    return snapshots


def load_events(ledger):
    events = []
    for path in sorted(ledger.glob("event-*.json")):
        event = read(path)
        require(event.get("schema") == SCHEMA and event.get("sequence") == len(events)+1, "Unknown ledger event order")
        require(event.get("status") in ("started", "completed", "failed", "adopted_prefix"), "Unknown ledger status")
        if event["status"] in ("completed", "failed"):
            require(events and events[-1]["status"] == "started" and
                    all(event.get(k) == events[-1].get(k) for k in ("step", "attempt", "stage", "language")),
                    "Terminal event lacks exact started attempt")
        require(event.get("previous_event") == (pin(ledger / f"event-{len(events):06d}.json") if events else None),
                "Immutable event chain changed")
        events.append(event)
    return events


def emit_event(ledger, plan, **data):
    events = load_events(ledger)
    index = len(events)+1
    value = {"schema": SCHEMA, "sequence": index, "timestamp": now(), "plan": pin(ledger / "plan.json"),
        "previous_event": pin(ledger / f"event-{index-1:06d}.json") if events else None,
        "rom_sha256": plan["rom_sha256"], "elf_sha256": plan["elf_sha256"], **data}
    write_immutable(ledger / f"event-{index:06d}.json", value)
    return value


def preflight(directory, ledger, plan, from_step, resume_note):
    events = load_events(ledger)
    current = reports(directory)
    for event in events:
        require(event["plan"] == pin(ledger / "plan.json"), "Ledger plan changed")
        for language, saved in event.get("reports", {}).items():
            require(pin(saved["path"]) == saved, "Immutable report snapshot changed")
            prior, latest = read(saved["path"]), current[language]
            require(latest is not None, "Previous native report disappeared")
            for key in HISTORY_FIELDS:
                before = prior.get(key, [])
                require(latest.get(key, [])[:len(before)] == before, "Prior report history changed: " + key)
    completed = completed_count(events)
    require(from_step is not None or not events, "Existing route needs explicit --from-step")
    start = 1 if from_step is None else from_step
    require(1 <= start <= len(plan["steps"])+1, "Resume step outside route")
    validate_prefix(current, plan, start-1)
    require(start-1 >= completed, "Cannot rerun completed step")
    if start-1 > completed:
        require(bool(resume_note and resume_note.strip()), "Adopting manually reconciled progress needs --resume-note")
        emit_event(ledger, plan, status="adopted_prefix", through_step=start-1, resume_note=resume_note,
            reports=snapshot_reports(directory, ledger, "adopt-" + uuid.uuid4().hex))
    attempted = any(e.get("step") == start and e["status"] == "started" for e in events)
    if attempted:
        require(start <= len(plan["steps"]) and plan["steps"][start-1]["stage"] == "boot",
                "Uncertain mutating stage cannot repeat; reconcile using single-stage harness then resume next step")
        require(bool(resume_note and resume_note.strip()), "Retrying observed boot requires --resume-note")
    return start


def training_class():
    spec = importlib.util.spec_from_file_location("training_route_stages", ROOT / "scripts/run-helix-training-e2e.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TrainingRun


def timeout_stage(signum, frame):
    raise TimeoutError("Finite training route stage exceeded its declared wall-clock budget")


def execute(directory, ledger, plan, start, *, runner_factory=None, through_step=None):
    factory = runner_factory or training_class()
    end = len(plan["steps"]) if through_step is None else through_step
    require(start-1 <= end <= len(plan["steps"]), "Stop bound outside pending route")
    for step in plan["steps"][start-1:end]:
        validate_prefix(reports(directory), plan, step["step"]-1)
        for source in plan.get("sources", {}).values():
            require(pin(source["path"]) == source, "Harness source changed; archive/reconcile with a new explicit ledger revision")
        saved = saved_path(directory, step)
        require(saved is None or not saved.exists(), "Refusing to overwrite ordinary stage save: " + str(saved))
        attempt = uuid.uuid4().hex
        emit_event(ledger, plan, status="started", **step, attempt=attempt,
            stage_budget_seconds=plan["stage_budget_seconds"],
            reports=snapshot_reports(directory, ledger, attempt + "-before"))
        started = time.monotonic()
        runner, failure = None, None
        previous_handler = signal.signal(signal.SIGALRM, timeout_stage)
        signal.setitimer(signal.ITIMER_REAL, plan["stage_budget_seconds"])
        try:
            runner = factory(directory, step["language"])
            runner.prefix += f"-route-{step['step']:02d}-{attempt[:8]}"
            runner.stage(step["stage"], 1, plan["opening_slot"], step["label"])
            validate_prefix(reports(directory), plan, step["step"])
        except BaseException as error:
            failure = error
            if runner is not None:
                runner.report.setdefault("diagnostics", []).append("route step " + str(step["step"]) + ": " + str(error))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous_handler)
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
                snapshots = snapshot_reports(directory, ledger, attempt + "-after")
            except BaseException as error:
                failure, snapshots = failure or error, {}
            elapsed = round(time.monotonic()-started, 6)
            emit_event(ledger, plan, status="failed" if failure else "completed", **step, attempt=attempt,
                elapsed_seconds=elapsed, stage_budget_seconds=plan["stage_budget_seconds"],
                provider_requests=0, cost_microusd=0, error=None if failure is None else type(failure).__name__ + ": " + str(failure),
                reports=snapshots)
        print(json.dumps({**step, "status": "failed" if failure else "completed", "elapsed_seconds": elapsed,
                          "stage_budget_seconds": plan["stage_budget_seconds"]}), flush=True)
        if failure:
            raise failure
    return {"status": "route-stages-completed" if end == len(plan["steps"]) else "paused-at-explicit-bound",
        "completed_through": end, "ledger": str(ledger), "visual_review": "pending", "launches_emulator": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--primary-language", choices=("en", "pt"), required=True)
    parser.add_argument("--opening-slot", type=int, choices=range(4), default=2)
    parser.add_argument("--stage-budget-seconds", type=int, default=900)
    parser.add_argument("--from-step", type=int)
    parser.add_argument("--through-step", type=int)
    parser.add_argument("--resume-note")
    parser.add_argument("--ledger-name", default="training-route", help="New explicit revision only after archiving changed harness sources")
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)
    require(re.fullmatch(r"training-route(?:-[a-z0-9-]{1,24})?", args.ledger_name), "Invalid ledger revision")
    directory = args.directory.resolve()
    plan = create_plan(directory, args.primary_language, args.opening_slot, args.stage_budget_seconds)
    if args.plan_only:
        print(json.dumps(plan, indent=2))
        return
    ledger = directory / args.ledger_name
    ledger.mkdir(exist_ok=True)
    with (directory / "training-route-owner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_immutable(ledger / "plan.json", plan)
        start = preflight(directory, ledger, plan, args.from_step, args.resume_note)
        print(json.dumps(execute(directory, ledger, plan, start, through_step=args.through_step), sort_keys=True))


if __name__ == "__main__":
    main()
