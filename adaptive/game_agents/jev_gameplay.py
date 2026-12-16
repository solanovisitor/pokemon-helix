"""Versioned, bounded Jev gameplay candidates; these functions grant no effects.

Every action is an advisory ID. Native legality, save receipts and revalidation
remain with its caller. Synthetic host evidence never becomes native admission.
"""
from __future__ import annotations

from hashlib import sha256
from itertools import combinations
import json
from typing import Annotated, Literal, TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, model_validator

from game_agents.public_lore import validate_public_value
from genetics.breeding import BreedingStore
from genetics.expression import ExpressionProfile
from genetics.lab_simulation import indicator_signal, MODEL as INDICATOR_MODEL
from genetics.models import MODEL_VERSION as INHERITANCE_MODEL

if TYPE_CHECKING:
    from companion.decisions import Candidate

POLICY = "helix-jev-gameplay-v1"
EXPERIMENT_MODEL = "helix-controlled-indicator-evidence-v1"
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
IndividualId = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]
Score = Annotated[int, Field(ge=0, le=100)]
Count = Annotated[int, Field(ge=0, le=65535)]
Habit = Literal["observe_water", "approach_signal", "stay_close", "wait"]
Style = Literal["cautious", "aggressive", "tactical", "instructional"]


class GameplayError(ValueError):
    """Only fixed safe diagnostics; never reflect rejected model/context text."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True,
                              hide_input_in_errors=True, revalidate_instances="always")


def _digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def _candidate(identifier: str, facts: dict, en: str, pt: str) -> Candidate:
    from companion.decisions import Candidate
    validate_public_value({"id": identifier, "facts": facts, "en": en, "pt": pt})
    return Candidate(id=identifier, facts={"policy_id": POLICY, **facts},
                     explanation_en=en, explanation_pt=pt)


class CompanionField(Strict):
    """One native snapshot. Legal interactions already exclude blocked tiles.

    The caller resolves the actual object/tile and revalidates it at execution.
    These actions never pathfind, move the player, award XP or complete clues.
    """
    individual_id: IndividualId
    accepted_profile_id: Hash
    accepted_genome_sha256: Hash
    place: Literal["village_water", "trail_beacon"]
    present_in_party: bool
    fainted: bool
    cancelled: bool
    cooldown_remaining: Count
    legal_interactions: tuple[Habit, ...] = Field(max_length=4)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.legal_interactions)) != len(self.legal_interactions):
            raise GameplayError("duplicate_interaction")
        return self


def companion_candidates(profile: ExpressionProfile, field: CompanionField) -> list[Candidate]:
    """Derive habits from *accepted expression*, never alleles or species lore."""
    profile = ExpressionProfile.model_validate(profile.model_dump(mode="json"))
    field = CompanionField.model_validate(field)
    if (profile.individual_id != field.individual_id
            or profile.profile_id != field.accepted_profile_id
            or profile.provenance.genome_sha256 != field.accepted_genome_sha256):
        raise GameplayError("accepted_expression_mismatch")
    if not field.present_in_party or field.fainted or field.cancelled or field.cooldown_remaining:
        return []
    scores = profile.expression.scores
    habits = {
        "observe_water": (scores.aquatic_affinity, "aquatic_affinity",
            "Your companion's accepted habits favour watching water.",
            "Os hábitos do companheiro favorecem observar a água."),
        "approach_signal": (scores.aurora_sensitivity, "aurora_sensitivity",
            "Your companion's accepted habits favour approaching signals.",
            "Os hábitos do companheiro favorecem aproximar-se de sinais."),
        "stay_close": (scores.sociability, "sociability",
            "Your companion's accepted habits favour staying close.",
            "Os hábitos do companheiro favorecem ficar por perto."),
        "wait": (100 - scores.curiosity, "curiosity",
            "Your companion can wait while you decide.",
            "O companheiro pode aguardar enquanto você decide."),
    }
    allowed = {"stay_close", "wait", "observe_water" if field.place == "village_water" else "approach_signal"}
    return [_candidate(action, {"individual_id": profile.individual_id,
                 "profile_id": profile.profile_id, "place": field.place,
                 "trait": habits[action][1], "preference": habits[action][0],
                 "effect": "visual_interaction_only"}, habits[action][2], habits[action][3])
            for action in sorted(set(field.legal_interactions) & allowed)]


def local_preference(candidates: list[Candidate]) -> str | None:
    """Stable tie break; preference is a authored ranking, never a probability."""
    if len(candidates) > 32 or len({c.id for c in candidates}) != len(candidates):
        raise GameplayError("candidate_bound")
    for candidate in candidates:
        preference = candidate.facts.get("preference", 0)
        if type(preference) is not int or not -10000 <= preference <= 10000:
            raise GameplayError("invalid_preference")
    return min(candidates, key=lambda c: (-c.facts.get("preference", 0), c.id)).id if candidates else None


class ExperimentReading(Strict):
    """New evidence protocol over the unchanged integer indicator model.

    A single equilibrium reading does not measure response span. The controlled
    protocol actually takes the zero reference and both perturbations; this is
    the finite resolution of an inconclusive result, not renamed old feedback.
    """
    condition: Literal["sheltered", "exposed"]
    protocol: Literal["single_reading", "controlled_comparison"]
    model: Literal["helix-controlled-indicator-evidence-v1"] = EXPERIMENT_MODEL
    indicator_model: Literal["helix-indicator-hill-v1"] = INDICATOR_MODEL
    stimuli: tuple[int, ...]
    values: tuple[int, ...]
    control: int | None
    span: int | None
    result: Literal["inconclusive", "stable", "sensitive"]
    useful_application: Literal["none", "stable_marker", "change_sensor"]

    @model_validator(mode="after")
    def recompute(self):
        if self.model_dump() != _experiment_values(self.condition, self.protocol):
            raise GameplayError("altered_experiment_result")
        return self


def _experiment_values(condition: str, protocol: str) -> dict:
    if condition not in {"sheltered", "exposed"} or protocol not in {"single_reading", "controlled_comparison"}:
        raise GameplayError("unsupported_experiment")
    baseline = 50 if condition == "sheltered" else 500
    controlled = protocol == "controlled_comparison"
    stimuli = (baseline - 50, baseline, baseline + 50) if controlled else (baseline,)
    values = tuple(indicator_signal(s) for s in stimuli)
    span = values[-1] - values[0] if controlled else None
    result = "inconclusive" if span is None else "stable" if span <= 3 else "sensitive" if span >= 8 else "inconclusive"
    return {"condition": condition, "protocol": protocol, "model": EXPERIMENT_MODEL,
            "indicator_model": INDICATOR_MODEL, "stimuli": stimuli, "values": values,
            "control": indicator_signal(0) if controlled else None, "span": span, "result": result,
            "useful_application": {"inconclusive": "none", "stable": "stable_marker", "sensitive": "change_sensor"}[result]}


def experiment_reading(condition: str, protocol: str) -> ExperimentReading:
    return ExperimentReading(**_experiment_values(condition, protocol))


def mira_candidates(reading: ExperimentReading, *, available_actions: tuple[str, ...]) -> list[Candidate]:
    reading = ExperimentReading.model_validate(reading)
    allowed = {"controlled_sheltered", "controlled_exposed", "install_stable_marker", "install_change_sensor"}
    if (not isinstance(available_actions, tuple) or len(available_actions) > 4
            or len(set(available_actions)) != len(available_actions) or set(available_actions) - allowed):
        raise GameplayError("unsupported_experiment_action")
    result = []
    if reading.result == "inconclusive":
        for condition in ("sheltered", "exposed"):
            action = "controlled_" + condition
            if action in available_actions:
                result.append(_candidate(action, {"reading_result": "inconclusive",
                    "evidence_model": EXPERIMENT_MODEL, "condition": condition,
                    "missing_evidence": "zero_reference_and_perturbation_span", "medium_cost": 1,
                    "preference": 100 if condition == reading.condition else 50},
                    "One reading cannot show a response. Keep the reference and compare three conditions.",
                    "Uma leitura não mostra a resposta. Mantenha a referência e compare três condições."))
    else:
        action = "install_" + reading.useful_application
        if action in available_actions:
            stable = reading.result == "stable"
            result.append(_candidate(action, {"evidence_model": EXPERIMENT_MODEL,
                "reading_result": reading.result, "span": reading.span, "control": reading.control,
                "application": reading.useful_application, "preference": 100},
                "The small response span supports a stable trail marker." if stable else "The larger response span supports a change sensor.",
                "A pequena variação sustenta um marcador estável na trilha." if stable else "A maior variação sustenta um sensor de mudança."))
    return result


class StyleFeatures(Strict):
    """Computed/observed public features; none is a victory probability."""
    action_id: ID
    pressure: Score
    safety: Score
    disruption: Score
    teaching: Score
    evidence_sha256: Hash


_STYLE_WEIGHTS = {
    "cautious": (1, 5, 1, 0), "aggressive": (5, 1, 0, 0),
    "tactical": (1, 2, 5, 0), "instructional": (1, 1, 0, 5),
}


def style_preference(legal_candidates: list[Candidate], features: tuple[StyleFeatures, ...], style: Style) -> str | None:
    """Apply style to alternatives from the engine; no extra information or RNG."""
    if style not in _STYLE_WEIGHTS:
        raise GameplayError("unsupported_style")
    if len(legal_candidates) > 32 or len(features) != len(legal_candidates):
        raise GameplayError("style_coverage_mismatch")
    checked = [StyleFeatures.model_validate(feature) for feature in features]
    if len({f.action_id for f in checked}) != len(checked) or {f.action_id for f in checked} != {c.id for c in legal_candidates}:
        raise GameplayError("style_coverage_mismatch")
    weights = _STYLE_WEIGHTS[style]
    score = {f.action_id: sum(w * v for w, v in zip(weights, (f.pressure, f.safety, f.disruption, f.teaching))) for f in checked}
    return min(score, key=lambda action: (-score[action], action)) if score else None


def breeding_candidates(store: BreedingStore, parent_ids: tuple[str, ...], *,
                        goal: Literal["night_exploration", "cooperation"]) -> list[Candidate]:
    """Read admitted parents using the exact unedited BreedingStore gate.

    Same frozen species config, distinct individuals, retained bound expression
    and artwork are required. No enqueue/breed/random call occurs. Edited parent
    revisions and native founder cross-species recipes are outside this slice.
    """
    if (goal not in {"night_exploration", "cooperation"} or not isinstance(parent_ids, tuple)
            or len(parent_ids) > 8 or len(set(parent_ids)) != len(parent_ids)):
        raise GameplayError("unsupported_breeding_input")
    for individual_id in parent_ids:
        if not isinstance(individual_id, str) or len(individual_id) != 24 or any(c not in "0123456789abcdef" for c in individual_id):
            raise GameplayError("unsupported_breeding_input")
    with store._transaction() as db:
        parents = {individual_id: store._load(db, individual_id, ready=True) for individual_id in sorted(parent_ids)}
    candidates = []
    for first_id, second_id in combinations(parents, 2):
        first, second = parents[first_id], parents[second_id]
        if first["context"]["species"] != second["context"]["species"]:
            continue
        profiles = [first["profile"], second["profile"]]
        trait = "nocturnality" if goal == "night_exploration" else "sociability"
        tradeoff = "sociability" if goal == "night_exploration" else "nocturnality"
        values = [getattr(p.expression.scores, trait) for p in profiles]
        candidates.append(_candidate("pair:" + _digest([first_id, second_id])[:24], {
            "parent_ids": [first_id, second_id], "profile_ids": [p.profile_id for p in profiles],
            "model": INHERITANCE_MODEL, "goal": goal, "parent_trait": trait,
            "parent_values": values, "tradeoff_trait": tradeoff,
            "tradeoff_parent_values": [getattr(p.expression.scores, tradeoff) for p in profiles],
            "preference": min(values), "child_phenotype": "unknown", "effect": "save_plan_only",
            "birth_authorized": False},
            "Compare these parents' saved habits. Their child's habits remain unknown; this stores only a plan.",
            "Compare os hábitos registrados dos pais. Os do filhote são desconhecidos; isto guarda só um plano."))
    return candidates

PublicFact = Literal["night_plan_started", "water_observed", "signal_observed", "control_missing", "stable_assay", "sensitive_assay"]
_NPC_FACTS = {
    "ivo": frozenset({"night_plan_started", "water_observed", "signal_observed"}),
    "mira": frozenset({"water_observed", "signal_observed", "control_missing", "stable_assay", "sensitive_assay"}),
    "ada": frozenset({"water_observed", "stable_assay", "sensitive_assay"}),
}


class RegisteredOpportunity(Strict):
    """A reviewed manifest pin, not a draft that installs itself."""
    content_id: ID
    revision: Count
    content_sha256: Hash
    build_id: ID
    handler_id: ID
    npc_id: Literal["ivo", "mira", "ada"]
    title_en: str = Field(min_length=1, max_length=96)
    title_pt: str = Field(min_length=1, max_length=96)
    required_facts: tuple[PublicFact, ...] = Field(max_length=6)
    preference: Score

    @model_validator(mode="after")
    def public(self):
        validate_public_value(self.model_dump(mode="json"))
        if set(self.required_facts) - _NPC_FACTS[self.npc_id]:
            raise GameplayError("npc_knowledge_mismatch")
        return self


class OpportunityState(Strict):
    build_id: ID
    source: Literal["native_snapshot", "synthetic_fixture"]
    snapshot_sha256: Hash
    public_facts: tuple[PublicFact, ...] = Field(max_length=6)
    # Exact hashes and handler revisions are read from the running build's
    # pinned manifest. The function cannot authenticate arbitrary caller data.
    installed_pins: tuple[tuple[ID, Count, Hash, ID], ...] = Field(max_length=16)
    active_pins: tuple[tuple[ID, Count, Hash], ...] = Field(max_length=16)
    completed_ids: tuple[ID, ...] = Field(max_length=16)
    cooling_down_ids: tuple[ID, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def unique(self):
        for sequence in (self.installed_pins, self.active_pins):
            if len({pin[0] for pin in sequence}) != len(sequence):
                raise GameplayError("duplicate_content_pin")
        if set(pin[0] for pin in self.active_pins) & set(self.completed_ids):
            raise GameplayError("conflicting_content_state")
        return self


def regional_candidates(registry: tuple[RegisteredOpportunity, ...], state: OpportunityState,
                        *, npc_id: Literal["ivo", "mira", "ada"]) -> list[Candidate]:
    """Project only an NPC's known facts; keep every active definition unchanged."""
    state = OpportunityState.model_validate(state)
    if npc_id not in _NPC_FACTS or len(registry) > 16:
        raise GameplayError("unsupported_region_context")
    registry = tuple(RegisteredOpportunity.model_validate(item) for item in registry)
    if len({item.content_id for item in registry}) != len(registry):
        raise GameplayError("duplicate_content_definition")
    result = []
    public = sorted(set(state.public_facts) & _NPC_FACTS[npc_id])
    active = {pin[0]: pin for pin in state.active_pins}
    for entry in registry:
        pin = (entry.content_id, entry.revision, entry.content_sha256, entry.handler_id)
        if (entry.npc_id != npc_id or entry.build_id != state.build_id or pin not in state.installed_pins
                or entry.content_id in state.completed_ids or entry.content_id in state.cooling_down_ids
                or not set(entry.required_facts).issubset(public)):
            continue
        if entry.content_id in active and active[entry.content_id] != pin[:3]:
            continue
        result.append(_candidate(entry.content_id, {"npc_id": npc_id, "definition_revision": entry.revision,
            "definition_sha256": entry.content_sha256, "handler_id": entry.handler_id,
            "public_facts": public, "source": state.source,
            "offer": "resume" if entry.content_id in active else "accept_or_defer",
            "preference": entry.preference}, entry.title_en, entry.title_pt))
    return result


class ReplayEvent(Strict):
    """A retained observed decision, before/after hashes and legal actions."""
    event_id: ID
    battle_id: ID
    turn: Count
    build_sha256: Hash
    before_sha256: Hash
    after_sha256: Hash
    legal_action_ids: tuple[ID, ...] = Field(min_length=1, max_length=16)
    chosen_action_id: ID
    observed_result: Literal["opponent_faints", "self_faints", "both_faint", "neither"]

    @model_validator(mode="after")
    def legal(self):
        if self.chosen_action_id not in self.legal_action_ids or len(set(self.legal_action_ids)) != len(self.legal_action_ids):
            raise GameplayError("unverified_replay_action")
        return self


class ReplayComparison(Strict):
    """Engine-produced conditional utilities; no utility is inferred from RNG.

    The orchestrator must admit these only from its pinned engine evaluator.
    Synthetic fixtures retain their label and cannot pass a native-only filter.
    """
    event_sha256: Hash
    build_sha256: Hash
    before_sha256: Hash
    source: Literal["exact_engine", "synthetic_fixture"]
    engine_report_sha256: Hash
    alternative_id: ID
    assumed_opponent_action: ID
    chosen_utility: Annotated[int, Field(ge=-10000, le=10000)]
    alternative_utility: Annotated[int, Field(ge=-10000, le=10000)]
    exercise_id: ID
    method: Literal["exact_enumeration", "seeded_sampling"]
    sample_count: Annotated[int, Field(ge=1, le=1000000)]
    seed_set_sha256: Hash


def replay_candidates(events: tuple[ReplayEvent, ...], comparisons: tuple[ReplayComparison, ...], *,
                      committed_event_hashes: frozenset[str], admitted_engine_report_hashes: frozenset[str],
                      installed_exercises: frozenset[str], allow_synthetic: bool = False) -> list[Candidate]:
    """Select an actual event and installed practice, never authorize a reward.

    Hash sets are trust boundaries supplied by the verified replay/evaluator
    stores, not by Jev. A valid hash alone does not prove a battle occurred.
    """
    if len(events) > 32 or len(comparisons) > 32 or type(allow_synthetic) is not bool:
        raise GameplayError("replay_bound")
    events = tuple(ReplayEvent.model_validate(event) for event in events)
    comparisons = tuple(ReplayComparison.model_validate(comparison) for comparison in comparisons)
    if len({event.event_id for event in events}) != len(events):
        raise GameplayError("duplicate_replay_event")
    by_hash = {_digest(event.model_dump(mode="json")): event for event in events}
    result = []
    seen = set()
    for comparison in comparisons:
        event = by_hash.get(comparison.event_sha256)
        if (event is None or comparison.event_sha256 not in committed_event_hashes
                or comparison.engine_report_sha256 not in admitted_engine_report_hashes
                or comparison.exercise_id not in installed_exercises
                or comparison.source == "synthetic_fixture" and not allow_synthetic
                or comparison.build_sha256 != event.build_sha256
                or comparison.before_sha256 != event.before_sha256
                or comparison.alternative_id not in event.legal_action_ids
                or comparison.alternative_id == event.chosen_action_id
                or comparison.alternative_utility <= comparison.chosen_utility):
            continue
        candidate_id = "replay:" + _digest([event.event_id, comparison.alternative_id, comparison.exercise_id])[:24]
        if candidate_id in seen:
            raise GameplayError("duplicate_replay_comparison")
        seen.add(candidate_id)
        result.append(_candidate(candidate_id, {"event_id": event.event_id, "turn": event.turn,
            "chosen_action": event.chosen_action_id, "alternative": comparison.alternative_id,
            "assumed_opponent_action": comparison.assumed_opponent_action,
            "conditional_utility_gain": comparison.alternative_utility - comparison.chosen_utility,
            "preference": min(10000, comparison.alternative_utility - comparison.chosen_utility),
            "method": comparison.method, "sample_count": comparison.sample_count,
            "source": comparison.source, "exercise_id": comparison.exercise_id,
            "effect": "practice_access_only", "reward": "none"},
            "This legal alternative improves the computed objective under the stated opponent assumption. Try it in practice.",
            "Esta alternativa legal melhora o objetivo calculado sob a hipótese indicada. Experimente no treino."))
    return result
