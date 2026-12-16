"""Verify the opening keeps one companion and CORAL blocked, read-only.

This certifies no CORAL birth, migration or breeding reward. It binds ordinary
native play to screenshots, unchanged copied predecessor identities and the
latest checksum-valid offline save. Future birth acceptance is separate.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


coral = module("blocked_coral_evidence", "verify-helix-coral-evidence.py")
require, digest, read_json = coral.require, coral.digest, coral.read_json


def blocked_snapshot(state, baseline, mappings):
    coral.unchanged_genesis(baseline, state)
    require(state["helixCross"]["raw"] == baseline["helixCross"]["raw"] == "00" * 20,
            "Blocked opening wrote a cross receipt or granted a reward")
    require(all(state["companion"][area] == baseline["companion"][area] for area in ("party", "boxed", "trainer_id")),
            "Blocked opening changed companions, ownership, XP or birth dates")
    coral.find_individual(state, mappings[0])
    coral.find_individual(state, mappings[3], required=False)


def guard_facts(state):
    return {"helix": state["helix"]["raw"], "cross": state["helixCross"]["raw"],
            "legacy": coral.birth.legacy_records(state), "quest": state["quest"], "motivation": state["motivation"],
            "investigation": state["companion"]["investigation"], "trainer": state["companion"]["trainer_id"],
            "mons": sorted([{key: mon[key] for key in ("species", "personality", "ot_id", "experience", "moves",
                                                        "checksum_valid", "is_egg", "is_bad_egg", "birth_date_raw", "birth_date")}
                            for area in ("party", "boxed") for mon in state["companion"][area]], key=coral.identity)}


def verify_legacy_guard(directory, build, seed, source, inputs, commands, captures):
    path = directory / "legacy-guard-report.json"
    if not path.exists():
        return None
    report = read_json(path)
    require(report.get("suite") == "helix-opening-legacy-signal-guard" and report.get("status") == "passed-state-assertions"
            and report.get("seed") == seed, "Legacy guard route is incomplete or belongs to another seed")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Legacy guard report/build binding differs")
    indexed = coral.bind_checkpoints(directory, report, captures)
    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated legacy guard checkpoint: " + label)
        return indexed[label][0]
    names = ("legacy-guard-lab-start", "legacy-guard-earlier-choice", "legacy-guard-earlier-selected",
             "legacy-guard-no-extra-companion", "legacy-guard-returned-unchanged")
    checkpoints = [unique(name) for name in names]
    positions = [c["input_index"] for c in checkpoints]
    require(positions == sorted(positions), "Legacy guard route is out of order")
    baseline = guard_facts(source)
    for rows in indexed.values():
        for checkpoint in rows:
            require(guard_facts(checkpoint["state"]) == baseline, "Legacy signal changed identity, XP, date or quest")
    for entry in inputs[positions[0]:positions[-1] + 1]:
        require(guard_facts(entry["state"]) == baseline, "Legacy route input contains changed identity/progress")
    choice, selected = checkpoints[1:3]
    require(choice["state"]["roster"]["vars"]["800A"] == 15
            and any(p[1:3] == ["press", "DOWN"] for p in commands[choice["input_index"]:selected["input_index"]])
            and any(p[1:3] == ["press", "A"] for p in commands[selected["input_index"]:positions[3]]),
            "Earlier signal was not chosen with ordinary menu controls")
    pages = [c for name, rows in indexed.items() if name.startswith("legacy-guard-study-page-") for c in rows]
    require(pages, "Legacy study explanation was not captured")
    yesno = build["symbols"]["Task_HandleYesNoInput"] & ~1
    require(all(yesno not in [task & ~1 for task in c["state"]["tasks"]] for c in pages),
            "Earlier signal still offered an extra companion")
    final = report["final_state"]
    require(final["locked"] == 0 and guard_facts(final) == baseline
            and all(final["companion"][area] == checkpoints[0]["state"]["companion"][area] for area in ("party", "boxed")),
            "Legacy guard did not restore its normal party and controls")
    require(all(final[key] == checkpoints[0]["state"][key] for key in ("group", "map", "x", "y")),
            "Legacy guard did not return to its original lab position")
    return {"report_sha256": digest(path), "checkpoint_count": len(report["checkpoints"]),
            "study_pages": len(pages), "extra_companions": 0, "new_xp": 0,
            "final_state_restored": True, "diagnostics": report.get("diagnostics", []),
            "scope": "Completed IVO Earlier signal retains notes without a new LUMIFIN. Route HP/PP may change; normal care restores them."}


def verify(directory):
    directory = directory.resolve()
    build, run, seed, report = (read_json(directory / filename) for filename in
                               ("build.json", "run.json", "seed.json", "coral-blocked-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-coral-opening-blocked"
            and report.get("status") == "passed-state-assertions", "Blocked opening route is incomplete")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}, "Copied accepted predecessor required")
    require(Path(seed["path"]).resolve() != (directory / "emerald-hack.sav").resolve()
            and digest(seed["path"]) == seed["sha256"], "Immutable source save changed")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Report/build binding differs: " + key)
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played fixture ROM differs")
    coral.birth.stopped_processes(run)
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Immutable package differs")
    native = coral.NativeSave(build)
    predecessor = coral.native_bindings(native, package)
    require(native.layout("gHelixCrossAdmissionReleased", 1) == (0,),
            "Played ROM enables the unreleased CORAL birth")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)

    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated required capture: " + label)
        return indexed[label][0]

    initial = unique("blocked-seed-loaded")
    first = initial["state"]
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    require(bytes.fromhex(source["helix"]["raw"])[16:48].hex() == predecessor,
            "Source does not bind the explicit compiled predecessor")
    blocked_snapshot(first, source, package["native_mapping"])
    parent = coral.find_individual(first, package["native_mapping"][0])
    require(parent["experience"] == 203 and coral.birth.date_pair(parent) == (0, None)
            and first["quest"] == 3 and first["motivation"] == 1,
            "Expected accepted legacy NAUTIL with completed first IVO investigation")
    for checkpoints in indexed.values():
        for checkpoint in checkpoints:
            blocked_snapshot(checkpoint["state"], source, package["native_mapping"])
    # No input observation in this fresh run may contain the child or a paid
    # receipt, even if a later screenshot would hide an unsaved admission.
    child = package["native_mapping"][3]
    for entry in inputs:
        state = entry["state"]
        require(not any(mon.get("species") == child["species"] or mon.get("personality") == child["personality"]
                        for area in ("party", "boxed") for mon in state.get("companion", {}).get(area, [])),
                "Input history contains a CORAL admission")
        raw = (state.get("helixCross") or {}).get("raw")
        require(raw in (None, "00" * 20), "Input history contains a cross receipt")

    languages = []
    for label, language in (("blocked-en", 0), ("blocked-pt", 1)):
        completed = indexed.get(label + "-locked-unchanged")
        if not completed:
            require(language != 0, "English locked opening was not played")
            continue
        done = unique(label + "-locked-unchanged")
        require(done["state"]["settings"]["language"] == language, "Locked language observation differs")
        pages = [c for name, items in indexed.items() if name.startswith(label + "-locked-page-") for c in items]
        require(pages and any(c["state"]["roster"]["script_result"] == 9 for c in pages),
                "Native journey-locked result was not captured")
        origin, pending = unique(label + "-founder-origin"), unique(label + "-child-pending")
        view = origin["state"]["helixPokedex"]
        require(view["open"] == 1 and view["page"] == 2 and view["recipe"] == 0 and view["metadataReady"] == 1,
                "Original founder Origin sheet was not preserved")
        view = pending["state"]["helixPokedex"]
        require(view["open"] == 1 and view["inspection"] == 1 and view["recipe"] == 65535 and view["metadataReady"] == 0,
                "Pending child page pretends CORAL has been born")
        for suffix in ("-native-list", "-native-search"):
            unique(label + suffix)
        languages.append("en-US" if language == 0 else "pt-BR")

    saved, loaded = unique("blocked-offline-saved"), unique("blocked-offline")
    require(saved["input_index"] < loaded["input_index"] and saved["state"].get("saved", 0) > 0
            and coral.shared.retained_state(saved["state"]) == coral.shared.retained_state(loaded["state"]),
            "Offline Save/Continue changed the founder or progress")
    between = [p[1] for p in commands[saved["input_index"] + 1:loaded["input_index"]]]
    require("disconnect" in between and "reset" in between and between.index("disconnect") < between.index("reset")
            and "connect" not in between and loaded["state"]["settings"]["available"] == 0,
            "Reload was not ordinary offline Save/Continue")
    replay, pending = unique("blocked-replay-locked-unchanged"), unique("blocked-offline-child-pending")
    origin = unique("blocked-offline-founder-origin")
    require(loaded["input_index"] < replay["input_index"] < origin["input_index"] < pending["input_index"],
            "Offline locked replay and sheet reopening are absent or out of order")
    for checkpoint in (replay, origin, pending):
        require(checkpoint["state"]["settings"]["available"] == 0
                and "connect" not in [p[1] for p in commands[loaded["input_index"]:checkpoint["input_index"]]],
                "Post-reload gameplay silently reconnected")
    require(origin["state"]["helixPokedex"]["page"] == 2 and origin["state"]["helixPokedex"]["recipe"] == 0
            and pending["state"]["helixPokedex"]["inspection"] == 1, "Offline native views differ")
    final = report["final_state"]
    require(final["locked"] == 0 and not final["helixPokedex"]["open"], "Final native controls remain locked")
    blocked_snapshot(final, source, package["native_mapping"])
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"]),
            "Final report does not match released native state")
    final_save, final_saved = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    blocked_snapshot(final_saved, source, package["native_mapping"])
    legacy_guard = verify_legacy_guard(directory, build, seed, source, inputs, commands, captures)
    return {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": "prepared-coral-blocked-in-opening", "directory": str(directory),
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "package_sha256": package["package_sha256"], "predecessor_package_sha256": predecessor,
            "seed": seed, "source_save_counter": source_save["counter"],
            "checkpoint_count": len(report["checkpoints"]) + (legacy_guard["checkpoint_count"] if legacy_guard else 0),
            "core_checkpoint_count": len(report["checkpoints"]), "legacy_signal_guard": legacy_guard,
            "report_sha256": digest(directory / "coral-blocked-report.json"), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "languages": languages, "founder_individual_id": package["native_mapping"][0]["individual_id"],
            "founder_xp": parent["experience"], "founder_birth_date": None,
            "cross_receipt": "absent", "new_individuals": 0, "new_parent_xp": 0,
            "original_genesis_52_bytes_unchanged": True, "quest_history_unchanged": True,
            "offline_reload_pairs": 1, "save_sha256": digest(directory / "emerald-hack.sav"),
            "save_slot": final_save["slot"], "save_counter": final_save["counter"],
            "diagnostics": report.get("diagnostics", []),
            "scope": "CORAL accepted content is prepared but birth remains unavailable. Native opening retention, locked explanation, pending sheet and offline replay only; future journey/birth unplayed."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("passed", "status", "checkpoint_count", "languages", "new_individuals", "new_parent_xp")}))


if __name__ == "__main__":
    main()
