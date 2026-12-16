"""Exact-build capacity adapter for the policy3 training move guard.

The legacy resource auditor has no injectable move-admission seam. Its complete
resource_inventory body is retained below, with only the guard inventory replaced
and a policy-scoped move inventory added. Helpers remain the immutable v1 ones.
The accompanying AST test refuses drift elsewhere in the copied body. ROM/ELF,
frozen-source, DWARF, map, linker and save checks are never bypassed.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
import struct

from game_agents.expansion_budget import (
    RESERVE_FIRST_FLAG, RESERVE_BYTES, digest, require, run, parse_sections,
    memory_usage, save_layout_identity, _linker_regions, _symbols, _dwarf,
    _source_identity, _define, _map_inventory,
)

SCHEMA = "helix-expansion-budget-v2"
BASE_MOVES = frozenset(("MOVE_TACKLE", "MOVE_WATER_GUN", "MOVE_CONFUSION", "MOVE_GROWL",
                       "MOVE_SWIFT", "MOVE_HARDEN", "MOVE_QUICK_ATTACK", "MOVE_MUD_SLAP"))
TRAINING_ONLY_MOVES = frozenset(("MOVE_PROTECT",))
_MOVE_GUARD = """return move == MOVE_NONE || move == MOVE_TACKLE || move == MOVE_WATER_GUN
    || move == MOVE_CONFUSION || move == MOVE_GROWL || move == MOVE_SWIFT
    || (training && move == MOVE_PROTECT) || move == MOVE_HARDEN
    || move == MOVE_QUICK_ATTACK || move == MOVE_MUD_SLAP;"""


def _compact(text):
    return re.sub(r"\s+", "", text)


def training_move_inventory(game: Path) -> dict:
    source = (game / "src/helix_decisions.c").read_text()
    guard = re.search(r"static bool32 IsCoveredMove\(u16 move, bool32 training\)\s*\{(.*?)\n\}", source, re.S)
    require(guard is not None and _compact(guard[1]) == _compact(_MOVE_GUARD),
            "Policy3 move guard differs from the reviewed scoped expression")
    # A scoped expression alone is insufficient if its caller passes TRUE or
    # changes the public policy association. Bind the actual observer callsite.
    compact = _compact(source)
    require(compact.count("IsCoveredMove(") == 2
            and "if(!IsCoveredMove(mon->moves[i],training))flags|=HELIX_DECISION_BAD_MOVE;" in compact,
            "Move guard must check each battler through its training argument")
    require(compact.count("ReadBattler(") == 2
            and "ReadBattler(&next.battlers[i],i,i?opponentIdentity:next.founder,trainingIdentity!=0)" in compact,
            "Move admission must use authenticated training identity")
    require(compact.count("trainingIdentity=HelixTrainingOpponentIdentity();") == 1
            and "next.knowledgePolicy=trainingIdentity?HELIX_DECISION_TRAINING_POLICY:expansionIdentity?HELIX_DECISION_CATALOG_POLICY:HELIX_DECISION_POLICY;" in compact,
            "Training identity must select the distinct public policy")
    require(_define(game, "include/helix_decisions.h", "HELIX_DECISION_TRAINING_POLICY") == 3,
            "Training policy version differs")
    require("constu16expected[2][4]={{MOVE_TACKLE,MOVE_WATER_GUN,MOVE_HARDEN,MOVE_PROTECT},"
            "{MOVE_WATER_GUN,MOVE_QUICK_ATTACK,MOVE_MUD_SLAP,MOVE_PROTECT}};" in compact
            and "if(mon->moves[i]!=wanted)flags|=HELIX_DECISION_BAD_MOVE;" in compact,
            "Training's exact four-slot subsets differ")
    require(set(re.findall(r"\bMOVE_\w+", guard[1])) - {"MOVE_NONE"} == BASE_MOVES | TRAINING_ONLY_MOVES,
            "Move subset differs")
    return {"public_policy": 3, "ordinary_moves": sorted(BASE_MOVES),
            "training_moves": sorted(BASE_MOVES | TRAINING_ONLY_MOVES),
            "training_only_moves": sorted(TRAINING_ONLY_MOVES),
            "training_player_kit": ["MOVE_TACKLE", "MOVE_WATER_GUN", "MOVE_HARDEN", "MOVE_PROTECT"],
            "training_opponent_kit": ["MOVE_WATER_GUN", "MOVE_QUICK_ATTACK", "MOVE_MUD_SLAP", "MOVE_PROTECT"],
            "source_files": {name: digest(game / name) for name in
                             ("src/helix_decisions.c", "include/helix_decisions.h")},
            "scope": "Guard and actual observer callsite inventory; engine effects and gameplay require separate exact-ROM proof."}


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
    move_admission = training_move_inventory(game)
    admitted_moves = move_admission["training_moves"]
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
                 "jev_move_admission": move_admission,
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
