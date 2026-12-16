"""Read-only bindings for the guide's practical utility and preserved founders.

A passed report establishes captured input/state/save facts, not visual approval.
The retained exact screenshots require a separate actual-image review.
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


region = module("utility_region_evidence", "verify-helix-region-evidence.py")
coral = region.coral
from genetics.genesis_snapshot import decode_record
require, digest, read_json = region.require, region.digest, region.read_json
VALID = {**{raw: (flags, 0) for raw, flags in region.VALID_RESEARCH.items()},
         0x521F: (15, 1), 0x523F: (15, 2), 0x525F: (15, 3)}
SITES = {"wall": (8, 8), "reeds": (6, 21)}


def progress(state):
    value = state.get("helixRegion")
    require(isinstance(value, dict) and type(value.get("raw")) is int and value["raw"] in VALID,
            "Unknown/missing persistent utility receipt")
    research, utility = VALID[value["raw"]]
    require(value.get("flags") == research and value.get("utility") == utility,
            "Utility/research projection differs from raw saved receipt")
    return research, utility


def saved_progress(native, saved):
    offset, variable, size, version = native.layout("gHelixRegionSaveLayout", 4)
    require((variable, size, version) == (0x40FF, 2, 1), "Unsupported regional utility save ABI")
    at = offset + (variable - 0x4000) * 2
    require(0 <= at <= len(saved["block1"]) - 2, "Utility variable outside SaveBlock1")
    raw = struct.unpack_from("<H", saved["block1"], at)[0]
    require(raw in VALID, "Unknown saved utility value")
    flags, utility = VALID[raw]
    result = {"raw": raw, "flags": flags, "utility": utility}
    progress({"helixRegion": result})
    return result


def founder_mapping(state, mappings):
    raw = bytes.fromhex(state["helix"]["raw"])
    # The package is independently bound to the compiled current/predecessor
    # above; use the shared CRC/schema decoder for recipe, never the soul field.
    record = decode_record(raw, raw[16:48].hex())
    return mappings[record["recipe"] - 1]


def preserved_snapshot(state, baseline, mappings):
    coral.unchanged_genesis(baseline, state)
    require(region.retained_facts(state) == region.retained_facts(baseline),
            "Utility changed identity, ownership, XP, birth date or old quest history")
    require(state["helixCross"]["raw"] == "00" * 20, "Utility wrote a birth or parent reward")
    coral.find_individual(state, founder_mapping(baseline, mappings))
    coral.find_individual(state, mappings[3], required=False)


def legal_transition(before, after):
    old_research, old_utility = progress(before)
    research, utility = progress(after)
    require(old_research | research == research, "Regional research was erased or rewound")
    allowed = {0: (0, 1), 1: (1, 2, 3), 2: (2, 3), 3: (2, 3)}
    require(utility in allowed[old_utility], "Utility skipped an offer or erased an installation")


def utility_tiles(state):
    """Read native map-buffer observations; never infer pixels from a preview."""
    require((state["group"], state["map"]) == (75, 0), "Utility cells require the loaded village")
    cells = state["helixRegion"].get("utility_tiles")
    require(isinstance(cells, list) and len(cells) == 2, "Missing read-only native utility tile cells")
    tiles = dict(zip(("wall", "reeds"), cells))
    utility = progress(state)[1]
    for name, active in (("wall", utility == 2), ("reeds", utility == 3)):
        value = tiles.get(name)
        # Static collision 1 and runtime MAPGRID_IMPASSABLE 3 are both solid;
        # ON_LOAD normally supplies the latter. Retain full raw values for review.
        require(type(value) is int and value & 0x3FF == (5 if active else 3)
                and (value >> 10) & 3 != 0,
                "Loaded village utility cell differs: " + name)
    return tiles


REQUIRED_UTILITY = {
    "utility-offer-cancelled": 0, "utility-started": 1,
    "wall-cancelled-preview": 1, "wall-cancelled-effect": 1, "wall-installed": 2,
    "wall-replay-unchanged": 2, "reeds-cancelled-preview": 2,
    "reeds-cancelled-effect": 2, "reeds-installed": 3, "reeds-replay-unchanged": 3,
    "utility-resident-unchanged": 3, "utility-guide-unchanged": 3,
}


def verify(directory):
    directory = directory.resolve()
    build, run, seed, report = (read_json(directory / name) for name in
                               ("build.json", "run.json", "seed.json", "utility-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-guide-village-utility"
            and report.get("status") == "passed-state-assertions", "Utility route is incomplete")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}
            and not Path(seed["path"]).resolve().is_relative_to(directory)
            and digest(seed["path"]) == seed["sha256"], "Separate immutable copied predecessor required")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Utility report/build differs: " + key)
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played fixture ROM differs")
    coral.birth.stopped_processes(run)
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Retained native package differs")
    native = coral.NativeSave(build)
    predecessor = coral.native_bindings(native, package)
    require(struct.unpack("<5H", native.read("gHelixUtilityDescriptor", 10)) == (1, 0x521F, 0x523F, 0x525F, 6),
            "Compiled utility descriptor differs from retained save/view ABI")
    require(native.layout("gHelixCrossAdmissionReleased", 1) == (0,), "Utility ROM enables CORAL admission")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)

    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated required utility capture: " + label)
        return indexed[label][0]

    first = unique("utility-seed-loaded")["state"]
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    source["helixRegion"] = saved_progress(native, source_save)
    require(bytes.fromhex(source["helix"]["raw"])[16:48].hex() in (predecessor, package["package_sha256"]),
            "Source seed lacks explicit compatible package binding")
    require(progress(source) == progress(first) and progress(first) in ((0, 0), (15, 0))
            and first["quest"] == source["quest"] == 3, "Seed starts with forged prerequisites or utility")
    preserved_snapshot(first, source, package["native_mapping"])
    require(all(first["companion"][area] == source["companion"][area] for area in ("party", "boxed")),
            "Continue changed the retained source party/PC")
    founder = founder_mapping(source, package["native_mapping"])
    if progress(first)[0] == 0:
        # The retained FERRO seed has completed IVO but no regional guide.
        required_order = []
        for label, research in region.REQUIRED_RESEARCH.items():
            if label in ("region-seed-loaded", "region-laboratory-returned"):
                continue
            entry = unique(label)
            require(progress(entry["state"]) == (research, 0), "Missing ordinary research prerequisite: " + label)
            required_order.append(entry["input_index"])
        require(required_order == sorted(required_order), "Prerequisite research was played out of order")
        require(progress(unique("utility-no-guide-unchanged")["state"]) == (0, 0),
                "Utility must explain the missing guide before research")
    required_order = []
    for label, utility in REQUIRED_UTILITY.items():
        entry = unique(label)
        require(progress(entry["state"]) == (15, utility), "Utility phase differs at " + label)
        required_order.append(entry["input_index"])
    require(required_order == sorted(required_order), "Utility confirmations/cancellations are out of order")
    previous = first
    tile_proofs = []
    for entry in report["checkpoints"]:
        state = entry["state"]
        preserved_snapshot(state, source, package["native_mapping"])
        legal_transition(previous, state)
        previous = state
        if (state["group"], state["map"]) == (75, 0):
            tile_proofs.append({"name": entry["name"], "tiles": utility_tiles(state)})
    for label, phase in (("utility-offer-cancel-choice", 23), ("utility-offer-retry-choice", 23),
                         ("wall-cancel-preview-try-choice", 26), ("wall-cancel-effect-effect-choice", 29),
                         ("wall-retry-effect-choice", 29), ("reeds-cancel-preview-try-choice", 27),
                         ("reeds-cancel-effect-effect-choice", 30), ("reeds-retry-effect-choice", 30)):
        entry = unique(label)
        require(entry["state"]["helixRegion"]["phase"] == phase,
                "Expected effect confirmation was not captured: " + label)
        require(entry["state"]["settings"]["language"] == (1 if founder["species"] == 1580 else 0),
                "NAUTIL EN / FERRO PT utility confirmation is not in its required language: " + label)
        require(any(task & ~1 == build["symbols"]["Task_HandleYesNoInput"] & ~1
                    for task in entry["state"].get("tasks", [])),
                "Preview capture is not a native yes/no confirmation: " + label)
    for prefix in ("wall-cancel-effect-effect-choice-explanation-", "wall-retry-effect-choice-explanation-",
                   "reeds-cancel-effect-effect-choice-explanation-", "reeds-retry-effect-choice-explanation-"):
        require(any(entry["state"]["helixRegion"]["phase"] == 28
                    and entry["state"]["helixRegion"]["recipe"] == (2 if founder["species"] == 1580 else 1)
                    for label, entries in indexed.items() if label.startswith(prefix) for entry in entries),
                "Existing founder trait preview was not captured before confirmation: " + prefix)
    # Check every captured input, including between report screenshots.
    child = package["native_mapping"][3]
    for entry in inputs:
        state = entry["state"]
        require(not any(mon.get("species") == child["species"] or mon.get("personality") == child["personality"]
                        for area in ("party", "boxed") for mon in state.get("companion", {}).get(area, [])),
                "Input history includes CORAL admission")
        require((state.get("helixCross") or {}).get("raw") in (None, "00" * 20),
                "Input history includes a birth or reward receipt")
    reloads, covered_maps, phases, counters = [], set(), set(), [source_save["counter"]]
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
                "Archived save differs from its offline loaded state")
        x, y, group, map_number = struct.unpack_from("<HHBB", saved["block1"])
        location = [group, map_number, x, y]
        require(location == item["location"] == [loaded["state"][key] for key in ("group", "map", "x", "y")],
                "Archived save differs from exact native location")
        covered_maps.add((group, map_number)); phases.add(progress(snapshot)); counters.append(saved["counter"])
        reloads.append({"label": label, "path": str(path), "sha256": item["sha256"],
                        "save_counter": saved["counter"], "location": location,
                        "research": progress(snapshot)[0], "utility": progress(snapshot)[1]})
    require(set(region.MAPS.values()) <= covered_maps, "Every regional map requires offline Save/Continue")
    require({(15, 0), (15, 1), (15, 2), (15, 3)} <= phases, "Every utility phase requires offline Save/Continue")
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
                  "village-care-cancelled", "village-care-completed", "region-laboratory-returned",
                  "first-hybrid-summary", "first-hybrid-summary-stats"):
        unique(label)
    for prefix, utility in (("utility-before", 0), ("utility-after", 3)):
        require(progress(unique(prefix + "-locked-unchanged")["state"])[1] == utility, "CORAL check does not bracket utility")
        view = unique(prefix + "-child-pending")["state"]["helixPokedex"]
        require(view["open"] == view["inspection"] == 1 and view["recipe"] == 65535 and view["metadataReady"] == 0,
                "Pending CORAL sheet pretends a child exists")
        require(any(item["state"]["roster"]["script_result"] == 9 for label, items in indexed.items()
                    if label.startswith(prefix + "-locked-page-") for item in items), "Blocked incubator status absent")
        for suffix in ("-native-list", "-native-search", "-founder-origin"):
            unique(prefix + suffix)
    if founder["species"] == 1579:
        boxed, withdrawn = unique("notes-founder-boxed"), unique("notes-founder-withdrawn")
        require(boxed["input_index"] < withdrawn["input_index"]
                and coral.find_individual(boxed["state"], founder)["box"] >= 0
                and coral.find_individual(withdrawn["state"], founder)["box"] == -1, "NAUTIL ordinary PC transfer absent")
        pc_scope = "ordinary deposit and withdrawal of retained NAUTIL; retained Wingull preserved"
    else:
        empty = unique("utility-pc-empty-box")["state"]["companion"]
        refused = unique("utility-pc-last-founder-feedback")["state"]["companion"]
        require(empty["storage_option"] == 2 and not empty["boxed"]
                and len(refused["party"]) == 1 and not refused["boxed"]
                and any(task & ~1 == build["symbols"]["Task_PCMainMenu"] & ~1
                        for task in unique("utility-pc-last-founder-feedback")["state"]["tasks"]),
                "FERRO PC evidence is not empty withdrawal and last-party deposit refusal")
        unique("utility-pc-last-founder-retained")
        pc_scope = "FERRO is the only owned individual; empty box inspected and last-party deposit refused"
    final = report["final_state"]
    require(final["locked"] == final["script"] == 0 and not final["helixPokedex"]["open"]
            and final["callback2"] & ~1 == build["symbols"]["CB2_Overworld"] & ~1
            and progress(final) == (15, 3), "Utility did not end with native field controls")
    preserved_snapshot(final, source, package["native_mapping"])
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"])
            and progress(inputs[-1]["state"]) == (15, 3), "Released final state differs from report")
    final_save, saved_final = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    saved_final["helixRegion"] = saved_progress(native, final_save)
    preserved_snapshot(saved_final, source, package["native_mapping"])
    require(progress(saved_final) == (15, 3) and all(final["companion"][area] == saved_final["companion"][area]
                                                   for area in ("party", "boxed")), "Final save differs from played state")
    x, y, group, map_number = struct.unpack_from("<HHBB", final_save["block1"])
    require([group, map_number, x, y] == [final[key] for key in ("group", "map", "x", "y")]
            and final_save["counter"] == counters[-1]
            and digest(directory / "emerald-hack.sav") == reloads[-1]["sha256"], "Final ordinary save binding differs")
    return {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "directory": str(directory), "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "package_sha256": package["package_sha256"], "seed": seed, "source_save_counter": source_save["counter"],
            "founder_species": founder["species"], "checkpoints": len(report["checkpoints"]), "input_commands": len(inputs),
            "report_sha256": digest(directory / "utility-report.json"), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "ordinary_saves": reloads, "final_save_counter": final_save["counter"],
            "final_save_sha256": digest(directory / "emerald-hack.sav"), "research": 15, "utility": 3,
            "new_individuals": 0, "new_parent_xp": 0, "coral": "blocked-before-and-after", "pc_scope": pc_scope,
            "native_utility_tile_captures": tile_proofs,
            "captured_languages": sorted({item["state"]["settings"]["language"] for item in report["checkpoints"]}),
            "diagnostics": report.get("diagnostics", []),
            "scope": "Bound native inputs, screenshots, independently decoded saves. Visual acceptance remains separate."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"schema_version": 1, "passed": True, "runs": [verify(path) for path in args.directories]}
    if len(result["runs"]) > 1:
        require({r["founder_species"] for r in result["runs"]} == {1579, 1580}, "Combined evidence requires both founders")
        require(len({r["rom_sha256"] for r in result["runs"]}) == 1, "Combined evidence requires the same ROM")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": True, "runs": len(result["runs"]), "checkpoints": sum(r["checkpoints"] for r in result["runs"])}))


if __name__ == "__main__":
    main()
