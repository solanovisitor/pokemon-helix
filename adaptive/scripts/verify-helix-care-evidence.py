"""Read-only exact-ROM evidence for the optional first seedling watering.

The v13 verifier and public save adapter remain bound to their old allowlist.
This verifier establishes input/state/save facts; images need separate review.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import struct


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


utility = module("care_utility_evidence", "verify-helix-utility-evidence.py")
region, coral = utility.region, utility.coral
require, digest, read_json = utility.require, utility.digest, utility.read_json
preserved_snapshot, founder_mapping = utility.preserved_snapshot, utility.founder_mapping
VALID = {**{raw: (*value, 0) for raw, value in utility.VALID.items()},
         0x527F: (15, 2, 1), 0x529F: (15, 3, 1),
         0x52BF: (15, 2, 2), 0x52DF: (15, 3, 2)}
DESCRIPTOR = (1, 0x527F, 0x529F, 0x52BF, 0x52DF, 8, 9)
SEED_ACCEPTANCE = Path(__file__).resolve().parents[1] / "artifacts/helix-utility/acceptance-v13.json"
SEED_ACCEPTANCE_SHA256 = "bf09007a880e16a733595fe16f0edca0de40abee4753583ce348b4c101a8acd8"
SEEDS = {
    1579: "d052a7f5fabb64acb1e2093838b8e789224ef9fae3558cbcfc15bbdab2c88e1f",
    1580: "c3d9602ffdefc28f51285a05fbcf7cde2c6090305e1cf3a38dc017802332d9f0",
}


def progress(state):
    value = state.get("helixRegion")
    require(isinstance(value, dict) and type(value.get("raw")) is int and value["raw"] in VALID,
            "Unknown/missing persistent care receipt")
    expected = VALID[value["raw"]]
    require(all(type(value.get(key)) is int and value[key] == expected[index]
                for index, key in enumerate(("flags", "utility", "care"))),
            "Care/research/utility projection differs from raw saved receipt")
    return expected


def saved_progress(native, saved):
    offset, variable, size, version = native.layout("gHelixRegionSaveLayout", 4)
    require((variable, size, version) == (0x40FF, 2, 1), "Unsupported regional care save ABI")
    at = offset + (variable - 0x4000) * 2
    require(0 <= at <= len(saved["block1"]) - 2, "Care variable outside SaveBlock1")
    raw = struct.unpack_from("<H", saved["block1"], at)[0]
    require(raw in VALID, "Unknown saved care value")
    flags, site, care = VALID[raw]
    return {"raw": raw, "flags": flags, "utility": site, "care": care}


def legal_transition(before, after):
    old_research, old_site, old_care = progress(before)
    research, site, care = progress(after)
    require(old_research | research == research, "Regional research was erased or rewound")
    require(site in {0: (0, 1), 1: (1, 2, 3), 2: (2, 3), 3: (2, 3)}[old_site],
            "Care skipped the bench offer or erased an installation")
    require(care in (old_care, old_care + 1) and care <= 2,
            "Care skipped player acceptance, regressed or repeated completion")
    if care != old_care:
        require(old_research == research == 15 and old_site == site and site in (2, 3),
                "Care advance requires the same existing installed bench")


def utility_tiles(state):
    """Care changes no metatiles: exactly one solid trough remains installed."""
    require((state["group"], state["map"]) == (75, 0), "Utility cells require the loaded village")
    cells = state["helixRegion"].get("utility_tiles")
    require(isinstance(cells, list) and len(cells) == 2, "Missing read-only native utility tile cells")
    site = progress(state)[1]
    for value, active in zip(cells, (site == 2, site == 3)):
        require(type(value) is int and value & 0x3FF == (5 if active else 3)
                and (value >> 10) & 3 != 0, "Loaded village care/utility cell differs")
    return dict(zip(("wall", "reeds"), cells))


def native_choice(entry, build, phase, language):
    state = entry["state"]
    require(state["helixRegion"]["phase"] == phase
            and state["settings"]["language"] == language,
            "Expected care phase/language was not captured")
    require(any(task & ~1 == build["symbols"]["Task_HandleYesNoInput"] & ~1
                for task in state.get("tasks", [])), "Care choice lacks a native yes/no task")


def next_choice_input(entry, commands, button):
    """Allow nonmutating capture/release between the picture and native press."""
    start = entry["input_index"]
    for index in range(start + 1, min(len(commands), start + 33)):
        parts = commands[index]
        if parts[1] in ("capture", "release"):
            continue
        require(parts[1:3] == ["press", button], "Captured care choice was not answered with " + button)
        return index
    raise ValueError("Captured care choice has no bounded native answer")


def cleared_title_start(inputs, commands, index, build, previous):
    """Recognize one bracketed START snapshot while native title initializes.

    This is an observer transient, not a saved care receipt. It cannot waive a
    capture or any loaded-state/identity/reward difference, and must immediately
    restore the pre-reset receipt on the next native A input.
    """
    try:
        title = build.get("symbols", {}).get("CB2_InitAuroraTitleScreen")
        if (type(title) is not int or not 0x08000000 <= (title & ~1) < 0x0A000000
                or not 0 < index < len(inputs) - 1
                or commands[index - 1][1] != "reset"
                or commands[index][1:3] != ["press", "START"]
                or commands[index + 1][1:3] != ["press", "A"]):
            return False
        state, following = inputs[index]["state"], inputs[index + 1]["state"]
        value = state.get("helixRegion", {})
        if (progress(state) != (0, 0, 0) or state.get("callback2", 0) & ~1 != title & ~1
                or any(type(state.get(key)) is not int or state[key] != 0
                       for key in ("quest", "group", "map", "script", "locked"))
                or any(type(value.get(key)) is not int or value[key] != 0
                       for key in ("phase", "state", "inspection", "recipe", "view_raw", "view_utility", "view_care"))
                or state.get("tasks") != []
                or state.get("helix", {}).get("raw") != "00" * 52
                or state.get("helixCross", {}).get("raw") != "00" * 20
                or state.get("companion", {}).get("party") != []
                or state.get("companion", {}).get("boxed") != []
                or state.get("companion", {}).get("trainer_id") != 0):
            return False
        return (progress(following) == progress(previous)
                and coral.shared.retained_state(following) == coral.shared.retained_state(previous)
                and region.retained_facts(following) == region.retained_facts(previous))
    except (KeyError, TypeError, ValueError):
        return False


def input_progress(inputs, commands, start, build):
    """Check every observed receipt, including unsaved facts between pictures."""
    previous, previous_index, advances, changes, reset_expected = None, None, [], [], None
    for index in range(start, len(inputs)):
        state = inputs[index]["state"]
        if commands[index][1] == "reset":
            require(previous is not None, "Native reset lacks its preceding care state")
            # mGBA may report a cleared view or no view during reset itself.
            # Neither is a new gameplay receipt; the next observation must
            # restore the exact previous receipt, independently of save checks.
            reset_expected = progress(previous)
            require(state.get("helixRegion") is None or progress(state) in ((0, 0, 0), reset_expected),
                    "Native reset contains an unexpected care receipt")
            continue
        require(state.get("helixRegion") is not None, "Missing care observation outside native reset")
        current = progress(state)
        if reset_expected is not None:
            if cleared_title_start(inputs, commands, index, build, previous):
                continue
            require(current == reset_expected, "Native Continue did not restore the pre-reset care receipt")
            reset_expected = None
        if previous is not None:
            legal_transition(previous, state)
            old = progress(previous)
            if old != current:
                require(commands[index][1:3] == ["press", "A"],
                        "Care/bench receipt changed outside a native affirmative input")
                phase = 37 if current[2] == 1 and old[2] == 0 else 40 if current[2] == 2 and old[2] == 1 else 30
                require(previous["helixRegion"]["phase"] == phase
                        and any(task & ~1 == build["symbols"]["Task_HandleYesNoInput"] & ~1
                                for task in previous.get("tasks", [])),
                        "Care/bench receipt changed without the preceding native choice")
                changes.append({"input_index": index, "before": list(old), "after": list(current),
                                "choice_input_index": previous_index})
                if current[2] != old[2]:
                    advances.append(changes[-1])
        previous, previous_index = state, index
    require(reset_expected is None, "Input history ends before native Continue restored care")
    require([item["after"][2] for item in advances] == [1, 2],
            "Input history must contain exactly one acceptance and one completion")
    return changes


def verify(directory):
    directory = directory.resolve()
    build, run, seed, report = (read_json(directory / name) for name in
                               ("build.json", "run.json", "seed.json", "care-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-companion-seedling-care"
            and report.get("status") == "passed-state-assertions", "Care route is incomplete")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}
            and not Path(seed["path"]).resolve().is_relative_to(directory)
            and digest(seed["path"]) == seed["sha256"], "Separate immutable copied v13 predecessor required")
    require(digest(SEED_ACCEPTANCE) == SEED_ACCEPTANCE_SHA256, "Accepted v13 predecessor record changed")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Care report/build differs: " + key)
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played fixture ROM differs")
    coral.birth.stopped_processes(run)
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Retained native package differs")
    native = coral.NativeSave(build)
    predecessor = coral.native_bindings(native, package)
    require(struct.unpack("<5H", native.read("gHelixUtilityDescriptor", 10)) == (1, 0x521F, 0x523F, 0x525F, 6),
            "Compiled predecessor utility descriptor changed")
    require(struct.unpack("<7H", native.read("gHelixCareDescriptor", 14)) == DESCRIPTOR,
            "Compiled care descriptor differs from the new bounded activity")
    require(native.layout("gHelixCrossAdmissionReleased", 1) == (0,), "Care ROM enables CORAL admission")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)

    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated required care capture: " + label)
        return indexed[label][0]

    initial = unique("care-seed-loaded")
    first = initial["state"]
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    source["helixRegion"] = saved_progress(native, source_save)
    require(bytes.fromhex(source["helix"]["raw"])[16:48].hex() in (predecessor, package["package_sha256"]),
            "Source seed lacks explicit compatible individual package binding")
    require(progress(source) == progress(first) == (15, 3, 0)
            and first["quest"] == source["quest"] == 3, "Care requires the real completed v13 hedge seed")
    founder = founder_mapping(source, package["native_mapping"])
    require(seed["sha256"] == SEEDS[founder["species"]], "Care source is not its accepted final v13 save")
    preserved_snapshot(first, source, package["native_mapping"])
    require(all(first["companion"][area] == source["companion"][area] for area in ("party", "boxed")),
            "Continue changed retained source party/PC")
    language, completed_site = (1, 3) if founder["species"] == 1580 else (0, 2)
    final_site = 5 - completed_site
    required = {
        "care-not-started-unchanged": (15, 3, 0), "care-offer-cancelled": (15, 3, 0),
        "care-started": (15, 3, 1), "care-cancelled-preview": (15, 3, 1),
        "care-cancelled-effect": (15, 3, 1), "care-pending-relocated": (15, 2, 1),
        "care-completed": (15, completed_site, 2),
        "care-relocated-after-complete": (15, final_site, 2),
        "care-bench-replay-unchanged": (15, final_site, 2),
        "care-resident-replay-unchanged": (15, final_site, 2),
    }
    order = []
    for label, expected in required.items():
        item = unique(label)
        require(progress(item["state"]) == expected, "Care phase differs at " + label)
        order.append(item["input_index"])
    require(order == sorted(order), "Care acceptance/cancellation/continuation/replay is out of order")
    previous, tile_proofs = first, []
    for entry in report["checkpoints"]:
        state = entry["state"]
        preserved_snapshot(state, source, package["native_mapping"])
        legal_transition(previous, state)
        previous = state
        if (state["group"], state["map"]) == (75, 0):
            tile_proofs.append({"name": entry["name"], "tiles": utility_tiles(state)})
    choice_specs = (("care-offer-cancel-choice", 37, "B"), ("care-offer-accept-choice", 37, "A"),
                    ("care-cancel-preview-try-choice", 45, "B"),
                    ("care-cancel-effect-try-choice", 45, "A"),
                    ("care-cancel-effect-effect-choice", 40, "B"),
                    ("care-complete-try-choice", 45, "A"), ("care-complete-effect-choice", 40, "A"))
    answers = {}
    for label, phase, button in choice_specs:
        item = unique(label)
        native_choice(item, build, phase, language)
        answers[label] = next_choice_input(item, commands, button)
    for prefix in ("care-cancel-effect-effect-choice-explanation-", "care-complete-effect-choice-explanation-"):
        require(any(entry["state"]["helixRegion"]["phase"] == 39
                    and entry["state"]["helixRegion"]["recipe"] == (2 if language else 1)
                    and entry["state"]["settings"]["language"] == language
                    for label, entries in indexed.items() if label.startswith(prefix) for entry in entries),
                "Existing founder trait preview was not captured: " + prefix)
    changes = input_progress(inputs, commands, initial["input_index"], build)
    advances = [item for item in changes if item["before"][2] != item["after"][2]]
    require([item["input_index"] for item in advances] ==
            [answers["care-offer-accept-choice"], answers["care-complete-effect-choice"]],
            "Care effects do not bind the actual captured player confirmations")
    child = package["native_mapping"][3]
    for entry in inputs:
        state = entry["state"]
        require(not any(mon.get("species") == child["species"] or mon.get("personality") == child["personality"]
                        for area in ("party", "boxed") for mon in state.get("companion", {}).get(area, [])),
                "Input history includes CORAL admission")
        require((state.get("helixCross") or {}).get("raw") in (None, "00" * 20),
                "Input history includes a birth or reward receipt")
    reloads, maps, phases, counters = [], set(), set(), [source_save["counter"]]
    for item in report.get("ordinary_saves", []):
        label = item["label"]
        require(label not in [entry["label"] for entry in reloads], "Duplicate ordinary-save proof")
        loaded = region.ordinary_offline_reload(indexed, commands, label)
        path = Path(item["path"]).resolve()
        require(path.is_relative_to(directory / "save-checkpoints") and digest(path) == item["sha256"],
                "Missing/changed/out-of-run ordinary save copy")
        saved, snapshot = coral.saved_snapshot(native, path, loaded["state"])
        snapshot["helixRegion"] = saved_progress(native, saved)
        preserved_snapshot(snapshot, source, package["native_mapping"])
        require(progress(snapshot) == progress(loaded["state"])
                and snapshot["helixRegion"]["raw"] == item["research_raw"]
                and all(snapshot["companion"][area] == loaded["state"]["companion"][area] for area in ("party", "boxed")),
                "Archived care save differs from its offline loaded state")
        x, y, group, map_number = struct.unpack_from("<HHBB", saved["block1"])
        location = [group, map_number, x, y]
        require(location == item["location"] == [loaded["state"][key] for key in ("group", "map", "x", "y")],
                "Archived care save differs from its exact native location")
        maps.add((group, map_number)); phases.add(progress(snapshot)); counters.append(saved["counter"])
        reloads.append({"label": label, "path": str(path), "sha256": item["sha256"],
                        "save_counter": saved["counter"], "location": location,
                        "research": 15, "utility": progress(snapshot)[1], "care": progress(snapshot)[2]})
    require(set(region.MAPS.values()) <= maps, "Every regional map requires offline Save/Continue")
    require({(15, 3, 0), (15, 3, 1), (15, 2, 1), (15, 2, 2), (15, 3, 2)} <= phases,
            "Initial care, acceptance, pending relocation, completion and completed relocation require offline saves")
    require(all(a < b for a, b in zip(counters, counters[1:])), "Native save counters did not advance")
    for name, corners in {"village": ((2, 2), (29, 2), (2, 25), (29, 25)),
                          "trail": ((2, 2), (21, 2), (2, 29), (21, 29)),
                          "post": ((1, 3), (10, 3), (1, 8), (10, 8))}.items():
        for label, point in [(name + "-perimeter-" + str(i), point) for i, point in enumerate(corners, 1)] + [
                (name + "-collision-west", corners[0]), (name + "-collision-east", corners[1])]:
            state = unique(label)["state"]
            require((state["group"], state["map"]) == region.MAPS[name] and (state["x"], state["y"]) == point,
                    "Perimeter/collision differs: " + label)
    for label in ("village-sign-south-unchanged", "village-sign-north-unchanged",
                  "first-hybrid-summary", "first-hybrid-summary-stats"):
        unique(label)
    require(any(progress(item["state"]) == (15, final_site, 2)
                and (item["state"]["group"], item["state"]["map"], item["state"]["x"], item["state"]["y"]) == (2, 5, 6, 10)
                for item in indexed.get("region-laboratory-returned", [])), "Completed care never returned through the laboratory doorway")
    for prefix, care in (("care-pending", 1), ("care-complete", 2)):
        for site, point in (("wall", (8, 9)), ("reeds", (6, 20))):
            state = unique(prefix + "-" + site + "-collision")["state"]
            require(progress(state)[2] == care and (state["group"], state["map"]) == (75, 0)
                    and (state["x"], state["y"]) == point, "Bench/marker collision was not retained")
    for prefix, care in (("care-before", 0), ("care-after", 2)):
        require(progress(unique(prefix + "-locked-unchanged")["state"])[2] == care,
                "Blocked CORAL check does not bracket care")
        view = unique(prefix + "-child-pending")["state"]["helixPokedex"]
        require(view["open"] == view["inspection"] == 1 and view["recipe"] == 65535 and view["metadataReady"] == 0,
                "Pending CORAL sheet pretends a child exists")
        require(any(item["state"]["roster"]["script_result"] == 9 for label, items in indexed.items()
                    if label.startswith(prefix + "-locked-page-") for item in items), "Blocked incubator status absent")
        for suffix in ("-native-list", "-native-search", "-founder-origin"):
            unique(prefix + suffix)
    instructions = unique("care-pending-instructions-unchanged")
    pages = [item for label, entries in indexed.items()
             if label.startswith("care-pending-instructions-page-") for item in entries]
    require(len(pages) >= 2 and len({item["name"] for item in pages}) == len(pages)
            and progress(instructions["state"])[2] == 1
            and instructions["state"]["helixRegion"]["phase"] == 38,
            "Pending care lacks the complete read-only continuation instructions")
    require(all(progress(item["state"])[2] == 1
                and item["state"]["helixRegion"]["phase"] == 38
                and item["state"]["settings"]["language"] == language
                and unique("care-pending-relocated")["input_index"] < item["input_index"] < instructions["input_index"]
                for item in pages), "Pending continuation pages are not captured before the PC route")
    pc_start = unique("notes-founder-boxed" if founder["species"] == 1579 else "utility-pc-empty-box")
    require(instructions["input_index"] < pc_start["input_index"],
            "Pending continuation instructions were not captured before PC inspection")
    if founder["species"] == 1579:
        boxed, withdrawn = unique("notes-founder-boxed"), unique("notes-founder-withdrawn")
        require(boxed["input_index"] < withdrawn["input_index"]
                and progress(boxed["state"])[2] == progress(withdrawn["state"])[2] == 1
                and coral.find_individual(boxed["state"], founder)["box"] >= 0
                and coral.find_individual(withdrawn["state"], founder)["box"] == -1,
                "Ordinary NAUTIL PC transfer during pending care absent")
        unavailable = unique("care-boxed-unavailable-unchanged")
        boxed_reload = unique("care-boxed-offline")
        require(any(item["label"] == "care-boxed-offline" for item in reloads)
                and boxed["input_index"] < boxed_reload["input_index"] < unavailable["input_index"]
                and progress(boxed_reload["state"])[2] == 1
                and coral.find_individual(boxed_reload["state"], founder)["box"] >= 0,
                "NAUTIL pending care lacks an ordinary offline Continue while boxed")
        require(boxed["input_index"] < unavailable["input_index"] < withdrawn["input_index"]
                and progress(unavailable["state"])[2] == 1
                and coral.find_individual(unavailable["state"], founder)["box"] >= 0,
                "Boxed founder care refusal was not retained between ordinary deposit/withdrawal")
        pc_scope = "ordinary NAUTIL deposit/withdrawal during pending care; retained Wingull preserved"
    else:
        empty = unique("utility-pc-empty-box")["state"]["companion"]
        refused = unique("utility-pc-last-founder-feedback")["state"]["companion"]
        require(empty["storage_option"] == 2 and not empty["boxed"]
                and len(refused["party"]) == 1 and not refused["boxed"]
                and any(task & ~1 == build["symbols"]["Task_PCMainMenu"] & ~1
                        for task in unique("utility-pc-last-founder-feedback")["state"]["tasks"]),
                "FERRO PC evidence is not empty withdrawal and native last-party refusal")
        unique("utility-pc-last-founder-retained")
        pc_scope = "FERRO remains sole owned individual; empty box and native last-party refusal inspected"
    final = report["final_state"]
    require(final["locked"] == final["script"] == 0 and not final["helixPokedex"]["open"]
            and final["callback2"] & ~1 == build["symbols"]["CB2_Overworld"] & ~1
            and progress(final) == (15, final_site, 2), "Care did not end with native field controls")
    preserved_snapshot(final, source, package["native_mapping"])
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"])
            and progress(inputs[-1]["state"]) == progress(final), "Released final state differs from report")
    final_save, saved_final = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    saved_final["helixRegion"] = saved_progress(native, final_save)
    preserved_snapshot(saved_final, source, package["native_mapping"])
    require(progress(saved_final) == progress(final) and all(final["companion"][area] == saved_final["companion"][area]
                                                            for area in ("party", "boxed")),
            "Final ordinary care save differs from played state")
    x, y, group, map_number = struct.unpack_from("<HHBB", final_save["block1"])
    require([group, map_number, x, y] == [final[key] for key in ("group", "map", "x", "y")]
            and final_save["counter"] == counters[-1]
            and digest(directory / "emerald-hack.sav") == reloads[-1]["sha256"], "Final ordinary save binding differs")
    return {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "directory": str(directory), "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "source_identity_sha256": build["source_identity_sha256"], "package_sha256": package["package_sha256"],
            "seed": seed, "source_acceptance_sha256": SEED_ACCEPTANCE_SHA256,
            "source_save_counter": source_save["counter"], "founder_species": founder["species"],
            "checkpoints": len(report["checkpoints"]), "input_commands": len(inputs),
            "report_sha256": digest(directory / "care-report.json"), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "ordinary_saves": reloads, "final_save_counter": final_save["counter"],
            "final_save_sha256": digest(directory / "emerald-hack.sav"), "research": 15,
            "utility": final_site, "care": 2, "care_descriptor": list(DESCRIPTOR), "native_receipt_changes": changes,
            "new_individuals": 0, "new_parent_xp": 0, "coral": "blocked-before-and-after", "pc_scope": pc_scope,
            "native_utility_tile_captures": tile_proofs,
            "captured_languages": sorted({item["state"]["settings"]["language"] for item in report["checkpoints"]}),
            "diagnostics": report.get("diagnostics", []),
            "scope": "New activity pin and exact native inputs/screenshots/decoded saves; geography package v4 remains unchanged. Visual acceptance is separate."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"schema_version": 1, "passed": True, "runs": [verify(path) for path in args.directories]}
    if len(result["runs"]) > 1:
        require({r["founder_species"] for r in result["runs"]} == {1579, 1580}, "Combined care evidence requires both founders")
        require(len({r["rom_sha256"] for r in result["runs"]}) == 1, "Combined care evidence requires the same ROM")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": True, "runs": len(result["runs"]),
                      "checkpoints": sum(r["checkpoints"] for r in result["runs"])}))


if __name__ == "__main__":
    main()
