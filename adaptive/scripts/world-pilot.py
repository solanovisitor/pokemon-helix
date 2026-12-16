#!/usr/bin/env python3
"""Run two synthetic director windows and one recoverable factory batch offline."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game_agents.schemas import GameEvent
from game_agents.service import LangGraphRuntime
from game_agents.world_director import WorldDirector
from game_agents.world_planner import WorldPlannerStore
from genetics.content_factory import ContentFactory

ACCEPTANCE = "bf09007a880e16a733595fe16f0edca0de40abee4753583ce348b4c101a8acd8"
SOURCE_FILES = ("game_agents/world_planner.py", "game_agents/world_director.py",
                "genetics/content_factory.py", "genetics/batches.py",
                "genetics/region_package.py", "scripts/world-pilot.py")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    with Path(path).open("rb") as handle:
        return sha256(handle.read()).hexdigest()


def immutable_json(path, value):
    with Path(path).open("x") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")


def baseline():
    path = ROOT / "artifacts/helix-utility/acceptance-v13.json"
    require(file_hash(path) == ACCEPTANCE, "v13 acceptance hash differs")
    accepted = json.loads(path.read_bytes())
    files = {str(path.relative_to(ROOT)): ACCEPTANCE}
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        files[accepted["build"] + "/" + name] = accepted[key]
    for run in accepted["mGBA"]["runs"]:
        files[str(Path(run["seed"]["path"]).relative_to(ROOT))] = run["seed"]["sha256"]
        files[str((Path(run["directory"]) / "emerald-hack.sav").relative_to(ROOT))] = run["final_save_sha256"]
    for path, expected in files.items():
        require(file_hash(ROOT / path) == expected, "Accepted artifact changed: " + path)
    return files


def event(event_id, kind, when, adventure=None):
    return {"event_id": "synthetic:" + event_id, "kind": kind,
            "adventure_id": None if adventure is None else "synthetic:" + adventure,
            "occurred_at": when.isoformat(), "source": "synthetic_fixture",
            "evidence_sha256": sha256(("public-fixture:" + event_id).encode()).hexdigest()}


def graph_context(director, output, sequence, save="synthetic-save-a"):
    runtime = LangGraphRuntime(world_store=director.planner, memory_path=output / "memory.sqlite3")
    result = runtime.invoke(GameEvent(
        kind="world_draft", world_id=director.world_id, save_id=save,
        session="a" * 32 + "-0", epoch=1, sequence=sequence,
        rom={"motivation": 1, "quest": 1}, brief="An optional public synthetic water observation."))
    require(result["result"]["runtime_action"] == "none", "Graph attempted a game effect")
    return result


def run_pilot(output):
    source_before = {name: file_hash(ROOT / name) for name in SOURCE_FILES}
    retained_before = baseline()
    require(not output.exists(), "Pilot output must be a new directory")
    output.mkdir(parents=True)
    day1 = datetime(2026, 9, 21, 23, 30, tzinfo=timezone.utc)
    day2 = day1 + timedelta(hours=24)
    director = WorldDirector(output / "director.sqlite3")
    initial = [event("start-a", "adventure_started", day1, "adventure-a"),
               event("start-b", "adventure_started", day1, "adventure-b")]
    admission = director.record_events(initial, received_at=day1)
    require(admission["added"] == 2, "Synthetic event admission failed")
    require(director.record_events(initial, received_at=day1)["added"] == 0,
            "Duplicate events were admitted")
    # Lose the caller after the real planner commits, before its outbox commits.
    with patch.object(director, "_finalize", side_effect=InterruptedError("fixture interruption")):
        try:
            director.tick(now=day1)
        except InterruptedError:
            pass
        else:
            raise ValueError("Outbox interruption was not exercised")
    director = WorldDirector(output / "director.sqlite3")
    recovery = director.recover(now=day1 + timedelta(minutes=6))
    require(recovery["recovered_outboxes"] == 1, "Accepted outbox was not recovered")
    first = director.tick(now=day1)
    require(first["status"] == "accepted", "First cycle failed")
    graph_before = graph_context(director, output, 1)
    pin_before = director.planner.project_context("world", adventure_id="synthetic:ongoing-adventure")
    near_midnight = director.tick(now=day1 + timedelta(hours=1))
    require(near_midnight == first, "UTC midnight incorrectly advanced rolling cadence")
    require(director.tick(now=day2 - timedelta(microseconds=1)) == first, "Early rolling cycle")
    director.record_events([
        event("complete-b", "adventure_completed", day2 - timedelta(hours=1), "adventure-b"),
        event("locus-b", "locus_discovered", day2 - timedelta(hours=1)),
    ], received_at=day2 - timedelta(minutes=1))
    second = director.tick(now=day2)
    require(second["status"] == "accepted" and second["latest_plan"]["revision"] == 2,
            "Second daily cycle was not accepted exactly once")
    require(second["observations"]["active_adventures"] == 1
            and second["observations"]["completed_adventures"] == 1,
            "Confirmed adventure history lost")
    director = WorldDirector(output / "director.sqlite3")
    require(director.tick(now=day2) == second, "Director restart changed a retained cycle")
    pin_after = director.planner.project_context("world", adventure_id="synthetic:ongoing-adventure")
    require(pin_after == pin_before, "Ongoing adventure pin changed")
    graph_after = graph_context(director, output, 2)
    graph_new = graph_context(director, output, 1, save="synthetic-save-b")
    # The graph projects the same scoped context used by NPC/draft routes.
    scope = f"{director.world_id}:local-player:synthetic-save-a"
    graph_pin = director.planner.project_context("world", adventure_id=sha256(scope.encode()).hexdigest())
    require(graph_pin["plan_revision"] == 1, "Existing graph adventure was repinned")
    new_scope = f"{director.world_id}:local-player:synthetic-save-b"
    require(director.planner.project_context("world", adventure_id=sha256(new_scope.encode()).hexdigest())["plan_revision"] == 2,
            "New graph adventure missed current direction")

    # Only the first proposal is selected explicitly; the second stays unqueued.
    request = {key: first["batch_requests"][0][key] for key in ("request_id", "plan_sha256")}
    factory = ContentFactory(output / "factory", max_workers=2)
    planned = factory.plan_fixture(request)
    require(factory.plan_fixture(request) == planned, "Factory replanned different job IDs")
    origin = 1000.0
    world = factory.claim("pilot-world", stage="world", now=origin, lease_seconds=10)
    factory.finish_fixture(world, now=origin)
    maps = factory.claim("pilot-maps", stage="maps", now=origin, lease_seconds=10)
    quests = factory.claim("pilot-quests", stage="quests", now=origin, lease_seconds=10)
    require(maps is not None and quests is not None, "Independent jobs could not be leased")
    require(factory.claim("pilot-extra", stage="items", now=origin) is None,
            "Worker bound was not enforced")
    quest_hash = factory.finish_fixture(quests, now=origin)
    factory.close()  # Maps worker was interrupted; sibling result is durable.
    factory = ContentFactory(output / "factory", max_workers=2)
    resumed = factory.claim("pilot-maps-resumed", stage="maps", now=origin + 11, lease_seconds=10)
    require(resumed["job_id"] == maps["job_id"] and resumed["token"] != maps["token"],
            "Expired claim was not fenced")
    try:
        factory.finish_fixture(maps, now=origin + 11)
    except ValueError:
        pass
    else:
        raise ValueError("Stale worker was allowed to complete")
    factory.finish_fixture(resumed, now=origin + 11)
    remaining = factory.run_fixture()
    require(remaining == 3, "Completed siblings were unnecessarily regenerated")
    require(factory.run_fixture() == 0, "Completed batch generated again")
    candidate = factory.export_candidate(output / "candidate")
    require(factory.export_candidate(output / "candidate") == candidate, "Export was not immutable")
    factory_state = factory.status()
    require(factory_state["counts"].get("complete") == 6, "Incomplete factory batch")
    require(factory_state["usage"]["claims"] == 7, "Unexpected retry/claim count")
    require(factory_state["native_queue"]["counts"].get("complete") == 6,
            "Native conversion queue did not complete")
    require(file_hash(output / "factory/results" / (quest_hash + ".json")) == quest_hash,
            "Completed sibling result was not preserved")
    native = factory_state["native_queue"]
    factory.close()

    # Separate scheduling comparison; this is not another gameplay day.
    civil = WorldPlannerStore(output / "civil-cadence.sqlite3")
    civil.tick(now=day1)
    civil_second = civil.tick(now=day1 + timedelta(hours=1))
    require(civil_second["latest_plan"]["revision"] == 2, "Legacy UTC day behavior changed")
    # Explicit failure diagnostic: preserve a previous plan and suppress retries.
    failure = WorldDirector(output / "failure-diagnostic.sqlite3")
    failure_first = failure.tick(now=day1)
    with patch("game_agents.world_planner.fixture_plan", side_effect=RuntimeError("synthetic provider failure")):
        failed = failure.tick(now=day2)
    require(failed["status"] == "unknown", "Uncertain failure was not closed")
    require(failed["latest_plan"] == failure_first["latest_plan"], "Failure lost the last plan")
    require(failure.tick(now=day2) == failed, "Uncertain cycle retried automatically")

    require(baseline() == retained_before, "v13 artifacts changed during pilot")
    require({name: file_hash(ROOT / name) for name in SOURCE_FILES} == source_before,
            "Pilot source changed during execution; retain this diagnostic and rerun in a new directory")
    report = {
        "schema_version": 1, "status": "passed_host_fixture_only", "mode": "fixture",
        "cadence": "rolling_24h", "simulated_cycles": [first, second],
        "confirmed_events": director.status()["confirmed_events"],
        "outbox_recovery": recovery, "last_plan_failure_diagnostic": failed,
        "cadence_comparison": {"first_at": day1.isoformat(), "check_at": (day1 + timedelta(hours=1)).isoformat(),
                               "rolling_revisions": 1, "utc_calendar_revisions": 2},
        "continuity": {"before": pin_before, "after": pin_after,
                       "graph_existing_adventure_revision": graph_pin["plan_revision"],
                       "graph_new_adventure_revision": 2,
                       "graph_routes": [result["route"] for result in (graph_before, graph_after, graph_new)]},
        "factory": {"plan": planned, "state": factory_state, "native_usage": native,
                    "interrupted_map_job": maps["job_id"], "resumed_map_job": resumed["job_id"],
                    "retained_quest_sha256": quest_hash, "remaining_jobs_after_restart": remaining,
                    "candidate_package_sha256": candidate["package_sha256"],
                    "unsubmitted_request_id": second["batch_requests"][0]["request_id"]},
        "retained_v13_files": retained_before,
        "source_sha256": source_before,
        "boundaries": {"paid_inference": False, "private_canon_read": False,
                       "cron_enabled": False, "published": False, "native_installation": False,
                       "rom_modified": False, "new_emulator_acceptance": False,
                       "coral": "prepared_blocked", "player_actions": [], "new_individuals": 0},
        "limitations": ["Synthetic receipts are not authenticated gameplay telemetry.",
                        "Maps reconvert the pinned accepted fixture; quest/item/tile are candidates only.",
                        "No Deep Agents model runtime, paid inference, deployment or uptime test.",
                        "Host adventure pins do not implement general native content migration.",
                        "No shared maps, multiplayer, tournaments or Trainer/Breeder progression implemented."],
    }
    # Close any WAL state before binding the immutable evidence inventory.
    for database in output.rglob("*.sqlite3"):
        db = sqlite3.connect(database)
        try:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            db.close()
    report["files"] = {p.relative_to(output).as_posix(): file_hash(p)
                       for p in sorted(output.rglob("*")) if p.is_file() and not p.name.endswith(("-wal", "-shm"))}
    immutable_json(output / "report.json", report)
    return report


def verify(output):
    report = json.loads((output / "report.json").read_bytes())
    require(report["status"] == "passed_host_fixture_only", "Pilot did not pass")
    require(set(report["source_sha256"]) == set(SOURCE_FILES), "Unexpected pilot source inventory")
    require(not any(p.is_symlink() for p in output.rglob("*")), "Symlinked pilot evidence refused")
    # Hashing the main DB alone misses committed pages still in its WAL. This
    # verifier stays read-only: refuse pending pages instead of checkpointing.
    for path in output.rglob("*"):
        if path.is_file() and path.name.endswith(("-wal", "-shm")):
            database = path.relative_to(output).as_posix()[:-4]
            require(database.endswith(".sqlite3") and database in report["files"],
                    "Unexpected SQLite sidecar")
            if path.name.endswith("-wal"):
                require(path.stat().st_size == 0, "Nonempty SQLite WAL changes retained evidence")
    actual = {p.relative_to(output).as_posix() for p in output.rglob("*")
              if p.is_file() and p.relative_to(output).as_posix() != "report.json"
              and not p.name.endswith(("-wal", "-shm"))}
    require(actual == set(report["files"]), "Pilot evidence inventory differs")
    for relative, expected in report["files"].items():
        path = (output / relative).resolve()
        require(path.is_relative_to(output.resolve()) and not (output / relative).is_symlink(),
                "Invalid evidence path")
        require(file_hash(path) == expected, "Pilot evidence changed: " + relative)
    for relative, expected in report["source_sha256"].items():
        require(file_hash(ROOT / relative) == expected, "Pilot source changed: " + relative)
    require(baseline() == report["retained_v13_files"], "v13 retention differs")
    return {"status": "verified", "report_sha256": file_hash(output / "report.json"),
            "files": len(report["files"]), "native_installation": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New isolated local directory")
    parser.add_argument("--verify", action="store_true", help="Read-only check of retained evidence")
    args = parser.parse_args()
    result = verify(args.output) if args.verify else run_pilot(args.output)
    print(json.dumps({"status": result["status"], "report": str(args.output / "report.json")}, sort_keys=True))


if __name__ == "__main__":
    main()
