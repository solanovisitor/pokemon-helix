"""Decode the bounded JEV1 production snapshot and its public tutorial view.

The caller must bind addresses/layout to the matching ELF and ROM manifest. This
module has no emulator access, performs no arithmetic forecast and sends no data.
"""
from __future__ import annotations

from hashlib import sha256
import json
import struct

MAGIC = 0x3156454A
VERSION = 1
WIRE_SIZE = 196
KNOWLEDGE_POLICY = "helix-noa-open-tutorial-v1"
TRAINING_KNOWLEDGE_POLICY = "helix-brisa-protect-open-training-v3"
CATALOG_KNOWLEDGE_POLICY = "helix-optional-open-catalog-v2"
# Native admission checks package, OT and personality. The host checks the public
# projection again; a species alone never establishes an opponent's identity.
OPTIONAL_OPPONENTS = {
    4: {"name": "TALO", "species": 1579, "types": (1, 5, 10), "moves": (33, 98, 189, 106)},
    5: {"name": "BRISA", "species": 1580, "types": (12, 1, 10), "moves": (55, 98, 189, 129)},
}
TRAINING_OPPONENT = {"name": "BRISA", "species": 1580, "types": (12, 1, 10), "moves": (55, 98, 189, 182)}
TRAINING_KITS = {1: (33, 55, 106, 182), 2: (33, 55, 106, 182)}
DESCRIPTOR = (MAGIC, VERSION, WIRE_SIZE, 64, 64, 128, 192, 24, 28, 32, 48, 50, 12, 16, 20, 1)
MOVE_FACTS = {
    182: {"name_en": "Protect", "name_pt": "Proteger", "type": 1, "category": "status", "power": 0, "accuracy": None, "priority": 4, "base_pp": 10, "target": "self", "effect": "protect_this_turn_with_engine_consecutive_failure"},
    33: {"name_en": "Tackle", "name_pt": "Investida", "type": 1, "category": "physical", "power": 40, "accuracy": 100, "target": "opponent", "effect": "damage"},
    45: {"name_en": "Growl", "name_pt": "Rosnar", "type": 1, "category": "status", "power": 0, "accuracy": 100, "target": "opponent", "effect": "lower_attack_one_stage"},
    55: {"name_en": "Water Gun", "name_pt": "Jato d'água", "type": 12, "category": "special", "power": 40, "accuracy": 100, "target": "opponent", "effect": "damage"},
    93: {"name_en": "Confusion", "name_pt": "Confusão", "type": 15, "category": "special", "power": 50, "accuracy": 100, "target": "opponent", "effect": "damage_possible_confusion"},
    98: {"name_en": "Quick Attack", "name_pt": "Ataque rápido", "type": 1, "category": "physical", "power": 40, "accuracy": 100, "priority": 1, "target": "opponent", "effect": "damage_with_plus_one_priority"},
    189: {"name_en": "Mud-Slap", "name_pt": "Tapa de lama", "type": 5, "category": "special", "power": 20, "accuracy": 100, "priority": 0, "target": "opponent", "effect": "damage_and_lower_accuracy_one_stage_on_success"},
    106: {"name_en": "Harden", "name_pt": "Endurecer", "type": 1, "category": "status", "power": 0, "accuracy": None, "target": "self", "effect": "raise_defense_one_stage"},
    129: {"name_en": "Swift", "name_pt": "Estrelas", "type": 1, "category": "special", "power": 60, "accuracy": None, "target": "opponent", "effect": "damage_bypasses_accuracy_check"},
}


def _fnv(data: bytes) -> int:
    value = 2166136261
    for byte in data:
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return value


def verify_descriptor(data: bytes) -> None:
    if len(data) != 64 or struct.unpack("<16I", data) != DESCRIPTOR:
        raise ValueError("JEV1 descriptor differs from the supported ABI")


def _battler(raw: bytes, policy: int) -> dict:
    words = struct.unpack_from("<8H", raw)
    mon = dict(zip(("species", "hp", "max_hp", "attack", "defense", "speed", "sp_attack", "sp_defense"), words))
    mon.update(moves=list(struct.unpack_from("<4H", raw, 16)), pp=list(raw[24:28]),
               stages=list(struct.unpack_from("<8b", raw, 28)), types=list(raw[36:39]), level=raw[39],
               item=struct.unpack_from("<H", raw, 40)[0], ability=struct.unpack_from("<H", raw, 42)[0],
               status=struct.unpack_from("<I", raw, 44)[0], confused=bool(raw[48]), resolved=raw[49], legal_mask=raw[50],
               last_move=struct.unpack_from("<H", raw, 52)[0], disabled_move=struct.unpack_from("<H", raw, 54)[0],
               encored_move=struct.unpack_from("<H", raw, 56)[0], choiced_move=struct.unpack_from("<H", raw, 58)[0],
               taunted=bool(raw[60]), encored=bool(raw[61]), throat_chopped=bool(raw[62]))
    if any(raw[i] not in (0, 1) for i in (48, 60, 61, 62)):
        raise ValueError("Private duration or invalid boolean in public snapshot")
    if policy == 3:
        if raw[63] not in (0, 1):
            raise ValueError("Invalid public Protect history")
        mon.update(protect_counter_raw=raw[51], last_resulting_was_protect=bool(raw[63]))
    elif raw[51] or raw[63]:
        raise ValueError("Reserved battler bytes are nonzero")
    return mon


def decode_snapshot(data: bytes) -> dict:
    if len(data) != WIRE_SIZE:
        raise ValueError("JEV1 snapshot has the wrong size")
    sequence, magic, version, size = struct.unpack_from("<IIHH", data)
    if magic != MAGIC or version != VERSION or size != WIRE_SIZE:
        raise ValueError("JEV1 identity mismatch")
    if not sequence or sequence & 1 or sequence != struct.unpack_from("<I", data, 192)[0]:
        raise ValueError("Torn or unpublished snapshot")
    epoch, revision, frame, state_hash, unsupported = struct.unpack_from("<5I", data, 12)
    status, menu, legal, opposing, founder, reserved_language, count, knowledge = data[48:56]
    if reserved_language or struct.unpack_from("<I", data, 60)[0]:
        raise ValueError("Reserved snapshot bytes are nonzero")
    if status not in (0, 1, 2, 3) or menu not in (0, 1, 2):
        raise ValueError("Unsupported JEV1 state")
    if status and state_hash != _fnv(data[28:192]):
        raise ValueError("JEV1 state hash mismatch")
    if status == 1 and (unsupported or menu != 2 or count != 2 or knowledge not in (1, 2, 3) or not legal or not opposing):
        raise ValueError("Ready snapshot violates coverage")
    if legal & ~15 or opposing & ~15 or (status != 1 and (legal or opposing)):
        raise ValueError("Illegal candidate mask")
    battlers = [_battler(data[64:128], knowledge), _battler(data[128:192], knowledge)]
    if status == 1:
        if (founder not in (1, 2) or battlers[0]["resolved"] != founder
                or (knowledge == 1 and battlers[1]["resolved"] != 3)
                or (knowledge == 2 and battlers[1]["resolved"] not in OPTIONAL_OPPONENTS)
                or (knowledge == 3 and battlers[1]["resolved"] != 6)):
            raise ValueError("Wrong tutorial individuals")
        if knowledge in (2, 3):
            opponent = TRAINING_OPPONENT if knowledge == 3 else OPTIONAL_OPPONENTS[battlers[1]["resolved"]]
            if (battlers[1]["species"] != opponent["species"]
                    or tuple(battlers[1]["moves"]) != opponent["moves"]
                    or tuple(battlers[1]["types"]) != opponent["types"]):
                raise ValueError("Optional opponent public kit differs from authenticated profile")
        if knowledge == 3 and tuple(battlers[0]["moves"]) != TRAINING_KITS[founder]:
            raise ValueError("Consented four-slot training kit mismatch")
        for index, mon in enumerate(battlers):
            if not 0 < mon["hp"] <= mon["max_hp"] or not 1 <= mon["level"] <= 100:
                raise ValueError("Invalid battler state")
            if mon["item"] or mon["ability"] != 35 or mon["status"] or any(x < 0 or x > 12 for x in mon["stages"]):
                raise ValueError("Unsupported battler facts")
            expected_mask = sum(1 << i for i, move in enumerate(mon["moves"]) if move and mon["pp"][i])
            if mon["legal_mask"] != (legal, opposing)[index] or expected_mask != mon["legal_mask"]:
                raise ValueError("Native/legal PP masks disagree")
            if any(move and (move not in MOVE_FACTS or move == 182 and knowledge != 3) for move in mon["moves"]):
                raise ValueError("Move outside declared coverage")
            if knowledge == 3 and (any(t not in range(21) for t in mon["types"])
                    or any(mon[k] for k in ("disabled_move", "encored_move", "choiced_move", "taunted", "encored", "throat_chopped"))):
                raise ValueError("Unsupported training public state")
    return {"sequence": sequence, "battle_epoch": epoch, "revision": revision, "frame": frame,
            "state_hash": state_hash, "unsupported": unsupported, "status": status, "menu": menu,
            "turn": struct.unpack_from("<H", data, 32)[0], "weather": struct.unpack_from("<H", data, 34)[0],
            "field": struct.unpack_from("<I", data, 36)[0], "sides": list(struct.unpack_from("<2I", data, 40)),
            "knowledge_policy_id": knowledge, "founder": founder, "legal_mask": legal, "opponent_legal_mask": opposing, "battlers": battlers,
            "wire_sha256": sha256(data).hexdigest()}


def public_projection(snapshot: dict) -> dict:
    """Allowlist only; never pass an instrumentation snapshot through wholesale."""
    if snapshot["status"] != 1:
        raise ValueError("Advice unavailable for this snapshot")
    allowed = ("species", "hp", "max_hp", "attack", "defense", "speed", "sp_attack", "sp_defense",
               "moves", "pp", "stages", "types", "level", "item", "ability", "status", "confused", "last_move")
    policy = snapshot.get("knowledge_policy_id", 1)
    disclosure = "NOA's tutorial explicitly shares REVA's accepted kit, current stats, HP and PP. The chosen action and remaining status durations stay unknown."
    if policy == 2:
        name = OPTIONAL_OPPONENTS[snapshot["battlers"][1]["resolved"]]["name"]
        disclosure = f"The optional practice explicitly shares {name}'s authenticated four-slot kit, current stats, HP and PP. The chosen action and remaining status durations stay unknown."
    if policy == 3:
        allowed += ("protect_counter_raw", "last_resulting_was_protect")
        disclosure = ("Consented temporary four-slot training shares both kits, stats, types, ability, HP, PP and observed Protect history. "
            "BRISA attempts Protect on even public turn numbers while it has PP, and public pressure on odd turns. "
            "The chosen action is not read. Protect may fail in succession or when acting last. Raw counter is engine state, not a success probability.")
    return {"knowledge_policy": TRAINING_KNOWLEDGE_POLICY if policy == 3 else CATALOG_KNOWLEDGE_POLICY if policy == 2 else KNOWLEDGE_POLICY,
            "disclosure": disclosure,
            "turn": snapshot["turn"], "weather": snapshot["weather"], "field": snapshot["field"], "sides": snapshot["sides"],
            "self": {key: snapshot["battlers"][0][key] for key in allowed},
            "opponent": {key: snapshot["battlers"][1][key] for key in allowed},
            "opponent_next_action": "unknown", "rng": "unknown"}


def legal_candidates(snapshot: dict) -> list[dict]:
    if snapshot["status"] != 1:
        return []
    mon = snapshot["battlers"][0]
    candidates = []
    for slot, move in enumerate(mon["moves"]):
        if snapshot["legal_mask"] & (1 << slot):
            facts = MOVE_FACTS[move]
            candidates.append({"id": f"move:{slot}", "slot": slot, "move_id": move, "pp": mon["pp"][slot],
                               "priority": 0, **facts})
    return candidates


def public_state_hash(snapshot: dict) -> str:
    return sha256(json.dumps(public_projection(snapshot), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
