"""Reconcile a selected ordinary saved combat transaction into its copied ledger.

Reads the save, ROM/ELF and observation without changing them. This is local
evidence chosen by the operator, not cryptographic emulator attestation.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventures import AdventureStore, _write_once
from genetics.individual_package import verify_individual_package, verify_compiled_combat
from genetics.primers import canonical, digest, hash_id
from genetics.progression_ledger import ProgressionLedger, level_from_experience, validate_manifest


def require(condition, message):
    if not condition:
        raise ValueError(message)


def uint(value, maximum=0xffffffff):
    return type(value) is int and 0 <= value <= maximum


def decode_record(raw_hex):
    require(isinstance(raw_hex, str) and len(raw_hex) == 64, "complete 32-byte combat record required")
    try:
        raw = bytes.fromhex(raw_hex)
    except ValueError:
        raise ValueError("invalid combat bytes") from None
    require(len(raw) == 32, "complete combat record required")
    magic, version, flags, attempts, before0, before2, after0, after2, outcome, profile, crc = struct.unpack("<4H4I2HI", raw)
    require(magic == 0xC071 and version == 2 and profile == 1 and crc == zlib.crc32(raw[:28]),
            "combat magic/version/profile/CRC mismatch")
    require(flags & 1 and not flags & ~63 and (not flags & 8 or flags & 4), "unsupported combat flags")
    require(not flags & 2 or (flags & 32 and attempts > 0 and outcome == 7), "capture must have a successful retained encounter")
    require(not flags & 4 or flags & 8, "birth must atomically consume rewards")
    require(not flags & 16 or flags & 12 == 12, "historical migration must consume the previous birth")
    require(not flags & 4 or flags & 16 or flags & 2, "new birth requires captured parent")
    if flags & 16:
        require((before0, before2, after0, after2) == (0, 0, 0, 0), "historical migration cannot contain XP rewards")
    elif flags & 8:
        require(all(0 <= before <= after <= 1000000 and after == min(before + 125, 1000000)
                    for before, after in ((before0, after0), (before2, after2))), "native XP receipt differs from bounded policy")
    else:
        require((before0, before2, after0, after2) == (0, 0, 0, 0), "uncompleted birth contains reward XP")
    return {"flags": flags, "attempts": attempts, "outcome": outcome,
            "xp_before": [before0, before2], "xp_after": [after0, after2], "historical_migration": bool(flags & 16)}


def resolve_snapshot(snapshot, manifest, ledger):
    """Verify selected immutable package + all three native IDs independently."""
    mappings = manifest["native_mapping"]
    combat, adventure, companion = (snapshot.get(k) for k in ("combat", "adventure", "companion"))
    require(all(isinstance(v, dict) for v in (combat, adventure, companion)), "complete native observations required")
    expected_descriptor = [1, 2, 3, 16, *[v for m in mappings for v in (m["species"], m["personality"])], 1, 125]
    require(isinstance(combat.get("descriptor"), list) and all(uint(v) for v in combat["descriptor"])
            and combat["descriptor"] == expected_descriptor, "combat descriptor differs from package")
    require(combat.get("ids") == [m["individual_id"] for m in mappings]
            and combat.get("profile_hashes") == [m["battle_profile_sha256"] for m in mappings], "combat full IDs/profile bindings differ")
    birth, encounter = ledger["birth_events"][0], ledger["encounters"][0]
    by_id = {p["individual_id"]: p for p in birth["parents"]}
    require(combat.get("event_ids") == [encounter["event_id"], birth["event_id"],
                                        by_id[mappings[0]["individual_id"]]["reward_key"],
                                        by_id[mappings[2]["individual_id"]]["reward_key"]], "native event/reward keys differ")
    require(adventure.get("ids") == [manifest["adventure_id"], manifest["package_sha256"],
                                     mappings[0]["individual_id"], mappings[1]["individual_id"]], "adventure IDs differ from package")
    expected_adventure = [1, 1, manifest["variant"], 2, *[v for m in mappings[:2] for v in (m["species"], m["personality"])]]
    require(isinstance(adventure.get("descriptor"), list) and all(uint(v) for v in adventure["descriptor"])
            and adventure["descriptor"] == expected_adventure, "adventure descriptor differs from package")
    require(isinstance(adventure.get("raw"), str) and len(adventure["raw"]) == 80, "complete adventure binding required")
    raw = bytes.fromhex(adventure["raw"])
    magic, flags, package_hash, crc = struct.unpack("<HH32sI", raw)
    require(magic == 0xAD71 and flags == 0x103 and package_hash.hex() == manifest["package_sha256"] and crc == zlib.crc32(raw[:36]),
            "saved adventure binding differs from selected package")
    record = decode_record(combat.get("raw"))
    trainer_id = companion.get("trainer_id")
    require(uint(trainer_id), "native trainer ID required")
    found = {}
    for area, count in (("party", 6), ("boxed", 420)):
        entries = companion.get(area)
        require(isinstance(entries, list) and len(entries) <= count, "complete bounded party/PC observation required")
        positions = set()
        for mon in entries:
            require(isinstance(mon, dict) and uint(mon.get("species"), 2047) and mon["species"] > 0
                    and uint(mon.get("personality")) and uint(mon.get("ot_id"))
                    and uint(mon.get("slot"), 5 if area == "party" else 29)
                    and (mon.get("box") == -1 if area == "party" else uint(mon.get("box"), 13)), "invalid native position/identity")
            position = (mon["box"], mon["slot"])
            require(position not in positions, "duplicate native position")
            positions.add(position)
            candidates = [i for i, m in enumerate(mappings) if m["species"] == mon["species"] or m["personality"] == mon["personality"]]
            if not candidates:
                continue
            require(len(candidates) == 1, "ambiguous native identity")
            index = candidates[0]
            mapping = mappings[index]
            require(index not in found and (mon["species"], mon["personality"]) == (mapping["species"], mapping["personality"])
                    and mon["ot_id"] == trainer_id and mon.get("checksum_valid") is True
                    and mon.get("is_egg") is False and mon.get("is_bad_egg") is False, "duplicate, corrupt or mismapped native individual")
            xp = mon.get("experience")
            level = level_from_experience(xp, "medium_fast")
            if area == "party":
                require(mon.get("level") == level, "native parent level differs from its retained XP curve")
            found[index] = {"individual_id": mapping["individual_id"], "location": area, "box": mon["box"], "slot": mon["slot"], "experience": xp}
    flags = record["flags"]
    if flags & 2:
        require(2 in found, "captured individual absent from complete party/PC snapshot")
    if flags & 4:
        require(all(i in found for i in (0, 1, 2)), "birth reconciliation requires the complete retained family")
    if flags & 4 and not flags & 16:
        require(all(found[index]["experience"] == record["xp_after"][position] for position, index in enumerate((0, 2))),
                "choose saved completion evidence before unrelated later battle XP")
    parents = []
    for parent in birth["parents"]:
        index = next(i for i, mapping in enumerate(mappings) if mapping["individual_id"] == parent["individual_id"])
        if flags & 4:
            native_position = 0 if index == 0 else 1
            before, after = (found[index]["experience"],) * 2 if flags & 16 else (record["xp_before"][native_position], record["xp_after"][native_position])
            parents.append({"individual_id": parent["individual_id"], "reward_key": parent["reward_key"],
                            "curve": "medium_fast", "xp_before": before, "xp_after": after})
    receipt = {"schema_version": 1, "adventure_id": manifest["adventure_id"], "event_id": birth["event_id"],
               "origin": "native", "manifest_sha256": ledger["manifest_sha256"], "historical_migration": bool(flags & 16), "parents": parents} if flags & 4 else None
    return {"record": record, "individuals": found, "trainer_id": trainer_id, "birth_receipt": receipt}


def read_saved_blocks(raw, layout):
    """Latest fully checksum-valid standard Emerald slot, including rollover."""
    sector_size, payload = layout["sector_bytes"], layout["data_bytes"]
    require(sector_size == 4096 and payload == 3968 and len(raw) >= 28 * sector_size, "unsupported ordinary save geometry")
    sizes = [layout["save_block_2"]]
    for name, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(payload, layout[name] - i * payload)) for i in range(count))
    require(all(0 < n <= payload for n in sizes), "unsupported save structure allocation")
    slots = []
    for slot in (0, 1):
        sectors, counters = {}, set()
        for physical in range(slot * 14, (slot + 1) * 14):
            block = raw[physical * sector_size:(physical + 1) * sector_size]
            identity = struct.unpack_from("<H", block, layout["sector_id"])[0]
            signature = struct.unpack_from("<I", block, layout["sector_signature"])[0]
            if identity >= 14 or signature != 0x08012025:
                continue
            total = sum(struct.unpack_from("<I", block, offset)[0] for offset in range(0, sizes[identity] - sizes[identity] % 4, 4)) & 0xffffffff
            checksum = ((total >> 16) + total) & 0xffff
            if checksum != struct.unpack_from("<H", block, layout["sector_checksum"])[0]:
                continue
            if identity in sectors:
                sectors = {}
                break
            sectors[identity] = block[:sizes[identity]]
            counters.add(struct.unpack_from("<I", block, layout["sector_counter"])[0])
        if len(sectors) == 14 and len(counters) == 1:
            slots.append({"slot": slot, "counter": counters.pop(), "sectors": sectors})
    require(slots, "no complete checksum-valid ordinary save slot")
    latest = next((slot for slot in slots if slot["counter"] == 0), None) if {s["counter"] for s in slots} == {0, 0xffffffff} else max(slots, key=lambda s: s["counter"])
    return {"slot": latest["slot"], "counter": latest["counter"], "valid_slots": len(slots),
            "block1": b"".join(latest["sectors"][i] for i in range(1, 5)), "block2": latest["sectors"][0]}


def saved_vars(block, layout, *, size, magic):
    require(isinstance(layout, list) and len(layout) == size // 2 + 4 and all(uint(v) for v in layout)
            and layout[1:4] == [size, size // 2, magic] and len(set(layout[4:])) == size // 2,
            "unsupported ROM save variable layout")
    result = bytearray()
    for variable in layout[4:]:
        offset = layout[0] + (variable - 0x4000) * 2
        require(variable >= 0x4000 and 0 <= offset <= len(block) - 2, "record variable outside saved block")
        result.extend(block[offset:offset + 2])
    return bytes(result)


def verify_saved_observation(snapshot, manifest, ledger, build, save_path, package_path):
    require(build.get("exit_code") == 0 and build.get("adventure_package_sha256") == manifest["package_sha256"], "matching successful build required")
    artifacts = build["artifacts"]
    rom = Path(artifacts["pokeemerald.gba"]["path"]).read_bytes()
    elf_path = Path(artifacts["pokeemerald.elf"]["path"])
    require(sha256(rom).hexdigest() == artifacts["pokeemerald.gba"]["sha256"] == build["rom_sha256"]
            and sha256(elf_path.read_bytes()).hexdigest() == artifacts["pokeemerald.elf"]["sha256"] == build["elf_sha256"], "retained ROM/ELF checksum changed")
    verify_compiled_combat(manifest, package_path, build, rom)
    spec = importlib.util.spec_from_file_location("combat_saved_evidence", Path(__file__).with_name("verify-adventure-evidence.py"))
    evidence = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evidence)
    elf = evidence.NATIVE.Elf32(elf_path.read_bytes())
    def rom_bytes(name, size):
        address = elf.symbols[name]["address"]
        require(build["symbols"][name] == address, "build symbol differs from matching ELF")
        return evidence.NATIVE.read_rom(rom, address, size)
    rom_bytes("gAuroraCombatProfiles", 48)
    rom_bytes("sPredecessorPackage", 32)
    for key, name, count in (("descriptor", "gAuroraCombatDescriptor", 12),):
        require(snapshot["combat"][key] == list(struct.unpack(f"<{count}I", rom_bytes(name, count * 4))), "observed combat descriptor differs from ROM")
    for key, name, count in (("ids", "gAuroraCombatIds", 3), ("profile_hashes", "gAuroraCombatProfileHashes", 3), ("event_ids", "gAuroraCombatEventIds", 4)):
        data = rom_bytes(name, count * 32)
        require(snapshot["combat"][key] == [data[i:i + 32].hex() for i in range(0, len(data), 32)], "observed combat identifiers differ from ROM")
    for key, name, count in (("descriptor", "gAuroraAdventureDescriptor", 8),):
        require(snapshot["adventure"][key] == list(struct.unpack(f"<{count}I", rom_bytes(name, count * 4))), "observed adventure descriptor differs from ROM")
    ids = rom_bytes("gAuroraAdventureIds", 128)
    require(snapshot["adventure"]["ids"] == [ids[i:i + 32].hex() for i in range(0, 128, 32)], "observed adventure IDs differ from ROM")
    layout = evidence.save_layout(elf_path)
    raw_save = save_path.read_bytes()
    saved = read_saved_blocks(raw_save, layout)
    for section, symbol, count, size, magic in (("combat", "gAuroraCombatSaveLayout", 20, 32, 0xC071),
                                                ("adventure", "gAuroraAdventureSaveLayout", 24, 40, 0xAD71)):
        record_layout = list(struct.unpack(f"<{count}I", rom_bytes(symbol, count * 4)))
        require(saved_vars(saved["block1"], record_layout, size=size, magic=magic).hex() == snapshot[section]["raw"],
                "observed record is absent from the latest complete ordinary save")
    return {"save_path": str(save_path.resolve()), "save_sha256": sha256(raw_save).hexdigest(),
            "save_counter": saved["counter"], "save_slot": saved["slot"], "rom_sha256": build["rom_sha256"],
            "elf_sha256": build["elf_sha256"], "snapshot_sha256": digest(snapshot),
            "trust": "Selected local observation; both event records independently match checksum-valid saved sectors and retained ROM identifiers."}


def reconcile(store_path, package_path, snapshot_path, save_path, build_path):
    manifest = verify_individual_package(package_path)
    ledger_manifest = json.loads((package_path / "ledger.json").read_bytes())
    validate_manifest(ledger_manifest)
    observed = json.loads(snapshot_path.read_bytes())
    snapshot = observed.get("state", observed)
    resolved = resolve_snapshot(snapshot, manifest, ledger_manifest)
    build = json.loads(build_path.read_bytes())
    proof = verify_saved_observation(snapshot, manifest, ledger_manifest, build, save_path, package_path)
    store = AdventureStore.open(store_path)
    ledger = ProgressionLedger(store)
    try:
        require(store.manifest["adventure_id"] == manifest["adventure_id"], "copied store differs from selected package")
        frozen = ledger.db.execute("SELECT payload FROM exports WHERE manifest_sha256=?", (ledger_manifest["manifest_sha256"],)).fetchone()
        require(frozen and json.loads(frozen[0]) == ledger_manifest, "selected package ledger was not exported by this copied store")
        # Proof publication precedes state changes, so an interrupted import retains
        # the exact observation used for its eventual idempotent retry.
        _write_once(store.path / "progression-observations" / (digest(proof) + ".json"), canonical({"proof": proof, "snapshot": snapshot}))
        capture = None
        encounter = ledger_manifest["encounters"][0]
        if resolved["record"]["flags"] & 2:
            owner = ledger.ownership(encounter["individual_id"])
            require(owner["kind"] == "wild" or owner["key"] == f"native-{resolved['trainer_id']:08x}",
                    "captured host ownership belongs to a different native player")
            capture = owner["capture"] or ledger.capture(encounter["encounter_intent"], player_key=f"native-{resolved['trainer_id']:08x}",
                                                       observation={"proof_sha256": digest(proof), "package_sha256": manifest["package_sha256"]})
        receipt = resolved["birth_receipt"]
        if receipt:
            ledger.reconcile_native_birth(ledger_manifest["birth_events"][0]["birth_intent"], receipt,
                                          expected_manifest_sha256=ledger_manifest["manifest_sha256"])
        return {"proof": proof, "capture": capture, "birth_receipt": receipt, "individuals": resolved["individuals"]}
    finally:
        ledger.close()
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("store", "package", "snapshot", "save"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = reconcile(args.store, args.package, args.snapshot, args.save, args.build or args.package / "build/build.json")
    if args.output:
        _write_once(args.output, canonical(result) + b"\n")
    print(json.dumps(result, indent=2))
