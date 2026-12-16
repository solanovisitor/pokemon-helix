"""Read-only verification of retained package ROM/ELF assets and native budgets.

Checks actual species-table pointers, decompresses ROM sprite bytes, and compares
tiles/palettes/icons with reviewed assets. This proves compiled content binding;
mGBA screenshots and identity/battle/PC/reload assertions remain separate proof.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventure_package import verify_package
from genetics.individual_package import art_directory, verify_compiled_combat
from genetics.roster import gba_asset, decode_png
from hack_common import TOOLCHAIN, write_json


class Elf32:
    def __init__(self, raw: bytes):
        if raw[:7] != b"\x7fELF\x01\x01\x01":
            raise ValueError("expected little-endian ELF32")
        header = struct.unpack_from("<16sHHIIIIIHHHHHH", raw)
        if header[2] != 40:
            raise ValueError("expected ARM machine ELF")
        self.programs = [dict(zip(("type", "offset", "vaddr", "paddr", "filesz", "memsz", "flags", "align"),
                                 struct.unpack_from("<8I", raw, header[5] + i * header[9]))) for i in range(header[10])]
        sections = [struct.unpack_from("<10I", raw, header[6] + i * header[11]) for i in range(header[12])]
        shstr = sections[header[13]]
        strings = raw[shstr[4]:shstr[4] + shstr[5]]
        def string(table, offset):
            return table[offset:table.index(b"\0", offset)].decode()
        self.sections = [dict(zip(("name_offset", "type", "flags", "addr", "offset", "size", "link", "info", "align", "entsize"), section),
                              name=string(strings, section[0])) for section in sections]
        self.symbols = {}
        for section in self.sections:
            if section["type"] != 2:
                continue
            table = self.sections[section["link"]]
            names = raw[table["offset"]:table["offset"] + table["size"]]
            for at in range(section["offset"], section["offset"] + section["size"], section["entsize"]):
                name, value, size, info, _, shndx = struct.unpack_from("<IIIBBH", raw, at)
                if name and shndx:
                    self.symbols[string(names, name)] = {"address": value, "size": size, "binding": info >> 4, "section": shndx}


def dwarf_layout(elf_path: Path, species: list[int]) -> dict:
    expressions = {"species_size": "sizeof(struct SpeciesInfo)",
                   **{field: f"&((struct SpeciesInfo*)0)->{field}" for field in ("frontPic", "backPic", "palette", "shinyPalette", "iconSprite", "frontPicFemale", "backPicFemale", "paletteFemale", "shinyPaletteFemale", "iconSpriteFemale")},
                   **{f"save_block_{i}": f"sizeof(struct SaveBlock{i})" for i in (1, 2, 3)},
                   "icon_palette3_pointer": "gMonIconPaletteTable[3].data",
                   "pokemon_storage": "sizeof(struct PokemonStorage)", "individual_record": "sizeof(struct AuroraIndividualRecord)",
                   "adventure_record": "sizeof(struct AuroraAdventureRecord)",
                   **{f"icon_palette_{number}": f"gSpeciesInfo[{number}].iconPalIndex" for number in species}}
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(elf_path)]
    for name, expression in expressions.items():
        command.extend(["-ex", f'printf "{name}=%u\\n", (unsigned int)({expression})'])
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    values = {name: int(value) for name, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
    if values.keys() != expressions.keys():
        raise ValueError("required matching ELF DWARF types/fields missing: " + result.stderr)
    return values


def decompress(raw: bytes) -> bytes:
    with tempfile.TemporaryDirectory(prefix="aurora-readonly-smol-") as directory:
        source, output = Path(directory) / "rom.smol", Path(directory) / "rom.4bpp"
        source.write_bytes(raw)
        subprocess.run([str(ROOT / "game/tools/compresSmol/compresSmol"), "-d", str(source), str(output)],
                       check=True, capture_output=True, timeout=15)
        result = output.read_bytes()
    if len(result) != 2048:
        raise ValueError("native sprite does not decode to exactly one 64x64 frame")
    return result


def read_rom(rom: bytes, address: int, count: int) -> bytes:
    offset = address - 0x08000000
    if not 0 <= offset <= len(rom) - count or count <= 0:
        raise ValueError("native symbol outside matching ROM")
    return rom[offset:offset + count]


def native_budget(elf: Elf32, dwarf: dict, rom: bytes, *, resident_capacity: int = 2) -> dict:
    if type(resident_capacity) is not int or resident_capacity not in (2, 3):
        raise ValueError("unsupported measured resident capacity")
    sections = [section for section in elf.sections if section["flags"] & 2]
    def ram(start, size):
        selected = [section for section in sections if start <= section["addr"] < start + size]
        used = max((section["addr"] + section["size"] - start for section in selected), default=0)
        return {"capacity_bytes": size, "linked_high_water_bytes": used, "unallocated_by_sections_bytes": size - used,
                "sections": [{key: section[key] for key in ("name", "addr", "size")} for section in selected]}
    loads = [segment for segment in elf.programs if segment["type"] == 1 and segment["filesz"] and 0x08000000 <= segment["paddr"] < 0x0A000000]
    used = max(segment["paddr"] + segment["filesz"] for segment in loads) - 0x08000000
    save = {"save_block_1": {"measured_bytes": dwarf["save_block_1"], "sector_payload_capacity_bytes": 3968 * 4},
            "save_block_2": {"measured_bytes": dwarf["save_block_2"], "sector_payload_capacity_bytes": 3968},
            "save_block_3": {"measured_bytes": dwarf["save_block_3"], "sector_payload_capacity_bytes": 116 * 14},
            "pokemon_storage": {"measured_bytes": dwarf["pokemon_storage"], "sector_payload_capacity_bytes": 3968 * 9}}
    for info in save.values():
        info["unallocated_sector_payload_bytes"] = info["sector_payload_capacity_bytes"] - info["measured_bytes"]
    layout = struct.unpack("<24I", read_rom(rom, elf.symbols["gAuroraAdventureSaveLayout"]["address"], 96))
    roster = struct.unpack("<8I", read_rom(rom, elf.symbols["gAuroraRosterSaveLayout"]["address"], 32))
    combat_record = {}
    if resident_capacity == 3:
        combat = struct.unpack("<20I", read_rom(rom, elf.symbols["gAuroraCombatSaveLayout"]["address"], 80))
        if combat[1:3] != (32, 16):
            raise ValueError("unsupported compiled combat save record")
        combat_record = {"combat_record_bytes": combat[1], "combat_save_layout": list(combat)}
    return {"rom": {"capacity_bytes": 32 * 1024 * 1024, "actual_linked_load_bytes": sum(item["filesz"] for item in loads),
                    "linked_high_water_bytes": used, "unallocated_by_loads_bytes": 32 * 1024 * 1024 - used,
                    "padded_rom_bytes": len(rom), "method": "ELF PT_LOAD physical addresses and file sizes, excluding zero-file-size RAM reservations"},
            "ewram": ram(0x02000000, 256 * 1024), "iwram": ram(0x03000000, 32 * 1024),
            "heap_reserved_bytes": elf.symbols["gHeap"]["size"], "save": save,
            "aurora_records": {"original_bytes": dwarf["individual_record"], "roster_extension_layout": list(roster),
                               "adventure_binding_bytes": dwarf["adventure_record"], "adventure_save_layout": list(layout),
                               "chapter_and_discovery_variable_bytes": 4, "save_struct_growth_bytes": 0, **combat_record},
            "selected_native_appearance_slots": resident_capacity, "preserved_legacy_appearances": 3,
            "party_capacity": 6, "pc_capacity": 420, "native_species_bits": 11,
            "staged_capacities": {"32": "untested", "64": "untested"},
            "limits": "Section slack is not measured runtime free memory: stack, allocator pressure and rendering time require separate experiments. No 32/64-slot support claim."}


def verify(package: Path) -> dict:
    package = package.resolve()
    manifest = verify_package(package)
    build = json.loads((package / "build/build.json").read_bytes())
    if build["exit_code"] != 0 or build["adventure_package_sha256"] != manifest["package_sha256"]:
        raise ValueError("successful build is not bound to this reviewed package")
    files = {}
    for name in ("pokeemerald.elf", "pokeemerald.gba"):
        # Resolve retained files in the package, never an unrelated absolute path.
        path = package / "build" / name
        files[name] = path.read_bytes()
        if sha256(files[name]).hexdigest() != build["artifacts"][name]["sha256"]:
            raise ValueError("retained ROM/ELF checksum differs from build evidence")
    elf_raw, rom = files["pokeemerald.elf"], files["pokeemerald.gba"]
    if manifest["schema_version"] == 2:
        verify_compiled_combat(manifest, package, build, rom)
    elf = Elf32(elf_raw)
    for segment in elf.programs:
        if segment["type"] == 1 and segment["filesz"]:
            if read_rom(rom, segment["paddr"], segment["filesz"]) != elf_raw[segment["offset"]:segment["offset"] + segment["filesz"]]:
                raise ValueError("retained ROM contents do not match the ELF load segments")
    all_species = [mapping["species"] for mapping in manifest["native_mapping"]] + [1573, 1574, 1575]
    dwarf = dwarf_layout(package / "build/pokeemerald.elf", all_species)
    ids = manifest["adventure_id"] + manifest["package_sha256"] + "".join(mapping["individual_id"] for mapping in manifest["native_mapping"][:2])
    if read_rom(rom, elf.symbols["gAuroraAdventureIds"]["address"], 128) != bytes.fromhex(ids):
        raise ValueError("ROM full-identity mapping differs from package")
    rows = []
    targets = [(mapping["species"], "AuroraFamily" + ("One", "Two", "Three")[slot-1], art_directory(package,slot), mapping["individual_id"])
               for slot, mapping in enumerate(manifest["native_mapping"], 1)]
    targets.extend((species, symbol, ROOT / "game/graphics/pokemon" / folder, "preserved-legacy") for species, symbol, folder in
                   ((1573, "Lumifin", "lumifin"), (1574, "LumifinChild", "lumifin_child"), (1575, "LumifinChildEdited", "lumifin_child_edited")))
    for species, suffix, folder, identity in targets:
        table_address = elf.symbols["gSpeciesInfo"]["address"] + dwarf["species_size"] * species
        row = {"species": species, "individual_id": identity, "species_table_address": table_address,
               "icon_palette_index": dwarf[f"icon_palette_{species}"], "assets": {}}
        if row["icon_palette_index"] != 3:
            raise ValueError("native icon table points to a different palette")
        for field in ("frontPicFemale", "backPicFemale", "paletteFemale", "shinyPaletteFemale", "iconSpriteFemale"):
            if struct.unpack("<I", read_rom(rom, table_address + dwarf[field], 4))[0] != 0:
                raise ValueError("gender-specific pointer can override reviewed individual artwork")
        expected_palette = None
        for role, field, symbol in (("front", "frontPic", "gMonFrontPic_"), ("back", "backPic", "gMonBackPic_"), ("icon", "iconSprite", "gMonIcon_")):
            asset = (folder / f"{role}.png").read_bytes()
            if suffix == "Lumifin" and role == "icon":
                # Preserve the original indexed-8 PNG exactly. Its used indices
                # are still native 4bpp; do not rewrite its historical encoding.
                width, height, bits, color, chunks, rows8 = decode_png(asset)
                if (width, height, bits, color) != (32, 64, 8, 3) or any(value > 15 for row8 in rows8 for value in row8):
                    raise ValueError("legacy icon no longer fits its preserved 4bpp native indices")
                tiles = bytes(rows8[y][x] | rows8[y][x + 1] << 4
                              for ty in range(0, 64, 8) for tx in range(0, 32, 8)
                              for y in range(ty, ty + 8) for x in range(tx, tx + 8, 2))
                colors = chunks[b"PLTE"][:48]
                palette = b"".join(struct.pack("<H", colors[i] >> 3 | (colors[i + 1] >> 3) << 5 | (colors[i + 2] >> 3) << 10)
                                   for i in range(0, 48, 3))
            else:
                tiles, palette = gba_asset(asset, width=32 if role == "icon" else 64, height=64)
            address, size = (elf.symbols[symbol + suffix][key] for key in ("address", "size"))
            pointer = struct.unpack("<I", read_rom(rom, table_address + dwarf[field], 4))[0]
            if pointer != address:
                raise ValueError("species table redirects an individual's native artwork")
            retained = read_rom(rom, pointer, size)
            decoded = retained if role == "icon" else decompress(retained)
            if decoded != tiles:
                raise ValueError("compiled sprite pixels differ from retained approved artwork")
            if role != "icon":
                expected_palette = palette
            elif read_rom(rom, dwarf["icon_palette3_pointer"], 32) != palette:
                raise ValueError("compiled icon palette 3 changes the reviewed icon colors")
            row["assets"][role] = {"rom_pointer": pointer, "compressed_bytes": size, "decoded_bytes": len(decoded),
                                      "decoded_tiles_sha256": sha256(decoded).hexdigest(), "approved_png_sha256": sha256(asset).hexdigest()}
        palette_address = elf.symbols["gMonPalette_" + suffix]["address"]
        for field in ("palette", "shinyPalette"):
            if struct.unpack("<I", read_rom(rom, table_address + dwarf[field], 4))[0] != palette_address:
                raise ValueError("species palette points to another individual's colors")
        if read_rom(rom, palette_address, 32) != expected_palette:
            raise ValueError("ROM RGB555 palette differs from approved artwork")
        row["palette_sha256"] = sha256(expected_palette).hexdigest()
        rows.append(row)
    return {"schema_version": 1, "suite": "adventure-compiled-art-and-budget", "status": "passed", "package": str(package),
            "package_sha256": manifest["package_sha256"], "rom_sha256": sha256(rom).hexdigest(), "elf_sha256": sha256(elf_raw).hexdigest(),
            "adventure_id": manifest["adventure_id"], "variant": manifest["variant"], "species_struct_bytes": dwarf["species_size"],
            "species": rows, "budget": native_budget(elf, dwarf, rom, resident_capacity=manifest["resident_capacity"]),
            "scope": "Actual compiled species pointers, decompressed tiles, palettes and icons. Runtime screenshots, party/PC identity and save/reload are separate evidence."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/adventures/native-budget.json")
    args = parser.parse_args()
    results = [verify(package) for package in args.packages]
    # Cross-build legacy assets must remain exactly equal even though pointers move.
    baseline = [[row["palette_sha256"], {role: data["decoded_tiles_sha256"] for role, data in row["assets"].items()}]
                for row in results[0]["species"] if row["individual_id"] == "preserved-legacy"]
    for result in results[1:]:
        preserved = [[row["palette_sha256"], {role: data["decoded_tiles_sha256"] for role, data in row["assets"].items()}]
                     for row in result["species"] if row["individual_id"] == "preserved-legacy"]
        if preserved != baseline:
            raise ValueError("legacy artwork differs across prepared ROM builds")
    write_json(args.output, {"schema_version": 1, "status": "passed", "packages": results,
                             "legacy_art_identical_across_builds": True, "32_and_64_slot_experiments": "not performed"})
    print(json.dumps({"status": "passed", "packages": len(results), "evidence": str(args.output),
                      "budgets": [{"variant": result["variant"], "rom_used": result["budget"]["rom"]["linked_high_water_bytes"],
                                   "ewram_used": result["budget"]["ewram"]["linked_high_water_bytes"],
                                   "iwram_used": result["budget"]["iwram"]["linked_high_water_bytes"]} for result in results]}))


if __name__ == "__main__":
    main()
