"""Read-only exact-ROM proof of legacy registration and a native full-party capture.

Inputs/saves establish recorded state; screenshot inspection remains separate.
No emulator inputs, save writes, identity issuance or inference occur here.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.universal_native import decode_native_mon, decode_store
from genetics.universal_xp_audit import NativeExperienceBounds

spec = importlib.util.spec_from_file_location("universal_garden_evidence", Path(__file__).with_name("verify-helix-expansion-evidence.py"))
garden = importlib.util.module_from_spec(spec)
spec.loader.exec_module(garden)
coral, care, region = garden.coral, garden.care, garden.region
require, digest = garden.require, garden.digest
SOURCE_SHA256 = "741b544d51b1deccefd060e3f79e0b7aa32a55bd8b3432d4b6d4b78ddc08e8ec"
LEGACY_PID, LEGACY_OT = 3541493158, 1907503075
STABLE_FIELDS = ("species", "personality", "ot_id", "experience", "moves", "birth_date_raw", "birth_date")


def registry(state):
    value = state.get("helixUniversal")
    require(isinstance(value, dict) and isinstance(value.get("raw"), str), "Missing native universal registry")
    decoded = decode_store(bytes.fromhex(value["raw"]))
    require(decoded["status"] == "ok", "Native registry is not readable")
    return decoded


def resolve(mon, store):
    require(mon.get("checksum_valid") is True and mon.get("is_bad_egg") is False
            and mon.get("is_egg") is False and mon.get("species") in (278, 279), "Invalid native DNA specimen")
    matches = [record for record in store["records"] if
               (record["personality"], record["ot_id"], record["tag"]) ==
               (mon.get("personality"), mon.get("ot_id"), mon.get("universal_tag"))]
    require(len(matches) == 1, "Native Pokémon must resolve exactly one immutable individual")
    return matches[0]


def owned(state, store=None):
    store = registry(state) if store is None else store
    result, positions = {}, set()
    for area, maximum in (("party", 6), ("boxed", 420)):
        mons = state["companion"][area]
        require(isinstance(mons, list) and len(mons) <= maximum, "Invalid owned native collection")
        for mon in mons:
            position = (area, mon.get("box"), mon.get("slot"))
            require(position not in positions, "Duplicate owned position")
            positions.add(position)
            if mon["species"] not in (278, 279):
                continue
            record = resolve(mon, store)
            require(record["id_hex"] not in result, "Duplicated owned native identity")
            coral.birth.date_pair(mon)
            result[record["id_hex"]] = {"area": area, "mon": mon, "record": record}
    return result


def assert_view(view, record):
    require(isinstance(view, dict) and view.get("status") == 1
            and view.get("individual_id") == record["id_hex"] and view.get("seed") == record["seed_hex"]
            and view.get("genome") == record["genome"]["packed_hex"]
            and view.get("origin") == (1 if record["origin"] == "wild_encounter" else 2)
            and view.get("genome_crc") == zlib.crc32(bytes.fromhex(record["genome"]["packed_hex"])),
            "Native displayed identity/genome differs from independent reconstruction")


def append_only(before, after):
    require(before["namespace_hex"] == after["namespace_hex"] and before["count"] <= after["count"]
            and before["next_serial"] <= after["next_serial"]
            and after["records"][:before["count"]] == before["records"], "Native identity history changed or regressed")
    additions = after["records"][before["count"]:]
    require(all(record["origin"] == "wild_encounter" for record in additions), "Legacy migration repeated during play")
    return additions


def battle_progress(before, after, command, build, legacy_id):
    old, new = owned(before)[legacy_id], owned(after)[legacy_id]
    battle = build["symbols"]["BattleMainCB2"] & ~1
    allowed = command[1] in ("capture", "release") or command[1] == "press" and command[2] in ("A", "B")
    enemies = before["companion"].get("enemies", [])
    require(allowed and old["area"] == new["area"] == "party"
            and any(value.get("callback2", 0) & ~1 == battle for value in (before, after))
            and not before["companion"].get("battle_flags", 0) & 9
            and before["companion"].get("active_party_slot") == old["mon"]["slot"]
            and len(enemies) == 1 and enemies[0].get("checksum_valid") is True,
            "Legacy training lacks ordinary active single wild-battle evidence")
    require(old["record"] == new["record"], "Training changed native identity or germline DNA")
    if after.get("callback2", 0) & ~1 == battle:
        following = after["companion"].get("enemies", [])
        require(len(following) == 1 and all(enemies[0][key] == following[0][key]
                for key in ("species", "personality", "ot_id", "level")), "Training changed observed opponent")
    return enemies[0]


def training_transition(before, after, command, build, legacy_id, bounds):
    """Keep ordinary acquired XP explicit and separate from immutable DNA.

    This binds gains to the active native wild battle; it does not claim to
    independently reproduce Emerald's experience-balancing arithmetic.
    """
    old, new = owned(before)[legacy_id], owned(after)[legacy_id]
    previous, current = old["mon"]["experience"], new["mon"]["experience"]
    require(type(previous) is int and type(current) is int and 0 <= previous <= current <= 1_000_000,
            "Legacy XP regressed or exceeded native limits")
    if current == previous:
        return None
    enemy = battle_progress(before, after, command, build, legacy_id)
    allowance = bounds.observe(enemy, old["mon"]["level"], current - previous)
    return {"before": previous, "after": current, "delta": current - previous,
            "source": "observed-native-wild-battle", **allowance}


class NativeLearnsetAudit:
    """Allow only compiled automatic learning, including delayed battle text."""
    def __init__(self, bounds, species, initial_level, moves):
        require(type(initial_level) is int and 1 <= initial_level <= 100 and len(moves) == 4,
                "Invalid initial learnset observation")
        self.bounds, self.species, self.level = bounds, species, initial_level
        self.moves, self.pending = list(moves), []

    def observe(self, before, after, command, build, legacy_id):
        entry = owned(after)[legacy_id]
        mon, events = entry["mon"], []
        require(mon["species"] == self.species, "Unexpected species change in training demonstration")
        if entry["area"] == "party":
            level = mon["level"]
            require(type(level) is int and self.level <= level <= 100, "Legacy level regressed")
            if level > self.level:
                battle_progress(before, after, command, build, legacy_id)
                current = list(self.pending[-1]["after"] if self.pending else self.moves)
                for learned_level, move in self.bounds.learnset(self.species):
                    if self.level < learned_level <= level and move not in current:
                        require(0 in current, "Move replacement needs a separate native choice proof")
                        previous = list(current)
                        current[current.index(0)] = move
                        self.pending.append({"level": learned_level, "move": move, "before": previous, "after": list(current)})
                self.level = level
        if mon["moves"] != self.moves:
            battle_progress(before, after, command, build, legacy_id)
            matches = [index for index, event in enumerate(self.pending) if event["after"] == mon["moves"]]
            require(len(matches) == 1, "Moves changed without compiled automatic learning into an empty slot")
            events = self.pending[:matches[0] + 1]
            self.pending = self.pending[matches[0] + 1:]
            self.moves = list(mon["moves"])
        battle = build["symbols"]["BattleMainCB2"] & ~1
        require(after.get("callback2", 0) & ~1 == battle or not self.pending,
                "Native automatic move learning is incomplete outside battle")
        return events


def withdrawal_transfer_snapshot(inputs, commands, index, build, legacy_id):
    """Recognize one uncaptured animation frame between boxed and party copies.

    Emerald temporarily owns the mon in its PC moving buffer. The observer
    exports party/PC only, so demand the exact native task and intact adjacent
    endpoints; never excuse a capture, lasting absence or changed other mon.
    """
    if not 0 < index < len(inputs) - 1 or commands[index][1:3] != ["press", "A"]:
        return False
    before, current, after = (inputs[i]["state"] for i in (index - 1, index, index + 1))
    symbols = build["symbols"]
    callback = symbols["CB2_PokeStorage"] & ~1
    if (any(s.get("callback2", 0) & ~1 != callback for s in (before, current, after))
            or [task & ~1 for task in current.get("tasks", [])] != [symbols["Task_WithdrawMon"] & ~1]
            or symbols["Task_OnSelectedMon"] & ~1 not in [task & ~1 for task in before.get("tasks", [])]
            or symbols["Task_PokeStorageMain"] & ~1 not in [task & ~1 for task in after.get("tasks", [])]):
        return False
    try:
        old, new = owned(before)[legacy_id], owned(after)[legacy_id]
        if (old["area"] != "boxed" or new["area"] != "party" or old["record"] != new["record"]
                or legacy_id in owned(current) or registry(before) != registry(current) or registry(before) != registry(after)):
            return False
        if any(old["mon"][key] != new["mon"][key] for key in old["mon"] if key not in ("box", "slot", "level", "hp", "max_hp")):
            return False
        expected_box = [mon for mon in before["companion"]["boxed"] if mon != old["mon"]]
        if (current["companion"]["party"] != before["companion"]["party"]
                or current["companion"]["boxed"] != expected_box or after["companion"]["boxed"] != expected_box
                or after["companion"]["party"] != before["companion"]["party"] + [new["mon"]]):
            return False
        keys = ("quest", "motivation", "group", "map", "x", "y", "helix", "roster", "adventure", "combat",
                "helixCross", "helixRegion", "helixQuest", "helixExpansion")
        for key in keys:
            left, middle, right = (state.get(key) for state in (before, current, after))
            if isinstance(left, dict) and "raw" in left:
                left, middle, right = (value["raw"] for value in (left, middle, right))
            if left != middle or left != right:
                return False
        return before["companion"].get("investigation") == current["companion"].get("investigation") == after["companion"].get("investigation")
    except (KeyError, ValueError):
        return False


def saved_native_mons(native, path, saved):
    """Decode exact encrypted party/PC bytes, without extending older parsers."""
    raw = Path(path).read_bytes()
    sectors = {}
    for physical in range(saved["slot"] * 14, (saved["slot"] + 1) * 14):
        sector = raw[physical * 4096:(physical + 1) * 4096]
        logical = struct.unpack_from("<H", sector, 4084)[0]
        require(logical < 14 and logical not in sectors, "Invalid selected native save sectors")
        sectors[logical] = sector[:3968]
    storage = b"".join(sectors[i] for i in range(5, 14))
    layout = native.layout("gAuroraCompanionLayout", 20)
    require(layout[2:8] == (100, 80, 0, 4, 32, 12) and layout[16:18] == (14, 30), "Native Pokémon ABI changed")
    order = native.read("sSubstructOffsets", 96)
    result = []
    for area, slots, container, offset, stride in (
            ("party", 6, saved["block1"], native.party_offset, 100),
            ("boxed", 420, storage, layout[15], 80)):
        for index in range(slots):
            value = container[offset + index * stride:offset + (index + 1) * stride]
            require(len(value) == stride, "Truncated native Pokémon container")
            if not value[19] & 2:
                continue
            decoded = decode_native_mon(value, order)
            result.append({**decoded, "area": area, "slot": index if area == "party" else index % 30,
                           "box": -1 if area == "party" else index // 30, "raw_box": value[:80].hex()})
    return result


def bind_saved_owned(state, records, store):
    expected = owned(state, store)
    actual = {}
    for mon in records:
        if mon["species"] not in (278, 279):
            continue
        match = [r for r in store["records"] if (r["personality"], r["ot_id"], r["tag"]) ==
                 (mon["personality"], mon["ot_id"], mon["tag"])]
        require(len(match) == 1 and match[0]["id_hex"] not in actual, "Saved native locator is missing or duplicated")
        actual[match[0]["id_hex"]] = mon
    require(set(actual) == set(expected), "Saved native ownership differs from Continue")
    for identifier, mon in actual.items():
        observed = expected[identifier]
        require(mon["area"] == observed["area"] and all(mon[k] == observed["mon"][k] for k in
                    ("species", "personality", "ot_id", "slot", "box")), "Saved native location differs from Continue")
    return actual


def attach_saved_tags(snapshot, records):
    """Enrich the older save decoder only with independently decrypted locators."""
    by_position = {(r["area"], r["box"], r["slot"]): r for r in records}
    for area in ("party", "boxed"):
        for mon in snapshot["companion"][area]:
            actual = by_position.get((area, mon["box"], mon["slot"]))
            require(actual is not None and all(actual[k] == mon[k] for k in ("species", "personality", "ot_id")),
                    "Independent save decoders disagree about native Pokémon")
            mon["universal_tag"] = actual["tag"]


def migration_population(records):
    """Bind protected source bytes to every original party/PC position.

    PID/OT is a locator, not a uniqueness key; preserving only a dictionary
    keyed by PID/OT could silently collapse indistinguishable native copies.
    """
    result = {}
    for mon in records:
        position = (mon["area"], mon["box"], mon["slot"])
        require(position not in result, "Duplicate native migration position")
        result[position] = mon["registration_invariant_hex"]
    return result


def protected_native_box(mon, order, *, training):
    """Preserve old native facts across gameplay without treating XP as DNA.

    Friendship may grow through walking. Only the demonstrated active legacy
    lead may gain XP/EVs or spend PP; high packed nickname/date/hypertraining
    bits sharing those words remain protected. Initial migration separately
    compares all 80/100 bytes with only locator/checksum normalization.
    """
    raw = bytes.fromhex(mon["raw_box"])
    decoded = decode_native_mon(raw, order)
    require(all(decoded[k] == mon[k] for k in ("species", "personality", "ot_id")),
            "Protected native bytes disagree with their locator")
    header = bytearray(raw[:32])
    header[28:30] = bytes(2)
    key = decoded["personality"] ^ decoded["ot_id"]
    plain = bytearray(b"".join(struct.pack("<I", word ^ key) for word in struct.unpack("<12I", raw[32:80])))
    permutation = decoded["personality"] % 24
    growth, attacks, evs, misc = (order[k * 24 + permutation] * 12 for k in range(4))
    if decoded["species"] in (278, 279):
        header[19] &= 0x7f
        header[31] &= 0x7f
        plain[misc + 11] &= 0xef
    plain[growth + 9] = 0  # friendship can grow through ordinary walking
    if training:
        experience_word = struct.unpack_from("<I", plain, growth + 4)[0]
        struct.pack_into("<I", plain, growth + 4, experience_word & ~0x1fffff)
        for offset in range(attacks + 8, attacks + 12):
            plain[offset] &= 0x80  # retain hypertraining bits alongside PP
        for offset in range(attacks, attacks + 8, 2):
            word = struct.unpack_from("<H", plain, offset)[0]
            struct.pack_into("<H", plain, offset, word & ~0x7ff)  # learning is separately bound to ROM and input events
        plain[evs:evs + 6] = bytes(6)
    return bytes(header + plain)


def preserve_original_native_bytes(originals, current, order):
    for original in originals:
        key = tuple(original[field] for field in ("species", "personality", "ot_id"))
        matches = [mon for mon in current if tuple(mon[field] for field in ("species", "personality", "ot_id")) == key]
        require(len(matches) == 1, "An original native Pokémon was lost, duplicated or replaced")
        training = key[1:] == (LEGACY_PID, LEGACY_OT)
        require(protected_native_box(original, order, training=training)
                == protected_native_box(matches[0], order, training=training),
                "Gameplay changed protected original IV/name/item/ability/origin/date bytes")


def verify(directory):
    directory = Path(directory).resolve()
    build, run, seed, report = (coral.read_json(directory / name) for name in
                               ("build.json", "run.json", "seed.json", "universal-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-native-individual-dna"
            and report.get("status") == "passed-state-assertions", "Incomplete native DNA run")
    require(report.get("seed") == seed and seed.get("sha256") == SOURCE_SHA256
            and not Path(seed["path"]).resolve().is_relative_to(directory)
            and digest(seed["path"]) == SOURCE_SHA256, "DNA seed is not the retained isolated V14 NAUTIL save")
    require(run.get("mode") == "fixture" and report.get("rom_sha256") == run.get("rom_sha256") == build["rom_sha256"]
            and report.get("source_identity_sha256") == build["source_identity_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Native DNA fixture ROM/source differs")
    coral.birth.stopped_processes(run)
    native = coral.NativeSave(build)
    garden.previous.native_contract(native)
    require(native.layout("gHelixUniversalDescriptor", 8) == (1, 3, 1, 96, 96, 2, 16, 40), "Unknown native genome contract")
    package = coral.verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Native DNA changed accepted package")
    coral.native_bindings(native, package)
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)
    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated native DNA checkpoint: " + label)
        return indexed[label][0]
    initial = unique("dna-legacy-migrated")
    first = initial["state"]
    initial_store = registry(first)
    require(initial_store["count"] == 1 and first["helixUniversal"]["migration_status"] == 1
            and first["helixUniversal"]["migrated"] == 1, "Expected exactly one normal legacy registration")
    legacy = initial_store["records"][0]
    require((legacy["personality"], legacy["ot_id"], legacy["origin"]) == (LEGACY_PID, LEGACY_OT, "legacy_registration"),
            "Migrated native Pokémon differs from accepted legacy Wingull")
    legacy_id = legacy["id_hex"]
    require(owned(first)[legacy_id]["area"] == "boxed", "Legacy Wingull was not originally boxed")
    source_save, source = coral.saved_snapshot(native, seed["path"], first)
    source["helixRegion"] = care.saved_progress(native, source_save)
    source["helixQuest"] = garden.previous.saved_quest(native, source_save)
    source["helixExpansion"] = garden.saved_garden(native, source_save)
    require(garden.saved_universal(native, seed["path"], source_save)["status"] == "empty", "Legacy seed already has new DNA bytes")
    source_raw = saved_native_mons(native, seed["path"], source_save)
    order = native.read("sSubstructOffsets", 96)
    source_legacy = [m for m in source_raw if (m["personality"], m["ot_id"]) == (LEGACY_PID, LEGACY_OT)]
    require(len(source_legacy) == 1 and source_legacy[0]["tag"] == 0, "Legacy source locator is ambiguous")
    source_legacy = source_legacy[0]
    founder_mapping = care.founder_mapping(source, package["native_mapping"])
    founder = coral.find_individual(source, founder_mapping)
    first_legacy = owned(first)[legacy_id]["mon"]
    require(first_legacy["experience"] == 8 and first_legacy["birth_date_raw"] == 0 and first_legacy["birth_date"] is None,
            "Legacy registration invented XP or birth date")

    def preserved(state):
        coral.unchanged_genesis(source, state)
        require(state["helixCross"]["raw"] == "00" * 20 and state["helixRegion"]["raw"] == source["helixRegion"]["raw"]
                and state["helixQuest"]["raw"] == source["helixQuest"]["raw"]
                and state["helixExpansion"]["raw"] == source["helixExpansion"]["raw"], "DNA route changed older quest/care/CORAL")
        current_founder = coral.find_individual(state, founder_mapping)
        require(all(current_founder[key] == founder[key] for key in STABLE_FIELDS), "DNA route changed accepted founder XP/moves/date/identity")
        coral.find_individual(state, package["native_mapping"][3], required=False)
        found = owned(state)
        require(legacy_id in found and found[legacy_id]["record"] == legacy
                and all(found[legacy_id]["mon"][key] == first_legacy[key] for key in STABLE_FIELDS if key not in ("experience", "moves"))
                and type(found[legacy_id]["mon"]["experience"]) is int
                and first_legacy["experience"] <= found[legacy_id]["mon"]["experience"] <= 1_000_000,
                "Legacy individual genome/moves/date changed or original XP was lost")
        return found

    pictures = []
    for checkpoint in report["checkpoints"]:
        preserved(checkpoint["state"])
        pictures.append({"path": checkpoint["screenshot"], "sha256": digest(checkpoint["screenshot"])})
    withdrawn, deposited = unique("dna-legacy-withdrawn"), unique("dna-legacy-boxed-again")
    require(initial["input_index"] < withdrawn["input_index"] < deposited["input_index"]
            and owned(withdrawn["state"])[legacy_id]["area"] == "party"
            and owned(deposited["state"])[legacy_id]["area"] == "boxed", "Legacy PC roundtrip is missing")
    target = report.get("capture_target")
    require(isinstance(target, dict) and target.get("party_count_before") == 6, "Native capture did not exercise a full party")
    target_id = target["record"]["id_hex"]
    candidates = [c for c in indexed.get("dna-wild-observed-before-capture", [])
                  if c["state"]["helixUniversal"]["encounter"].get("individual_id") == target_id]
    require(len(candidates) == 1, "Missing/ambiguous matching pre-capture native observation")
    encounter = candidates[0]
    encountered_store = registry(encounter["state"])
    enemies = [m for m in encounter["state"]["companion"]["enemies"] if m["species"] == 278
               and resolve(m, encountered_store)["id_hex"] == target_id]
    require(len(enemies) == 1 and enemies[0] == target["mon"] and len(encounter["state"]["companion"]["party"]) == 6,
            "Capture target differs from complete native enemy/party evidence")
    target_record = resolve(enemies[0], encountered_store)
    require(target_record == target["record"] and target_record["origin"] == "wild_encounter"
            and target_id not in owned(encounter["state"]), "Captured identity did not start as the observed wild individual")
    assert_view(encounter["state"]["helixUniversal"]["encounter"], target_record)
    captures_after = [c for c in report["checkpoints"] if captures[Path(c["screenshot"]).stem][0] > encounter["input_index"]
                      and target_id in owned(c["state"])]
    require(captures_after, "Observed wild individual was never captured")
    captured = captures_after[0]
    captured_entry = owned(captured["state"])[target_id]
    require(captured_entry["area"] == "boxed" and captured_entry["record"] == target_record,
            "Full-party capture did not transfer the same individual to PC")
    require(all(captured_entry["mon"][k] == enemies[0][k] for k in ("species", "personality", "ot_id", "experience", "moves", "birth_date_raw", "birth_date")),
            "Capture rewrote identity/genome/date or native acquisition fields")
    # Validate every loaded input, not only selected screenshots.
    bounds = NativeExperienceBounds(native)
    initial_level = owned(withdrawn["state"])[legacy_id]["mon"]["level"]
    require(initial_level == 2, "Original XP8 Wingull must first enter the party at level two")
    learning = NativeLearnsetAudit(bounds, first_legacy["species"], initial_level, first_legacy["moves"])
    observed, reset_expected, additions, transients, training, learned, transfers = first, None, [], [], [], [], []
    for index in range(initial["input_index"] + 1, len(inputs)):
        state = inputs[index]["state"]
        if commands[index][1] == "reset":
            reset_expected = registry(observed)
            continue
        if reset_expected is not None:
            if care.cleared_title_start(inputs, commands, index, build, observed):
                continue
            require(registry(state) == reset_expected, "Offline Continue lost or reminted native DNA")
            require(state["helixUniversal"]["migrated"] == 0, "Repeated Continue changed individual identity")
            reset_expected = None
        if garden.previous.map_load_snapshot(inputs, commands, index, build, observed):
            require(registry(inputs[index + 1]["state"]) == registry(observed), "Map relocation changed universal DNA")
            transients.append(index)
            continue
        if withdrawal_transfer_snapshot(inputs, commands, index, build, legacy_id):
            transfers.append(index)
            continue
        preserved(state)
        additions.extend(append_only(registry(observed), registry(state)))
        progress = training_transition(observed, state, commands[index], build, legacy_id, bounds)
        if progress:
            training.append({"input_index": index, **progress})
        learned.extend({"input_index": index, **event} for event in
                       learning.observe(observed, state, commands[index], build, legacy_id))
        observed = state
    require(reset_expected is None and not learning.pending, "Native evidence ends during reset or incomplete move learning")
    reloads, counters, captured_reload = [], [source_save["counter"]], False
    migration_exact = False
    for item in report.get("ordinary_saves", []):
        label = item["label"]
        require(label not in {s["label"] for s in reloads}, "Repeated native save checkpoint")
        loaded = region.ordinary_offline_reload(indexed, commands, label)
        path = Path(item["path"]).resolve()
        require(path.is_relative_to(directory / "save-checkpoints") and digest(path) == item["sha256"], "Native save evidence changed")
        saved, snapshot = coral.saved_snapshot(native, path, loaded["state"])
        snapshot["helixRegion"] = care.saved_progress(native, saved)
        snapshot["helixQuest"] = garden.previous.saved_quest(native, saved)
        snapshot["helixExpansion"] = garden.saved_garden(native, saved)
        saved_store = garden.saved_universal(native, path, saved)
        require(saved_store == registry(loaded["state"]) and loaded["state"]["helixUniversal"]["raw"] == item["universal_raw"],
                "Ordinary save DNA differs from Continue")
        require(all(garden.traditional_collection(snapshot["companion"], area) == garden.traditional_collection(loaded["state"]["companion"], area)
                    for area in ("party", "boxed")), "Ordinary saved Pokémon differ from Continue")
        records = saved_native_mons(native, path, saved)
        preserve_original_native_bytes(source_raw, records, order)
        actual = bind_saved_owned(loaded["state"], records, saved_store)
        attach_saved_tags(snapshot, records)
        preserved(snapshot)
        if label == "dna-migration-offline":
            require(loaded["input_index"] < withdrawn["input_index"] and saved_store == initial_store
                    and actual[legacy_id]["registration_invariant_hex"] == source_legacy["registration_invariant_hex"],
                    "Legacy migration changed protected Pokémon bytes")
            require(migration_population(source_raw) == migration_population(records),
                    "Migration changed existing native Pokémon positions or protected bytes")
            migration_exact = True
        if target_id in actual:
            require(loaded["input_index"] > encounter["input_index"]
                    and [r for r in saved_store["records"] if r["id_hex"] == target_id] == [target_record],
                    "Captured native identity was replaced during Save/Continue")
            captured_reload = True
        counters.append(saved["counter"])
        reloads.append({"label": label, "path": str(path), "sha256": item["sha256"],
                        "counter": saved["counter"], "count": saved_store["count"], "owned_native_ids": sorted(actual)})
    require(migration_exact and captured_reload and len(reloads) >= 4, "Missing exact migration/PC/capture offline proof")
    require(all(a < b for a, b in zip(counters, counters[1:])), "Native ordinary save counters did not advance")
    final = report["final_state"]
    preserved(final)
    require(coral.shared.retained_state(final) == coral.shared.retained_state(inputs[-1]["state"])
            == coral.shared.retained_state(report["checkpoints"][-1]["state"])
            and registry(final) == registry(inputs[-1]["state"]) == registry(report["checkpoints"][-1]["state"]),
            "Native final report lacks bound last capture/release")
    final_save, final_snapshot = coral.saved_snapshot(native, directory / "emerald-hack.sav", final)
    final_snapshot["helixRegion"] = care.saved_progress(native, final_save)
    final_snapshot["helixQuest"] = garden.previous.saved_quest(native, final_save)
    final_snapshot["helixExpansion"] = garden.saved_garden(native, final_save)
    final_store = garden.saved_universal(native, directory / "emerald-hack.sav", final_save)
    require(final_store == registry(final), "Final saved native registry differs")
    final_records = saved_native_mons(native, directory / "emerald-hack.sav", final_save)
    preserve_original_native_bytes(source_raw, final_records, order)
    actual = bind_saved_owned(final, final_records, final_store)
    attach_saved_tags(final_snapshot, final_records)
    preserved(final_snapshot)
    require(all(final_snapshot["companion"][area] == final["companion"][area] for area in ("party", "boxed")),
            "Final saved native Pokémon differ from last observation")
    require(legacy_id in actual and target_id in actual, "Final save lost a demonstrated native individual")
    languages = set()
    for c in report["checkpoints"]:
        if c["name"].endswith("-record"):
            view = c["state"]["helixUniversal"]["view"]
            matching = [r for r in registry(c["state"])["records"] if r["id_hex"] == view.get("individual_id")]
            require(len(matching) == 1, "Desk view cannot resolve its native identity")
            assert_view(view, matching[0])
            languages.add(c["state"]["settings"]["language"])
    require(languages == {0, 1}, "Native identity desk lacks EN/PT observations")
    return {"passed": True, "status": "candidate-verified-state-visual-review-separate", "directory": str(directory),
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "source_identity_sha256": build["source_identity_sha256"], "seed": seed,
            "legacy_individual": legacy, "captured_individual": target_record, "full_party_capture_to_pc": True,
            "migration_exact_protected_bytes": True, "commands": len(commands), "checkpoints": len(pictures),
            "original_immutable_native_bytes_preserved_in_all_saves": True,
            "pictures": pictures, "inputs_sha256": digest(directory / "inputs.jsonl"), "ordinary_saves": reloads,
            "report_sha256": digest(directory / "universal-report.json"),
            "final_save_sha256": digest(directory / "emerald-hack.sav"),
            "final_save_counter": final_save["counter"], "final_save_slot": final_save["slot"],
            "encounter_records_added": len(additions), "relocation_snapshots": transients,
            "native_withdrawal_animation_snapshots": transfers,
            "legacy_training_events": training,
            "legacy_move_learning_events": learned, "native_training_tables": bounds.metadata,
            "diagnostics": report.get("diagnostics", []),
            "remaining": ["actual evolution", "native inherited offspring", "other species and creation paths",
                          "more than forty lifetime records", "hardware interrupted-save recovery"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.directory)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({k: result[k] for k in ("passed", "checkpoints", "commands", "rom_sha256")}))
