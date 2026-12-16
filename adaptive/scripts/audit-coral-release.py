#!/usr/bin/env python3
"""Read-only CORAL release audit; write evidence only to a new output directory.

snapshot freezes the old preservation manifests and every currently retained
artifact. check delegates exact-path comparison to verify-preserved-files.py;
it never silently adds later files to the baseline. No save bytes are decoded or
modified by this utility.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PINNED = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
OLD_MANIFESTS = (
    "artifacts/helix-birth-dates/preservation-before-v10.json",
    "artifacts/helix-coral/preserved-before.json",
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_new(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def stamp(path: Path) -> dict:
    stat = path.stat()
    return {
        "size": stat.st_size,
        "mtime_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        "birthtime_utc": datetime.fromtimestamp(stat.st_birthtime, timezone.utc).isoformat()
        if hasattr(stat, "st_birthtime") else None,
    }


def snapshot(output: Path) -> None:
    if (output / "preserved-before.json").exists():
        raise ValueError("Existing preservation baseline is immutable")
    revision = subprocess.check_output(["git", "-C", str(ROOT / "game"), "rev-parse", "HEAD"], text=True).strip()
    if revision != PINNED:
        raise ValueError("Pinned upstream differs")
    expected = {}
    origins = {}
    for name in OLD_MANIFESTS:
        manifest_path = ROOT / name
        manifest = json.loads(manifest_path.read_text())
        origins[name] = {"sha256": digest(manifest_path), "count": len(manifest)}
        for raw_path, checksum in manifest.items():
            path = (ROOT / raw_path).resolve()
            if not path.is_relative_to(ROOT):
                raise ValueError("Old preservation manifest escaped repository")
            key = str(path.relative_to(ROOT))
            if key in expected and expected[key] != checksum:
                raise ValueError(f"Old preservation manifests disagree: {key}")
            expected[key] = checksum
    paths = {ROOT / name for name in expected}
    # Capture the finite path inventory before hashing. Exclude only this audit's
    # output; all accepted builds/packages/runs and ignored artifacts are included.
    paths.update(p for p in (ROOT / "artifacts").rglob("*") if p.is_file() and not p.is_relative_to(output))
    paths.update(p for p in (ROOT / ".local").rglob("*.sav") if p.is_file())
    ordered = sorted(paths)
    started = datetime.now(timezone.utc).isoformat()
    hashes, metadata, changed = {}, {}, []
    for path in ordered:
        key = str(path.relative_to(ROOT))
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or symbolic protected file: {key}")
        hashes[key] = digest(path)
        metadata[key] = stamp(path)
        if key in expected and expected[key] != hashes[key]:
            changed.append(key)
    # Always retain an audit finding; do not silently bless historical drift.
    write_new(output / "preserved-before.json", hashes)
    write_new(output / "preservation-inventory.json", {
        "schema_version": 1, "started_at_utc": started,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "game_revision": revision, "old_manifests": origins,
        "protected_count": len(hashes), "protected_bytes": sum(v["size"] for v in metadata.values()),
        "prior_manifest_paths": len(expected), "prior_manifest_changed": changed,
        "files": metadata,
    })
    print(json.dumps({"protected_count": len(hashes), "prior_manifest_changed": changed, "output": str(output)}, indent=2))
    if changed:
        raise ValueError("Historical baseline drift requires explanation")


def check(output: Path, label: str) -> None:
    baseline = output / "preserved-before.json"
    manifest = json.loads(baseline.read_text())
    after, report = output / f"preserved-after-{label}.json", output / f"preservation-{label}.json"
    if after.exists() or report.exists():
        raise ValueError("Existing comparison evidence is immutable; choose another label")
    subprocess.run([sys.executable, str(ROOT / "scripts/verify-preserved-files.py"),
                    "--before", str(baseline), "--after", str(after), "--report", str(report),
                    "--expected-count", str(len(manifest))], check=True)
    arrivals = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "artifacts").rglob("*")
                      if p.is_file() and not p.is_relative_to(output) and str(p.relative_to(ROOT)) not in manifest)
    write_new(output / f"later-files-{label}.json", {
        "schema_version": 1, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "New artifact paths reported separately; original baseline is never refreshed",
        "new_files": arrivals,
    })


def compiled(output: Path, build: Path, label: str) -> None:
    """Independently read actual ROM pointers/pixels and matching ELF geometry."""
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    from hack_common import TOOLCHAIN
    from genetics.region_package import validate, native_files, verify_append_only
    spec = importlib.util.spec_from_file_location("release_helix_assets", ROOT / "scripts/verify-helix-assets.py")
    assets = importlib.util.module_from_spec(spec); spec.loader.exec_module(assets)
    common = assets.common
    package = ROOT / "artifacts/helix-coral/package-v11"
    old = ROOT / "artifacts/helix-coral/build-v11c"
    builds = [old, build]
    manifests = [json.loads((directory / "build.json").read_bytes()) for directory in builds]
    roms = [(directory / "pokeemerald.gba").read_bytes() for directory in builds]
    elves = [common.Elf32((directory / "pokeemerald.elf").read_bytes()) for directory in builds]
    def need(condition, message):
        if not condition: raise ValueError(message)
    def symbol(which, name, size=None):
        entry = elves[which].symbols[name]
        return common.read_rom(roms[which], entry["address"], size or entry["size"])
    for which in (0, 1):
        need(digest(builds[which] / "pokeemerald.gba") == manifests[which]["rom_sha256"], "ROM hash differs")
        need(digest(builds[which] / "pokeemerald.elf") == manifests[which]["elf_sha256"], "ELF hash differs")
        need(manifests[which]["game_revision"] == PINNED, "Upstream changed")
    art = assets.verify(package, build)
    write_new(output / f"compiled-assets-{label}.json", art)
    expressions = {**{name: f"sizeof(struct {name})" for name in ("SaveBlock1", "SaveBlock2", "SaveBlock3", "Pokemon", "BoxPokemon", "PokemonStorage", "MapHeader", "MapLayout", "MapEvents", "ObjectEventTemplate", "WarpEvent", "BgEvent", "MapConnection")},
                   "party": "&((struct SaveBlock1*)0)->playerParty", "vars": "&((struct SaveBlock1*)0)->vars", "filler1": "&((struct SaveBlock1*)0)->filler1",
                   "pokedex": "&((struct SaveBlock2*)0)->pokedex", "encryption": "&((struct SaveBlock2*)0)->encryptionKey"}
    layouts = []
    for directory in builds:
        command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(directory / "pokeemerald.elf")]
        for key, expression in expressions.items():
            command.extend(["-ex", f'printf "{key}=%u\\n", (unsigned int)({expression})'])
        completed = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
        values = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", completed.stdout, re.M)}
        need(values.keys() == expressions.keys(), "Missing matching DWARF geometry")
        layouts.append(values)
    need(layouts[0] == layouts[1], "Native save or map geometry changed")
    for key in ("gAuroraIndividualSaveLayout", "gAuroraRosterSaveLayout", "gAuroraAdventureSaveLayout", "gAuroraCombatSaveLayout", "gHelixGenesisSaveLayout", "gHelixCrossSaveLayout", "gPokemonBirthDateDescriptor",
                "gHelixGenesisPackageHash", "gHelixGenesisIds", "gHelixGenesisPersonalities", "gHelixGenesisProfiles", "gHelixGenesisProfileHashes"):
        need(symbol(0, key) == symbol(1, key), "Existing identity/receipt/geometry changed: " + key)
    need(struct.unpack("<I", symbol(1, "gHelixCrossAdmissionReleased"))[0] == 0, "CORAL birth was released")
    need(struct.unpack("<4I", symbol(1, "gHelixRegionSaveLayout")) == (layouts[1]["vars"], 0x40FF, 2, 1), "Region receipt allocation differs")
    title = {}
    for key in ("gHelixGeneratedTitleDescriptor", "gHelixGeneratedTitleSourceHash", "gHelixGeneratedTitleTiles", "gHelixGeneratedTitleMap", "gHelixGeneratedTitlePalette", "gHelixTitleSpriteDescriptor", "gHelixTitleSpriteFrames", "gHelixTitleSpriteRegions"):
        before, after = symbol(0, key), symbol(1, key)
        need(before == after, "Compiled approved title asset changed: " + key)
        title[key] = {"bytes": len(after), "sha256": hashlib.sha256(after).hexdigest()}
    need(manifests[0]["generated_presentation"] == manifests[1]["generated_presentation"], "Title provenance changed")
    fixture = json.loads((ROOT / "data/regions/helix-field-v1.json").read_text())
    validation = validate(fixture); files, _ = native_files(fixture)
    need(layouts[1]["MapHeader"] == 28 and layouts[1]["MapLayout"] == 28 and layouts[1]["MapEvents"] == 20
         and layouts[1]["WarpEvent"] == 8 and layouts[1]["ObjectEventTemplate"] == 24
         and layouts[1]["BgEvent"] == 12 and layouts[1]["MapConnection"] == 12, "Unsupported compiled map geometry")
    def read(address, count): return common.read_rom(roms[1], address, count)
    def u32(address): return struct.unpack("<I", read(address, 4))[0]
    ids = {m["map_json"]["id"]: (m["group"], m["number"]) for m in fixture["maps"]}
    maps = []
    for item in fixture["maps"]:
        header = u32(u32(elves[1].symbols["gMapGroups"]["address"] + 4 * item["group"]) + 4 * item["number"])
        need(header == elves[1].symbols[item["name"]]["address"], "Compiled positional map ID differs")
        layout, events, scripts, connections = struct.unpack("<4I", read(header, 16))
        width, height, border, grid, primary, secondary, frlg, bw, bh, pad = struct.unpack("<ii4I4B", read(layout, 28))
        want = item["layout"]
        # Emerald mapjson deliberately writes zero border-dimension bytes; its
        # fieldmap.c uses an implicit 2x2 border. FRLG variable borders differ.
        need((width, height, frlg, bw, bh) == (want["width"], want["height"], 0, 0, 0)
             and want["border_width"] == want["border_height"] == 2, "Compiled dimensions differ")
        need(primary == elves[1].symbols[want["primary_tileset"]]["address"] and secondary == elves[1].symbols[want["secondary_tileset"]]["address"], "Compiled tileset bindings differ")
        for suffix, pointer, count in (("map.bin", grid, width * height * 2), ("border.bin", border, 8)):
            need(read(pointer, count) == files[f'data/layouts/{item["name"]}/{suffix}'], "Compiled metatile/collision grid differs")
        counts = tuple(read(events, 4)); native = item["map_json"]
        need(counts == tuple(len(native[k]) for k in ("object_events", "warp_events", "coord_events", "bg_events")), "Compiled event counts differ")
        pointers = struct.unpack("<4I", read(events + 4, 16))
        for idx, warp in enumerate(native["warp_events"]):
            x, y, elevation, dest_warp, number, group = struct.unpack("<hh4B", read(pointers[1] + idx * 8, 8))
            need((x, y, elevation, dest_warp, group, number) == (warp["x"], warp["y"], warp["elevation"], int(warp["dest_warp_id"]), *ids[warp["dest_map"]]), "Compiled warp destination differs")
        for kind, index, stride, offset in (("object_events", 0, 24, 16), ("bg_events", 3, 12, 8)):
            for idx, event in enumerate(native[kind]):
                at = pointers[index] + idx * stride
                x, y = struct.unpack("<hh", read(at + (4 if index == 0 else 0), 4))
                need((x, y) == (event["x"], event["y"]) and u32(at + offset) == elves[1].symbols[event["script"]]["address"], "Compiled interaction binding differs")
        expected_connections = native["connections"] or []
        need((u32(connections) if connections else 0) == len(expected_connections), "Compiled connection count differs")
        for idx, connection in enumerate(expected_connections):
            direction, offset, group, number = struct.unpack("<B3xiBB2x", read(u32(connections + 4) + idx * 12, 12))
            need((direction, offset, group, number) == ({"down": 1, "up": 2, "left": 3, "right": 4}[connection["direction"]], connection["offset"], *ids[connection["map"]]), "Compiled map connection differs")
        need(read(scripts, 1) == b"\0", "Generated empty map script differs")
        maps.append({"name": item["name"], "group": item["group"], "number": item["number"], "header_address": header, "layout_address": layout, "width": width, "height": height, "compiled_grid_sha256": hashlib.sha256(read(grid, width * height * 2)).hexdigest(), "event_counts": counts})
    sections = [s for s in elves[1].sections if s["flags"] & 2]
    budget = {}
    for label_, base, capacity in (("ewram", 0x02000000, 262144), ("iwram", 0x03000000, 32768)):
        used = max(s["addr"] + s["size"] - base for s in sections if base <= s["addr"] < base + capacity)
        budget[label_] = {"linked_high_water_bytes": used, "capacity_bytes": capacity}
    loads = [p for p in elves[1].programs if p["type"] == 1 and p["filesz"] and 0x08000000 <= p["paddr"] < 0x0A000000]
    budget["rom"] = {"linked_high_water_bytes": max(p["paddr"] + p["filesz"] for p in loads) - 0x08000000, "capacity_bytes": 33554432}
    report = {"schema_version": 1, "build": str(build.relative_to(ROOT)), "rom_sha256": manifests[1]["rom_sha256"], "elf_sha256": manifests[1]["elf_sha256"], "helix_package_sha256": art["helix_package_sha256"],
              "save_and_map_geometry": layouts[1], "save_geometry_matches_v11c": True, "old_identity_receipt_descriptors_unchanged": True, "coral_locked": True,
              "title_compiled_assets": title, "title_provenance_unchanged": True, "title_cadence_replayed": False,
              "compiled_maps": maps, "region_validation": validation, "linked_memory_budget": budget,
              "append_only": verify_append_only(json.loads((output / "region-native-before.json").read_text()), ROOT / "game"),
              "limitations": ["No emulator action is performed by this audit; gameplay and visual review are separate.", "Linked memory slack is not measured runtime free heap or stack."]}
    write_new(output / f"compiled-audit-{label}.json", report)
    print(json.dumps({"passed": True, "build": report["build"], "maps": len(maps), "resident_art": len(art["residents"]), "save_geometry_unchanged": True, "title_preserved": True, "budget": budget}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("snapshot", "check", "compiled"))
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/helix-coral-release")
    parser.add_argument("--label", default="final")
    parser.add_argument("--build", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "artifacts"):
        raise ValueError("Audit output must remain under repository artifacts")
    if not args.label.replace("-", "").replace("_", "").isalnum():
        raise ValueError("Invalid comparison label")
    if args.action == "snapshot":
        snapshot(output)
    elif args.action == "check":
        check(output, args.label)
    else:
        if args.build is None: raise ValueError("Compiled audit requires --build")
        compiled(output, args.build.resolve(), args.label)
