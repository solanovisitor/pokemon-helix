"""Versioned read-only training coach request adapter; fixture is the default."""
from .decisions import Candidate, DecisionContext, DecisionRequest
from .jev_coach import make_request as original_request
from .jev_r5_snapshot import decode_snapshot, public_projection, legal_candidates
from .jev_r5_policy import coach_slot, forecast_availability

POLICY = 'helix-protect-training-tutor-v3'


def make_request(raw: bytes, *, build: str, branch: str, session: str, adapter_epoch: int):
    state = decode_snapshot(raw)
    if state['knowledge_policy_id'] != 3:
        return original_request(raw, build=build, branch=branch, session=session, adapter_epoch=adapter_epoch)
    candidates = []
    for move in legal_candidates(state):
        facts = dict(move, forecast_used_by_policy=False)
        if move['move_id'] == 182:
            en = 'Protect has priority +4 and covers this turn. Consecutive uses may fail; the engine decides success.'
            pt = 'Proteger tem prioridade +4 e cobre este turno. Usos seguidos podem falhar; o motor decide o sucesso.'
        elif move['move_id'] == 106:
            en = 'Harden prepares Defense while BRISA guards; its effect persists until battle ends or the engine removes it.'
            pt = 'Endurecer prepara a Defesa enquanto BRISA se protege; o efeito continua até o fim da batalha ou o motor removê-lo.'
        else:
            en = 'Attacking spends PP and can pressure BRISA when it does not protect. Damage remains an engine decision.'
            pt = 'Atacar gasta PP e pode pressionar BRISA quando ela não se protege. O motor determina o dano.'
        candidates.append(Candidate(move['id'], facts, en, pt))
    selected = coach_slot(state) if state['status'] == 1 else None
    public = public_projection(state) if state['status'] == 1 else {'available': False}
    public['policy'] = POLICY
    public['forecast'] = forecast_availability(state)
    public['choice_authority'] = 'Player chooses; advice does not execute a move.'
    context = DecisionContext(build_id=build, abi=1, policy_id=POLICY,
        player_id='tutorial-' + str(state['founder']), save_branch=branch, session=session,
        epoch=adapter_epoch, request_id=state['revision'], scope='battle',
        scope_id=str(state['battle_epoch']), revision=state['revision'])
    return state, DecisionRequest.create(context, public, candidates, None if selected is None else f'move:{selected}')
