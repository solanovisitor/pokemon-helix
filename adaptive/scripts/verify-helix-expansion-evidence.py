"""Read-only garden candidate audit: exact ROM, inputs, PNG bindings and saves."""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import struct


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


previous = module("garden_previous_evidence", "verify-helix-quest-evidence.py")
require, digest = previous.require, previous.digest
coral, care, region = previous.coral, previous.care, previous.region
from genetics.universal_native import decode_save_slot, decode_store


def decode(raw):
    require(type(raw) is int and 0 <= raw <= 65535, "Garden raw must be u16")
    if not raw:
        return dict(raw=0, stage=0, clues=0, method=0, resolution=0)
    clues, method, resolution = raw & 3, (raw >> 2) & 3, (raw >> 4) & 3
    require(raw & 0xffc0 == 0x6000 and method < 3 and resolution < 3,
            "Unknown garden receipt")
    require(not method or clues == 3, "Garden finding requires both clues")
    require(not resolution or method, "Garden solution requires finding")
    return dict(raw=raw, stage=3 if resolution else 2 if method else 1,
                clues=clues, method=method, resolution=resolution)


def garden(state, recipe=None):
    value = decode(state.get("helixExpansion", {}).get("raw"))
    require(recipe is None or type(recipe) is int and recipe in (1, 2), "Unknown garden founder")
    require(recipe is None or value["method"] in (0, recipe), "Wrong founder garden method")
    return value


def traditional_collection(companion, area):
    """The legacy independent decoder predates only the new locator projection."""
    return [{k: v for k, v in mon.items() if k != "universal_tag"} for mon in companion[area]]


def saved_garden(native, saved):
    require(native.layout("gHelixExpansionSaveLayout", 4) == (4720, 0x30, 2, 2), "Garden save ABI differs")
    require(len(saved["block1"]) >= 4728, "Truncated garden save")
    return decode(struct.unpack_from("<H", saved["block1"], 4726)[0])


def legal_transition(before, after):
    old, new = garden(before), garden(after)
    if old == new:
        return None
    require(not old["resolution"], "Completed garden result changed")
    if not old["raw"]:
        require(new["raw"] == 0x6000, "Garden skipped player acceptance")
        return "accept"
    require(new["raw"] != 0, "Garden acceptance was erased")
    changed = [key for key in ("clues", "method", "resolution") if old[key] != new[key]]
    require(len(changed) == 1, "Garden combined unrelated effects")
    field = changed[0]
    if field == "clues":
        require(old["clues"] | new["clues"] == new["clues"] and old["clues"] ^ new["clues"] in (1, 2),
                "Garden erased or invented simultaneous clues")
        return "bed" if old["clues"] ^ new["clues"] == 1 else "mouth"
    require(not old[field] and new[field] in (1, 2), "Garden repeated an existing finding/solution")
    return "observe" if field == "method" else "resolve"


def active_choice(state, build, *, recipe, language, menu=None):
    value, view = garden(state, recipe), state["helixExpansion"]
    require(state.get("settings", {}).get("language") == language, "Garden choice language differs")
    task = "Task_HandleYesNoInput" if menu is None else "Task_HandleMultichoiceInput"
    require(any(t & ~1 == build["symbols"][task] & ~1 for t in state.get("tasks", [])),
            "Garden choice lacks matching native task")
    require((state.get("group"), state.get("map")) == (75, 3)
            and (state.get("x"), state.get("y")) == ((7, 15) if menu is None else (10, 11)),
            "Garden choice is not at its authored location")
    require(view.get("view_raw", view["raw"]) == value["raw"]
            and all(type(view.get(k)) is int and view[k] == value[k] for k in ("stage", "clues", "method", "resolution")),
            "Active garden view differs from saved receipt")
    if menu is not None:
        require(view.get("menu") == menu and view.get("inspection") == 1 and view.get("recipe") == recipe,
                "Garden action lacks the retained ready founder")
        if menu == 2:
            require(view.get("prepared") == recipe, "Garden observation lacks matching preparation")


def effect_input(before, after, command, build, recipe, language):
    action = legal_transition(before, after)
    if action is None:
        return None
    garden(after, recipe)
    require(command[1:3] == ["press", "A"], "Garden effect lacks ordinary player A")
    if action in ("accept", "observe", "resolve"):
        active_choice(before, build, recipe=recipe, language=language,
                      menu={"accept": None, "observe": 2, "resolve": 3}[action])
    else:
        require((before.get("group"), before.get("map")) == (75, 3)
                and (before.get("x"), before.get("y")) == ((5, 12) if action == "bed" else (15, 6)),
                "Garden clue lacks its physical location")
    return action


def saved_universal(native, path, saved):
    layout = native.layout("gHelixUniversalSaveLayout", 16)
    require(layout[:8] == (4, 1472, 36, 32, 24, 1476, 80, 100), "Unknown universal save ABI")
    geometry = native.geometry
    sizes = [geometry["save_block_2"]]
    for key, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(3968, geometry[key] - i * 3968)) for i in range(count))
    return decode_save_slot(Path(path).read_bytes(), saved["slot"], tuple(sizes), store_offset=layout[0])["store"]


def captured_pages(indexed, *, start, stop, phases, language):
    cursor, evidence = start, []
    for phase in phases:
        candidates = [entry for entries in indexed.values() for entry in entries
                      if cursor < entry["input_index"] < stop
                      and entry["state"].get("helixExpansion", {}).get("phase") == phase
                      and entry["state"].get("settings", {}).get("language") == language
                      and type(entry["state"].get("script")) is int
                      and 0x08000000 <= entry["state"]["script"] < 0x0A000000
                      and entry["state"].get("locked") == 1]
        require(candidates, "Missing ordered native garden consequence/preparation phase: " + str(phase))
        entry = min(candidates, key=lambda value: value["input_index"])
        cursor = entry["input_index"]
        evidence.append({"input_index": cursor, "phase": phase, "name": entry["name"]})
    return evidence


def verify(directory):
    directory = Path(directory).resolve()
    build, report, run, seed = (coral.read_json(directory / name) for name in
                               ("build.json", "expansion-report.json", "run.json", "seed.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-quiet-garden-native"
            and report.get("status") == "passed-state-assertions", "Incomplete garden run")
    require(report.get("rom_sha256") == build["rom_sha256"]
            and report.get("source_identity_sha256") == build["source_identity_sha256"],
            "Garden ROM/source identity differs")
    require(report.get("language") in (0, 1) and type(report["language"]) is int
            and report.get("solution") in ("bed", "mouth"), "Unknown garden language/solution")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}
            and not Path(seed["path"]).resolve().is_relative_to(directory)
            and digest(Path(seed["path"])) == seed["sha256"], "Seed changed or is not an isolated predecessor")
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played fixture ROM differs")
    coral.birth.stopped_processes(run)
    native = coral.NativeSave(build)
    previous.native_contract(native)
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"]
            and package["native_mapping"] == build["helix_native_mapping"], "Retained individual package differs")
    coral.native_bindings(native, package)
    require(native.layout("gHelixExpansionSaveLayout", 4) == (4720, 0x30, 2, 2), "Garden save ABI differs")
    require(struct.unpack("<6H", native.read("gHelixExpansionDescriptor", 12)) ==
            (1, 0x6000, 0xffc0, 0x30, 16, 2), "Garden descriptor differs")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)
    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated garden checkpoint: " + label)
        return indexed[label][0]
    initial = unique("garden-seed-loaded")
    first = initial["state"]
    recipe = first["helix"]["recipe"]
    initial_universal = decode_store(bytes.fromhex(first["helixUniversal"]["raw"]))
    require(initial_universal["status"] == "ok" and first["helixUniversal"]["migration_status"] == 1,
            "Initial native individual registration failed")
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    source["helixRegion"] = care.saved_progress(native, source_save)
    source["helixQuest"] = previous.saved_quest(native, source_save)
    source["helixExpansion"] = saved_garden(native, source_save)
    require(garden(first)["raw"] == garden(source)["raw"] == 0 and care.progress(source)[2] == 2,
            "Seed already has garden effects or lacks completed care")
    require(all(traditional_collection(first["companion"], area) == traditional_collection(source["companion"], area)
                for area in ("party", "boxed")),
            "Initial Continue changed source Pokémon facts")
    def preserved(state):
        care.preserved_snapshot(state, source, package["native_mapping"])
        require(state["helixQuest"]["raw"] == source["helixQuest"]["raw"]
                and state["helixRegion"]["raw"] == source["helixRegion"]["raw"], "Older quest/care changed")
        require(state.get("helixUniversal", {}).get("raw") == first["helixUniversal"]["raw"],
                "Garden changed native identity/DNA registry")
    preserved(first)
    expected_result = (2 if report["solution"] == "mouth" else 1)
    pictures = []
    receipts = []
    for checkpoint in report["checkpoints"]:
        state = checkpoint["state"]
        value = garden(state, recipe)
        preserved(state)
        # SceneRun records absolute screenshot paths and corresponding capture names.
        picture = Path(checkpoint["screenshot"])
        require(picture.is_file() and picture.resolve().is_relative_to(directory / "screenshots"), "Missing or external screenshot")
        pictures.append({"path": str(picture), "sha256": digest(picture)})
        if not receipts or receipts[-1] != value["raw"]:
            receipts.append(value["raw"])
        if checkpoint["name"] in ("garden-observation-choice", "garden-solution-choice"):
            require(state["settings"]["language"] == report["language"], "Wrong choice language")
            require(any(t & ~1 == build["symbols"]["Task_HandleMultichoiceInput"] & ~1 for t in state["tasks"]),
                    "Choice lacks native task")
    required = {"garden-declined", "garden-accepted", "garden-test-cancelled", "garden-tested",
                "garden-solution-cancelled", "garden-resolved", "garden-notes-replayed",
                "garden-result-lia", "garden-result-tom", "garden-trail-returned"}
    names = {c["name"] for c in report["checkpoints"]}
    require(required <= names, "Missing required garden branch")
    require(receipts in ([0, 0x6000, 0x6001, 0x6003, 0x6003 | recipe << 2,
                          0x6003 | recipe << 2 | expected_result << 4],
                         [0, 0x6000, 0x6002, 0x6003, 0x6003 | recipe << 2,
                          0x6003 | recipe << 2 | expected_result << 4]), "Invalid recorded garden progression")
    declined, accepted, cancelled, tested, pending, resolved = (unique(label) for label in
        ("garden-declined", "garden-accepted", "garden-test-cancelled", "garden-tested",
         "garden-solution-cancelled", "garden-resolved"))
    require(garden(declined["state"])["raw"] == 0 and garden(accepted["state"])["raw"] == 0x6000
            and garden(cancelled["state"])["method"] == 0 and cancelled["state"]["helixExpansion"]["prepared"] == 0
            and garden(tested["state"])["method"] == recipe and garden(pending["state"])["resolution"] == 0
            and garden(resolved["state"])["resolution"] == expected_result, "Cancellation/decision evidence differs")
    require(declined["input_index"] < accepted["input_index"] < cancelled["input_index"] < tested["input_index"]
            < pending["input_index"] < resolved["input_index"], "Garden decisions out of order")
    choices = {}
    for label, endpoint, menu, button in (
            ("garden-offer-choice", declined, None, "B"), ("garden-offer-choice", accepted, None, "A"),
            ("garden-observation-choice", cancelled, 2, "B"), ("garden-observation-choice", tested, 2, "A"),
            ("garden-solution-choice", pending, 3, "B"), ("garden-solution-choice", resolved, 3, "A")):
        candidates = [entry for entry in indexed.get(label, []) if entry["input_index"] < endpoint["input_index"]]
        require(candidates, "Garden decision lacks captured menu")
        entry = max(candidates, key=lambda value: value["input_index"])
        active_choice(entry["state"], build, recipe=recipe, language=report["language"], menu=menu)
        answer = previous.next_answer(entry, commands, button)
        require(answer < endpoint["input_index"], "Garden answer lacks matching input")
        choices[(label, button)] = answer
    text_proofs = []
    for start, stop, phases in (
            (accepted["input_index"], cancelled["input_index"], (23,)),
            (cancelled["input_index"], tested["input_index"], (23, 10)),
            (tested["input_index"], choices[("garden-solution-choice", "B")], (11, 12)),
            (pending["input_index"], choices[("garden-solution-choice", "A")], (11, 12)),
            (choices[("garden-solution-choice", "A")] - 1, resolved["input_index"], (24,))):
        text_proofs.extend(captured_pages(indexed, start=start, stop=stop, phases=phases, language=report["language"]))
    for label in ("garden-notes-replayed", "garden-result-lia", "garden-result-tom"):
        require(all(entry["input_index"] > resolved["input_index"]
                    and garden(entry["state"])["raw"] == garden(resolved["state"])["raw"]
                    for entry in indexed[label]), "Garden replay changed or predates the selected result")
    for index, point in enumerate(((2, 2), (17, 2), (17, 17), (2, 17))):
        current = unique("garden-perimeter-" + str(index))["state"]
        require((current["group"], current["map"], current["x"], current["y"]) == (75, 3, *point)
                and garden(current)["raw"] == 0, "Garden free exploration checkpoint differs")
    changes, observed, reset_expected, transients = [], first, None, []
    for index in range(initial["input_index"] + 1, len(inputs)):
        state = inputs[index]["state"]
        if commands[index][1] == "reset":
            reset_expected = garden(observed)["raw"]
            require(state.get("helixExpansion") is None or garden(state)["raw"] in (0, reset_expected),
                    "Reset introduced another garden receipt")
            continue
        if reset_expected is not None:
            if care.cleared_title_start(inputs, commands, index, build, observed):
                require(garden(state)["raw"] == 0, "Title contains garden progress")
                continue
            require(garden(state)["raw"] == reset_expected, "Continue lost/invented garden progress")
            reset_expected = None
        if previous.map_load_snapshot(inputs, commands, index, build, observed):
            require(garden(inputs[index + 1]["state"])["raw"] == garden(observed)["raw"],
                    "Relocation failed to restore garden receipt")
            transients.append(index)
            continue
        preserved(state)
        effect = effect_input(observed, state, commands[index], build, recipe, report["language"])
        if effect:
            changes.append({"input_index": index, "action": effect})
        observed = state
    require(reset_expected is None and sorted(c["action"] for c in changes) == ["accept", "bed", "mouth", "observe", "resolve"],
            "Garden effect history incomplete, duplicated or still resetting")
    saves, counters, universal = [], [source_save["counter"]], None
    require(len(report["ordinary_saves"]) >= 6, "Missing ordinary saves")
    for entry in report["ordinary_saves"]:
        require(entry["label"] not in {saved["label"] for saved in saves}, "Repeated garden save label")
        loaded = region.ordinary_offline_reload(indexed, commands, entry["label"])
        require(garden(unique(entry["label"] + "-saved")["state"]) == garden(loaded["state"]),
                "Offline Continue changed garden state")
        path = Path(entry["path"])
        require(path.resolve().is_relative_to(directory / "save-checkpoints") and digest(path) == entry["sha256"], "Saved proof changed")
        saved, snapshot = coral.saved_snapshot(native, path, loaded["state"])
        snapshot["helixRegion"] = care.saved_progress(native, saved)
        snapshot["helixQuest"] = previous.saved_quest(native, saved)
        snapshot["helixExpansion"] = saved_garden(native, saved)
        preserved(snapshot)
        raw = garden(snapshot)["raw"]
        require(raw == entry["expansion_raw"], "Ordinary save garden differs")
        require(garden(snapshot) == garden(loaded["state"])
                and all(traditional_collection(snapshot["companion"], area)
                        == traditional_collection(loaded["state"]["companion"], area) for area in ("party", "boxed")),
                "Saved Pokémon/garden differs from bound Continue")
        x, y, group, number = struct.unpack_from("<HHBB", saved["block1"])
        require(entry["location"] == [group, number, x, y]
                == [loaded["state"][key] for key in ("group", "map", "x", "y")], "Saved garden location differs")
        current_universal = saved_universal(native, path, saved)
        require(current_universal["status"] == "ok", "Save lacks valid universal registry")
        if universal is None:
            universal = current_universal
        require(current_universal == universal == initial_universal, "Garden changed the native individual registry")
        counters.append(saved["counter"])
        saves.append({"label": entry["label"], "path": str(path), "sha256": digest(path), "raw": raw,
                      "save_counter": saved.get("counter"), "slot": saved["slot"]})
    require(all(left < right for left, right in zip(counters, counters[1:])), "Garden save counters did not advance")
    require({garden(c["state"])["stage"] for c in report["checkpoints"] if c["name"].endswith("-offline")} >= {1, 2, 3},
            "Missing pending/finding/resolved offline saves")
    final = report["final_state"]
    preserved(final)
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"])
            == coral.shared.retained_state(report["checkpoints"][-1]["state"])
            and garden(final) == garden(inputs[-1]["state"]) == garden(report["checkpoints"][-1]["state"]),
            "Final state is not bound to last capture/release")
    final_save, final_snapshot = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    final_snapshot["helixRegion"] = care.saved_progress(native, final_save)
    final_snapshot["helixQuest"] = previous.saved_quest(native, final_save)
    final_snapshot["helixExpansion"] = saved_garden(native, final_save)
    preserved(final_snapshot)
    require(garden(final_snapshot) == garden(final)
            and all(traditional_collection(final_snapshot["companion"], area)
                    == traditional_collection(final["companion"], area) for area in ("party", "boxed"))
            and saved_universal(native, directory / "emerald-hack.sav", final_save) == initial_universal,
            "Final ordinary save differs from last native observation")
    require(decode(report["final_state"]["helixExpansion"]["raw"])["resolution"] == expected_result,
            "Final solution differs")
    return {"passed": True, "status": "candidate-verified-state-visual-review-separate", "directory": str(directory),
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "source_identity_sha256": build["source_identity_sha256"], "recipe": recipe,
            "language": report["language"], "solution": report["solution"], "commands": len(commands),
            "checkpoints": len(pictures), "pictures": pictures, "ordinary_saves": saves,
            "inputs_sha256": digest(directory / "inputs.jsonl"), "changes": changes,
            "relocation_snapshots": transients, "universal_registry": universal, "text_proofs": text_proofs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.directory)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({key: result[key] for key in ("passed", "checkpoints", "commands", "rom_sha256")}))
