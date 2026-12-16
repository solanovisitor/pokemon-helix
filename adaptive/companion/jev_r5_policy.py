"""BRISA v3 authored preferences over public facts; no damage forecast or RNG."""
from __future__ import annotations

POLICY = "helix-brisa-public-pressure-v3"
TYPE_ROWS = {
    1: (2,2,2,2,2,2,1,2,0,1,2,2,2,2,2,2,2,2,2,2,2),
    12: (2,2,2,2,2,4,4,2,2,2,2,4,1,1,2,2,2,1,2,2,2),
    5: (2,2,2,0,4,2,4,1,2,4,2,4,2,1,4,2,2,2,2,2,2),
}
PRESSURE_MOVES = {33: (40, 1, True), 98: (40, 1, True),
                  129: (60, 1, False), 55: (40, 12, False), 189: (20, 5, False)}


def _stages(stage: int) -> tuple[int, int]:
    return (stage - 4, 2) if stage >= 6 else (2, 8 - stage)


def accuracy_setup_useful(opponent: dict) -> bool:
    return opponent['ability'] != 35 and opponent['stages'][6] >= 6 and 3 not in opponent['types']


def pressure_scores(self: dict, opponent: dict, mask: int) -> dict[int, int]:
    if not 0 < mask <= 15:
        raise ValueError('invalid_pressure_mask')
    for mon in (self, opponent):
        if (len(mon['types']) != 3 or any(type(t) is not int or not 0 <= t < 21 for t in mon['types'])
                or len(mon['stages']) != 8 or any(type(s) is not int or not 0 <= s <= 12 for s in mon['stages'])
                or len(mon['moves']) != 4 or len(mon['pp']) != 4):
            raise ValueError('invalid_public_pressure_state')
    scores = {}
    for slot, move in enumerate(self['moves']):
        if not mask & 1 << slot or not self['pp'][slot] or move not in PRESSURE_MOVES:
            continue
        power, type_id, physical = PRESSURE_MOVES[move]
        score = power * 64
        if type_id in self['types']:
            score = score * 3 // 2
        for opposing_type in dict.fromkeys(opponent['types']):
            score = score * TYPE_ROWS[type_id][opposing_type] // 2
        an, ad = _stages(self['stages'][1 if physical else 4])
        dn, dd = _stages(opponent['stages'][2 if physical else 5])
        scores[slot] = score * an * dd // (ad * dn)
    return scores


def pressure_slot(self: dict, opponent: dict, mask: int) -> int | None:
    scores = pressure_scores(self, opponent, mask)
    return min(scores, key=lambda slot: (-scores[slot], slot)) if scores else None


def guard_turn(turn: int, opponent: dict, mask: int) -> bool:
    return turn % 2 == 0 and any(move == 182 and opponent['pp'][slot] and mask & 1 << slot
                                for slot, move in enumerate(opponent['moves']))


def opponent_slot(snapshot: dict) -> int | None:
    if snapshot['status'] != 1 or snapshot['knowledge_policy_id'] != 3:
        raise ValueError('training_policy_unavailable')
    player, opponent = snapshot['battlers']
    mask = snapshot['opponent_legal_mask']
    if guard_turn(snapshot['turn'], opponent, mask):
        return opponent['moves'].index(182)
    if accuracy_setup_useful(player):
        for slot, move in enumerate(opponent['moves']):
            if move == 189 and mask & 1 << slot:
                return slot
    result = pressure_slot(opponent, player, mask)
    if result is not None:
        return result
    return next((slot for slot in range(4) if mask & 1 << slot), None)


def coach_slot(snapshot: dict) -> int | None:
    if snapshot['status'] != 1 or snapshot['knowledge_policy_id'] != 3:
        raise ValueError('training_policy_unavailable')
    self, opponent = snapshot['battlers']
    guard = guard_turn(snapshot['turn'], opponent, snapshot['opponent_legal_mask'])
    wanted = 106 if guard and self['stages'][2] < 12 else 182 if not guard and not self['last_resulting_was_protect'] else 0
    for slot, move in enumerate(self['moves']):
        if move == wanted and snapshot['legal_mask'] & 1 << slot:
            return slot
    return pressure_slot(self, opponent, snapshot['legal_mask'])


def forecast_availability(snapshot: dict) -> dict:
    return {'available': False, 'reason': 'No admitted v3 engine corpus or multi-turn Protect model.',
            'horizon_turns': None, 'policy_uses_forecast': False}
