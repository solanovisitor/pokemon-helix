"""Later project offers grounded in committed public Jev evidence.

This chooses among already admitted methods. It never forecasts a move, reruns
Jev, invents an assay result, or turns battle performance into a player trait.
"""
from dataclasses import dataclass

from game_agents.jev_gameplay import ReplayEvent
from game_agents.quest_program import canonical,digest
from game_agents.trainer_context import TrainerGameContext


@dataclass(frozen=True)
class ReplayOfferEvidence:
    event_sha256: str
    event_id: str
    battle_id: str
    observed_result: str
    current_hp_care: bool | None
    current_pp_care: bool | None
    current_companion_ready: bool | None

    @property
    def outcome_fact(self):
        # A faint in a retained turn is not a claim about an entire battle,
        # a new experiment, or the current restored party's condition.
        return "jev."+self.observed_result


def replay_offer_evidence(context):
    context=TrainerGameContext.model_validate(context)
    if context.jev is None or context.location is None or context.location.mode!="field":return None
    public=context.jev.public()
    if public["state_availability"]=="ready" or not public["committed_replay"]:return None
    # Do not reach back past a newer incomplete/nonterminal turn to reuse an
    # old terminal result. The adapter already checks build, order and commit.
    event=ReplayEvent.model_validate_json(canonical(public["committed_replay"][-1]))
    if event.observed_result=="neither":return None
    selected=next((p for p in context.party or () if p.individual_id==context.selected_companion.individual_id),None)
    hp=pp=ready=None
    if selected is not None and context.selected_companion.location=="party":
        hp=selected.hp<selected.max_hp
        pp=any(m.move_id and m.pp<m.max_pp for m in selected.moves)
        ready=bool(selected.hp>0 and not selected.status and not selected.is_egg and not selected.bad_egg
                   and any(m.move_id and m.pp>0 for m in selected.moves))
    return ReplayOfferEvidence(digest(event.model_dump(mode="json")),event.event_id,event.battle_id,
        event.observed_result,hp,pp,ready)


def ground_replay_offers(context, offers, *, explicit_preference=False):
    """Return a subset, evidence and a policy name; never synthesize actions.

    Explicit player controls dominate this default recommendation. An observed
    self-faint can lead to currently feasible care, or eligible fixed practice
    when the present companion is ready. An opponent-faint favors other useful
    methods when available. No stronger opponent or new exercise is invented.
    """
    evidence=replay_offer_evidence(context)
    offers=tuple(offers)
    if evidence is None or explicit_preference:return offers,evidence,"unchanged"
    def actions(offer):return {n.capability for n in offer[1].nodes if n.op=="action"}
    if evidence.observed_result in {"self_faints","both_faint"}:
        care=tuple(o for o in offers if (evidence.current_hp_care and 7 in actions(o)
                                      or evidence.current_pp_care and 8 in actions(o)))
        if care:return care,evidence,"current_care_after_faint"
        practice=tuple(o for o in offers if 9 in actions(o))
        if evidence.current_companion_ready and practice:
            # A replay lesson must not make another battle the only way to get
            # a project. Keep one already feasible noncombat alternative.
            alternative=next((o for o in offers if 9 not in actions(o)),None)
            selected=practice[:1]+(() if alternative is None else (alternative,))
            return selected,evidence,"practice_after_faint"
    elif evidence.observed_result=="opponent_faints":
        alternatives=tuple(o for o in offers if 9 not in actions(o))
        if alternatives:return alternatives,evidence,"other_method_after_opponent_faint"
    return offers,evidence,"unchanged"


def excluded_replay_actions(original, selected):
    """The same recipe restriction reaches live producer admission, not text only."""
    def actions(offers):return {(n.capability,n.arguments) for _,p in offers for n in p.nodes if n.op=="action"}
    return tuple(sorted(actions(original)-actions(selected)))
