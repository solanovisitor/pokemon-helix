"""Observed native affordances for an agent to compose, never quest templates.

The catalog describes only released handlers and their real preconditions. A
preparation can make an installation feasible later in the same graph; unrelated
actions remain choices for the planner rather than an adapter-selected route.
Native guards still decide each effect after controller confirmation.
"""
from dataclasses import replace

from companion.field_research import COLLECT_FLAGS, PROCESS_FLAGS
from companion.quest_program_service import Eligibility, NativeSnapshot
from game_agents.quest_program import (
    CAPABILITIES, CapabilityDefinition, CapabilityRegistry, CapabilityVariant, require,
)
from game_agents.quest_program_producer import ProjectionRules
from game_agents.trainer_context import TrainerGameContext


RULES = ProjectionRules(
    sample_resources={"prepared_sample": "expedition.prepared_sample", "field_culture": "field_research.culture"},
    companion_pp_resources={"founder_first_move_pp": 0},
    map_facts={"at_lab": (2, 5), "at_care_station": (75, 2)},
)


def _variant(*, argument=0, requires=(), provides=(), costs=None, outcome="none"):
    return CapabilityVariant(arguments=(argument,), requires=requires, provides=provides,
                             costs=costs or {}, outcome=outcome)


def available_capabilities(snapshot, trainer_context, *, build_sha256, capability_mask):
    """Return registry, projection rules and baseline offer eligibility.

    Call ``eligibility_for_program`` on the selected result before publication:
    its conditions concern the chosen actions, never an unchosen alternative.
    Proof remains provisional until the release's exact-ROM qualification; this
    function does not promote a capability to ``native_verified``.
    """
    require(type(capability_mask) is int and capability_mask in (510, 1022, 7166), "candidate_capability_mask")
    require(isinstance(snapshot, NativeSnapshot) and snapshot.build_sha256 == build_sha256
            and snapshot.founder_status == 1, "no_feasible_candidate")
    context = TrainerGameContext.model_validate(trainer_context)
    require(context.provenance.build_sha256 == build_sha256
            and context.provenance.revision == snapshot.sequence, "sdk_snapshot_context_mismatch")
    founder = next((p for p in snapshot.party if p.slot == snapshot.founder_slot), None)
    require(founder is not None and founder.hp > 0 and not founder.is_egg and not founder.bad_egg,
            "companion_unavailable")
    place = snapshot.map_group, snapshot.map_number
    flags = snapshot.expedition_flags
    definitions = []

    def add(code, op, kind, *variants):
        if capability_mask & (1 << code):
            definitions.append(CapabilityDefinition(id=code, name=CAPABILITIES[code], op=op, kind=kind,
                proof="synthetic_fixture", variants=variants))

    if flags is not None:
        for code, flag, fact in ((1, 2, "field.water_observed"), (2, 4, "field.signal_observed")):
            if flags & flag:
                add(code, "observe", "field", _variant(requires=(fact,)))
        if flags & 64:
            add(3, "observe", "comparison", _variant(requires=("inconclusive",)))
        if flags & 8 and snapshot.condition in (1, 2):
            fact = "controlled_stable" if snapshot.condition == 1 else "controlled_sensitive"
            add(4, "observe", "preparation", _variant(argument=snapshot.condition, requires=(fact,)))
            if flags & 16:
                add(snapshot.condition + 4, "observe", "installation",
                    _variant(requires=("device.installed", fact)))

        if place == (2, 5) and flags & 7 == 7 and not flags & 16:
            ready = ("at_lab", "companion_ready")
            if not flags & 8 and snapshot.sample_available == 1:
                if not flags & 64:
                    add(3, "action", "comparison", _variant(requires=ready + ("field_observations",),
                        provides=("inconclusive",)))
                add(4, "action", "preparation", *(_variant(argument=method,
                    requires=ready + ("inconclusive",), provides=(fact,), costs={"prepared_sample": 1})
                    for method, fact in ((1, "controlled_stable"), (2, "controlled_sensitive"))))
                methods = (1, 2)
            else:
                methods = (snapshot.condition,) if flags & 8 and snapshot.sample_available == 0 else ()
            for method in methods:
                if method in (1, 2):
                    add(method + 4, "action", "installation", _variant(
                        requires=ready + ("controlled_stable" if method == 1 else "controlled_sensitive",),
                        provides=("device.installed",), outcome="installation"))

    if place == (75, 2) and flags is not None and snapshot.expansion_state in (0, 0xA1, 0xA3, 0xA5, 0xA7):
        if snapshot.station_state in (0xB3, 0xB5) and founder.hp < founder.max_hp:
            add(7, "action", "care", _variant(requires=("companion_ready", "at_care_station", "hp_station_needed"),
                outcome="care"))
        if snapshot.station_state in (0xB4, 0xB6) and any(pp < maximum for move, pp, maximum in founder.moves if move):
            add(8, "action", "care", _variant(requires=("companion_ready", "at_care_station", "pp_station_needed"),
                outcome="care"))

    if (place == (2, 5) and len(snapshot.party) == 1 and snapshot.founder_slot == 0
            and context.progress is not None and "training_available" in context.progress.equipment):
        add(9, "action", "training", _variant(requires=("companion_ready", "at_lab", "training_available"),
            outcome="training"))

    research = snapshot.field_research_flags
    if capability_mask == 7166 and research is not None and not research & 128:
        if snapshot.field_culture == 0 and research & COLLECT_FLAGS == COLLECT_FLAGS and snapshot.field_collections < 65535:
            add(11, "action", "resource", _variant(
                requires=("companion_ready", "device.installed", "field_research.collect_ready"),
                costs={"founder_first_move_pp": 2}, provides=("field_research.culture_carried",), outcome="resource"))
        if snapshot.field_culture == 1 and research & PROCESS_FLAGS == PROCESS_FLAGS:
            add(12, "action", "resource", _variant(
                requires=("companion_ready", "device.installed", "field_research.process_ready"),
                costs={"field_culture": 1}, provides=("field_research.portable_care",), outcome="resource"))

    require(any(c.op == "action" and any(v.outcome != "none" for v in c.variants) for c in definitions),
            "no_feasible_candidate")
    registry = CapabilityRegistry(build_sha256=build_sha256, release_id="native-observed-affordances-v1",
                                  capabilities=tuple(sorted(definitions, key=lambda c: c.id)))
    return registry, RULES, Eligibility(map_id=place)


def eligibility_for_program(snapshot, program, trainer_context, *, capability_mask):
    """Recheck only the actions and observations retained in a composed graph."""
    _unique_native_actions((program,))
    return _eligibility_for_nodes(snapshot,program.nodes,trainer_context,capability_mask=capability_mask)


def eligibility_for_episode(snapshot, episode, trainer_context, *, capability_mask):
    """Include later promised domains and their one-use effects before offering."""
    _unique_native_actions(episode.segments)
    return _eligibility_for_nodes(snapshot,tuple(n for s in episode.segments for n in s.nodes),
        trainer_context,capability_mask=capability_mask)


def _unique_native_actions(segments):
    # Node IDs restart per segment; NEXT preserves the effects on that path.
    pending, seen = [(0,0,frozenset())], set()
    while pending:
        ordinal,index,used=pending.pop()
        if (ordinal,index,used) in seen: continue
        seen.add((ordinal,index,used))
        require(len(seen)<=4096,'admission_state_budget')
        node=segments[ordinal].nodes[index]
        if node.op=='action' and node.capability in (3,4,5,6,7,8,11,12):
            require(node.capability not in used,'native_action_already_satisfied')
            used=used|{node.capability}
        if node.op=='next_segment':
            require(ordinal+1<len(segments),'episode_segment_terminal')
            pending.append((ordinal+1,0,used))
        else: pending.extend((ordinal,target,used) for target in node.targets())


def _eligibility_for_nodes(snapshot, nodes, trainer_context, *, capability_mask):
    registry, _, rule = available_capabilities(snapshot, trainer_context,
        build_sha256=snapshot.build_sha256, capability_mask=capability_mask)
    definitions = {c.id: c for c in registry.capabilities}
    actions = set()
    observed_flags = 0
    for node in nodes:
        if node.op not in ("action", "observe"):
            continue
        definition = definitions.get(node.capability)
        require(definition is not None and definition.op == node.op
                and any((v.arguments, v.condition) == (node.arguments, node.condition) for v in definition.variants),
                "unsupported_capability")
        if node.op == "action":
            actions.add(node.capability)
        else:
            observed_flags |= {1: 2, 2: 4, 3: 64, 4: 8, 5: 16, 6: 16}[node.capability]
    require(actions, "no_feasible_candidate")
    rule = replace(rule, flags_all=observed_flags)
    if actions & {3, 4, 5, 6}:
        flags = snapshot.expedition_flags
        rule = replace(rule, flags_all=rule.flags_all | 7 | (flags & (8 | 64)),
            flags_none=16 | ((8 | 64) & ~flags), condition=snapshot.condition if flags & 8 else None,
            sample_available=snapshot.sample_available)
    if actions & {7, 8}:
        rule = replace(rule, station_states=(0xB3, 0xB5) if 7 in actions else (0xB4, 0xB6),
                       needs_hp=7 in actions, needs_pp=8 in actions)
    if 9 in actions:
        rule = replace(rule, needs_training=True)
    if actions & {11, 12}:
        require(not {11, 12} <= actions, "field_research_single_cargo_cycle")
        rule = replace(rule, flags_all=rule.flags_all | 16, condition=snapshot.condition,
            field_research_required=COLLECT_FLAGS if 11 in actions else PROCESS_FLAGS,
            field_culture=0 if 11 in actions else 1)
    return rule
