#!/usr/bin/env python3
"""Read-only comparison of the utility candidate with the accepted v12c ROM.

Reads matching ELF DWARF, ROM pointers/assets and exact region package bytes.
No emulator, save edits, build, inference or installation is performed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.region_package import export_region, native_files, require, validate, verify_native, verify_predecessor_package
from genetics.adventure_package import ASSET_NAMES, verify_package
from genetics.genesis_package import content_header, verify_genesis_package
from genetics.individual_package import art_directory, combat_content_header
from hack_common import TOOLCHAIN, source_identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--previous", type=Path, default=ROOT / "artifacts/helix-region/build-v12c")
    parser.add_argument("--region-package", type=Path, default=ROOT / "artifacts/helix-utility/package-v4")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "Compiled audit output already exists")
    spec = importlib.util.spec_from_file_location("utility_assets", ROOT / "scripts/verify-helix-assets.py")
    assets = importlib.util.module_from_spec(spec); spec.loader.exec_module(assets)
    common = assets.common
    builds = [args.previous.resolve(), args.build.resolve()]
    manifests = [json.loads((p / "build.json").read_bytes()) for p in builds]
    roms = [(p / "pokeemerald.gba").read_bytes() for p in builds]
    elves = [common.Elf32((p / "pokeemerald.elf").read_bytes()) for p in builds]

    def symbol(which, key):
        entry = elves[which].symbols[key]
        return common.read_rom(roms[which], entry["address"], entry["size"])

    for i, build in enumerate(builds):
        require(manifests[i]["exit_code"] == 0, "Build did not succeed")
        require(sha256(roms[i]).hexdigest() == manifests[i]["rom_sha256"], "Retained ROM hash differs")
        require(sha256((build / "pokeemerald.elf").read_bytes()).hexdigest() == manifests[i]["elf_sha256"], "Retained ELF hash differs")
        require(manifests[i]["game_revision"] == "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f", "Pinned upstream changed")
    # build-genesis installs package headers/art temporarily and restores them.
    # Reconstruct that exact source projection in memory, without installing or
    # forgiving arbitrary differences in the working tree.
    current = source_identity()
    package = ROOT / "artifacts/helix-coral/package-v11"
    legacy = ROOT / "artifacts/individual-combat/package"
    residents = verify_genesis_package(package); previous = verify_package(legacy)
    installed_inputs = {"include/constants/aurora_adventure_content.h": combat_content_header(previous, legacy),
                        "include/constants/helix_genesis_content.h": content_header(residents, package)}
    for slot, folder in enumerate(("aurora_family_one", "aurora_family_two", "aurora_family_three"), 1):
        for name in ASSET_NAMES:
            installed_inputs[f"graphics/pokemon/{folder}/{name}"] = (art_directory(legacy, slot) / name).read_bytes()
    for slot, folder in enumerate(("helix_founder_one", "helix_founder_two", "helix_rival", "helix_child"), 1):
        for name in ASSET_NAMES:
            installed_inputs[f"graphics/pokemon/{folder}/{name}"] = (package / f"slot-{slot}" / name).read_bytes()
    projected = {"game_revision": current["game_revision"], "tracked_patch_sha256": current["tracked_patch_sha256"],
                 "untracked_files": current["untracked_files"] | {key: sha256(raw).hexdigest() for key, raw in installed_inputs.items()}}
    require(sha256(json.dumps(projected, sort_keys=True).encode()).hexdigest() == manifests[1]["source_identity_sha256"],
            "Game source or temporary package input changed after candidate build")
    predecessor = verify_predecessor_package(ROOT / "artifacts/helix-region/package-v3")
    fixture = json.loads((args.region_package / "fixture.json").read_bytes())
    region = export_region(fixture, args.region_package)
    validation = validate(fixture)
    installed = verify_native(fixture, ROOT / "game")
    files, _ = native_files(fixture)
    art = assets.verify(ROOT / "artifacts/helix-coral/package-v11", builds[1])
    expressions = {**{name: f"sizeof(struct {name})" for name in (
        "SaveBlock1", "SaveBlock2", "SaveBlock3", "Pokemon", "BoxPokemon", "PokemonStorage",
        "MapHeader", "MapLayout", "MapEvents", "ObjectEventTemplate", "WarpEvent", "BgEvent", "MapConnection")},
        "party": "&((struct SaveBlock1*)0)->playerParty", "vars": "&((struct SaveBlock1*)0)->vars",
        "filler1": "&((struct SaveBlock1*)0)->filler1", "pokedex": "&((struct SaveBlock2*)0)->pokedex",
        "encryption": "&((struct SaveBlock2*)0)->encryptionKey"}
    layouts = []
    for build in builds:
        command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(build / "pokeemerald.elf")]
        for key, expression in expressions.items():
            command += ["-ex", f'printf "{key}=%u\\n", (unsigned int)({expression})']
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
        found = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
        require(found.keys() == expressions.keys(), "Incomplete matching DWARF geometry")
        layouts.append(found)
    require(layouts[0] == layouts[1], "Save or map geometry changed")
    identities = {}
    for key in ("gAuroraIndividualSaveLayout", "gAuroraRosterSaveLayout", "gAuroraAdventureSaveLayout",
                "gAuroraCombatSaveLayout", "gHelixGenesisSaveLayout", "gHelixCrossSaveLayout",
                "gPokemonBirthDateDescriptor", "gHelixRegionSaveLayout", "gHelixGenesisPackageHash",
                "gHelixGenesisIds", "gHelixGenesisPersonalities", "gHelixGenesisProfiles", "gHelixGenesisProfileHashes"):
        before, after = symbol(0, key), symbol(1, key)
        require(before == after, "Existing identity/receipt changed: " + key)
        identities[key] = sha256(after).hexdigest()
    require(struct.unpack("<I", symbol(1, "gHelixCrossAdmissionReleased")) == (0,), "CORAL was released")
    require(struct.unpack("<4I", symbol(1, "gHelixRegionSaveLayout")) == (layouts[1]["vars"], 0x40FF, 2, 1), "Regional save allocation changed")
    utility = struct.unpack("<5H", symbol(1, "gHelixUtilityDescriptor"))
    require(utility == (1, 0x521F, 0x523F, 0x525F, 6), "Utility descriptor differs")
    title = {}
    for key in ("gHelixGeneratedTitleDescriptor", "gHelixGeneratedTitleSourceHash", "gHelixGeneratedTitleTiles",
                "gHelixGeneratedTitleMap", "gHelixGeneratedTitlePalette", "gHelixTitleSpriteDescriptor",
                "gHelixTitleSpriteFrames", "gHelixTitleSpriteRegions"):
        before, after = symbol(0, key), symbol(1, key)
        require(before == after, "Compiled title asset changed: " + key)
        title[key] = {"bytes": len(after), "sha256": sha256(after).hexdigest()}
    require(manifests[0]["generated_presentation"] == manifests[1]["generated_presentation"], "Title provenance changed")
    require(tuple(layouts[1][key] for key in ("MapHeader", "MapLayout", "MapEvents", "WarpEvent", "ObjectEventTemplate", "BgEvent", "MapConnection"))
            == (28, 28, 20, 8, 24, 12, 12), "Unsupported compiled map geometry")

    def read(address, count): return common.read_rom(roms[1], address, count)
    def u32(address): return struct.unpack("<I", read(address, 4))[0]
    ids = {m["map_json"]["id"]: (m["group"], m["number"]) for m in fixture["maps"]}
    maps = []
    for item in fixture["maps"]:
        header = u32(u32(elves[1].symbols["gMapGroups"]["address"] + 4 * item["group"]) + 4 * item["number"])
        require(header == elves[1].symbols[item["name"]]["address"], "Compiled map address differs")
        layout, events, scripts, connections = struct.unpack("<4I", read(header, 16))
        layout_id = struct.unpack("<H", read(header + 18, 2))[0]
        require(layout_id == 786 + item["number"], "Compiled permanent layout ID differs")
        width, height, border, grid, primary, secondary, frlg, bw, bh, _ = struct.unpack("<ii4I4B", read(layout, 28))
        want = item["layout"]
        require((width, height, frlg, bw, bh) == (want["width"], want["height"], 0, 0, 0), "Compiled map dimensions differ")
        require((primary, secondary) == tuple(elves[1].symbols[want[k]]["address"] for k in ("primary_tileset", "secondary_tileset")), "Compiled tilesets differ")
        for suffix, pointer, size in (("map.bin", grid, width * height * 2), ("border.bin", border, 8)):
            require(read(pointer, size) == files[f'data/layouts/{item["name"]}/{suffix}'], "Compiled grid/border differs")
        counts = tuple(read(events, 4)); native = item["map_json"]
        require(counts == tuple(len(native[k]) for k in ("object_events", "warp_events", "coord_events", "bg_events")), "Compiled event count differs")
        pointers = struct.unpack("<4I", read(events + 4, 16))
        for i, warp in enumerate(native["warp_events"]):
            x, y, elevation, dest, number, group = struct.unpack("<hh4B", read(pointers[1] + i * 8, 8))
            require((x, y, elevation, dest, group, number) == (warp["x"], warp["y"], warp["elevation"], int(warp["dest_warp_id"]), *ids[warp["dest_map"]]), "Compiled warp differs")
        for kind, index, stride, offset in (("object_events", 0, 24, 16), ("bg_events", 3, 12, 8)):
            for i, event in enumerate(native[kind]):
                at = pointers[index] + i * stride
                x, y = struct.unpack("<hh", read(at + (4 if index == 0 else 0), 4))
                require((x, y) == (event["x"], event["y"])
                        and u32(at + offset) == elves[1].symbols[event["script"]]["address"], "Compiled interaction binding differs")
        expected = native["connections"] or []
        require((u32(connections) if connections else 0) == len(expected), "Compiled connection count differs")
        for i, conn in enumerate(expected):
            direction, offset, group, number = struct.unpack("<B3xiBB2x", read(u32(connections + 4) + i * 12, 12))
            require((direction, offset, group, number) == ({"down": 1, "up": 2, "left": 3, "right": 4}[conn["direction"]], conn["offset"], *ids[conn["map"]]), "Compiled connection differs")
        if item["name"] == "HelixFieldVillage":
            callback = elves[1].symbols["HelixFieldVillage_OnLoad"]["address"]
            helper = elves[1].symbols["HelixRegion_ApplyUtilityLayout"]["address"]
            require(read(scripts, 6) == b"\1" + struct.pack("<I", callback) + b"\0", "Compiled ON_LOAD binding differs")
            require(read(callback, 6) == b"\4" + struct.pack("<I", helper) + b"\2", "Compiled callback must call helper and end")
        else:
            require(read(scripts, 1) == b"\0", "Retained map script changed")
        maps.append({"name": item["name"], "address": [item["group"], item["number"]], "header_pointer": header,
                     "layout_pointer": layout, "layout_id": layout_id, "grid_sha256": sha256(read(grid, width * height * 2)).hexdigest(), "event_counts": counts})
    lab_layouts = []
    for i in (0, 1):
        def old_read(address, count): return common.read_rom(roms[i], address, count)
        def old_u32(address): return struct.unpack("<I", old_read(address, 4))[0]
        header = old_u32(old_u32(elves[i].symbols["gMapGroups"]["address"] + 4 * 2) + 4 * 5)
        require(header == elves[i].symbols["HelixLaboratory"]["address"], "Laboratory permanent address changed")
        layout = old_u32(header)
        width, height, border, grid = struct.unpack("<iiII", old_read(layout, 16))
        require((width, height) == (13, 13), "Laboratory dimensions changed")
        lab_layouts.append({"width": width, "height": height, "border_sha256": sha256(old_read(border, 8)).hexdigest(),
                            "grid_sha256": sha256(old_read(grid, width * height * 2)).hexdigest()})
    require(lab_layouts[0] == lab_layouts[1], "Compiled laboratory grid/black border changed")
    allocated = [s for s in elves[1].sections if s["flags"] & 2]
    budget = {}
    for label, base, capacity in (("ewram", 0x02000000, 262144), ("iwram", 0x03000000, 32768)):
        used = max(s["addr"] + s["size"] - base for s in allocated if base <= s["addr"] < base + capacity)
        require(used <= capacity, "Linked memory budget exceeded")
        budget[label] = {"linked_high_water_bytes": used, "capacity_bytes": capacity}
    loads = [p for p in elves[1].programs if p["type"] == 1 and p["filesz"] and 0x08000000 <= p["paddr"] < 0x0A000000]
    budget["rom"] = {"linked_high_water_bytes": max(p["paddr"] + p["filesz"] for p in loads) - 0x08000000, "capacity_bytes": 33554432}
    report = {"schema_version": 1, "checked_at_utc": datetime.now(timezone.utc).isoformat(), "status": "passed_compiled_audit",
              "build": str(builds[1].relative_to(ROOT)), "previous_build": str(builds[0].relative_to(ROOT)),
              "rom_sha256": manifests[1]["rom_sha256"], "elf_sha256": manifests[1]["elf_sha256"],
              "source_identity_sha256": manifests[1]["source_identity_sha256"], "region_package_sha256": region["package_sha256"],
              "build_source_projection": "exact current source plus verified temporary build-genesis package headers/art; no files written",
              "predecessor_verification": predecessor, "installed_native": installed, "region_validation": validation,
              "save_and_map_geometry": layouts[1], "save_geometry_matches_v12c": True, "coral_locked": True,
              "unchanged_identity_descriptors": identities, "utility_descriptor": utility, "compiled_maps": maps,
              "unchanged_laboratory_layout": lab_layouts[1],
              "title_assets": title, "resident_assets": art, "linked_memory_budget": budget,
              "limitations": ["Compiled evidence does not establish mGBA playability, visuals, or save continuation.",
                              "Linked memory slack is not measured runtime free heap or stack."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True); stream.write("\n")
    print(json.dumps({"status": report["status"], "output": str(args.output), "rom_sha256": report["rom_sha256"],
                      "maps": len(maps), "individuals": len(art["residents"]), "memory": budget}, indent=2))


if __name__ == "__main__":
    main()
