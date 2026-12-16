"""Read-only exact native identity checks for local genesis reconciliation."""
from __future__ import annotations

import struct
import zlib

from genetics.primers import hash_id
from genetics.birth_dates import decode_birth_date


def require(condition, message):
    if not condition:
        raise ValueError(message)


def profile_bytes(mapping: dict) -> bytes:
    # Same pinned native constants as the retained individual combat verifier.
    types = {"TYPE_NORMAL": 1, "TYPE_WATER": 12, "TYPE_ICE": 16, "TYPE_PSYCHIC": 15}
    moves = {"MOVE_TACKLE": 33, "MOVE_WATER_GUN": 55, "MOVE_QUICK_ATTACK": 98,
             "MOVE_CONFUSION": 93, "MOVE_SWIFT": 129, "MOVE_GROWL": 45, "MOVE_HARDEN": 106}
    fields = mapping["battle_fields"]
    return struct.pack("<8B4H", *fields["base_stats"], *[types[t] for t in fields["types"]], *[moves[m] for m in fields["moves"]])


def saved_companions(block1: bytes, block2: bytes, storage: bytes, *, party_offset: int, layout: tuple, order: bytes,
                     include_birth_date: bool = False) -> dict:
    """Independently decode encrypted ordinary-save Pokémon using retained ROM layout."""
    require(len(layout) == 20 and len(order) == 96 and layout[16:18] == (14, 30), "unsupported native companion layout")
    require(0 <= party_offset <= len(block1) - layout[2] * 6 and layout[15] + layout[3] * 420 <= len(storage), "native party/storage exceeds saved bytes")
    def decode(raw: bytes, party: bool, slot: int, box: int):
        def number(offset, size):
            return int.from_bytes(raw[offset:offset + size], "little")
        personality, ot = number(layout[4], 4), number(layout[5], 4)
        if personality == ot == 0:
            return None
        key = personality ^ ot
        plain = b"".join(struct.pack("<I", number(layout[6] + i, 4) ^ key) for i in range(0, layout[7] * 4, 4))
        checksum = sum(struct.unpack("<" + "H" * (len(plain) // 2), plain)) & 0xffff
        def sub(kind, offset, size):
            start = order[kind * 24 + personality % 24] * layout[7] + offset
            require(0 <= start <= len(plain) - size, "invalid retained substructure layout")
            return int.from_bytes(plain[start:start + size], "little")
        species = sub(0, layout[8], 2) & 0x7ff
        valid = checksum == number(layout[19], 2)
        if species == 0 and valid:
            return None
        result = {"species": species, "personality": personality, "ot_id": ot, "slot": slot, "box": box, "checksum_valid": valid,
                "experience": sub(0, layout[9], 4) & 0x1fffff, "level": number(layout[12], 1) if party else 0,
                "hp": number(layout[13], 2) if party else 0, "max_hp": number(layout[14], 2) if party else 0,
                "moves": [sub(1, layout[10] + i * 2, 2) & 0x7ff for i in range(4)], "pp": [sub(1, layout[11] + i, 1) & 0x7f for i in range(4)],
                "is_egg": bool((sub(3, 4, 4) >> 30) & 1), "is_bad_egg": bool(number(19, 1) & 1)}
        if include_birth_date:
            packed = ((sub(0, 2, 2) >> 10) & 63) | (((sub(0, 4, 4) >> 29) & 7) << 6) \
                | (((sub(0, 10, 2) >> 14) & 3) << 9) | (((sub(1, 4, 2) >> 11) & 31) << 11) \
                | (((sub(1, 6, 2) >> 11) & 7) << 16)
            result.update(birth_date_raw=packed, birth_date=decode_birth_date(packed) if valid else None)
        return result
    party, boxed = [], []
    for slot in range(6):
        at = party_offset + slot * layout[2]
        mon = decode(block1[at:at + layout[2]], True, slot, -1)
        if mon is not None:
            party.append(mon)
    for box in range(14):
        for slot in range(30):
            at = layout[15] + (box * 30 + slot) * layout[3]
            mon = decode(storage[at:at + layout[3]], False, slot, box)
            if mon is not None:
                boxed.append(mon)
    return {"trainer_id": int.from_bytes(block2[layout[18]:layout[18] + 4], "little"), "party": party, "boxed": boxed}


def decode_record(raw: bytes, package_sha256: str) -> dict:
    hash_id(package_sha256)
    require(isinstance(raw, bytes) and len(raw) == 52, "complete 52-byte genesis record required")
    magic, version, stage, soul, dna, recipe, issued, wins, outcome, attempts, memories, package, crc = struct.unpack("<I8B2H32sI", raw)
    require(magic == 0x31475848 and version == 1 and zlib.crc32(raw[:48]) == crc, "genesis magic/version/CRC mismatch")
    require(stage == 6 and issued == 1 and soul in (1, 2, 3) and dna in (0, 1) and recipe in (1, 2) and wins in (0, 1), "only completed explicit genesis can be admitted")
    require(package.hex() == package_sha256, "native genesis belongs to a different package")
    return {"stage": stage, "soul": soul, "dna_choice": dna, "recipe": recipe, "issued": issued,
            "duel_wins": wins, "outcome": outcome, "attempts": attempts, "memories": memories, "package_sha256": package.hex()}


def resolve_snapshot(snapshot: dict, manifest: dict) -> dict:
    helix, companion = snapshot.get("helix"), snapshot.get("companion")
    require(isinstance(helix, dict) and isinstance(companion, dict), "complete Helix and party/PC snapshot required")
    try:
        raw = bytes.fromhex(helix["raw"])
    except (KeyError, ValueError, TypeError):
        raise ValueError("invalid native genesis bytes") from None
    record = decode_record(raw, manifest["package_sha256"])
    mappings = manifest["native_mapping"]
    require(helix.get("descriptor") == [1, 1, 3, 1579, 1580, 1581, 0x484C5831, 16, 0x31475848]
            and helix.get("ids") == [m["individual_id"] for m in mappings]
            and helix.get("personalities") == [m["personality"] for m in mappings]
            and helix.get("profile_hashes") == [m["battle_profile_sha256"] for m in mappings]
            and helix.get("profiles") == [profile_bytes(m).hex() for m in mappings], "compiled native identity/profile binding differs")
    require(all(helix.get(k) == v for k, v in record.items()) and helix.get("valid_crc") is True, "decoded snapshot differs from its raw genesis record")
    trainer = companion.get("trainer_id")
    require(type(trainer) is int and 0 <= trainer <= 0xffffffff, "native trainer OT required")
    chosen = mappings[record["recipe"] - 1]
    found = []
    for area, count in (("party", 6), ("boxed", 420)):
        entries = companion.get(area)
        require(isinstance(entries, list) and len(entries) <= count, "complete bounded party/PC observations required")
        positions = set()
        for mon in entries:
            require(isinstance(mon, dict) and type(mon.get("slot")) is int and 0 <= mon["slot"] < (6 if area == "party" else 30)
                    and (mon.get("box") == -1 if area == "party" else type(mon.get("box")) is int and 0 <= mon["box"] < 14), "invalid native storage position")
            position = (mon["box"], mon["slot"])
            require(position not in positions, "duplicate storage position")
            positions.add(position)
            if "birth_date_raw" in mon or "birth_date" in mon:
                require("birth_date_raw" in mon and "birth_date" in mon,
                        "both raw and decoded birth date are required")
                decoded = decode_birth_date(mon["birth_date_raw"])
                require(mon["birth_date"] == (decoded if mon.get("checksum_valid") is True else None),
                        "birth date differs from encrypted calendar encoding")
            candidates = [m for m in mappings if m["species"] == mon.get("species") or m["personality"] == mon.get("personality")]
            if not candidates:
                continue
            require(len(candidates) == 1 and candidates[0] == chosen and mon.get("species") == chosen["species"]
                    and mon.get("personality") == chosen["personality"] and mon.get("ot_id") == trainer
                    and mon.get("checksum_valid") is True and mon.get("is_egg") is False and mon.get("is_bad_egg") is False,
                    "party/PC contains an unchosen, duplicated, corrupt or mismapped genesis individual")
            found.append({"location": area, "native": mon})
    require(len(found) == 1, "exactly one selected native companion must survive in party or PC")
    return {"record": record, "individual_id": chosen["individual_id"], "native_ot": trainer, **found[0]}
