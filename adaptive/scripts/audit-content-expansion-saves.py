#!/usr/bin/env python3
"""Independent ordinary-save comparison; read-only, no emulator or savestates.

This proves decoded local files and bounded differences, not input causality or
cryptographic provenance. Screenshots/input journals remain separate evidence.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from game_agents.expansion_budget import decode_reservation, digest, require, save_layout_identity, valid_save_slot, write_immutable
from genetics.genesis_snapshot import decode_record
from genetics.rom_snapshot import decode_adventure_binding
from genetics.universal_native import decode_native_mon, decode_save_slot

EFFECTS = ("trial", "trial+language", "field-install", "field-install+language", "field-hp", "field-pp",
           "field-hp+walking", "field-pp+walking",
           "language", "language+walking", "wild-encounter", "wild-encounter+walking",
           "wild-encounter-unregistered+walking", "walking", "migration")
BASE_LAYOUT = "9b3eea0bb633546307147eedab3945b2b9ddcc95f6fdbb82b299264117f4b1d6"
PRACTICE_FLAG = 0x500 + 856
ENGINE_PINS = {
    "src/pokemon.c": "34de007d2c5d20f43e7bd6e8c8b363c5db800f3d51f1f90e199fa94125ec7e63",
    "src/field_control_avatar.c": "57b0d66868c3c574f798956871914a819a7ccafd4c9f1acee6900f5477d0251a",
    "src/overworld.c": "8090b574cdc0358e90411801024a4fc56443ba981eb656c664a9eb375469f782",
    "src/tv.c": "6ad1c5063e1f007b662b8b4c80897d090c85bae2dc4a9f0ce0ca52aa04ca49de",
    "src/battle_setup.c": "0f27df28b6407747636418e5d579fc50afc1f8bd28e56119a471f8e61bc0e472",
    "include/constants/item_effects.h": "264f2957eeb8bcfd26e24fd15d800f38a8e1418dd8688ed4155e40a5336e2139",
    "include/constants/game_stat.h": "aeaff5a26cdc8c579887c378a185660020e69817498f1b491b3954be997e20ef",
    "include/constants/pokeball.h": "25012f4576ab74e189dd86e08ef9462ce6bc064cfa794cbd8dcd68bafe333cca",
    "include/constants/vars.h": "7b49d8342765e5313246ddb39d0ddf795727400d25d4cf438c96a3e5c436ec0e",
    "include/pokemon.h": "c6b3dbd4d1d2a8323eca6dbf37f9e8c2aa2476bc9dd72140b5769a965dae5248",
    "src/helix_universal.c": "34999f1b11426e6690580798af285f11d388264e91ba22f388d99568a619378b",
    "src/wild_encounter.c": "e87222c3c7b570220b45f04c6318bc702c5869792c832b131ba93817ef9b1939",
    "include/helix_universal.h": "c0d74c6987fa70d0930f144de958eae71d232da78e0c3b89b7692a8e5ec4096a",
}
# Pins above describe retained upstream mechanics, not a save authenticity claim.
WALK_MAPS = frozenset(("HelixLaboratory", "OldaleTown", "Route103", "HelixFieldVillage",
                      "HelixShelterTrail", "HelixResearchPost", "HelixQuietGarden"))


@lru_cache(None)
def helper(name):
    spec = importlib.util.spec_from_file_location("content_save_" + name.replace("-", "_"), ROOT / "scripts" / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def pin(path):
    path = Path(path).resolve()
    return {"path": str(path), "sha256": digest(path), "bytes": path.stat().st_size}


def strict_selected(raw, sizes):
    """Do not silently fall back from an interrupted newer ordinary save."""
    slots, rejected = [], []
    for slot in (0, 1):
        try:
            counter, _ = valid_save_slot(raw, slot, list(sizes))
            slots.append({"slot": slot, "counter": counter})
        except ValueError as error:
            counters = []
            for physical in range(slot * 14, (slot + 1) * 14):
                footer = raw[physical * 4096 + 4084:physical * 4096 + 4096]
                if len(footer) == 12:
                    identity, _, signature, count = struct.unpack("<HHII", footer)
                    if signature == 0x08012025 and identity < 14:
                        counters.append(count)
            rejected.append({"slot": slot, "reason": str(error), "counters": sorted(set(counters))})
    require(slots, "no complete checksum-valid ordinary save slot")
    if len(slots) == 1:
        latest = slots[0]
    else:
        delta = (slots[1]["counter"] - slots[0]["counter"]) & 0xffffffff
        require(delta not in (0, 0x80000000), "ambiguous save counters")
        latest = slots[1] if delta < 0x80000000 else slots[0]
    for slot in rejected:
        require(not any(0 <= ((counter - latest["counter"]) & 0xffffffff) < 0x80000000
                        for counter in slot["counters"]), "incomplete newer save; refusing silent previous-slot fallback")
    # Sector checksums exclude SB3: independently validate its registry CRC too.
    result = decode_save_slot(raw, latest["slot"], tuple(sizes))
    return result | {"valid_slots": slots, "rejected_older_slots": rejected}


def owner_tag(trainer_id, namespace):
    first, second = 2166136261, 0x9e3779b9
    for byte in struct.pack("<I", trainer_id) + bytes.fromhex(namespace):
        first = ((first ^ byte) * 16777619) & 0xffffffff
        second = ((second ^ byte) * 2246822519) & 0xffffffff
    return struct.pack("<II", first, second)


def expedition(raw, native):
    require(len(raw) == 64, "expedition size differs")
    if not any(raw):
        return {"raw": raw.hex(), "flags": 0}
    flags, recipe, condition = raw[3:6]
    require(struct.unpack_from("<H", raw)[0] == 0x4A45 and raw[2] in (1, 2)
            and flags & 1 and not flags & 128 and recipe in (1, 2) and condition <= 2
            and struct.unpack_from("<H", raw, 6)[0] and raw[44] <= 3 and raw[45] <= 4
            and raw[50] <= 1
            and zlib.crc32(raw[:60]) == struct.unpack_from("<I", raw, 60)[0], "expedition schema/CRC differs")
    if raw[2] == 1:
        require(not any(raw[52:60]), "legacy expedition reserved bytes differ")
    else:
        from companion.field_research import DESCRIPTOR
        require(native.read("gHelixFieldResearchDescriptor", 48) == struct.pack("<12I", *DESCRIPTOR),
                "field research release descriptor differs")
        cargo, source, collected, processed, reserved = struct.unpack_from("<BBHHH", raw, 52)
        require(flags & 16 and cargo <= 1 and collected > 0 and processed <= collected
                and collected - processed == cargo and source == (condition if cargo else 0)
                and reserved == 0, "field research cargo history differs")
    require(raw[8:12] == native.read("gHelixGenesisPersonalities", 16)[(recipe-1)*4:recipe*4]
            and raw[12:44] == native.read("gHelixGenesisProfileHashes", 128)[(recipe-1)*32:recipe*32],
            "expedition identity/profile binding differs")
    require(not flags & 64 or flags & 6 == 6, "expedition lacks observations")
    for child, parent in ((8, 64), (16, 8), (32, 16)):
        require(not flags & child or flags & parent, "expedition phase dependency differs")
    require(raw[51] == (50 if flags & 64 else 0), "expedition single reading differs")
    control, span = struct.unpack_from("<HH", raw, 46)
    require((condition in (1, 2) and control == 10 and span == (3 if condition == 1 else 8) and raw[50] == 0)
            if flags & 8 else (condition == control == span == 0 and raw[50] == 1), "expedition bounded result differs")
    return {"raw": raw.hex(), "flags": flags, "recipe": recipe, "condition": condition}


@lru_cache(None)
def load_build(directory):
    directory = Path(directory).resolve()
    if directory.is_file():
        directory = directory.parent
    manifest_path = directory / "build.json"
    build = json.loads(manifest_path.read_text())
    require(build.get("exit_code") == 0, "build did not succeed")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        require(digest(directory / name) == build[key] == build["artifacts"][name]["sha256"], "build artifact SHA mismatch: " + name)
        build["artifacts"][name]["path"] = str(directory / name)
    native = helper("verify-helix-coral-evidence").NativeSave(build)
    layout = save_layout_identity(native.evidence.TOOLCHAIN / "bin", native.elf_path)
    require(layout["sha256"] == BASE_LAYOUT, "full SaveBlock1/2/3 layout fingerprint changed")
    native.inventory_layout = helper("audit-helix-lab-v17").inventory_layout(native)
    native.build_pin = pin(manifest_path)
    native.layout_identity = layout
    native.package = native.read("gHelixGenesisPackageHash", 32).hex()
    require(native.package == build["helix_package_sha256"], "compiled genesis package differs from build")
    native.contracts = {}
    for name, size in (("gHelixGenesisIds", 128), ("gHelixGenesisPersonalities", 16),
                       ("gHelixGenesisProfileHashes", 128), ("gHelixGenesisProfiles", 64), ("gHelixGenesisPredecessorHash", 32),
                       ("gHelixPokedexGenome", None), ("gHelixCrossAdmissionReleased", 4),
                       ("gAuroraCompanionLayout", 80), ("sSubstructOffsets", 96)):
        if size is None:
            size = native.elf.symbols[name]["size"]
        native.contracts[name] = sha256(native.read(name, size)).hexdigest()
    require(native.read("gHelixCrossAdmissionReleased", 4) == bytes(4), "CORAL admission was enabled")
    command = [str(native.evidence.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(native.elf_path),
               "-ex", 'printf "move_size=%u\\npp_offset=%u\\nstats_offset=%u\\n", (unsigned int)sizeof(struct MoveInfo), (unsigned int)&((struct MoveInfo*)0)->pp, (unsigned int)&((struct SaveBlock1*)0)->gameStats']
    values = dict(re.findall(r"^(move_size|pp_offset|stats_offset)=(\d+)$", subprocess.check_output(command, text=True), re.M))
    require(set(values) == {"move_size", "pp_offset", "stats_offset"}, "exact compiled move PP/stat geometry required")
    native.move_size, native.move_pp_offset = int(values["move_size"]), int(values["pp_offset"])
    native.stats_offset = int(values["stats_offset"])
    game = directory.parent / "game"
    native.engine_sources = {name: pin(game / name) for name in ENGINE_PINS}
    require(all(value["sha256"] == ENGINE_PINS[name] for name, value in native.engine_sources.items()),
            "retained HP/walking/wild-counter engine semantics changed")
    groups = json.loads((game / "data/maps/map_groups.json").read_text())
    native.map_names = {(group, index): name for group, key in enumerate(groups["group_order"])
                        for index, name in enumerate(groups[key])}
    native.engine_sources["data/maps/map_groups.json"] = pin(game / "data/maps/map_groups.json")
    native.field_enabled = 0
    if "gHelixContentExpansionDescriptor" in native.elf.symbols:
        descriptor = native.layout("gHelixContentExpansionDescriptor", 8)
        require(descriptor[:5] == (1, 0x8F0, 16, 1624, 40) and descriptor[5] in (0, 1)
                and descriptor[6:] == (4, 5), "new content descriptor differs")
        native.field_enabled = descriptor[5]
    return native


def snapshot(native, path):
    raw = Path(path).read_bytes()
    geometry = native.geometry
    sizes = [geometry["save_block_2"]]
    for key, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(3968, geometry[key] - index * 3968)) for index in range(count))
    selected = strict_selected(raw, sizes)
    coral = helper("verify-helix-coral-evidence")
    saved, legacy = coral.saved_snapshot(native, path, {"companion": {}})
    require((saved["slot"], saved["counter"]) == (selected["slot"], selected["counter"]), "independent ordinary-save readers disagree")
    block1, block2, block3 = saved["block1"], saved["block2"], bytes.fromhex(selected["save_block_3_hex"])
    require(len(block1) == 15568 and len(block2) == 3884 and len(block3) == 1624, "saved blocks changed size")
    store = selected["store"]
    require(store["status"] == "ok", "complete admitted registry required")
    trainer = legacy["companion"]["trainer_id"]
    encryption = struct.unpack_from("<I", block2, native.geometry["encryption_key"])[0]
    saved_stats = {name: struct.unpack_from("<I", block1, native.stats_offset + index*4)[0] ^ encryption
                   for name, index in (("steps", 5), ("wild_battles", 8))}
    practice = helper("run-jev-practice-e2e").decode_practice(block3[1580:1620].hex(), [0]*10, block3[1620:1624].hex())
    if any(block3[1580:1620]):
        require(block3[1596:1608].hex() == native.package[:24]
                and block3[1608:1616] == owner_tag(trainer, store["namespace_hex"]), "practice owner/package binding differs")
    require(practice["version"] == 2 or practice["exercise_stamp"] == 0, "orphan exercise stamp")
    projects = helper("run-jev-projects-e2e").decode_projects(block3[1548:1580].hex(), [0]*12)
    if projects["flags"]:
        require(block3[1564:1576].hex() == native.package[:24], "projects package differs")
    genesis_raw = bytes.fromhex(legacy["helix"]["raw"])
    genesis_package = genesis_raw[16:48].hex()
    predecessor = native.read("gHelixGenesisPredecessorHash", 32).hex()
    require(genesis_package in (native.package, predecessor) and int(genesis_package, 16), "unknown genesis package")
    genesis = decode_record(genesis_raw, genesis_package)
    cross = coral.cross_record(legacy)
    require(genesis_package == native.package or cross["flags"] == 0, "predecessor genesis has a later cross receipt")
    if any(bytes.fromhex(legacy["combat"]["raw"])):
        native.reader.decode_record(legacy["combat"]["raw"])
    adventure = bytes.fromhex(legacy["adventure"]["raw"])
    if any(adventure):
        ids = native.read("gAuroraAdventureIds", 128)
        decoded_adventure = decode_adventure_binding(adventure.hex(), list(native.layout("gAuroraAdventureDescriptor", 8)),
                                                     [ids[i:i+32].hex() for i in range(0, 128, 32)])
        require(decoded_adventure["state"] == "bound", "legacy adventure schema/package/CRC differs")
    layout, order = native.layout("gAuroraCompanionLayout", 20), native.read("sSubstructOffsets", 96)
    universal = helper("verify-helix-universal-evidence")
    natives = universal.saved_native_mons(native, path, saved)
    mons = {}
    for mon in natives:
        key = f"{mon['area']}:{mon['box']}:{mon['slot']}"
        decoded = next((x for x in legacy["companion"][mon["area"]] if x["slot"] == mon["slot"] and x["box"] == mon["box"]), None)
        require(decoded is not None and decoded["checksum_valid"], "independent Pokémon decoders disagree")
        record = bytes.fromhex(mon["raw_box"])
        if mon["area"] == "party":
            at = native.party_offset + mon["slot"] * 100
            record = block1[at:at+100]
        identity = decode_native_mon(record, order)
        pid, ot = struct.unpack_from("<II", record)
        plain = b"".join(struct.pack("<I", value ^ pid ^ ot) for value in struct.unpack("<12I", record[32:80]))
        # Canonical raw bytes preserve all hidden IV/EV/ribbon/date/tag bits.
        canonical = bytearray(record[:28] + b"\0\0" + record[30:32] + plain + record[80:])
        pp_at = 32 + order[24 + pid % 24] * 12 + layout[11]
        growth = order[pid % 24] * 12
        bonuses = plain[growth + 8]
        friendship, ball = plain[growth + 9], struct.unpack_from("<H", plain, growth + 10)[0] & 63
        maximum_pp = []
        for index, move in enumerate(decoded["moves"]):
            require(move * native.move_size + native.move_pp_offset < native.elf.symbols["gMovesInfo"]["size"], "move outside compiled table")
            base_pp = native.evidence.NATIVE.read_rom(native.rom, native.elf.symbols["gMovesInfo"]["address"] + move * native.move_size + native.move_pp_offset, 1)[0]
            maximum_pp.append(base_pp + base_pp * 20 * ((bonuses >> (index * 2)) & 3) // 100)
        require(all(pp <= maximum for pp, maximum in zip(decoded["pp"], maximum_pp, strict=True)), "saved PP exceeds compiled move maximum")
        require(mon["area"] != "party" or decoded["hp"] <= decoded["max_hp"], "saved HP exceeds maximum")
        hp_lost = struct.unpack_from("<H", record, 30)[0] & 0x3fff
        require(mon["area"] != "party" or hp_lost == decoded["max_hp"] - decoded["hp"], "boxed HP-loss cache disagrees with party HP")
        dna = None
        if mon["species"] in (278, 279):
            matches = [r for r in store["records"] if (r["personality"], r["ot_id"], r["tag"]) == (pid, ot, identity["tag"])]
            require(len(matches) == 1, "owned native mon lacks unique identity/genome/origin")
            dna = matches[0]
        elif mon["species"] in (1579, 1580, 1581, 1582):
            index = mon["species"] - 1579
            require(pid == struct.unpack_from("<I", native.read("gHelixGenesisPersonalities", 16), index*4)[0]
                    and ot == trainer, "resident identity/owner differs")
            dna = {"individual_id": native.read("gHelixGenesisIds", 128)[index*32:(index+1)*32].hex(),
                   "profile_sha256": native.read("gHelixGenesisProfileHashes", 128)[index*32:(index+1)*32].hex(),
                   "compiled_genome_table_sha256": native.contracts["gHelixPokedexGenome"],
                   "origin": "retained_genesis" if index < 2 else "retained_cross"}
            if index < 3:
                genome = native.read("gHelixPokedexGenome", 288)[index*96:(index+1)*96]
                dna.update(genome_packed_hex=genome.hex(), genome_sha256=sha256(genome).hexdigest())
        mons[key] = {**decoded, "area": mon["area"], "identity": dna, "canonical_hex": canonical.hex(),
                     "pp_offset": pp_at, "hp_offset": layout[13], "maximum_pp": maximum_pp, "hp_lost": hp_lost,
                     "friendship": friendship, "friendship_offset": 32 + growth + 9, "pokeball": ball}
    require(len(mons) == len(legacy["companion"]["party"]) + len(legacy["companion"]["boxed"]), "incomplete party/PC enumeration")
    founder = [key for key, mon in mons.items() if mon["species"] == 1578 + genesis["recipe"]]
    require(len(founder) == 1, "selected founder missing or duplicated")
    return {"file": pin(path), "slot": selected["slot"], "counter": selected["counter"],
            "valid_slots": selected["valid_slots"], "rejected_older_slots": selected["rejected_older_slots"],
            "blocks_sha256": {"sb1": sha256(block1).hexdigest(), "sb2": sha256(block2).hexdigest(), "sb3": sha256(block3).hexdigest()},
            "trainer": trainer, "trainer_name_gender_hex": block2[:9].hex(), "genesis": genesis,
            "legacy": {k: legacy[k] for k in ("helix", "helixCross", "adventure", "combat", "roster", "quest", "motivation")},
            "investigation": legacy["companion"]["investigation"], "cross": cross,
            "inventory": helper("audit-helix-lab-v17").saved_inventory(native, saved, native.inventory_layout),
            "saved_engine_stats": saved_stats,
            "map_name": native.map_names.get((block1[4], block1[5]), "unknown"),
            "flags_hex": block1[4720:5020].hex(), "vars": list(struct.unpack_from("<256H", block1, 5020)),
            "reservation": decode_reservation(block1[5006:5008]), "block3_hex": block3.hex(), "store": store,
            "language": helper("audit-helix-offline-v18").preference(block3[1476:1480]),
            "interview": helper("audit-helix-quest-v19").interview_record(block3[1480:1484]),
            "expedition": expedition(block3[1484:1548], native), "projects": projects, "practice": practice,
            "mons": mons, "founder": founder[0], "field_enabled": native.field_enabled}


def compare(before, after, effect, *, encounter=None):
    require(effect in EFFECTS, "unsupported effect")
    requested_effect = effect
    unregistered = effect == "wild-encounter-unregistered+walking"
    walking = effect in ("walking", "language+walking", "wild-encounter+walking",
                        "field-hp+walking", "field-pp+walking") or unregistered
    if walking:
        effect = "migration" if effect == "walking" else effect.removesuffix("+walking")
    if unregistered:
        require(isinstance(encounter, dict) and encounter.get("status") == 2
                and type(encounter.get("species")) is int and 0 < encounter["species"] <= 65535
                and encounter["species"] not in (278, 279) and encounter.get("individual_id") == "0"*32,
                "Unregistered wild effect requires observed unsupported species and no native identity")
        effect = "wild-encounter"
    else:
        require(encounter is None, "Encounter context is only allowed for explicit unregistered wild effect")
    combined_language = effect in ("trial+language", "field-install+language")
    if combined_language:
        require(before["language"] != after["language"], effect + " needs an actual native language change")
        require(before["language"].get("language") in (0, 1) and after["language"].get("language") in (0, 1)
                and before["language"]["language"] != after["language"]["language"], effect + " must switch EN/PT")
        effect = effect.removesuffix("+language")
    for key in ("trainer", "trainer_name_gender_hex", "genesis", "legacy", "investigation", "inventory", "interview", "expedition", "projects", "founder"):
        require(before[key] == after[key], "protected saved field changed: " + key)
    delta = (after["counter"] - before["counter"]) & 0xffffffff
    require(delta < 0x80000000, "save counter went backwards")
    require(delta != 0 or before["blocks_sha256"] == after["blocks_sha256"], "different saved payload with unchanged counter")
    bt, bf = (before["reservation"][key] for key in ("trial", "field"))
    at, af = (after["reservation"][key] for key in ("trial", "field"))
    # Independently validate snapshots passed directly by tests/other callers.
    decode_reservation(bytes((bt, bf))); decode_reservation(bytes((at, af)))
    changes = {"effect": requested_effect, "save_counter_delta": delta, "trial": [bt, at], "field": [bf, af]}
    crossing_counts = [0]
    if walking:
        require(before["map_name"] in WALK_MAPS and after["map_name"] in WALK_MAPS, "walking context outside reviewed Helix route")
        steps = after["saved_engine_stats"]["steps"] - before["saved_engine_stats"]["steps"]
        require(0 < steps <= 512 and after["saved_engine_stats"]["steps"] < 0xffffff, "walking needs a bounded nonsaturated saved step increase")
        counter_before, counter_after = before["vars"][0x2A], after["vars"][0x2A]
        require(0 <= counter_before < 128 and 0 <= counter_after < 128, "walking counter schema differs")
        # Warps/step scripts can exclude a step from friendship processing.
        # Enumerate every eligible-step count consistent with BOTH saved facts;
        # do not assert an unobserved exact route or an RNG result.
        eligible = list(range((counter_after-counter_before) % 128, steps+1, 128))
        require(eligible, "friendship counter exceeds actual saved movement")
        crossing_counts = sorted({(counter_before+count)//128 for count in eligible})
        changes["walking"] = {"saved_steps": [before["saved_engine_stats"]["steps"], after["saved_engine_stats"]["steps"]],
            "step_delta": steps, "friendship_counter": [counter_before, counter_after], "eligible_step_candidates": eligible,
            "possible_128_step_crossings": crossing_counts, "somatic_friendship_changes": [],
            "scope": "Bounded native walking possibilities; no input-path or RNG authentication."}
        if effect == "language":
            require(before["language"] != after["language"], "language+walking needs an actual preference change")
    if combined_language:
        changes["composed_effects"] = [effect, "language"]
        changes["language"] = [before["language"], after["language"]]
    practice_changed = before["practice"] != after["practice"]
    if combined_language:
        require(practice_changed or bt != at if effect == "trial" else bf != af,
                requested_effect + " lacks a " + ("trial" if effect == "trial" else "field") + " change")
    if effect == "trial":
        require(bf == af and at and (at | (bt or 0xA1)) == at, "trial regressed or changed field branch")
        old, new = before["practice"], after["practice"]
        if practice_changed:
            require(new["version"] == 1 and new["exercise_stamp"] == 0 and new["style"] in (2, 3)
                    and new["completed"] == old["completed"] + 1, "trial must record exactly one supported battle")
            for number, key in enumerate(("wins", "losses", "draws"), 1):
                require(new[key] == old[key] + (number == new["outcome"]), "trial outcome counters differ")
            expected = (bt or 0xA1) | ((2 if new["style"] == 2 else 4) if new["outcome"] == 1 else 0)
            require(at == expected, "trial win bit not bound to saved style/outcome")
        else:
            require(at == (bt or 0xA1), "trial flags changed without receipt")
    else:
        require(bt == at and not practice_changed, "unrelated trial/receipt changed")
    if effect == "field-install":
        require(after["field_enabled"] == 1 and before["expedition"]["flags"] & 6 == 6,
                "field installation needs compiled capability and previously saved observations")
        require((bf == 0 and af in (0xB2, 0xB3, 0xB4)) or (bf == 0xB1 and af == 0xB2)
                or (bf == 0xB2 and af in (0xB3, 0xB4)), "unsupported field installation transition")
    elif effect in ("field-hp", "field-pp"):
        require(after["field_enabled"] == 1, "field effect absent from compiled candidate")
        require((bf in (0xB3, 0xB5) and af == 0xB5) if effect == "field-hp"
                else (bf in (0xB4, 0xB6) and af == 0xB6), "wrong installed branch for effect")
    else:
        require(bf == af, "unrelated field state changed")
    require(effect == "language" or combined_language or before["language"] == after["language"], "unrelated language changed")
    old_store, new_store = before["store"], after["store"]
    if unregistered:
        require(old_store == new_store, "Unregistered encounter changed the lifetime registry")
        require(before["saved_engine_stats"]["wild_battles"] < 0xfffffe
                and after["saved_engine_stats"]["wild_battles"] == before["saved_engine_stats"]["wild_battles"] + 1
                and after["vars"][0xE7] == (before["vars"][0xE7] + 1) & 0xffff,
                "Unregistered effect requires exactly one saved wild encounter")
        changes["unregistered_wild_encounter"] = encounter
        changes["daily_wild_counter"] = [before["vars"][0xE7], after["vars"][0xE7]]
    elif effect == "wild-encounter":
        count = old_store["count"]
        added = new_store["records"][count:]
        require(old_store["namespace_hex"] == new_store["namespace_hex"] and added
                and new_store["records"][:count] == old_store["records"]
                and new_store["next_serial"] == old_store["next_serial"] + len(added)
                and all(r["origin"] == "wild_encounter" and r["serial"] == old_store["next_serial"] + i for i, r in enumerate(added)),
                "wild route must only append consecutive natural encounter identities")
        changes["natural_wild_additions"] = added
        require(after["vars"][0xE7] == (before["vars"][0xE7] + len(added)) & 0xffff,
                "daily wild counter differs from exact registered encounter count")
        require(after["saved_engine_stats"]["wild_battles"] == min(0xffffff, before["saved_engine_stats"]["wild_battles"] + len(added)),
                "saved wild battle counter differs from registered encounters")
        changes["daily_wild_counter"] = [before["vars"][0xE7], after["vars"][0xE7]]
    else:
        require(old_store == new_store, "unrelated lifetime registry changed")
    left, right = bytearray.fromhex(before["block3_hex"]), bytearray.fromhex(after["block3_hex"])
    for start, stop in ([(1580, 1624)] if effect == "trial" else [(1476, 1480)] if effect == "language"
                        else [(4, 1476)] if effect == "wild-encounter" and not unregistered else []):
        left[start:stop] = right[start:stop] = bytes(stop-start)
    if combined_language:
        left[1476:1480] = right[1476:1480] = bytes(4)
    require(left == right, "unallowed SaveBlock3 bytes changed")
    left, right = bytearray.fromhex(before["flags_hex"]), bytearray.fromhex(after["flags_hex"])
    changes["temporary_flags"] = [left[:4].hex(), right[:4].hex()]
    left[:4] = right[:4] = bytes(4)
    if effect == "trial":
        flag_before, flag_after = (bool(x[PRACTICE_FLAG//8] & (1 << (PRACTICE_FLAG%8))) for x in (left, right))
        require(flag_before == flag_after or (not flag_before and flag_after and practice_changed and after["practice"]["outcome"] == 1),
                "practice trainer flag changed without victory")
        left[PRACTICE_FLAG//8] &= ~(1 << (PRACTICE_FLAG%8)); right[PRACTICE_FLAG//8] &= ~(1 << (PRACTICE_FLAG%8))
    left[286:288] = right[286:288] = bytes(2)
    require(left == right, "protected event flags changed")
    housekeeping = set(range(16)) | {0x2A, 0x2B}
    if effect == "wild-encounter":
        housekeeping.add(0xE7)  # Exact increment already tied to new encounter records above.
    variables = []
    for index, (old, new) in enumerate(zip(before["vars"], after["vars"], strict=True)):
        if old != new:
            require(index in housekeeping, f"protected quest/variable changed: 0x{0x4000+index:04X} ({old}->{new})")
            require(index != 0x2A or max(old, new) <= 127, "friendship step counter out of bounds")
            require(index != 0x2B or max(old, new) <= 3, "poison step counter out of bounds")
            variables.append({"id": hex(0x4000+index), "before": old, "after": new})
    changes["map_temporary_or_walking_variables"] = variables
    require(before["mons"].keys() == after["mons"].keys(), "party/PC ownership or location changed")
    changed_mons = []
    for key, old in before["mons"].items():
        new = after["mons"][key]
        require(old["identity"] == new["identity"], "owned identity/genome/origin changed: " + key)
        left, right = bytearray.fromhex(old["canonical_hex"]), bytearray.fromhex(new["canonical_hex"])
        is_target = key == before["founder"] and old["area"] == "party"
        allow_hp = (effect == "field-hp" and is_target) or (effect == "wild-encounter" and old["area"] == "party")
        allow_pp = (effect == "field-pp" and is_target) or (effect == "wild-encounter" and old["area"] == "party")
        if allow_hp:
            require(new["hp"] == new["max_hp"] and new["hp"] >= old["hp"] if effect == "field-hp"
                    else new["hp"] <= old["hp"], "HP violates effect direction")
            at_hp = old["hp_offset"]
            left[at_hp:at_hp+2] = right[at_hp:at_hp+2] = bytes(2)
            # SetMonData(HP) also updates this 14-bit box cache. Preserve its two
            # adjacent shiny/native-tag bits; never mask the entire halfword.
            for raw_mon, mon in ((left, old), (right, new)):
                stored = struct.unpack_from("<H", raw_mon, 30)[0]
                require(stored & 0x3fff == mon["max_hp"] - mon["hp"], "HP-loss cache violates selected effect")
                struct.pack_into("<H", raw_mon, 30, stored & 0xc000)
        if allow_pp:
            require(all(new_pp >= old_pp if effect == "field-pp" else new_pp <= old_pp
                        for old_pp, new_pp in zip(old["pp"], new["pp"], strict=True)), "PP violates effect direction")
            require(effect != "field-pp" or new["pp"] == new["maximum_pp"], "PP did not reach exact compiled move maximum")
            for index in range(4):
                left[old["pp_offset"]+index] &= 0x80; right[new["pp_offset"]+index] &= 0x80
        if walking and old["area"] == "party":
            old_friendship, new_friendship = old["friendship"], new["friendship"]
            # Walking's base modifier is one. Friendship-up item rounds 1.5
            # down to one; Luxury adds one and matching met-map adds one.
            base_gain = 1 + (old["pokeball"] == 14)
            reachable = set()
            for crossings in crossing_counts:
                possibilities = {old_friendship}
                for _ in range(crossings):
                    possibilities = {min(255, value+gain) for value in possibilities for gain in (0, base_gain, base_gain+1)}
                reachable.update(possibilities)
            require(new_friendship in reachable, "friendship exceeds saved-step/native-bonus bounds")
            if old_friendship != new_friendship:
                changes["walking"]["somatic_friendship_changes"].append({"position": key, "before": old_friendship,
                    "after": new_friendship, "possible_values": sorted(reachable), "max_per_trigger": base_gain+1})
            left[old["friendship_offset"]] = right[new["friendship_offset"]] = 0
        require(left == right, "protected Pokémon bytes changed: " + key)
        if old["hp"] != new["hp"] or old["pp"] != new["pp"]:
            changed_mons.append({"position": key, "hp": [old["hp"], new["hp"]], "pp": [old["pp"], new["pp"]]})
    if effect in ("field-hp", "field-pp"):
        require(before["founder"].startswith("party:"), "field target absent from party")
        require(changed_mons, "no useful HP/PP recovery; this pair cannot prove the requested effect")
    if unregistered:
        old, new = before["mons"][before["founder"]], after["mons"][after["founder"]]
        require(0 < new["hp"] < old["hp"] and any(a < b for a, b in zip(new["pp"], old["pp"], strict=True)),
                "Unregistered setup requires actual founder HP and PP loss without fainting")
    changes["changed_party_resources"] = changed_mons
    return changes


def unregistered_encounter_report(path, native, before, after):
    """Bind observed enemy eligibility; saved content is still compared separately."""
    path = Path(path).resolve()
    report_pin = pin(path)
    require(report_pin["bytes"] <= 32*1024*1024, "Encounter report exceeds bound")
    report = json.loads(path.read_text())
    require(report.get("suite") == "helix-content-expansion-v1"
            and report.get("status") == "passed-state-assertions-for-listed-stages"
            and report.get("rom_sha256") == native.build["rom_sha256"]
            and report.get("elf_sha256") == native.build["elf_sha256"]
            and report.get("source_identity_sha256") == native.build["source_identity_sha256"]
            and "injure" in report.get("completed_stages", []), "Encounter report lacks this exact native stage/build")
    for snapshot, suffix in ((before, "field-installed"), (after, "natural-hp-pp-loss")):
        require(Path(snapshot["file"]["path"]).resolve().parent.parent == path.parent
                and any(Path(item["path"]).resolve() == Path(snapshot["file"]["path"]).resolve()
                        and item["sha256"] == snapshot["file"]["sha256"] and item["label"].endswith(suffix)
                        for item in report.get("ordinary_saves", [])), "Encounter report refers to another save transition")
    captures = [item for item in report.get("checkpoints", []) if item.get("name") == "expansion-natural-wild-run"]
    require(1 <= len(captures) <= 8, "Bounded ordinary wild checkpoint missing")
    identities, capture_pins = set(), []
    empty = {"status": 2, "origin": 0, "location": 0, "slot": 0, "species": 0, "count": 0,
             "individual_id": "0"*32, "seed": "0"*32, "genome": "0"*192, "genome_crc": 0}
    for capture in captures:
        state = capture["state"]
        enemies = state["companion"]["enemies"]
        require((state["group"], state["map"]) == (0, 18)
                and state["companion"]["battle_flags"] == 4 and len(enemies) == 1,
                "Observed context is not the ordinary single Route103 wild battle")
        enemy = enemies[0]
        require(enemy["checksum_valid"] is True and not enemy["is_egg"] and not enemy["is_bad_egg"]
                and enemy["universal_tag"] == 0 and enemy["species"] not in (278, 279)
                and 0 < enemy["species"] <= 65535 and enemy["ot_id"] == before["trainer"],
                "Registrable/tagged or invalid enemy cannot use unsupported encounter effect")
        require(state["helixUniversal"]["encounter"] == empty, "Observed encounter status is not unsupported without identity")
        require(state["helixUniversal"]["raw"] == before["block3_hex"][8:2952] == after["block3_hex"][8:2952],
                "Observed lifetime registry differs from the unchanged ordinary saves")
        identities.add((enemy["species"], enemy["personality"], enemy["ot_id"]))
        capture_pin = pin(capture["screenshot"])
        require(capture_pin["sha256"] == capture["screenshot_sha256"]
                and Path(capture_pin["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "Encounter capture changed")
        capture_pins.append(capture_pin)
    require(len(identities) == 1 and pin(path) == report_pin, "Encounter identity/report changed during audit")
    species, personality, trainer = identities.pop()
    return report_pin, {"species": species, "personality": personality, "ot_id": trainer, "status": 2,
                        "status_name": "HELIX_UNIVERSAL_UNSUPPORTED", "individual_id": "0"*32,
                        "checkpoints": capture_pins, "registry_preserved": True,
                        "scope": "Native observed eligibility metadata; no new identity is granted and images are not auto-approved."}


def audit(before_path, after_path, before_build, after_build, effect, *, encounter_report=None):
    old_native, new_native = load_build(str(before_build)), load_build(str(after_build))
    require(old_native.layout_identity == new_native.layout_identity, "full save layouts differ")
    require(old_native.package == new_native.package and old_native.contracts == new_native.contracts, "compiled retained identity/genome contracts differ")
    before, after = snapshot(old_native, before_path), snapshot(new_native, after_path)
    extra, observed = {}, None
    if effect == "wild-encounter-unregistered+walking":
        require(encounter_report is not None, "Unregistered effect requires the retained native encounter report")
        extra["encounter_report"], observed = unregistered_encounter_report(encounter_report, new_native, before, after)
    else:
        require(encounter_report is None, "Unexpected encounter report for this effect")
    changes = compare(before, after, effect, encounter=observed)
    return {"status": "passed", "effect": effect, "before": before, "after": after, "changes": changes, **extra,
            "builds": {"before": old_native.build_pin, "after": new_native.build_pin},
            "rom_sha256": new_native.build["rom_sha256"], "before_rom_sha256": old_native.build["rom_sha256"],
            "elf_sha256": new_native.build["elf_sha256"], "save_layout_identity": new_native.layout_identity,
            "retained_contracts": new_native.contracts,
            "retained_engine_sources": {"before": old_native.engine_sources, "after": new_native.engine_sources}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "before-build", "after-build", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--effect", choices=EFFECTS, required=True)
    parser.add_argument("--encounter-report", type=Path)
    args = parser.parse_args()
    report = {"schema": "helix-content-expansion-save-audit-v1", "effect": args.effect,
              "scope": "Ordinary local save facts; no savestate/EWRAM input, no emulator, no input-causality or cryptographic-provenance claim.",
              "excluded_engine_housekeeping": "Map/player coordinates, object templates, clock, RNG, play time, game statistics and encryption key are not content outcomes. Temporary map flags/vars and bounded walking counters are reported separately. All persistent flags/vars, inventory, owned Pokemon bytes and Helix records are checked.",
              "inputs": {"before": pin(args.before), "after": pin(args.after)}}
    try:
        report.update(audit(args.before, args.after, args.before_build, args.after_build, args.effect,
                            encounter_report=args.encounter_report))
    except (ValueError, KeyError, OSError, struct.error, subprocess.CalledProcessError) as error:
        report.update(status="failed", error=str(error))
    report["decoder_sources"] = {str(Path(__file__).resolve()): digest(Path(__file__))}
    for path in (ROOT / "genetics").glob("*.py"):
        if path.name in ("universal_native.py", "genesis_snapshot.py"):
            report["decoder_sources"][str(path)] = digest(path)
    for name in ("expansion_budget.py",):
        path = ROOT / "game_agents" / name
        report["decoder_sources"][str(path)] = digest(path)
    for name in ("verify-helix-coral-evidence", "verify-helix-universal-evidence", "reconcile-combat-progress",
                 "audit-helix-lab-v17", "audit-helix-offline-v18", "audit-helix-quest-v19", "run-jev-practice-e2e", "run-jev-projects-e2e"):
        path = ROOT / "scripts" / (name + ".py")
        report["decoder_sources"][str(path)] = digest(path)
    write_immutable(args.output, report)
    print(json.dumps({"status": report["status"], "output": str(args.output), "sha256": digest(args.output), "error": report.get("error")}, sort_keys=True))
    return report["status"] != "passed"


if __name__ == "__main__":
    raise SystemExit(main())
