#!/usr/bin/env python3
"""Offline synthetic walkthrough + read-only verification, never native acceptance."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents.helix_quest import (  # noqa: E402
    BASELINE, QuestSession, canonical, command, digest, load_definition, measure_text,
)

SOURCES = (
    "game_agents/helix_quest.py", "data/quests/helix-wayward-sign-v1.json",
    "scripts/helix-quest-prototype.py", "tests/test_helix_quest.py",
    "tests/test_helix_quest_independent.py", "tests/test_helix_quest_state_space.py",
    "docs/helix-quest-arcs.md",
    "docs/helix-quest-contract.md",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def baseline():
    paths = {
        "acceptance_sha256": ROOT / "artifacts/helix-utility/acceptance-v13.json",
        "rom_sha256": ROOT / "artifacts/helix-utility/build-v13/pokeemerald.gba",
        "elf_sha256": ROOT / "artifacts/helix-utility/build-v13/pokeemerald.elf",
    }
    for key, path in paths.items():
        if sha(path) != BASELINE[key]:
            raise ValueError(f"accepted v13 mismatch: {key}")
    accepted = json.loads(paths["acceptance_sha256"].read_text())
    if accepted["status"] != "complete-native-regional-utility-nautil-ferro-coral-blocked":
        raise ValueError("candidate cannot substitute for accepted v13")
    if accepted["source_identity_sha256"] != BASELINE["source_identity_sha256"]:
        raise ValueError("compiled identity mismatch")
    protected = {}
    for relative, expected in accepted["source_and_evidence_sha256"].items():
        if sha(ROOT / relative) != expected:
            raise ValueError(f"retained evidence changed: {relative}")
        protected[relative] = expected
    package_files = 0
    for folder, key in (("artifacts/helix-utility/package-v4", "region_package_sha256"),
                        ("artifacts/helix-coral/package-v11", "individual_package_sha256")):
        path = ROOT / folder / "manifest.json"
        manifest = json.loads(path.read_text())
        expected = manifest.pop("package_sha256")
        if digest(manifest) != expected or expected != BASELINE[key]:
            raise ValueError("canonical accepted package identity mismatch")
        for relative, expected_file in manifest["files"].items():
            if sha(ROOT / folder / relative) != expected_file:
                raise ValueError(f"accepted package input changed: {relative}")
            package_files += 1
        protected[f"{folder}/manifest.json"] = sha(path)
    return {"pins": BASELINE, "evidence_files": len(accepted["source_and_evidence_sha256"]),
            "package_files": package_files, "protected": protected}


def run(output):
    checked = baseline()  # Do this before creating any outputs.
    definition = load_definition(ROOT / "data/quests/helix-wayward-sign-v1.json")
    budget = measure_text(definition, ROOT / "game")
    source_hashes = {path: sha(ROOT / path) for path in SOURCES}
    output.mkdir(parents=True, exist_ok=False)
    routes = []
    for founder in ("NAUTIL", "FERRO"):
        for language in ("en", "pt"):
            for solution in ("lock", "split"):
                name = f"{founder.lower()}-{language}-{solution}"
                db_path = output / (name + ".sqlite")
                session = QuestSession.create(db_path, definition, founder)
                events = []

                def act(action, location="sign", **fields):
                    before = session.state.model_dump(mode="json")
                    keys = session.act(command(session, action, **fields), location=location)
                    events.append({"input": {"action": action, "location": location, **fields},
                        "before": before, "after": session.state.model_dump(mode="json"),
                        "text": {key: session.text(key, language) for key in keys},
                        "knowledge": session.knowledge()})

                def reopen():
                    nonlocal session
                    before = session.state.model_dump(mode="json")
                    session.close()
                    session = QuestSession.open(db_path)
                    events.append({"input": {"action": "reopen"}, "before": before,
                        "after": session.state.model_dump(mode="json"), "text": {},
                        "knowledge": session.knowledge()})

                act("decline", "guide")
                act("inspect", "post", clue="reference")  # Exploration is never forced opt-in.
                act("accept", "guide")
                act("hypothesize", "guide", hypothesis="moved")
                act("inspect", "sign", clue="scratches")
                act("inspect", "guide", clue="guide")
                act("inspect", "post", clue="reference")
                act("prepare_test")
                act("cancel")
                reopen()  # Preview is lost, notes retained.
                act("resume", "guide")
                act("prepare_test")
                act("complete_test")
                act("cancel")  # Final menu cancellation: no solution selected.
                reopen()
                act("review")
                act("resolve", solution=solution)
                version = session.state.version
                act("resolve", solution=solution)
                if session.state.version != version:
                    raise ValueError("duplicate result wrote another effect")
                reopen()
                act("review", "post")
                routes.append({"name": name, "origin": "synthetic_fixture", "founder": founder,
                    "language": language, "solution": solution, "events": events,
                    "knowledge": session.knowledge(), "consequence": session.consequence(),
                    "state": session.state.model_dump(mode="json")})
                session.close()
    (output / "walkthroughs.json").write_text(json.dumps(routes, ensure_ascii=False, indent=2) + "\n")
    protected_after = baseline()
    if checked != protected_after or source_hashes != {path: sha(ROOT / path) for path in SOURCES}:
        raise ValueError("sources or retained baseline changed while recording")
    budget = measured_budget(output, definition)
    report = {"schema_version": 1, "status": "host-prototype-verified-not-native-accepted",
        "origin": "synthetic_fixture", "native_quest_played": False,
        "routes": len(routes), "baseline": checked, "budget": budget,
        "sources": source_hashes, "outputs": {path.name: sha(path) for path in sorted(output.iterdir())},
        "open_gates": ["native ownership release", "native state allocation and compatibility audit",
                       "new exact ROM and ELF", "mGBA all branches with inspected images",
                       "ordinary Emerald Save/Continue", "native collisions and return",
                       "normal-speed pacing and player enjoyment"]}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "routes", "budget", "open_gates")}, indent=2))


def measured_budget(output, definition):
    budget = measure_text(definition, ROOT / "game")
    payload_sizes = []
    for path in output.glob("*.sqlite"):
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            payload_sizes.append(len(db.execute("SELECT payload FROM quest").fetchone()[0].encode()))
        finally:
            db.close()
    budget.update({"max_payload_bytes": max(payload_sizes), "max_store_bytes": max(
        path.stat().st_size for path in output.glob("*.sqlite")), "new_native_maps": 0,
        "new_native_objects": 0, "new_native_state_bytes": 0,
        "proposed_native_state_bytes": 4, "proposed_added_background_events": 0})
    return budget


def verify_routes(output, definition):
    """Replay synthetic input in scratch files; never write the retained fixtures."""
    routes = json.loads((output / "walkthroughs.json").read_text())
    expected = {(f, l, s) for f in ("NAUTIL", "FERRO") for l in ("en", "pt") for s in ("lock", "split")}
    if len(routes) != 8 or {(r["founder"], r["language"], r["solution"]) for r in routes} != expected:
        raise ValueError("route matrix is incomplete or duplicated")
    with tempfile.TemporaryDirectory(prefix="helix-quest-replay-") as scratch:
        for route in routes:
            founder, language, solution = route["founder"], route["language"], route["solution"]
            name = f"{founder.lower()}-{language}-{solution}"
            if route["name"] != name or route["origin"] != "synthetic_fixture":
                raise ValueError("route identity or scope mismatch")
            path = Path(scratch) / (name + ".sqlite")
            session = QuestSession.create(path, definition, founder)
            reloads = 0
            try:
                for event in route["events"]:
                    if session.state.model_dump(mode="json") != event["before"]:
                        raise ValueError("recorded pre-state mismatch")
                    fields = dict(event["input"])
                    action = fields.pop("action")
                    if action == "reopen":
                        if fields:
                            raise ValueError("unexpected reopen input")
                        session.close()
                        session = QuestSession.open(path)
                        keys = ()
                        reloads += 1
                    else:
                        location = fields.pop("location")
                        keys = session.act(command(session, action, **fields), location=location)
                    if session.state.model_dump(mode="json") != event["after"]:
                        raise ValueError("recorded effect mismatch")
                    rendered = {key: list(session.text(key, language)) for key in keys}
                    if rendered != event["text"] or session.knowledge() != event["knowledge"]:
                        raise ValueError("recorded text or knowledge mismatch")
                if reloads != 3 or session.state.resolution != solution:
                    raise ValueError("missing host reopen coverage or chosen result")
                if (session.state.model_dump(mode="json") != route["state"]
                        or session.knowledge() != route["knowledge"]
                        or session.consequence() != route["consequence"]):
                    raise ValueError("route result mismatch")
                # The retained DB must contain precisely the independently replayed envelope.
                db = sqlite3.connect((output / (name + ".sqlite")).resolve().as_uri() + "?mode=ro", uri=True)
                try:
                    retained = db.execute("SELECT singleton, payload, checksum FROM quest").fetchall()
                finally:
                    db.close()
                rebuilt = session._db.execute("SELECT singleton, payload, checksum FROM quest").fetchall()
                if retained != rebuilt:
                    raise ValueError("retained store differs from replayed inputs")
            finally:
                session.close()
    return len(routes)


def verify(output):
    report = json.loads((output / "report.json").read_text())
    if (type(report["schema_version"]) is not int or report["schema_version"] != 1
            or report["origin"] != "synthetic_fixture"
            or report["status"] != "host-prototype-verified-not-native-accepted"
            or report["native_quest_played"] is not False):
        raise ValueError("invalid evidence scope")
    if set(report["sources"]) != set(SOURCES):
        raise ValueError("source inventory changed")
    for path, expected in report["sources"].items():
        if sha(ROOT / path) != expected:
            raise ValueError(f"source differs from retained report: {path}")
    expected_outputs = {f"{f}-{l}-{s}.sqlite" for f in ("nautil", "ferro")
                        for l in ("en", "pt") for s in ("lock", "split")} | {"walkthroughs.json"}
    if set(report["outputs"]) != expected_outputs or {path.name for path in output.iterdir()} != expected_outputs | {"report.json"}:
        raise ValueError("unexpected output inventory")
    for name, expected in report["outputs"].items():
        if (output / name).is_symlink() or sha(output / name) != expected:
            raise ValueError(f"retained output differs: {name}")
    if baseline() != report["baseline"]:
        raise ValueError("baseline differs")
    definition = load_definition(ROOT / "data/quests/helix-wayward-sign-v1.json")
    if report["routes"] != verify_routes(output, definition) or report["budget"] != measured_budget(output, definition):
        raise ValueError("reported route count or measured budget mismatch")
    print("Verified hashes, eight replayed host routes, budgets and retained v13. No new native acceptance.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    (verify if args.verify else run)(args.output.resolve())


if __name__ == "__main__":
    main()
