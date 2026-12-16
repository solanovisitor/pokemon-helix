#!/usr/bin/env python3
"""Read-only compiled Helix resident art verification against its exact package."""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.genesis_package import verify_genesis_package
from genetics.roster import gba_asset
from hack_common import write_json

spec = importlib.util.spec_from_file_location("helix_asset_common", Path(__file__).with_name("verify-adventure-art.py"))
common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(common)


def verify(package, build):
    manifest = verify_genesis_package(package)
    report = json.loads((build / "build.json").read_bytes())
    if report.get("exit_code") != 0 or report.get("helix_package_sha256") != manifest["package_sha256"]:
        raise ValueError("successful build must match the explicitly selected Helix package")
    files = {name: (build / name).read_bytes() for name in ("pokeemerald.gba", "pokeemerald.elf")}
    for name, raw in files.items():
        if sha256(raw).hexdigest() != report["artifacts"][name]["sha256"]:
            raise ValueError("selected retained ROM/ELF changed")
    rom, elf = files["pokeemerald.gba"], common.Elf32(files["pokeemerald.elf"])
    for segment in elf.programs:
        if segment["type"] == 1 and segment["filesz"]:
            if common.read_rom(rom, segment["paddr"], segment["filesz"]) != files["pokeemerald.elf"][segment["offset"]:segment["offset"] + segment["filesz"]]:
                raise ValueError("ROM no longer matches ELF load bytes")
    mappings = manifest["native_mapping"]
    dwarf = common.dwarf_layout(build / "pokeemerald.elf", [m["species"] for m in mappings])
    rows = []
    for index, mapping in enumerate(mappings):
        suffix = ("HelixFounderOne", "HelixFounderTwo", "HelixRival", "HelixChild")[index]
        table = elf.symbols["gSpeciesInfo"]["address"] + dwarf["species_size"] * mapping["species"]
        if dwarf[f"icon_palette_{mapping['species']}"] != 3:
            raise ValueError("Helix resident icon palette index changed")
        for field in ("frontPicFemale", "backPicFemale", "paletteFemale", "shinyPaletteFemale", "iconSpriteFemale"):
            if struct.unpack("<I", common.read_rom(rom, table + dwarf[field], 4))[0] != 0:
                raise ValueError("gender-specific art can override accepted resident art")
        assets, front_palette = {}, None
        for role, field, prefix in (("front", "frontPic", "gMonFrontPic_"), ("back", "backPic", "gMonBackPic_"), ("icon", "iconSprite", "gMonIcon_")):
            tiles, palette = gba_asset((package / f"slot-{index + 1}/{role}.png").read_bytes(), width=32 if role == "icon" else 64, height=64)
            symbol = elf.symbols[prefix + suffix]
            pointer = struct.unpack("<I", common.read_rom(rom, table + dwarf[field], 4))[0]
            if pointer != symbol["address"]:
                raise ValueError("species table does not reference its own reviewed resident art")
            raw = common.read_rom(rom, pointer, symbol["size"])
            decoded = raw if role == "icon" else common.decompress(raw)
            if decoded != tiles:
                raise ValueError("compiled sprite pixels differ from accepted conversion")
            if role == "front":
                front_palette = palette
            elif role == "back" and palette != front_palette:
                raise ValueError("back palette differs from front palette")
            elif role == "icon" and common.read_rom(rom, dwarf["icon_palette3_pointer"], len(palette)) != palette:
                raise ValueError("actual global icon palette differs")
            assets[role] = {"symbol": prefix + suffix, "address": pointer, "compiled_bytes": len(raw), "decoded_sha256": sha256(decoded).hexdigest()}
        for field in ("palette", "shinyPalette"):
            pointer = struct.unpack("<I", common.read_rom(rom, table + dwarf[field], 4))[0]
            if pointer != elf.symbols["gMonPalette_" + suffix]["address"] or common.read_rom(rom, pointer, len(front_palette)) != front_palette:
                raise ValueError("compiled normal/shiny palette differs from accepted appearance")
        rows.append({"individual_id": mapping["individual_id"], "species": mapping["species"], "assets": assets})
    return {"status": "passed_compiled_pixels_and_table_bindings", "helix_package_sha256": manifest["package_sha256"],
        "rom_sha256": sha256(rom).hexdigest(), "elf_sha256": sha256(files["pokeemerald.elf"]).hexdigest(),
        "residents": rows, "save_sizes": {key: dwarf[key] for key in ("save_block_1", "save_block_2", "save_block_3", "pokemon_storage")},
        "limitations": ["Compiled asset equality is separate from actual mGBA rendering and gameplay acceptance."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = verify(args.package.resolve(), args.build.resolve())
    write_json(args.output, result)
    print(json.dumps(result, indent=2))
