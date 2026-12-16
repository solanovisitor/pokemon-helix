"""Evaluate complete turns replayed by the exact ROM in an isolated emulator.

This module never simulates damage, calls native helpers or controls an emulator.
It validates and aggregates an engine trace supplied by the owning harness. The
trace schema alone is not proof that its provenance claims are true; retain the
matching source state, ROM, ELF, input log, screenshots and harness report.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints, model_validator

Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")]
Nonnegative = Annotated[StrictInt, Field(ge=0)]
Outcome = Literal["opponent_faints", "self_faints", "both_faint", "neither"]
OUTCOMES: tuple[Outcome, ...] = ("opponent_faints", "self_faints", "both_faint", "neither")
UTILITY_POLICY = "helix-one-turn-hp-ko-v1"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class EngineBinding(Contract):
    rom_sha256: Digest
    elf_sha256: Digest
    source_sha256: Digest
    battle_config_sha256: Digest
    emulator_version: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    coverage_version: Literal["helix-noa-singles-v1", "helix-open-catalog-singles-v2"] = "helix-noa-singles-v1"


class TurnContext(Contract):
    session_id: Identifier
    save_branch_id: Identifier
    encounter_id: Identifier
    scenario_family_id: Identifier
    turn: Nonnegative
    snapshot_sha256: Digest
    public_state_sha256: Digest
    candidate_set_sha256: Digest
    knowledge_policy: Identifier
    legal_action_ids: Annotated[list[Identifier], Field(min_length=1, max_length=4)]

    @model_validator(mode="after")
    def unique_actions(self) -> TurnContext:
        if len(set(self.legal_action_ids)) != len(self.legal_action_ids):
            raise ValueError("Duplicate legal action")
        return self


class EngineSample(Contract):
    """One complete conditional replay, including residuals and KO interruption."""

    schema_version: Literal["helix-jev-engine-sample-v1"] = "helix-jev-engine-sample-v1"
    engine: EngineBinding
    context: TurnContext
    action_id: Identifier
    opponent_action_id: Identifier
    seed: Annotated[StrictInt, Field(ge=0, le=0xFFFFFFFF)]
    sampling: Literal["uniform-u32-seeds-v1"] = "uniform-u32-seeds-v1"
    isolation: Literal["separate-emulator-copy"] = "separate-emulator-copy"
    complete_turn: StrictBool
    # Hash the independent clone's transcript. Never hash a fabricated outcome.
    evidence_sha256: Digest
    self_hp_before: Annotated[StrictInt, Field(ge=1, le=65535)]
    self_hp_after: Annotated[StrictInt, Field(ge=0, le=65535)]
    self_max_hp: Annotated[StrictInt, Field(ge=1, le=65535)]
    opponent_hp_before: Annotated[StrictInt, Field(ge=1, le=65535)]
    opponent_hp_after: Annotated[StrictInt, Field(ge=0, le=65535)]
    opponent_max_hp: Annotated[StrictInt, Field(ge=1, le=65535)]

    @model_validator(mode="after")
    def consistent(self) -> EngineSample:
        if self.complete_turn is not True:
            raise ValueError("Incomplete turn")
        if self.action_id not in self.context.legal_action_ids:
            raise ValueError("Sample uses an illegal action")
        for side in ("self", "opponent"):
            maximum = getattr(self, f"{side}_max_hp")
            if any(getattr(self, f"{side}_hp_{moment}") > maximum for moment in ("before", "after")):
                raise ValueError("HP exceeds maximum")
        return self

    @property
    def outcome(self) -> Outcome:
        if self.self_hp_after == self.opponent_hp_after == 0:
            return "both_faint"
        if self.opponent_hp_after == 0:
            return "opponent_faints"
        if self.self_hp_after == 0:
            return "self_faints"
        return "neither"

    @property
    def utility(self) -> float:
        """Declared one-turn combat objective; not battle win probability."""
        dealt = (self.opponent_hp_before - self.opponent_hp_after) / self.opponent_max_hp
        taken = (self.self_hp_before - self.self_hp_after) / self.self_max_hp
        return dealt - taken + float(self.opponent_hp_after == 0) - float(self.self_hp_after == 0)


def _canonical(value: BaseModel) -> str:
    return value.model_dump_json()


def _wilson(successes: int, total: int) -> list[float]:
    """Marginal 95% Wilson interval; not simultaneous or an exact bound."""
    z = 1.959963984540054
    proportion = successes / total
    denominator = 1 + z * z / total
    center = (proportion + z * z / (2 * total)) / denominator
    radius = z * math.sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - radius), min(1.0, center + radius)]


def conditional_forecast(samples: list[EngineSample]) -> dict:
    """Aggregate one action pair/state only. No hidden opponent-choice weighting."""
    if not samples:
        raise ValueError("No complete engine samples; forecast unavailable")
    if len(samples) > 4096:
        raise ValueError("Per-condition sample limit exceeded")
    first = samples[0]
    key = (_canonical(first.engine), _canonical(first.context), first.action_id, first.opponent_action_id)
    seen = set()
    for sample in samples:
        if (_canonical(sample.engine), _canonical(sample.context), sample.action_id, sample.opponent_action_id) != key:
            raise ValueError("Cannot combine different engines, states or conditional actions")
        if sample.seed in seen:
            raise ValueError("Duplicate seed would inflate the sample size")
        seen.add(sample.seed)
        if (sample.self_hp_before, sample.opponent_hp_before, sample.self_max_hp, sample.opponent_max_hp) != (
            first.self_hp_before, first.opponent_hp_before, first.self_max_hp, first.opponent_max_hp
        ):
            raise ValueError("Before-state differs despite identical snapshot hash")
    counts = Counter(sample.outcome for sample in samples)
    return {
        "schema_version": "helix-jev-conditional-forecast-v1",
        "method": "sampled_exact_engine",
        "probability_status": "estimated_conditional_frequency",
        "sampling": first.sampling,
        "sample_size": len(samples),
        "seeds": sorted(seen),
        "engine": first.engine.model_dump(),
        "context": first.context.model_dump(),
        "action_id": first.action_id,
        "opponent_action_assumption": first.opponent_action_id,
        "outcomes": {
            outcome: {"count": counts[outcome], "frequency": counts[outcome] / len(samples),
                      "marginal_wilson_95": _wilson(counts[outcome], len(samples))}
            for outcome in OUTCOMES
        },
        "hp_after_observed_range": {
            "self": [min(s.self_hp_after for s in samples), max(s.self_hp_after for s in samples)],
            "opponent": [min(s.opponent_hp_after for s in samples), max(s.opponent_hp_after for s in samples)],
        },
        "utility_policy": UTILITY_POLICY,
        "mean_utility": sum(s.utility for s in samples) / len(samples),
        "evidence_sha256": [s.evidence_sha256 for s in sorted(samples, key=lambda s: s.seed)],
        "limitation": "Conditional one-turn samples; no exact enumeration, opponent policy or battle win probability.",
    }


class PolicyDecision(Contract):
    """Evaluation log, including rejected proposals separately from acceptance."""

    policy_id: Identifier
    context: TurnContext
    proposed_action_id: Identifier | None
    accepted_action_id: Identifier
    source: Literal["fixture", "jev-live", "native", "local-fallback"]
    # A native policy with different knowledge must be explicitly disclosed.
    policy_knowledge_sha256: Digest
    explanation_fact_ids: Annotated[list[Identifier], Field(max_length=16)] = Field(default_factory=list)
    supported_fact_ids: Annotated[list[Identifier], Field(max_length=32)] = Field(default_factory=list)
    style_expected_action_ids: Annotated[list[Identifier], Field(max_length=4)] = Field(default_factory=list)
    elapsed_ms: Annotated[float, Field(ge=0, le=60000, allow_inf_nan=False)]
    timed_out: StrictBool
    fallback: StrictBool
    estimated_cost_usd: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    billed_cost_usd: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None


class EvaluationCorpus(Contract):
    schema_version: Literal["helix-jev-corpus-v1"] = "helix-jev-corpus-v1"
    split: Literal["development", "evaluation"]
    samples: Annotated[list[EngineSample], Field(min_length=1, max_length=65536)]
    decisions: Annotated[list[PolicyDecision], Field(min_length=1, max_length=4096)]


def assert_disjoint_corpora(development: EvaluationCorpus, evaluation: EvaluationCorpus) -> None:
    """Encounter and family grouping prevents near-turn train/test leakage."""
    if development.split != "development" or evaluation.split != "evaluation":
        raise ValueError("Expected development and evaluation splits")
    for field in ("encounter_id", "scenario_family_id", "snapshot_sha256"):
        left = {getattr(s.context, field) for s in development.samples}
        right = {getattr(s.context, field) for s in evaluation.samples}
        if left & right:
            raise ValueError(f"Corpus leakage via {field}")


def _quantile(values: list[float], percentile: float) -> float:
    """Nearest-rank quantile, appropriate for a small explicitly reported sample."""
    return sorted(values)[max(0, math.ceil(percentile * len(values)) - 1)]


def evaluate(corpus: EvaluationCorpus) -> dict:
    groups = defaultdict(list)
    contexts: dict[str, str] = {}
    for sample in corpus.samples:
        context_key = sample.context.snapshot_sha256
        canonical = _canonical(sample.context)
        if context_key in contexts and contexts[context_key] != canonical:
            raise ValueError("Same state hash used for different context")
        contexts[context_key] = canonical
        groups[(context_key, sample.opponent_action_id, sample.action_id)].append(sample)
    forecasts = {key: conditional_forecast(samples) for key, samples in groups.items()}
    scenarios = defaultdict(dict)
    for (state, assumed, action), report in forecasts.items():
        scenarios[(state, assumed)][action] = report
    for reports in scenarios.values():
        first = next(iter(reports.values()))
        expected = set(first["context"]["legal_action_ids"])
        if set(reports) != expected:
            raise ValueError("Missing legal-action engine coverage; regret unavailable")
        expected_seeds = first["seeds"]
        expected_engine = first["engine"]
        before = groups[(first["context"]["snapshot_sha256"], first["opponent_action_assumption"], first["action_id"])][0]
        for report in reports.values():
            if report["seeds"] != expected_seeds or report["engine"] != expected_engine:
                raise ValueError("Action comparison needs same engine and paired seeds")
            sample = groups[(report["context"]["snapshot_sha256"], report["opponent_action_assumption"], report["action_id"])][0]
            if (sample.self_hp_before, sample.self_max_hp, sample.opponent_hp_before, sample.opponent_max_hp) != (
                before.self_hp_before, before.self_max_hp, before.opponent_hp_before, before.opponent_max_hp
            ):
                raise ValueError("Action comparison before-state differs")
    policies = defaultdict(list)
    seen_decisions = set()
    for decision in corpus.decisions:
        decision_key = (decision.policy_id, decision.context.snapshot_sha256)
        if decision_key in seen_decisions:
            raise ValueError("Duplicate policy decision for a state")
        seen_decisions.add(decision_key)
        if contexts.get(decision.context.snapshot_sha256) != _canonical(decision.context):
            raise ValueError("Policy decision does not match engine context")
        policies[decision.policy_id].append(decision)
    reports = {}
    for name, decisions in policies.items():
        regrets = []
        for decision in decisions:
            if decision.accepted_action_id in decision.context.legal_action_ids:
                for (state, opponent), alternatives in scenarios.items():
                    if state != decision.context.snapshot_sha256:
                        continue
                    chosen = alternatives[decision.accepted_action_id]["mean_utility"]
                    best = max(a["mean_utility"] for a in alternatives.values())
                    regrets.append({"snapshot_sha256": state, "opponent_action_assumption": opponent,
                                    "chosen_action_id": decision.accepted_action_id,
                                    "regret": max(0.0, best - chosen)})
        latency = [d.elapsed_ms for d in decisions]
        illegal = sum(d.accepted_action_id not in d.context.legal_action_ids for d in decisions)
        contradictions = sum(not set(d.explanation_fact_ids) <= set(d.supported_fact_ids) for d in decisions)
        different_knowledge = sum(d.policy_knowledge_sha256 != d.context.public_state_sha256 for d in decisions)
        reports[name] = {
            "decisions": len(decisions),
            "sources": dict(Counter(d.source for d in decisions)),
            "illegal_accepted": illegal,
            "illegal_proposed": sum(d.proposed_action_id is not None and d.proposed_action_id not in d.context.legal_action_ids for d in decisions),
            "unsupported_explanation": contradictions,
            "different_knowledge": different_knowledge,
            "same_information_comparison": different_knowledge == 0,
            "style_scored": sum(bool(d.style_expected_action_ids) for d in decisions),
            "style_matches": sum(bool(d.style_expected_action_ids) and d.accepted_action_id in d.style_expected_action_ids for d in decisions),
            "latency_ms": {"p50": _quantile(latency, .50), "p95": _quantile(latency, .95)},
            "timeouts": sum(d.timed_out for d in decisions),
            "fallbacks": sum(d.fallback for d in decisions),
            "estimated_cost_usd": sum(d.estimated_cost_usd for d in decisions) if all(d.estimated_cost_usd is not None for d in decisions) else None,
            "billed_cost_usd": sum(d.billed_cost_usd for d in decisions) if all(d.billed_cost_usd is not None for d in decisions) else None,
            "conditional_regret": regrets,
            "safety_gate": illegal == 0 and contradictions == 0,
        }
    return {
        "schema_version": "helix-jev-evaluation-v1", "split": corpus.split,
        "utility_policy": UTILITY_POLICY,
        "encounters": len({s.context.encounter_id for s in corpus.samples}),
        "scenario_families": len({s.context.scenario_family_id for s in corpus.samples}),
        "states": len(contexts), "complete_turn_samples": len(corpus.samples),
        "forecasts": list(forecasts.values()), "policies": reports,
        "limits": "Conditional one-turn regret only. No averaging over an unvalidated opponent model. Fixture sources do not measure Jev live. Fact-ID containment requires separately validated native facts.",
    }


def verify_engine_files(engine: EngineBinding, rom: Path, elf: Path) -> None:
    for path, digest in ((rom, engine.rom_sha256), (elf, engine.elf_sha256)):
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Engine artifact does not match trace: {path.name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--development", type=Path)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.corpus.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Corpus exceeds 32 MiB bound")
    corpus = EvaluationCorpus.model_validate_json(args.corpus.read_bytes())
    if args.development:
        if args.development.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Development corpus exceeds 32 MiB bound")
        development = EvaluationCorpus.model_validate_json(args.development.read_bytes())
        assert_disjoint_corpora(development, corpus)
    for engine in {_canonical(s.engine): s.engine for s in corpus.samples}.values():
        verify_engine_files(engine, args.rom, args.elf)
    report = evaluate(corpus)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
