#!/usr/bin/env python3
"""Independent exact-ROM quest receipt/input/save checks; visuals stay separate."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import struct
import zlib


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


care = module("quest_care_evidence", "verify-helix-care-evidence.py")
coral, region = care.coral, care.region
require, digest, read_json = care.require, care.digest, care.read_json
ROOT = Path(__file__).resolve().parents[1]
SEED_ACCEPTANCE = ROOT / "artifacts/helix-care/acceptance-v14.json"
SEED_ACCEPTANCE_SHA256 = "6fdd506c7e5f485a865659341379dde504fde247ebe5b2451a7075ab5d61b6c0"
SEEDS = {1579: "741b544d51b1deccefd060e3f79e0b7aa32a55bd8b3432d4b6d4b78ddc08e8ec",
         1580: "47c3d890431d36d31471a09a0ec8280ea655d2f523ae3a4b5d9087008b4bd1f6"}
DESCRIPTOR = (1, 0x5000, 0xFE00, 0x20, 16, 2)
VIEW_FIELDS = ("raw", "stage", "clues", "hypothesis", "method", "resolution",
               "prepared", "phase", "menu", "inspection", "recipe")


def decode_word(raw, recipe=None):
    """Independent packed receipt decoder, without importing quest implementation."""
    require(type(raw) is int and 0 <= raw <= 65535, "Quest word must be an exact u16")
    require(recipe is None or type(recipe) is int and recipe in (1, 2), "Unsupported founder recipe")
    if raw == 0:
        return {"raw": 0, "stage": 0, "accepted": False, "clues": 0,
                "hypothesis": 0, "method": 0, "resolution": 0}
    require(raw & 0xFE00 == 0x5000, "Unknown quest signature; preserve and refuse")
    clues, hypothesis, method, resolution = raw & 7, (raw >> 3) & 3, (raw >> 5) & 3, (raw >> 7) & 3
    require(max(hypothesis, method, resolution) <= 2, "Unsupported quest enum")
    require(not method or clues & 3 == 3, "Quest finding lacks both physical clues")
    require(not resolution or method, "Quest resolution lacks a performed method")
    require(recipe is None or method in (0, recipe), "Quest method belongs to another founder")
    return {"raw": raw, "stage": 3 if resolution else 2 if method else 1,
            "accepted": True, "clues": clues, "hypothesis": hypothesis,
            "method": method, "resolution": resolution}


def quest(state, recipe=None):
    value = state.get("helixQuest")
    require(isinstance(value, dict), "Missing native quest observation")
    # Native raw is read directly from save RAM. The separately exported debug
    # view may be stale after Continue; only an active menu establishes its view.
    return decode_word(value.get("raw"), recipe)


def native_contract(native):
    layout = native.layout("gHelixQuestSaveLayout", 4)
    require(layout == (4720, 0x20, 2, 2), "Quest storage must retain audited v14 flags geometry")
    descriptor = struct.unpack("<6H", native.read("gHelixQuestDescriptor", 12))
    require(descriptor == DESCRIPTOR, "Compiled quest descriptor differs")
    require(struct.unpack("<7H", native.read("gHelixCareDescriptor", 14)) == care.DESCRIPTOR,
            "Compiled care receipt changed")
    require(native.layout("gHelixCrossAdmissionReleased", 1) == (0,), "Quest enables CORAL admission")
    return layout, descriptor


def saved_quest(native, saved, recipe=None):
    offset, first_flag, size, version = native.layout("gHelixQuestSaveLayout", 4)
    require((offset, first_flag, size, version) == (4720, 0x20, 2, 2), "Unknown flags save ABI")
    at = offset + first_flag // 8
    require(0 <= at <= len(saved["block1"]) - size, "Quest receipt outside SaveBlock1")
    return decode_word(struct.unpack_from("<H", saved["block1"], at)[0], recipe)


def legal_transition(before, after):
    """One explicit authored fact can change at a time; old facts never disappear."""
    old, new = quest(before), quest(after)
    if old == new:
        return None
    require(not old["resolution"], "Completed quest was rewritten")
    if not old["accepted"]:
        require(new["raw"] == 0x5000, "Quest skipped explicit acceptance")
        return "accept"
    require(new["accepted"], "Quest acceptance erased")
    fields = [key for key in ("clues", "hypothesis", "method", "resolution") if old[key] != new[key]]
    require(len(fields) == 1, "Quest combined unrelated effects")
    field = fields[0]
    if field == "clues":
        delta = old["clues"] ^ new["clues"]
        require(old["clues"] | new["clues"] == new["clues"] and delta in (1, 2, 4),
                "Quest erased clues or invented multiple observations")
        return {1: "scratches", 2: "reference", 4: "guide"}[delta]
    if field == "hypothesis":
        require(not old["method"] and new["hypothesis"] in (1, 2),
                "Quest changed a hypothesis after confirmation or cleared it")
        return "hypothesis"
    if field == "method":
        require(old["method"] == 0 and new["method"] in (1, 2), "Quest repeated or changed its method")
        return "observe"
    require(old["resolution"] == 0 and new["resolution"] in (1, 2), "Invalid resolution transition")
    return "resolve"


def active_choice(state, build, *, recipe, language, menu=None, yes_no=False):
    current = quest(state, recipe)
    view = state["helixQuest"]
    require(view.get("view_raw", view.get("raw")) == current["raw"]
            and all(type(view.get(key)) is int and view[key] == current[key]
                    for key in ("stage", "clues", "hypothesis", "method", "resolution")),
            "Active quest menu view differs from actual saved receipt")
    require(state["settings"]["language"] == language, "Native quest choice language differs")
    symbol = "Task_HandleYesNoInput" if yes_no else "Task_HandleMultichoiceInput"
    require(any(task & ~1 == build["symbols"][symbol] & ~1 for task in state.get("tasks", [])),
            "Quest choice lacks the native menu input task")
    if menu is not None:
        require(view.get("menu") == menu, "Quest choice uses the wrong authored menu")


def next_answer(entry, commands, button):
    start = entry["input_index"]
    for index in range(start + 1, min(len(commands), start + 33)):
        parts = commands[index]
        if parts[1] in ("capture", "release") or parts[1:3] in (
                ["press", "UP"], ["press", "DOWN"]):
            continue
        require(parts[1:3] == ["press", button], "Captured quest menu lacks its expected player answer")
        return index
    raise ValueError("Quest menu was not answered in the bounded input window")


def effect_input(before, after, command, build, recipe, language):
    effect = legal_transition(before, after)
    if effect is None:
        return None
    require(command[1:3] == ["press", "A"], "Quest changed outside explicit native A input")
    menu = {"scratches": 3, "reference": 2, "guide": 1,
            "hypothesis": 5, "observe": 4, "resolve": 6}.get(effect)
    active_choice(before, build, recipe=recipe, language=language,
                  menu=menu, yes_no=effect == "accept")
    place = (75, 2) if effect == "reference" else (75, 0)
    point = (6, 3) if effect == "reference" else (14, 24) if effect in (
        "accept", "guide", "hypothesis") else (18, 3)
    require((before["group"], before["map"]) == place
            and abs(before["x"] - point[0]) + abs(before["y"] - point[1]) == 1,
            "Quest effect was performed remotely from its authored interaction")
    if effect in ("observe", "resolve"):
        require(before["helixQuest"].get("inspection") == 1
                and before["helixQuest"].get("recipe") == recipe,
                "Physical quest effect lacks the original healthy founder")
    if effect == "observe":
        require(before["helixQuest"].get("prepared") == recipe,
                "Quest observation skipped physical preparation")
    return effect


def captured_pages(indexed, *, start, stop, phases, language, recipe):
    """Require ordered native text captures within the relevant player interaction."""
    cursor, evidence = start, []
    for phase in phases:
        candidates = [entry for entries in indexed.values() for entry in entries
                      if cursor < entry["input_index"] < stop
                      and entry["state"].get("helixQuest", {}).get("phase") == phase
                      and type(entry["state"].get("script")) is int
                      and 0x08000000 <= entry["state"]["script"] < 0x0A000000
                      and entry["state"].get("locked") == 1
                      and entry["state"].get("settings", {}).get("language") == language]
        require(candidates, "Missing ordered native quest text phase: " + str(phase))
        entry = min(candidates, key=lambda value: value["input_index"])
        view = entry["state"]["helixQuest"]
        if phase == 27:
            require(view.get("prepared") == view.get("recipe") == recipe
                    and view.get("inspection") == 1, "Preparation text lacks matching founder hold")
        if phase == 28:
            require(quest(entry["state"], recipe)["method"] == recipe,
                    "Finding text claims an unperformed method")
        if phase == 29:
            require(quest(entry["state"], recipe)["resolution"] != 0,
                    "Result text claims an unselected solution")
        cursor = entry["input_index"]
        evidence.append({"input_index": cursor, "phase": phase, "name": entry["name"]})
    return evidence


def map_load_snapshot(inputs, commands, index, build, previous):
    """One uncaptured torn read while Emerald relocates save blocks on a warp.

    CB2_LoadMap2 calls MoveSaveBlocks_ResetHeap through DoMapLoadLoop. The frame
    observer can see the new pointers before the saved bytes have been copied.
    Only invalid-CRC save bytes or invalid-checksum boxed bytes are eligible,
    bracketed by unchanged valid records, party/PC, quest and care. No result or
    capture is waived. The storage-only case preserves every other field.
    """
    try:
        if not 0 < index < len(inputs) - 1 or commands[index][1:3] not in (
                ["press", "UP"], ["press", "DOWN"], ["press", "LEFT"], ["press", "RIGHT"]):
            return False
        loading, overworld = (build["symbols"][name] & ~1 for name in ("CB2_LoadMap2", "CB2_Overworld"))
        current, following = inputs[index]["state"], inputs[index + 1]["state"]
        if (not 0x08000000 <= loading < 0x0A000000
                or current.get("callback2", 0) & ~1 != loading
                or any(neighbor.get("callback2", 0) & ~1 != overworld for neighbor in (previous, following))
                or current.get("tasks") != [] or current.get("script") != 0 or current.get("locked") != 0
                or (previous["group"], previous["map"]) == (following["group"], following["map"])):
            return False
        raw = bytes.fromhex(current["helix"]["raw"])
        if len(raw) != 52:
            return False
        left, right = (coral.shared.retained_state(neighbor) for neighbor in (previous, following))
        left.pop("location"); right.pop("location")
        restored = (left == right and region.retained_facts(previous) == region.retained_facts(following)
                and quest(previous) == quest(following)
                and care.progress(previous) == care.progress(following)
                and {k: v for k, v in current["helixQuest"].items() if k != "raw"}
                    == {k: v for k, v in previous["helixQuest"].items() if k != "raw"})
        if not restored:
            return False
        if zlib.crc32(raw[:48]) != struct.unpack_from("<I", raw, 48)[0]:
            # The invalid relocated block also contains location; neither zero
            # nor garbage coordinates can be treated as a real map arrival.
            return (current["helixQuest"]["raw"] == 0
                    and (current["helixRegion"]["raw"] not in care.VALID
                         or current["helixRegion"]["raw"] == 0
                         and [current.get(key) for key in ("group", "map", "x", "y")] == [0, 0, 0, 0]))
        intermediate = coral.shared.retained_state(current)
        intermediate.pop("location"); intermediate.pop("boxed"); left.pop("boxed")
        boxed = current["companion"]["boxed"]
        return (boxed and all(mon.get("checksum_valid") is False for mon in boxed)
                and intermediate == left
                and current["companion"]["trainer_id"] == previous["companion"]["trainer_id"]
                and current["helixCross"] == previous["helixCross"]
                and quest(current) == quest(previous) and care.progress(current) == care.progress(previous)
                and (current["group"], current["map"]) == (following["group"], following["map"])
                and abs(current["x"] - following["x"]) + abs(current["y"] - following["y"]) <= 1)
    except (KeyError, TypeError, ValueError, struct.error):
        return False


def verify(directory):
    directory = directory.resolve()
    build, run, seed, report = (read_json(directory / name) for name in
        ("build.json", "run.json", "seed.json", "quest-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-wayward-sign-native"
            and report.get("status") == "passed-state-assertions", "Native quest route is incomplete")
    require(type(report.get("language")) is int and report["language"] in (0, 1)
            and report.get("solution") in ("lock", "split"), "Invalid native route selection")
    language, solution = report["language"], 1 if report["solution"] == "lock" else 2
    require(digest(SEED_ACCEPTANCE) == SEED_ACCEPTANCE_SHA256, "Accepted v14 predecessor changed")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}
            and not Path(seed["path"]).resolve().is_relative_to(directory)
            and digest(seed["path"]) == seed["sha256"], "Immutable separate copied v14 seed required")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256", "source_identity_sha256"):
        require(report.get(key) == build[key], "Quest report/build binding differs: " + key)
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played quest ROM differs")
    coral.birth.stopped_processes(run)
    native = coral.NativeSave(build)
    native_contract(native)
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"]
            == "0c6a6c3ab374e1731aab4cf9b0fe87e9e548236ec5798c327a901d168e3b8dc6",
            "Accepted individual package changed")
    coral.native_bindings(native, package)
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)

    def unique(label, predicate=lambda entry: True):
        entries = [entry for entry in indexed.get(label, []) if predicate(entry)]
        require(len(entries) == 1, "Missing/repeated required quest checkpoint: " + label)
        return entries[0]

    initial = unique("quest-seed-loaded")
    first = initial["state"]
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    source["helixRegion"] = care.saved_progress(native, source_save)
    source["helixQuest"] = saved_quest(native, source_save)
    founder = care.founder_mapping(source, package["native_mapping"])
    recipe = 1 if founder["species"] == 1579 else 2
    require(seed["sha256"] == SEEDS[founder["species"]], "Quest seed is not accepted final v14")
    require(quest(source)["raw"] == quest(first)["raw"] == 0
            and care.progress(source) == care.progress(first)
            and care.progress(source)[0] == 15 and care.progress(source)[2] == 2,
            "Quest seed is not untouched completed care")
    preserved = lambda state: care.preserved_snapshot(state, source, package["native_mapping"])
    preserved(first)
    require(all(first["companion"][area] == source["companion"][area] for area in ("party", "boxed")),
            "Native seed Continue changed party/PC")
    retained_raw = source["helixRegion"]["raw"]
    tile_proofs = []
    for entry in report["checkpoints"]:
        state = entry["state"]
        preserved(state)
        quest(state, recipe)
        require(state["helixRegion"]["raw"] == retained_raw, "Quest altered care, research or utility")
        if (state["group"], state["map"]) == (75, 0):
            tile_proofs.append({"name": entry["name"], "tiles": care.utility_tiles(state)})
    zero = unique("quest-declined-unchanged")
    require(quest(zero["state"])["raw"] == 0, "Decline silently accepted quest")
    scratch_early = unique("quest-scratches", lambda c: quest(c["state"])["raw"] == 0)
    accepted = unique("quest-accepted")
    require(zero["input_index"] < scratch_early["input_index"] < accepted["input_index"]
            and quest(accepted["state"])["raw"] == 0x5000,
            "Exploration or offer attributed progress before acceptance")
    scratch = unique("quest-scratches", lambda c: quest(c["state"])["accepted"])
    reference = unique("quest-reference")
    require(quest(scratch["state"])["clues"] & 1 and quest(reference["state"])["clues"] & 2,
            "Both physical clues were not recorded")
    cancelled = unique("quest-prepare-cancelled")
    found = unique("quest-observed")
    pending = unique("quest-solution-cancelled")
    resolved = unique("quest-resolved")
    require(quest(cancelled["state"])["method"] == 0
            and cancelled["state"]["helixQuest"]["prepared"] == 0
            and quest(found["state"], recipe)["method"] == recipe
            and quest(pending["state"])["resolution"] == 0
            and quest(resolved["state"])["resolution"] == solution,
            "Cancellation, founder method or selected solution differs")
    require(max(scratch["input_index"], reference["input_index"]) < cancelled["input_index"]
            < found["input_index"] < pending["input_index"] < resolved["input_index"],
            "Quest discovery/decision sequence is not connected")
    final_raw = quest(resolved["state"])["raw"]
    for label in ("quest-replay-unchanged", "quest-guide-replay", "quest-post-replay"):
        replay = unique(label)
        require(replay["input_index"] > resolved["input_index"]
                and quest(replay["state"])["raw"] == final_raw, "Quest replay changed its result")
    # Bind actual menu captures to subsequent B/A input, independent of report assertions.
    answer_indices = {}
    for label, before_index, menu, yes_no, button in (
            ("quest-offer-choice", accepted["input_index"], None, True, "A"),
            ("quest-observation-choice", cancelled["input_index"], 4, False, "B"),
            ("quest-observation-choice", found["input_index"], 4, False, "A"),
            ("quest-solution-choice", pending["input_index"], 6, False, "B"),
            ("quest-solution-choice", resolved["input_index"], 6, False, "A")):
        entries = [c for c in indexed.get(label, []) if c["input_index"] < before_index]
        require(entries, "Missing native menu capture: " + label)
        entry = max(entries, key=lambda c: c["input_index"])
        active_choice(entry["state"], build, recipe=recipe, language=language, menu=menu, yes_no=yes_no)
        answer_indices[(label, button)] = next_answer(entry, commands, button)
    early_offer = min(indexed.get("quest-offer-choice", []), key=lambda c: c["input_index"])
    active_choice(early_offer["state"], build, recipe=recipe, language=language, yes_no=True)
    require(next_answer(early_offer, commands, "B") < zero["input_index"], "Offer refusal lacks native B")
    text_proofs = []
    for start, stop, phases in (
            (max(scratch["input_index"], reference["input_index"]), cancelled["input_index"], (27,)),
            (cancelled["input_index"], found["input_index"], (27, 28)),
            (found["input_index"], answer_indices[("quest-solution-choice", "B")], (16, 17, 18)),
            (pending["input_index"], answer_indices[("quest-solution-choice", "A")], (16, 17, 18)),
            (answer_indices[("quest-solution-choice", "A")] - 1, resolved["input_index"], (29,))):
        text_proofs.extend(captured_pages(indexed, start=start, stop=stop, phases=phases,
                                         language=language, recipe=recipe))
    changes, relocation_snapshots, previous, reset_expected = [], [], first, None
    for index in range(initial["input_index"] + 1, len(inputs)):
        state = inputs[index]["state"]
        if commands[index][1] == "reset":
            reset_expected = quest(previous)["raw"]
            require(state.get("helixQuest") is None or quest(state)["raw"] in (0, reset_expected),
                    "Reset introduced an unrelated quest receipt")
            continue
        if reset_expected is not None:
            if care.cleared_title_start(inputs, commands, index, build, previous):
                require(quest(state)["raw"] == 0, "Cleared title snapshot has quest progress")
                continue
            require(quest(state, recipe)["raw"] == reset_expected, "Continue lost or invented quest progress")
            reset_expected = None
        if map_load_snapshot(inputs, commands, index, build, previous):
            relocation_snapshots.append({"input_index": index, "callback": "CB2_LoadMap2",
                                         "reason": "uncaptured CRC/checksum-invalid relocation read; exact next-state restoration"})
            continue
        quest(state, recipe)
        preserved(state)
        require(state["helixRegion"]["raw"] == retained_raw, "Input history changed care or bench receipt")
        effect = effect_input(previous, state, commands[index], build, recipe, language)
        if effect:
            changes.append({"input_index": index, "action": effect,
                            "before": quest(previous)["raw"], "after": quest(state)["raw"]})
        previous = state
    require(reset_expected is None, "Input history ended before Continue restored quest")
    actions = [entry["action"] for entry in changes]
    require(actions.count("accept") == actions.count("observe") == actions.count("resolve") == 1
            and actions.count("scratches") == actions.count("reference") == 1,
            "Quest needs exactly one acceptance, each physical clue, observation and solution")
    for effect, key in (("accept", ("quest-offer-choice", "A")),
                        ("observe", ("quest-observation-choice", "A")),
                        ("resolve", ("quest-solution-choice", "A"))):
        require(next(c["input_index"] for c in changes if c["action"] == effect) == answer_indices[key],
                "Quest effect is not bound to its captured native choice")
    reloads, counters, saved_stages, saved_maps = [], [source_save["counter"]], set(), set()
    for item in report.get("ordinary_saves", []):
        label = item["label"]
        require(label not in {entry["label"] for entry in reloads}, "Duplicate ordinary save checkpoint")
        loaded = region.ordinary_offline_reload(indexed, commands, label)
        saved_capture = unique(label + "-saved")
        require(quest(saved_capture["state"]) == quest(loaded["state"]), "Offline Continue changed quest")
        path = Path(item["path"]).resolve()
        require(path.is_relative_to(directory / "save-checkpoints") and digest(path) == item["sha256"],
                "Save checkpoint missing, changed or outside isolated run")
        saved, snapshot = coral.saved_snapshot(native, path, loaded["state"])
        snapshot["helixRegion"] = care.saved_progress(native, saved)
        snapshot["helixQuest"] = saved_quest(native, saved, recipe)
        preserved(snapshot)
        require(snapshot["helixRegion"]["raw"] == retained_raw == item["research_raw"]
                and quest(snapshot) == quest(loaded["state"])
                and quest(snapshot)["raw"] == item["quest_raw"], "Saved receipt differs from native Continue")
        require(all(snapshot["companion"][area] == loaded["state"]["companion"][area] for area in ("party", "boxed")),
                "Saved party/PC differs from native Continue")
        x, y, group, number = struct.unpack_from("<HHBB", saved["block1"])
        location = [group, number, x, y]
        require(location == item["location"] == [loaded["state"][k] for k in ("group", "map", "x", "y")],
                "Saved location differs from native Continue")
        saved_stages.add(quest(snapshot)["stage"]); saved_maps.add((group, number)); counters.append(saved["counter"])
        reloads.append({"label": label, "path": str(path), "sha256": item["sha256"],
                        "counter": saved["counter"], "location": location,
                        "quest_raw": quest(snapshot)["raw"], "research_raw": retained_raw})
    require({1, 2, 3} <= saved_stages and {(75, 0), (75, 1), (75, 2), (2, 5)} <= saved_maps,
            "Pending/found/result and all map/lab ordinary offline saves are required")
    require(all(a < b for a, b in zip(counters, counters[1:])), "Ordinary save counters did not advance")
    for name, corners in {"village": ((2, 2), (29, 2), (2, 25), (29, 25)),
                          "trail": ((2, 2), (21, 2), (2, 29), (21, 29)),
                          "post": ((1, 3), (10, 3), (1, 8), (10, 8))}.items():
        for suffix, point in [("perimeter-" + str(i), point) for i, point in enumerate(corners, 1)] + [
                ("collision-west", corners[0]), ("collision-east", corners[1])]:
            state = unique("quest-" + name + "-" + suffix)["state"]
            require((state["group"], state["map"]) == region.MAPS[name]
                    and (state["x"], state["y"]) == point, "Quest traversal/collision differs")
    for prefix in ("quest-before", "quest-after"):
        unique(prefix + "-locked-unchanged")
        require(any(c["state"]["roster"]["script_result"] == 9
                    for label, entries in indexed.items() if label.startswith(prefix + "-locked-page-")
                    for c in entries), "CORAL blocked explanation absent")
    for name, point in (("wall", (8, 9)), ("reeds", (6, 20))):
        state = unique("quest-preserved-bench-" + name + "-collision")["state"]
        require((state["group"], state["map"], state["x"], state["y"]) == (75, 0, *point),
                "Preserved care/utility obstacle collision differs")
    old_interactions = (
        ("quest-original-directions", 17, (75, 0, 18, 4)),
        ("quest-original-research", 13, (75, 2, 6, 4)),
        ("quest-original-south-sign", 17, (75, 0, 18, 24)),
        ("care-bench-replay", 43, (75, 0, *( (8, 9) if care.progress(source)[1] == 2 else (6, 20)))),
        ("care-resident-replay", 44, (75, 0, 5, 11)),
    )
    for label, phase, point in old_interactions:
        end = unique(label + "-unchanged")
        require(end["input_index"] > resolved["input_index"]
                and quest(end["state"])["raw"] == final_raw
                and tuple(end["state"][key] for key in ("group", "map", "x", "y")) == point,
                "Retained interaction was not replayed in place: " + label)
        require(any(resolved["input_index"] < entry["input_index"] < end["input_index"]
                    and entry["state"]["helixRegion"]["phase"] == phase
                    and entry["state"]["settings"]["language"] == language
                    and entry["state"]["locked"] == 1
                    and type(entry["state"].get("script")) is int
                    and 0x08000000 <= entry["state"]["script"] < 0x0A000000
                    for name, entries in indexed.items() if name.startswith(label + "-page-")
                    for entry in entries), "Retained native explanation was not captured: " + label)
    for label in ("quest-after-native-list", "quest-after-native-search", "quest-after-founder-origin",
                  "first-hybrid-summary", "first-hybrid-summary-stats"):
        unique(label)
    child = unique("quest-after-child-pending")["state"]["helixPokedex"]
    require(child["open"] == child["inspection"] == 1 and child["recipe"] == 65535
            and child["metadataReady"] == 0, "Pending CORAL sheet pretends child was admitted")
    if recipe == 1:
        boxed, withdrawn = unique("notes-founder-boxed"), unique("notes-founder-withdrawn")
        refused = unique("quest-boxed-refused")
        require(boxed["input_index"] < refused["input_index"] < withdrawn["input_index"]
                and coral.find_individual(boxed["state"], founder)["box"] >= 0
                and coral.find_individual(refused["state"], founder)["box"] >= 0
                and coral.find_individual(withdrawn["state"], founder)["box"] == -1
                and quest(refused["state"])["method"] == 0
                and any(r["label"] == "quest-boxed-offline" for r in reloads),
                "Pending NAUTIL PC transfer/offline refusal/recovery absent")
        pc_scope = "ordinary NAUTIL deposit/withdrawal and boxed pending offline refusal"
    else:
        empty = unique("utility-pc-empty-box")["state"]["companion"]
        refused = unique("utility-pc-last-founder-feedback")["state"]
        require(not empty["boxed"] and len(refused["companion"]["party"]) == 1
                and not refused["companion"]["boxed"]
                and any(task & ~1 == build["symbols"]["Task_PCMainMenu"] & ~1 for task in refused["tasks"]),
                "FERRO last-party PC refusal absent")
        pc_scope = "FERRO remains sole individual; native last-party deposit refusal"
    final = report["final_state"]
    require(final["locked"] == final["script"] == 0 and not final["helixPokedex"]["open"]
            and final["callback2"] & ~1 == build["symbols"]["CB2_Overworld"] & ~1
            and (final["group"], final["map"]) == (2, 5)
            and quest(final)["raw"] == final_raw, "Quest did not return final native lab controls")
    preserved(final)
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"])
            and quest(final) == quest(inputs[-1]["state"]), "Final released input differs from report")
    final_saved, snapshot = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    snapshot["helixQuest"] = saved_quest(native, final_saved, recipe)
    snapshot["helixRegion"] = care.saved_progress(native, final_saved)
    preserved(snapshot)
    require(quest(snapshot) == quest(final) and snapshot["helixRegion"]["raw"] == retained_raw
            and final_saved["counter"] == counters[-1]
            and digest(directory / "emerald-hack.sav") == reloads[-1]["sha256"],
            "Final ordinary save differs from played quest")
    return {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "directory": str(directory), **{key: build[key] for key in (
                "rom_sha256", "elf_sha256", "source_identity_sha256", "helix_package_sha256")},
            "source_acceptance_sha256": SEED_ACCEPTANCE_SHA256, "seed": seed,
            "founder_species": founder["species"], "language": language, "solution": report["solution"],
            "checkpoints": len(report["checkpoints"]), "input_commands": len(inputs),
            "native_receipt_changes": changes, "ordinary_saves": reloads,
            "save_relocation_snapshots": relocation_snapshots,
            "native_text_phases": text_proofs,
            "retained_interactions": [label for label, _, _ in old_interactions],
            "final_save_counter": final_saved["counter"], "final_save_sha256": digest(directory / "emerald-hack.sav"),
            "report_sha256": digest(directory / "quest-report.json"), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "run_sha256": digest(directory / "run.json"), "source_save_counter": source_save["counter"],
            "final_quest": quest(final), "retained_care_raw": retained_raw, "pc_scope": pc_scope,
            "native_utility_tile_captures": tile_proofs, "new_individuals": 0, "new_xp": 0,
            "coral": "blocked-before-and-after", "inputs_released": True, "managed_processes_stopped": True,
            "visual_review": "separate-required", "scope": "Exact-ROM native input/state/ordinary-save facts only; screenshots still require independent visual inspection."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runs = [verify(path) for path in args.directories]
    if len(runs) > 1:
        require(len({r["rom_sha256"] for r in runs}) == len({r["elf_sha256"] for r in runs}) == 1,
                "Aggregate quest evidence mixes compiled candidates")
        actual = {(r["founder_species"], r["language"], r["solution"]) for r in runs}
        require(len(actual) == len(runs), "Aggregate quest evidence repeats a route")
    result = {"schema_version": 1, "passed": True, "runs": runs,
              "coverage": [{"founder_species": r["founder_species"], "language": r["language"],
                            "solution": r["solution"]} for r in runs],
              "scope": "Only these exact native routes; no unplayed cross-product or visual acceptance implied."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"passed": True, "runs": len(runs), "checkpoints": sum(r["checkpoints"] for r in runs)}))


if __name__ == "__main__":
    main()
