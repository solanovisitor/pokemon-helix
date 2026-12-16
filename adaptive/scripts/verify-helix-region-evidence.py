"""Read-only evidence checks for the first native Helix region.

The region may record research, but must preserve the existing individuals,
birth dates, XP, older quests and the blocked CORAL admission. Screenshots still
need an explicit visual review against the exact played ROM.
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


coral = module("region_coral_evidence", "verify-helix-coral-evidence.py")
require, digest, read_json = coral.require, coral.digest, coral.read_json
MAPS = {"village": (75, 0), "trail": (75, 1), "post": (75, 2)}
VALID_RESEARCH = {0: 0, 0x5201: 1, 0x5203: 3, 0x5205: 5, 0x5207: 7, 0x520F: 15}


def research(state):
    value = state.get("helixRegion")
    require(isinstance(value, dict) and type(value.get("raw")) is int
            and value["raw"] in VALID_RESEARCH, "Invalid/missing persistent regional research")
    require(value.get("flags") == VALID_RESEARCH[value["raw"]],
            "Regional research flags differ from saved raw value")
    return VALID_RESEARCH[value["raw"]]


def saved_research(native, saved):
    offset, variable, size, version = native.layout("gHelixRegionSaveLayout", 4)
    require((variable, size, version) == (0x40FF, 2, 1), "Unsupported regional research save ABI")
    at = offset + (variable - 0x4000) * 2
    require(0 <= at <= len(saved["block1"]) - 2, "Research variable outside SaveBlock1")
    raw = struct.unpack_from("<H", saved["block1"], at)[0]
    value = {"raw": raw, "flags": raw & 15}
    research({"helixRegion": value})
    return value


def individual_facts(state):
    """Native identity/progression, allowing ordinary journey HP/PP changes."""
    companion = state["companion"]
    positions, identities, result = set(), set(), []
    for area, bound in (("party", 6), ("boxed", 420)):
        entries = companion[area]
        require(isinstance(entries, list) and len(entries) <= bound, "Unbounded native collection")
        for mon in entries:
            position = (mon["box"], mon["slot"])
            ident = coral.identity(mon)
            require(position not in positions and ident not in identities,
                    "Duplicated native individual or storage position")
            require(mon["checksum_valid"] is True and mon["is_bad_egg"] is False,
                    "Corrupt native individual")
            coral.birth.date_pair(mon)
            positions.add(position)
            identities.add(ident)
            result.append({key: mon[key] for key in (
                "species", "personality", "ot_id", "experience", "moves",
                "checksum_valid", "is_egg", "is_bad_egg", "birth_date_raw", "birth_date")})
    return sorted(result, key=coral.identity)


def retained_facts(state):
    return {"helix": state["helix"]["raw"], "cross": state["helixCross"]["raw"],
            "legacy": coral.birth.legacy_records(state), "quest": state["quest"],
            "motivation": state["motivation"], "investigation": state["companion"]["investigation"],
            "trainer": state["companion"]["trainer_id"], "individuals": individual_facts(state)}


def preserved_snapshot(state, baseline, mappings):
    coral.unchanged_genesis(baseline, state)
    require(retained_facts(state) == retained_facts(baseline),
            "Region changed existing identity, ownership, XP, date or quest history")
    require(state["helixCross"]["raw"] == "00" * 20,
            "Region wrote a CORAL receipt or parent reward")
    coral.find_individual(state, mappings[0])
    coral.find_individual(state, mappings[3], required=False)


def ordinary_offline_reload(indexed, commands, label):
    def unique(name):
        require(len(indexed.get(name, [])) == 1, "Missing/repeated reload capture: " + name)
        return indexed[name][0]
    saved, loaded = unique(label + "-saved"), unique(label)
    start, end = saved["input_index"], loaded["input_index"]
    require(start < end and saved["state"].get("saved", 0) > 0,
            "Ordinary Save was not observed before Continue")
    require(coral.shared.retained_state(saved["state"]) == coral.shared.retained_state(loaded["state"])
            and saved["state"]["helixCross"]["raw"] == loaded["state"]["helixCross"]["raw"]
            and saved["state"]["helixRegion"]["raw"] == loaded["state"]["helixRegion"]["raw"],
            "Offline Save/Continue changed identity, research or location")
    between = [parts[1] for parts in commands[start + 1:end]]
    require("disconnect" in between and "reset" in between
            and between.index("disconnect") < between.index("reset")
            and not {"connect", "settingsconnect"}.intersection(between)
            and loaded["state"]["settings"]["available"] == 0,
            "Reload silently reconnected or was not offline")
    return loaded


REQUIRED_RESEARCH = {
    "region-seed-loaded": 0, "research-offer-cancelled": 0, "research-started": 1,
    "shelter-cancelled-try": 1, "shelter-cancelled-record": 1, "shelter-recorded": 3,
    "exposure-cancelled-try": 3, "exposure-cancelled-record": 3, "exposure-recorded": 7,
    "compare-wrong-unchanged": 7, "compare-cancel-unchanged": 7, "research-completed": 15,
    "research-replay-unchanged": 15, "region-laboratory-returned": 15,
}


def verify(directory):
    directory = directory.resolve()
    build, run, seed, report = (read_json(directory / name) for name in
                               ("build.json", "run.json", "seed.json", "region-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-first-native-region"
            and report.get("status") == "passed-state-assertions", "Region route is incomplete")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}
            and Path(seed["path"]).resolve() != (directory / "emerald-hack.sav").resolve()
            and digest(seed["path"]) == seed["sha256"], "Separate immutable copied predecessor required")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Region report/build binding differs: " + key)
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played fixture ROM differs")
    coral.birth.stopped_processes(run)
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Immutable native package differs")
    native = coral.NativeSave(build)
    predecessor = coral.native_bindings(native, package)
    require(native.layout("gHelixCrossAdmissionReleased", 1) == (0,), "Region ROM enables CORAL admission")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)

    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated required regional capture: " + label)
        return indexed[label][0]

    initial = unique("region-seed-loaded")
    first = initial["state"]
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    require(bytes.fromhex(source["helix"]["raw"])[16:48].hex() in (predecessor, package["package_sha256"]),
            "Source seed has no explicit compatible package binding")
    source["helixRegion"] = saved_research(native, source_save)
    require(research(source) == research(first) == 0, "Region starts with fabricated research history")
    preserved_snapshot(first, source, package["native_mapping"])
    require(first["quest"] == 3 and all(source["companion"][area] == first["companion"][area]
                                       for area in ("party", "boxed")), "Continue changed the accepted seed")
    previous, required_order = 0, []
    for name, expected in REQUIRED_RESEARCH.items():
        checkpoint = unique(name)
        require(research(checkpoint["state"]) == expected, "Research state differs at " + name)
        required_order.append(checkpoint["input_index"])
    require(required_order == sorted(required_order), "Research cancellation/record/replay route is out of order")
    for checkpoint in report["checkpoints"]:
        state = checkpoint["state"]
        preserved_snapshot(state, source, package["native_mapping"])
        current = research(state)
        require(previous | current == current, "Recorded research was erased or rewound")
        previous = current

    perimeters = {"village": ((2, 2), (29, 2), (2, 25), (29, 25)),
                  "trail": ((2, 2), (21, 2), (2, 29), (21, 29)),
                  "post": ((1, 3), (10, 3), (1, 8), (10, 8))}
    for name, corners in perimeters.items():
        for label, point in [(name + "-perimeter-" + str(index), point) for index, point in enumerate(corners, 1)] + [
                (name + "-collision-west", corners[0]), (name + "-collision-east", corners[1])]:
            state = unique(label)["state"]
            require((state["group"], state["map"]) == MAPS[name] and (state["x"], state["y"]) == point,
                    "Map perimeter or native collision evidence differs: " + label)
        unique(name + "-explored")
    for label in ("village-resident-unchanged", "village-sign-south-unchanged", "village-sign-north-unchanged",
                  "village-care-cancelled", "village-care-completed"):
        unique(label)
    boxed, withdrawn = unique("notes-founder-boxed"), unique("notes-founder-withdrawn")
    require(boxed["input_index"] < withdrawn["input_index"]
            and coral.find_individual(boxed["state"], package["native_mapping"][0])["box"] >= 0
            and coral.find_individual(withdrawn["state"], package["native_mapping"][0])["box"] == -1,
            "Existing founder was not ordinarily deposited and withdrawn")

    # Inputs cannot hide an unsaved child/reward between selected screenshots.
    child = package["native_mapping"][3]
    for entry in inputs:
        state = entry["state"]
        require(not any(mon.get("species") == child["species"] or mon.get("personality") == child["personality"]
                        for area in ("party", "boxed") for mon in state.get("companion", {}).get(area, [])),
                "Regional input history includes CORAL admission")
        require((state.get("helixCross") or {}).get("raw") in (None, "00" * 20),
                "Regional input history includes a cross receipt/reward")

    reloads, covered_maps, counters = [], set(), [source_save["counter"]]
    for item in report.get("ordinary_saves", []):
        label = item["label"]
        require(label not in [entry["label"] for entry in reloads], "Duplicate ordinary-save proof")
        loaded = ordinary_offline_reload(indexed, commands, label)
        path = Path(item["path"]).resolve()
        require(path.is_relative_to(directory / "save-checkpoints") and digest(path) == item["sha256"],
                "Missing/changed/out-of-run ordinary save copy")
        saved, snapshot = coral.saved_snapshot(native, path, loaded["state"])
        snapshot["helixRegion"] = saved_research(native, saved)
        preserved_snapshot(snapshot, source, package["native_mapping"])
        require(snapshot["helixRegion"]["raw"] == loaded["state"]["helixRegion"]["raw"] == item["research_raw"]
                and all(snapshot["companion"][area] == loaded["state"]["companion"][area] for area in ("party", "boxed")),
                "Archived ordinary save differs from offline loaded state")
        x, y, group, map_number = struct.unpack_from("<HHBB", saved["block1"])
        location = [group, map_number, x, y]
        require(location == item["location"] == [loaded["state"][key] for key in ("group", "map", "x", "y")],
                "Archived save does not retain its exact played map/location")
        counters.append(saved["counter"])
        covered_maps.add((group, map_number))
        reloads.append({"label": label, "path": str(path), "sha256": item["sha256"],
                        "save_counter": saved["counter"], "location": location, "research": research(snapshot)})
    require(set(MAPS.values()) <= covered_maps, "Every new map requires its own offline Save/Continue and retained save")
    require(all(a < b for a, b in zip(counters, counters[1:])), "Ordinary saves did not advance the source counter")

    # Native blocked explanations and true pending sheets before and after research.
    for prefix, expected in (("region-before", 0), ("region-after", 15)):
        completed = unique(prefix + "-locked-unchanged")
        pending = unique(prefix + "-child-pending")
        require(research(completed["state"]) == expected and research(pending["state"]) == expected,
                "CORAL blocked checks do not bracket the new research")
        view = pending["state"]["helixPokedex"]
        require(view["open"] == 1 and view["inspection"] == 1 and view["recipe"] == 65535
                and view["metadataReady"] == 0, "Pending CORAL sheet pretends a child was born")
        pages = [item for name, items in indexed.items() if name.startswith(prefix + "-locked-page-") for item in items]
        require(pages and any(item["state"]["roster"]["script_result"] == 9 for item in pages),
                "Native blocked incubator status was not captured")
        for suffix in ("-native-list", "-native-search", "-founder-origin"):
            unique(prefix + suffix)

    final = report["final_state"]
    require(final["locked"] == 0 and final["script"] == 0
            and final["callback2"] & ~1 == build["symbols"]["CB2_Overworld"] & ~1
            and not final["helixPokedex"]["open"] and research(final) == 15,
            "Research did not finish with native field controls")
    preserved_snapshot(final, source, package["native_mapping"])
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"])
            and research(inputs[-1]["state"]) == 15, "Released final state differs from the report")
    final_save, saved_final = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    saved_final["helixRegion"] = saved_research(native, final_save)
    preserved_snapshot(saved_final, source, package["native_mapping"])
    require(research(saved_final) == 15 and all(final["companion"][area] == saved_final["companion"][area]
                                              for area in ("party", "boxed")), "Final ordinary save differs")
    x, y, group, map_number = struct.unpack_from("<HHBB", final_save["block1"])
    require([group, map_number, x, y] == [final[key] for key in ("group", "map", "x", "y")]
            and final_save["counter"] == counters[-1]
            and digest(directory / "emerald-hack.sav") == reloads[-1]["sha256"],
            "Final native location or latest ordinary save differs from its retained offline proof")
    return {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "directory": str(directory), "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "package_sha256": package["package_sha256"], "seed": seed, "source_save_counter": source_save["counter"],
            "checkpoints": len(report["checkpoints"]), "report_sha256": digest(directory / "region-report.json"),
            "inputs_sha256": digest(directory / "inputs.jsonl"), "ordinary_saves": reloads,
            "final_save_counter": final_save["counter"], "final_save_sha256": digest(directory / "emerald-hack.sav"),
            "research": 15, "new_individuals": 0, "new_parent_xp": 0, "coral": "blocked-before-and-after",
            "captured_languages": sorted({state["state"]["settings"]["language"] for state in report["checkpoints"]}),
            "diagnostics": report.get("diagnostics", []),
            "scope": "Exact native screenshots/buttons/checksum-valid saves. Visual appearance and unplayed branches require separate review."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("passed", "checkpoints", "research", "coral")}))


if __name__ == "__main__":
    main()
