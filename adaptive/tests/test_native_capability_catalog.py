"""Planner freedom is bounded by real observed affordances, not quest presets."""
from dataclasses import replace
import struct
import unittest

from companion.native_capability_catalog import available_capabilities, eligibility_for_program, eligibility_for_episode
from companion.native_trainer_context import trainer_context_from_snapshot
from companion.quest_program_service import decode_snapshot
from companion.quest_segment_backend import bind_context
from game_agents.quest_program import LocalizedText, Node, QuestProgram, admit
from game_agents.quest_program_producer import trainer_admission_context
from game_agents.quest_segments import EpisodeProgram, QuestSegment, SegmentNode
from tests.test_field_research import research_wire
from tests.test_quest_program_director_backend import lab_wire
from tests.test_quest_program_service import BUILD


class NativeCapabilityCatalogTests(unittest.TestCase):
    def catalog(self, wire, *, training=False, mask=7166):
        snapshot = decode_snapshot(wire, BUILD, "isolated")
        context = trainer_context_from_snapshot(snapshot)
        if training:
            context = context.model_copy(update={"progress": context.progress.model_copy(update={
                "equipment": context.progress.equipment + ("training_available",)})})
        registry, rules, eligibility = available_capabilities(snapshot, context,
            build_sha256=BUILD, capability_mask=mask)
        context = bind_context(context, registry)
        return snapshot, context, registry, rules, eligibility

    def program(self, registry, actions, outcome):
        copy = LocalizedText(en="Try this approach.", pt="Tente este método.")
        nodes = tuple(Node(id=i, op="action", capability=code, arguments=(argument,), text=copy, next=i+1)
                      for i, (code, argument) in enumerate(actions))
        return QuestProgram(program_id="agent:composed", origin="generated", build_sha256=BUILD,
            capability_pack_sha256=registry.sha256,
            nodes=nodes + (Node(id=len(nodes), op="end", text=copy, outcome=outcome),))

    def test_unresolved_research_and_training_coexist_without_selecting_a_quest(self):
        snapshot, context, registry, rules, eligibility = self.catalog(lab_wire(flags=7), training=True)
        self.assertEqual({c.id for c in registry.capabilities}, {1, 2, 3, 4, 5, 6, 9})
        self.assertEqual(next(c for c in registry.capabilities if c.id == 4).variants[0].costs, {"prepared_sample": 1})
        admission = trainer_admission_context(context, registry, rules)
        # The same catalog permits agent-chosen research, practice, or their
        # composition; neither graph nor ordering is selected by the adapter.
        for actions, outcome in (([(3, 0), (4, 1), (5, 0)], "installation"),
                                 ([(3, 0), (4, 2), (6, 0)], "installation"),
                                 ([(9, 0)], "training"),
                                 ([(9, 0), (3, 0), (4, 2), (6, 0)], "installation")):
            program = self.program(registry, actions, outcome)
            admit(program, registry, admission)
            rule = eligibility_for_program(snapshot, program, context, capability_mask=7166)
            self.assertTrue(rule.available(snapshot, context))
            self.assertEqual(rule.needs_training, any(code == 9 for code, _ in actions))
        self.assertFalse(hasattr(registry, "nodes"))
        self.assertTrue(eligibility.available(snapshot, context))

    def test_accepted_assay_only_exposes_its_existing_installation(self):
        for condition in (1, 2):
            snapshot, context, registry, rules, _ = self.catalog(lab_wire(flags=79, condition=condition))
            self.assertEqual({c.id for c in registry.capabilities if c.op == "action"}, {condition + 4})
            self.assertEqual(next(c for c in registry.capabilities if c.id == 4).op, "observe")
            program = self.program(registry, [(condition+4, 0)], "installation")
            admit(program, registry, trainer_admission_context(context, registry, rules))
            rule = eligibility_for_program(snapshot, program, context, capability_mask=7166)
            self.assertFalse(rule.available(replace(snapshot, condition=3-condition), context))

    def test_installed_assay_cannot_be_replayed_and_unknown_training_is_not_invented(self):
        with self.assertRaisesRegex(ValueError, "no_feasible_candidate"):
            self.catalog(lab_wire(flags=95, condition=1))

    def test_research_cost_and_cargo_guards_are_chosen_result_specific(self):
        for cargo, code, cost in ((0, 11, {"founder_first_move_pp": 2}), (1, 12, {"field_culture": 1})):
            snapshot, context, registry, rules, _ = self.catalog(research_wire(cargo=cargo, field=not cargo))
            self.assertEqual({c.id for c in registry.capabilities if c.op == "action"}, {code})
            self.assertEqual(next(c for c in registry.capabilities if c.id == code).variants[0].costs, cost)
            program = self.program(registry, [(code, 0)], "resource")
            admit(program, registry, trainer_admission_context(context, registry, rules))
            rule = eligibility_for_program(snapshot, program, context, capability_mask=7166)
            self.assertTrue(rule.available(snapshot, context))
            self.assertFalse(rule.available(replace(snapshot, field_culture=1-cargo), context))
            self.assertFalse(rule.available(replace(snapshot, field_research_flags=snapshot.field_research_flags | 128), context))
        # Training remains available without requiring an unrelated berry slot.
        snapshot, context, registry, _, _ = self.catalog(research_wire(cargo=1, field=False, bag_ready=False), training=True)
        self.assertNotIn(12, {c.id for c in registry.capabilities})
        rule = eligibility_for_program(snapshot, self.program(registry, [(9, 0)], "training"), context, capability_mask=7166)
        self.assertEqual((rule.field_research_required, rule.field_culture), (0, None))
        self.assertTrue(rule.available(snapshot, context))

    def test_old_build_missing_pp_existing_berry_and_exhaustion_never_offer_new_actions(self):
        for wire, mask in ((research_wire(), 1022), (research_wire(pp=1), 7166),
                           (research_wire(cargo=1, field=False, bag_ready=False), 7166)):
            with self.subTest(mask=mask), self.assertRaisesRegex(ValueError, "no_feasible_candidate"):
                self.catalog(wire, mask=mask)
        wire = bytearray(research_wire())
        struct.pack_into("<I", wire, 29*4, struct.unpack_from("<I", wire, 29*4)[0] | 128)
        with self.assertRaisesRegex(ValueError, "no_feasible_candidate"):
            self.catalog(bytes(wire))

    def test_care_requires_the_correct_native_station_and_a_real_need(self):
        for state, code in ((0xB3, 7), (0xB5, 7), (0xB4, 8), (0xB6, 8)):
            wire = bytearray(lab_wire())
            struct.pack_into("<II", wire, 28, 75, 2)
            struct.pack_into("<I", wire, 19*4, state)
            # Captured HP is below maximum; first move's PP is below capacity.
            struct.pack_into("<II", wire, 128+5*4, 1, 20)
            struct.pack_into("<I", wire, 128+10*4, 1 | (1 << 16))
            snapshot, context, registry, rules, _ = self.catalog(bytes(wire))
            self.assertEqual({c.id for c in registry.capabilities if c.op == "action"}, {code})
            program = self.program(registry, [(code, 0)], "care")
            admit(program, registry, trainer_admission_context(context, registry, rules))
            rule = eligibility_for_program(snapshot, program, context, capability_mask=7166)
            self.assertTrue(rule.available(snapshot, context))
            self.assertFalse(rule.available(replace(snapshot, station_state=0xB1), context))

    def test_repeated_one_use_effect_in_a_path_is_rejected_before_publication(self):
        snapshot, context, registry, _, _ = self.catalog(lab_wire(flags=7))
        program = self.program(registry, [(3, 0), (3, 0), (4, 1), (5, 0)], "installation")
        with self.assertRaisesRegex(ValueError, "native_action_already_satisfied"):
            eligibility_for_program(snapshot, program, context, capability_mask=7166)

    def test_later_episode_training_contributes_to_offer_eligibility(self):
        snapshot,context,registry,_,_=self.catalog(lab_wire(flags=7),training=True)
        copy=LocalizedText(en='Continue preparing.',pt='Continue a preparação.')
        def segment(ordinal,nodes,final):
            return QuestSegment(episode_id='episode:training',program_id=f'program:{ordinal}',revision=ordinal+1,
                segment_ordinal=ordinal,final=final,origin='generated',build_sha256=BUILD,
                capability_pack_sha256=registry.sha256,nodes=nodes)
        episode=EpisodeProgram(episode_id='episode:training',promised_outcomes=('training',),segments=(
            segment(0,(SegmentNode(id=0,op='observe',capability=1,arguments=(0,),text=copy,next=1),
                       SegmentNode(id=1,op='next_segment',text=copy)),False),
            segment(1,(SegmentNode(id=0,op='action',capability=9,arguments=(0,),text=copy,next=1),
                       SegmentNode(id=1,op='end',outcome='training',text=copy)),True)))
        rule=eligibility_for_episode(snapshot,episode,context,capability_mask=7166)
        self.assertTrue(rule.needs_training)
        absent=context.model_copy(update={'progress':context.progress.model_copy(update={'equipment':()})})
        self.assertFalse(rule.available(snapshot,absent))

    def test_one_use_effect_cannot_repeat_after_next_segment(self):
        snapshot,context,registry,_,_=self.catalog(research_wire())
        copy=LocalizedText(en='Continue collecting.',pt='Continue coletando.')
        segments=tuple(QuestSegment(episode_id='episode:repeat',program_id=f'program:{i}',revision=i+1,
            segment_ordinal=i,final=bool(i),origin='generated',build_sha256=BUILD,
            capability_pack_sha256=registry.sha256,nodes=(
                SegmentNode(id=0,op='action',capability=11,arguments=(0,),text=copy,next=1),
                SegmentNode(id=1,op='end' if i else 'next_segment',outcome='resource' if i else 'none',text=copy)))
            for i in range(2))
        episode=EpisodeProgram(episode_id='episode:repeat',promised_outcomes=('resource',),segments=segments)
        with self.assertRaisesRegex(ValueError,'native_action_already_satisfied'):
            eligibility_for_episode(snapshot,episode,context,capability_mask=7166)
