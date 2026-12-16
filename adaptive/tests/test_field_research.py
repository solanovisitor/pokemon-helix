"""New research verbs through coherent native capture, SDK and immutable service.

These are host contracts, separate from the compiled-ROM evidence.
"""
import asyncio
from dataclasses import replace
from pathlib import Path
import struct
import tempfile
import unittest

from companion.field_research import CAPABILITY_MASK, MAGIC, ORAN_BERRY
from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.project_context import summarize_payload
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload
from game_agents.quest_program import admit, digest, parse, QuestProgram
from tests.test_quest_program_director_backend import lab_wire
from tests.test_quest_program_service import BUILD


def research_wire(*, seq=1, cargo=0, processed=0, condition=1, field=True, pp=12, bag_ready=True,
                  active=None, checkpoint=0, effects=0, locale=0):
    raw = bytearray(lab_wire(seq=seq, active=active, checkpoint=checkpoint, effects=effects,
                             flags=95, condition=condition))
    struct.pack_into("<I", raw, 4, 2)
    struct.pack_into("<I", raw, 24, locale)
    struct.pack_into("<II", raw, 28, *( (75, 1) if field else (2, 5)))
    struct.pack_into("<I", raw, 128+40, 1 | (pp << 16))
    struct.pack_into("<I", raw, 23*4, MAGIC)
    flags = 1 | 2 | 4 | (8 if pp >= 2 else 0) | (16 if bag_ready else 0) | (32 if field else 64)
    struct.pack_into("<6I", raw, 26*4, cargo, processed+cargo, processed, flags, 1, pp)
    if not bag_ready:
        struct.pack_into("<4H", raw, 608+4*8, 4, 0, ORAN_BERRY, 1)
    return bytes(raw)


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "director",
            world_id="fixture", capability_mask=CAPABILITY_MASK)
        self.addCleanup(self.backend.close)
        self.adapter = NativeContextAdapter(self.root / "contexts.sqlite", scope=NativeContextScope(world_id="fixture", session_id="research"))
        self.addCleanup(self.adapter.close)
        self.service = QualificationService(self.root / "programs.sqlite", build_sha256=BUILD,
            backend=self.backend, context_adapter=self.adapter, capability_mask=CAPABILITY_MASK)
        self.addCleanup(self.service.close)

    def decode(self, raw):
        return decode_snapshot(raw, BUILD, "isolated")

    def produce(self, raw):
        snapshot = self.decode(raw)
        return asyncio.run(self.service.resolve_for_transport(snapshot, slot=0, language=snapshot.language))

    def test_old_capture_is_unknown_not_empty_cargo(self):
        old = self.decode(lab_wire())
        self.assertIsNone(old.field_culture)
        self.assertIsNone(old.field_research_flags)
        self.assertIn("progress.field_research", trainer_context_from_snapshot(old).unavailable_fields)

    def test_tgx2_validates_cargo_counts_move_and_descriptor(self):
        good = research_wire(cargo=1, processed=3)
        decoded = self.decode(good)
        self.assertEqual((decoded.field_culture, decoded.field_collections, decoded.field_processed), (1, 4, 3))
        for index, value in ((23, 0), (26, 2), (27, 2), (28, 65536), (29, 256), (30, 2), (31, 13)):
            bad = bytearray(good)
            struct.pack_into("<I", bad, index*4, value)
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.decode(bytes(bad))

    def test_both_research_results_generate_different_grounded_field_routes(self):
        for condition, site, device in ((1, 1, 5), (2, 2, 6)):
            with self.subTest(condition=condition):
                captured = self.decode(research_wire(condition=condition, seq=condition))
                context = trainer_context_from_snapshot(captured, scope=self.adapter.scope)
                candidate = self.backend(captured, slot=0, language="en", trainer_context=context)
                program, registry = self.backend.archive.lookup(candidate.records.program_sha256)
                self.assertEqual([n.capability for n in program.nodes if n.capability], [site, device, 11])
                action = next(c for c in registry.capabilities if c.id == 11)
                self.assertEqual(action.variants[0].costs, {"founder_first_move_pp": 2})
                self.assertEqual(program.nodes[-1].outcome, "resource")
                self.assertEqual(context.inventory.prepared_samples, ())
                self.assertIn("field_research.collect_ready", context.progress.discovered_facts)

    def test_collection_rehydrates_exact_payload_after_pp_spent_cargo_change_and_restart(self):
        payload = self.produce(research_wire())
        calls = self.backend.offline_model._calls
        # Current accepted pin is authoritative, even after its entry cost is spent.
        current = self.decode(research_wire(seq=2, cargo=1, pp=10, active=payload, checkpoint=4, effects=1 << 3))
        self.assertEqual(self.service.resolve(current, slot=0, language="en"), payload)
        self.assertEqual(self.backend.offline_model._calls, calls)
        summary = summarize_payload(current, 0, payload, capabilities=CAPABILITY_MASK)
        self.assertEqual(summary.committed_actions[0].capability, "field.culture.collect")
        another = QualificationService(self.root / "programs.sqlite", build_sha256=BUILD, backend=self.backend,
            context_adapter=self.adapter, capability_mask=CAPABILITY_MASK)
        try:
            self.assertEqual(another.resolve(current, slot=0, language="en"), payload)
        finally:
            another.close()

    def test_lab_processing_requires_real_cargo_and_bag_space_and_carries_cost(self):
        payload = self.produce(research_wire(cargo=1, field=False, locale=1))
        program, registry = self.backend.archive.lookup(validate_payload(payload)["package_sha256"])
        self.assertEqual({n.capability for n in program.nodes if n.op == "action"}, {12})
        self.assertEqual(next(c for c in registry.capabilities if c.id == 12).variants[0].costs, {"field_culture": 1})
        current = self.decode(research_wire(seq=2, cargo=1, field=False, active=payload, checkpoint=3, locale=1))
        summary = summarize_payload(current, 0, payload, capabilities=CAPABILITY_MASK)
        self.assertEqual(summary.next_step.field_culture_cost, 1)
        for capture in (research_wire(seq=3, field=False), research_wire(seq=4, cargo=1, field=False, bag_ready=False)):
            with self.assertRaisesRegex(ValueError, "offer_no_longer_feasible"):
                changed = self.decode(capture)
                self.service.resolve(replace(changed, language="pt-BR"), slot=0, language="pt-BR")

    def test_no_offer_for_short_pp_carried_culture_or_old_build(self):
        for raw in (research_wire(pp=1), research_wire(cargo=1)):
            with self.subTest(raw=raw[104:120]), self.assertRaises(ValueError):
                self.produce(raw)
        old = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "old", world_id="fixture", capability_mask=1022)
        self.addCleanup(old.close)
        captured = self.decode(research_wire())
        with self.assertRaises(ValueError):
            old(captured, slot=0, language="en", trainer_context=trainer_context_from_snapshot(captured))

    def test_repeated_cycles_are_earned_and_do_not_claim_structural_novelty(self):
        signatures = []
        from game_agents.quest_program import structure_signature
        for count in (0, 1, 20):
            captured = self.decode(research_wire(seq=count+1, processed=count))
            context = trainer_context_from_snapshot(captured, scope=self.adapter.scope)
            candidate = self.backend(captured, slot=0, language="en", trainer_context=context)
            program, _ = self.backend.archive.lookup(candidate.records.program_sha256)
            signatures.append(structure_signature(program))
        self.assertEqual(len(set(signatures)), 1)


if __name__ == "__main__":
    unittest.main()
