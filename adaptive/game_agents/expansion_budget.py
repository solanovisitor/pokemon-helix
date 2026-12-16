"""Read-only exact-build capacity and save-reservation evidence.

Counts are allocation/encoding limits, not promises that every remaining ID is
available. ROM padding, debug ELF bytes, and runtime RAM are kept separate.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess

SCHEMA = "helix-expansion-budget-v1"
RESERVE_FIRST_FLAG = 0x8F0
RESERVE_BYTES = 2
RESERVE_TRIAL_VALUES = frozenset((0, 0xA1, 0xA3, 0xA5, 0xA7))
RESERVE_FIELD_VALUES = frozenset((0, 0xB1, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6))


def digest(path: Path) -> str:
    with path.open("rb") as source:
        h = sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def run(argv: list[str], *, cwd: Path | None = None) -> str:
    return subprocess.check_output(argv, cwd=cwd, text=True, stderr=subprocess.PIPE)


def require(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


def write_immutable(path: Path, document: dict) -> None:
    """An identical rerun reuses evidence; a changed input needs a new path."""
    raw = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as output:
            output.write(raw)
    except FileExistsError:
        require(path.read_bytes() == raw, f"refusing divergent existing evidence: {path}")


def parse_sections(output: str) -> dict[str, dict[str, int]]:
    return {name: {"bytes": int(size), "address": int(address)}
            for name, size, address in re.findall(r"^(\S+)\s+(\d+)\s+(\d+)\s*$", output, re.M)}


def memory_usage(sections: dict, regions: dict) -> dict:
    result = {}
    for name, region in regions.items():
        start, limit = region["origin"], region["limit_bytes"]
        owned = {key: val for key, val in sections.items()
                 if start <= val["address"] < start + limit and val["bytes"]}
        end = max((v["address"] + v["bytes"] for v in owned.values()), default=start)
        require(end <= start + limit, f"{name} allocation exceeds linker region")
        used = end - start
        result[name.lower() + "_bytes"] = {"used": used, "limit": limit,
                                            "remaining": limit - used, "sections": owned}
    return result


def _linker_regions(game: Path) -> dict:
    script = (game / "ld_script_modern.ld").read_text()
    matches = re.findall(r"(EWRAM|IWRAM|ROM)\s+\([^)]*\)\s*:\s*ORIGIN\s*=\s*(0x[\da-fA-F]+),\s*LENGTH\s*=\s*(\d+)([KM])", script)
    require(len(matches) == 3, "unsupported linker memory declaration")
    return {name: {"origin": int(origin, 16), "limit_bytes": int(amount) * (1024 if unit == "K" else 1024**2)}
            for name, origin, amount, unit in matches}


def _symbols(tool: Path, elf: Path) -> dict:
    output = run([str(tool / "arm-none-eabi-nm"), "-S", "--defined-only", str(elf)])
    return {name: {"address": int(address, 16), "bytes": int(size, 16), "type": kind}
            for address, size, kind, name in re.findall(r"^([\da-f]+) ([\da-f]+) (\S) (\S+)$", output, re.M)}


def _dwarf(tool: Path, elf: Path) -> dict:
    expressions = {
        "save_block_1": "sizeof(struct SaveBlock1)", "save_block_2": "sizeof(struct SaveBlock2)",
        "save_block_3": "sizeof(struct SaveBlock3)", "storage": "sizeof(struct PokemonStorage)",
        "flags_offset": "(unsigned int)&((struct SaveBlock1*)0)->flags",
        "vars_offset": "(unsigned int)&((struct SaveBlock1*)0)->vars",
        "flags_bytes": "sizeof(((struct SaveBlock1*)0)->flags)",
        "vars_count": "sizeof(((struct SaveBlock1*)0)->vars)/2",
        "species_entry_bytes": "sizeof(struct SpeciesInfo)", "move_entry_bytes": "sizeof(struct MoveInfo)",
        "trainer_entry_bytes": "sizeof(struct Trainer)", "profile_entry_bytes": "sizeof(struct AuroraCombatProfile)",
        "species_count": "NUM_SPECIES", "moves_count": "MOVES_COUNT", "moves_all_count": "MOVES_COUNT_ALL",
        "trainer_difficulties": "DIFFICULTY_COUNT",
        "object_template_count": "sizeof(((struct SaveBlock1*)0)->objectEventTemplates)/sizeof(struct ObjectEventTemplate)",
        "object_live_count": "sizeof(((struct SaveBlock1*)0)->objectEvents)/sizeof(struct ObjectEvent)",
    }
    args = [str(tool / "arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(elf)]
    for key, value in expressions.items():
        args += ["-ex", f'printf "{key}=%u\\n", (unsigned int)({value})']
    output = run(args)
    values = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", output, re.M)}
    require(set(values) == set(expressions), "missing exact ELF DWARF types")
    return values


def save_layout_identity(tool: Path, elf: Path) -> dict:
    """Full DWARF layout binds member offsets, nested types and array extents."""
    names = ("SaveBlock1", "SaveBlock2", "SaveBlock3")
    result = {}
    for name in names:
        text = run([str(tool / "arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(elf),
                    "-ex", "ptype /o struct " + name])
        require("total size" in text, "missing detailed save DWARF layout: " + name)
        result[name] = {"sha256": sha256(text.encode()).hexdigest(), "dwarf_layout": text}
    fingerprints = {name: value["sha256"] for name, value in result.items()}
    return {"algorithm": "sha256-gdb-ptype-o-per-save-struct-v1", "structs": result,
            "sha256": sha256(json.dumps(fingerprints, sort_keys=True).encode()).hexdigest()}


def _source_identity(game: Path) -> dict:
    revision = run(["git", "rev-parse", "HEAD"], cwd=game).strip()
    patch = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--"], cwd=game)
    untracked = run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=game)
    files = {p: digest(game / p) for p in sorted(untracked.split("\0")) if p and (game / p).is_file()}
    identity = {"game_revision": revision, "tracked_patch_sha256": sha256(patch).hexdigest(), "untracked_files": files}
    identity["source_identity_sha256"] = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    identity["source_dirty"] = bool(patch or files)
    return identity


def _define(game: Path, path: str, name: str) -> int:
    match = re.search(r"^#define\s+" + re.escape(name) + r"\s+(0x[\da-fA-F]+|\d+)\b", (game / path).read_text(), re.M)
    require(match is not None, f"missing literal configuration {name}")
    return int(match[1], 0)


def _map_inventory(game: Path, dwarf: dict) -> dict:
    groups = json.loads((game / "data/maps/map_groups.json").read_text())
    counts = {name: len(groups[name]) for name in groups["group_order"]}
    maps = {}
    for name in (name for group in groups["group_order"] for name in groups[group]):
        path = game / "data/maps" / name / "map.json"
        data = json.loads(path.read_text())
        maps[name] = {field: len(data.get(field, [])) for field in ("object_events", "warp_events", "coord_events", "bg_events")}
    return {"groups": len(counts), "maps": sum(counts.values()), "maps_by_group": counts,
            "group_id_encoding": "signed 8-bit WarpData.mapGroup; -1 is dynamic/sentinel",
            "normal_group_capacity": 128, "normal_maps_per_group_capacity": 128,
            "per_map_counts": maps, "per_map_limits": {"object_events": dwarf["object_template_count"],
            "warp_events": 255, "coord_events": 255, "bg_events": 255},
            "live_object_limit": dwarf["object_live_count"],
            "note": "Static templates and simultaneously active objects are separate limits; no free IDs inferred."}


def resource_inventory(build_dir: Path, toolchain: Path | None = None) -> dict:
    build_dir = build_dir.resolve()
    root = Path(__file__).resolve().parents[1]
    game = build_dir.parent / "game"
    manifest_path = build_dir / "build.json"
    manifest = json.loads(manifest_path.read_text())
    if toolchain is None:
        candidates = sorted((root / ".local/toolchains").glob("arm-gnu*/bin/arm-none-eabi-size"))
        require(len(candidates) == 1, "select an unambiguous --toolchain")
        tool = candidates[0].parent
    else:
        tool = toolchain / "bin"
    elf, rom_path = build_dir / "pokeemerald.elf", build_dir / "pokeemerald.gba"
    for kind, path in (("rom", rom_path), ("elf", elf)):
        require(digest(path) == manifest[kind + "_sha256"], f"{kind} hash differs from build manifest")
        require(path.stat().st_size == manifest["artifacts"][path.name]["bytes"], f"{kind} size mismatch")
    source = _source_identity(game)
    for key, value in source.items():
        require(manifest[key] == value, f"source/build identity mismatch: {key}")
    snapshot = Path(manifest.get("jev_source_snapshot", build_dir.parent / "source"))
    source_manifest = json.loads((snapshot / "manifest.json").read_text())
    require(source_manifest == source, "frozen source manifest differs from compiled tree")
    require(digest(snapshot / "game.patch") == source["tracked_patch_sha256"], "frozen patch hash mismatch")
    for name, expected in source["untracked_files"].items():
        require(digest(snapshot / "untracked" / name) == expected, "frozen untracked file changed: " + name)
    sections = parse_sections(run([str(tool / "arm-none-eabi-size"), "-A", str(elf)]))
    resources = memory_usage(sections, _linker_regions(game))
    symbols, dwarf, rom = _symbols(tool, elf), _dwarf(tool, elf), rom_path.read_bytes()
    protocols = {}
    for name, symbol in symbols.items():
        if name.startswith("gHelix") and (name.endswith("Descriptor") or name.endswith("SaveLayout")):
            offset = symbol["address"] - 0x08000000
            require(0 <= offset <= len(rom) - symbol["bytes"], "descriptor outside ROM")
            raw = rom[offset:offset + symbol["bytes"]]
            # A few old descriptors are u16; preserve raw bytes, never infer their word widths.
            protocols[name] = {**symbol, "hex": raw.hex(), "sha256": sha256(raw).hexdigest()}
    universal = protocols["gHelixUniversalDescriptor"]
    capacity = struct.unpack("<8I", bytes.fromhex(universal["hex"]))[-1]
    require(capacity == _define(game, "include/helix_universal_types.h", "HELIX_UNIVERSAL_CAPACITY"), "universal source/binary cap mismatch")
    chunk = _define(game, "include/save.h", "SAVE_BLOCK_3_CHUNK_SIZE")
    sectors_per_slot = _define(game, "include/save.h", "NUM_SECTORS_PER_SLOT")
    resources["save_block_3_bytes"] = {"used": dwarf["save_block_3"], "limit": chunk * sectors_per_slot,
                                       "remaining": chunk * sectors_per_slot - dwarf["save_block_3"]}
    require(resources["save_block_3_bytes"]["remaining"] >= 0, "SaveBlock3 exceeds sector tails")
    tables = {}
    for name, entry in (("gSpeciesInfo", "species"), ("gMovesInfo", "move"), ("gTrainers", "trainer"),
                        ("gAuroraCombatProfiles", "profile"), ("gHelixGenesisProfiles", "profile")):
        symbol = symbols[name]
        tables[name] = {**symbol, "entry_bytes": dwarf[entry + "_entry_bytes"],
                        "entries": symbol["bytes"] // dwarf[entry + "_entry_bytes"]}
    tables["gTrainers"]["difficulties"] = dwarf["trainer_difficulties"]
    tables["gTrainers"]["trainer_ids"] = tables["gTrainers"]["entries"] // dwarf["trainer_difficulties"]
    static_assets = {prefix: {"symbols": sum(n.startswith(prefix) for n in symbols),
                              "rom_bytes": sum(v["bytes"] for n, v in symbols.items() if n.startswith(prefix))}
                     for prefix in ("gTilesetTiles_", "gTilesetPalettes_", "gMetatiles_", "gMetatileAttributes_")}
    move_guard = re.search(r"static bool32 IsCoveredMove\(u16 move\)\s*\{(.*?)\n\}",
                           (game / "src/helix_decisions.c").read_text(), re.S)
    require(move_guard is not None, "supported move guard requires a new audit")
    admitted_moves = sorted(set(re.findall(r"\bMOVE_\w+", move_guard[1])) - {"MOVE_NONE"})
    maps = _map_inventory(game, dwarf)
    protected_inputs = ["ld_script_modern.ld", "include/global.h", "include/global.fieldmap.h", "include/save.h",
                        "include/constants/flags.h", "include/constants/vars.h", "include/constants/opponents.h",
                        "include/fieldmap.h", "include/helix_universal_types.h", "src/event_data.c", "src/save.c",
                        "src/helix_decisions.c", "data/maps/map_groups.json"]
    return {"schema_version": SCHEMA, "identity": {key: manifest[key] for key in
            ("rom_sha256", "elf_sha256", "game_revision", "source_identity_sha256", "tracked_patch_sha256")},
            "resources": resources, "artifact_bytes": {"rom_padded": len(rom), "elf_with_debug": elf.stat().st_size},
            "save": {**dwarf, "universal_lifetime_capacity": capacity, "save_block_3_free_bytes": resources["save_block_3_bytes"]["remaining"],
                     "reservation": {"first_flag": RESERVE_FIRST_FLAG, "bytes": RESERVE_BYTES,
                                     "save_block_1_offset": dwarf["flags_offset"] + RESERVE_FIRST_FLAG // 8,
                                     "status": "requires separately pinned source and original-save audit"}},
            "catalogues": {"maps": maps, "binary_tables": tables,
                 "jev_admitted_moves": admitted_moves,
                 "dynamic_memory": {"heap_reserved_bytes": symbols["gHeap"]["bytes"],
                                    "heap_peak_in_use": None, "stack_peak_in_use": None,
                                    "note": "Heap storage already included in EWRAM; dynamic high-water marks require exact-ROM runtime measurement. IWRAM linker remainder includes stack/IRQ needs, not an allocatable guarantee."},
                 "trainers_save_flag_capacity": _define(game, "include/constants/opponents.h", "MAX_TRAINERS_COUNT_EMERALD"),
                 "flags": {"allocated_bits": dwarf["flags_bytes"] * 8, "free_ids": None,
                           "note": "UNUSED labels are not an allocation map: native code uses raw flags and vars."},
                 "vars": {"allocated_words": dwarf["vars_count"], "free_ids": None},
                 "assets": {"linked": static_assets, "per_map_tiles": _define(game, "include/fieldmap.h", "NUM_TILES_TOTAL"),
                            "per_map_metatiles": _define(game, "include/fieldmap.h", "NUM_METATILES_TOTAL"),
                            "per_map_palettes": _define(game, "include/fieldmap.h", "NUM_PALS_TOTAL"),
                            "primary_tiles": _define(game, "include/fieldmap.h", "NUM_TILES_IN_PRIMARY"),
                            "primary_palettes": _define(game, "include/fieldmap.h", "NUM_PALS_IN_PRIMARY"),
                            "note": "Linked compressed ROM bytes are not decoded VRAM occupancy; validate each installed tileset pair."},
                 "texts": {"compound_string_bytes": sections[".rodata.compound_string"]["bytes"],
                           "script_data_bytes": sections["script_data"]["bytes"],
                           "separate_text_limit": None, "note": "Shared ROM budget; script_data also includes nontext event data."}},
            "protocols": protocols, "save_layout_identity": save_layout_identity(tool, elf),
            "evidence": {"build_manifest_sha256": digest(manifest_path), "frozen_untracked_files": len(source["untracked_files"]),
                         "source_manifest_sha256": digest(snapshot / "manifest.json"), "all_source_and_artifact_hashes_verified": True,
                         "source_files": {name: digest(game / name) for name in protected_inputs},
                         "method": "Exact ELF sections/symbols/DWARF, ROM descriptors, frozen sources, linker/config definitions.",
                         "scope": "Static capacity; no emulator, gameplay, live inference or per-player occupancy claim."}}


def protected_audit(root: Path, manifest_path: Path) -> dict:
    expected = json.loads(manifest_path.read_text())
    actual = {name: digest(root / name) if (root / name).is_file() else None for name in expected}
    changed = [name for name in expected if expected[name] != actual[name]]
    return {"manifest_sha256": digest(manifest_path), "count": len(expected), "changed": changed,
            "all_unchanged": not changed, "files": actual}


def decode_reservation(raw: bytes) -> dict:
    require(len(raw) == 2, "expansion reservation must be exactly two bytes")
    require(raw[0] in RESERVE_TRIAL_VALUES and raw[1] in RESERVE_FIELD_VALUES,
            "unknown expansion reservation; refuse without resetting or migrating")
    return {"trial": raw[0], "field": raw[1]}


def valid_save_slot(save: bytes, slot: int, sizes: list[int]) -> tuple[int, bytes]:
    require(len(save) in (0x20000, 0x20010) and slot in (0, 1), "unsupported save file/slot")
    require(len(sizes) == 14 and all(0 <= s <= 3968 and s % 4 == 0 for s in sizes), "invalid exact save layout")
    sectors, counters = {}, set()
    for physical in range(14):
        offset = (slot * 14 + physical) * 4096
        sector = save[offset:offset + 4096]
        logical, checksum, signature, counter = struct.unpack_from("<HHII", sector, 4084)
        require(logical < 14 and logical not in sectors and signature == 0x08012025, "invalid save sector identity")
        total = sum(struct.unpack("<" + "I" * (sizes[logical] // 4), sector[:sizes[logical]])) & 0xFFFFFFFF
        require(((total >> 16) + (total & 0xFFFF)) & 0xFFFF == checksum, "save sector checksum mismatch")
        sectors[logical], _ = sector, counters.add(counter)
    require(len(counters) == 1, "incomplete save: mixed counters")
    counter = counters.pop()
    require(counter % 2 == slot, "slot/counter parity mismatch")
    return counter, b"".join(sectors[i][:sizes[i]] for i in range(1, 5))


def reserve_audit(root: Path, game: Path, inventory: dict, saves: list[Path]) -> dict:
    """Candidate08 baseline only: reject any new writer or already occupied byte."""
    source_pins, references = {}, []
    pattern = re.compile(r"FLAG_UNUSED_0x8F[0-9A-F]\b|\b0x8[fF][0-9a-fA-F]\b")
    for directory in ("src", "data", "include"):
        for path in sorted((game / directory).rglob("*")):
            if path.suffix not in (".c", ".h", ".inc", ".json", ".s") or not path.is_file():
                continue
            relative = str(path.relative_to(game))
            raw = path.read_bytes()
            source_pins[relative] = sha256(raw).hexdigest()
            if relative in ("include/constants/flags.h", "include/constants/flags_frlg.h"):
                continue
            for number, line in enumerate(raw.decode(errors="replace").splitlines(), 1):
                if pattern.search(line):
                    references.append({"file": relative, "line": number, "text": line.strip()})
    require(not references, "candidate reserve has source references; audit manually before allocation")
    d = inventory["save"]
    sizes = [d["save_block_2"]] + [min(3968, max(0, d["save_block_1"] - 3968 * n)) for n in range(4)]
    sizes += [min(3968, max(0, d["storage"] - 3968 * n)) for n in range(9)]
    offset = d["flags_offset"] + RESERVE_FIRST_FLAG // 8
    evidence, nonzero = {}, []
    for path in sorted(set(p.resolve() for p in saves)):
        raw, slots = path.read_bytes(), []
        for slot in range(2):
            try:
                counter, block = valid_save_slot(raw, slot, sizes)
                value = block[offset:offset + RESERVE_BYTES]
                record = {"slot": slot, "status": "valid", "counter": counter, "reserved_hex": value.hex()}
                if value != bytes(RESERVE_BYTES):
                    nonzero.append({"path": str(path.relative_to(root)), **record})
            except ValueError as exc:
                record = {"slot": slot, "status": "rejected", "reason": str(exc)}
            slots.append(record)
        evidence[str(path.relative_to(root))] = {"sha256": sha256(raw).hexdigest(), "slots": slots}
    valid = sum(s["status"] == "valid" for f in evidence.values() for s in f["slots"])
    require(valid > 0 and not nonzero, "reservation lacks valid zero-filled baseline saves")
    return {"schema_version": "helix-expansion-save-reserve-audit-v1", "identity": inventory["identity"],
            "first_flag": RESERVE_FIRST_FLAG, "last_flag": RESERVE_FIRST_FLAG + 15, "bytes": RESERVE_BYTES,
            "save_block_1_offset": offset, "sector_sizes": sizes, "source_references": references,
            "source_sha256": source_pins, "saves": evidence, "save_files": len(evidence), "valid_slots": valid,
            "rejected_slots": len(evidence) * 2 - valid, "all_valid_slots_zero": True,
            "interpretation": "Available in audited candidate08 only. Explicit exclusive reservation required; unknown states refuse. No arbitrary historical save is assumed zero.",
            "indirect_access_review": ["event_data.c: reset all at new game; temporary0..31; daily0x920..95F; generic flags accessor",
               "helix_quest.c: flags0x20..2F", "helix_expansion.c: flags0x30..3F", "helix_lab_items.c: flags0x40..4F",
               "trainer range0x500..85F; reserve0x8F0..8FF is outside", "flags.h: all16 reserve IDs UNUSED; vars UNUSED labels are not free"]}
