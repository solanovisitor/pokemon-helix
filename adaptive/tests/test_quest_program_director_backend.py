import asyncio
from dataclasses import replace
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from companion.dynamic_history import NativeHistoryStore, decode_ring
from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload, wrap_records
from game_agents.quest_program_composition import future_program
from game_agents.quest_program import structure_signature
from companion.quest_successor_service import decode_control, prepare_successor
from companion.trainer_supplement import apply_supplement, decode_supplement
from tests.test_quest_program_service import BUILD, snapshot


def ring(*, epoch, mutation, serial, instance):
    raw = bytearray(1088)
    struct.pack_into("<9I", raw, 0, 0x31524548, 1, 1088, 4, 1, 1, epoch, 0, 10)
    raw[36:52] = b"s" * 16
    struct.pack_into("<I", raw, 52, 4)
    struct.pack_into("<9I", raw, 64, 1, 3, mutation, 10, serial, 0, 6, 0, 0xffffffff)
    raw[100:116] = instance
    struct.pack_into("<3I", raw, 116, 0, 0xffffffff, 0)
    return bytes(raw)


def lab_wire(*, seq=1, active=None, checkpoint=0, effects=0, flags=71, condition=0):
    raw = bytearray(snapshot(seq=seq, active=active))
    struct.pack_into("<II", raw, 7*4, 2, 5)
    struct.pack_into("<3I", raw, 15*4, flags, condition, 0 if flags & 8 else 1)
    if active:
        store = bytearray(raw[-256:])
        struct.pack_into("<H", store, 64+56, checkpoint)
        struct.pack_into("<I", store, 64+60, effects)
        struct.pack_into("<I", store, 36, 0)
        struct.pack_into("<I", store, 36, zlib.crc32(store))
        raw[-256:] = store
    return bytes(raw)


def control(snapshot, *, goal=2):
    selected = snapshot.storage.slots[0]
    raw = bytearray(128)
    struct.pack_into("<12I", raw, 0, 0x31534e48, 1, 128, 1, snapshot.sequence, 0, goal, selected.checkpoint,
        snapshot.storage.mutation_revision, selected.receipt_revision, snapshot.storage.saved_generation, selected.revision)
    raw[48:64] = bytes.fromhex(snapshot.storage.store_id)
    raw[64:96] = bytes.fromhex(selected.package_sha256)
    raw[96:112] = bytes.fromhex(selected.instance_id)
    return bytes(raw)


def training_context(snapshot, scope, *, available=True):
    raw = bytearray(2244)
    struct.pack_into("<8I", raw, 0, 0x31535854, 1, 2244, snapshot.sequence, 1, 100, 1, 0)
    raw[32:48] = bytes.fromhex(snapshot.storage.store_id)
    extras = bytearray(268)
    struct.pack_into("<12I", extras, 0, 2, 0x31585448, 1, 268, snapshot.sequence, snapshot.trainer_id,
                     snapshot.save_counter, 100, 0, 0, 0, 8 | (16 if available else 0))
    extras[48:64] = bytes.fromhex(snapshot.storage.store_id)
    struct.pack_into("<I", extras, 264, 2)
    raw[64:332] = extras
    base = trainer_context_from_snapshot(snapshot, scope=scope, observed_at=1790000000)
    return apply_supplement(base, decode_supplement(bytes(raw), snapshot, native_epoch=1))


class ControllerDirectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scope = NativeContextScope(world_id="fixture", session_id="controller")
        self.backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "director", world_id="fixture")
        self.adapter = NativeContextAdapter(self.root / "contexts.sqlite3", scope=self.scope, clock=lambda: 1790000000)
        self.addCleanup(self.adapter.close)
        self.history = NativeHistoryStore(self.root / "history.sqlite3", build_sha256=BUILD)
        self.addCleanup(self.history.close)
        self.service = QualificationService(self.root / "wire.sqlite3", build_sha256=BUILD, backend=self.backend,
                                            context_adapter=self.adapter, history_store=self.history)
        self.addCleanup(self.service.close)

    def decode(self, raw):
        return decode_snapshot(raw, BUILD, "isolated")

    def initial(self, **updates):
        return asyncio.run(self.service.resolve_for_transport(self.decode(lab_wire(**updates)), slot=0, language="en"))

    def test_entry_menu_contains_distinct_useful_native_methods(self):
        payload = self.initial()
        program, registry = self.backend.archive.lookup(validate_payload(payload)["package_sha256"])
        self.assertEqual(len(program.nodes[0].choices), 2)
        self.assertEqual({c.label.en for c in program.nodes[0].choices}, {"Stable guide", "Change sensor"})
        self.assertEqual({n.arguments for n in program.nodes if n.capability == 4}, {(1,), (2,)})
        self.assertEqual({n.capability for n in program.nodes if n.op == "action"}, {4, 5, 6})
        self.assertEqual(self.backend.offline_model._calls, 2)

    def test_successor_keeps_old_payload_and_new_pin_resumes_only_after_native_observation(self):
        old = self.initial()
        current = self.decode(lab_wire(seq=2, active=old))
        new = asyncio.run(prepare_successor(self.service, current, control(current, goal=2), old, language="en"))
        metadata = validate_payload(new)
        self.assertEqual(metadata["revision"], 2)
        self.assertEqual(metadata["instance_id"], validate_payload(old)["instance_id"])
        program, _ = self.backend.archive.lookup(metadata["package_sha256"])
        self.assertIn(6, {n.capability for n in program.nodes})
        self.assertNotIn(5, {n.capability for n in program.nodes})
        # Merely returning a candidate never changes the old active binding.
        kept = self.decode(lab_wire(seq=3, active=old))
        self.assertEqual(self.service.resolve(kept, slot=0, language="en"), old)
        accepted = self.decode(lab_wire(seq=4, active=new))
        self.assertEqual(self.service.resolve(accepted, slot=0, language="en"), new)
        self.assertEqual(self.service.db.execute("SELECT count(*) FROM qualification_payloads").fetchone()[0], 2)
        self.assertEqual(self.service.db.execute("SELECT count(*) FROM qualification_versions").fetchone()[0], 2)

    def test_completed_preliminary_effect_prefix_survives_sensor_negotiation(self):
        old = self.initial(flags=7)
        before = self.decode(lab_wire(seq=2, active=old, flags=7))
        stable = asyncio.run(prepare_successor(self.service, before, control(before, goal=1), old, language="en"))
        parent, _ = self.backend.archive.lookup(validate_payload(stable)["package_sha256"])
        # Stop at the stable method's native checkpoint after observed work.
        checkpoint = next(n.id for n in parent.nodes if n.op == "checkpoint")
        self.assertEqual(parent.nodes[2].op, "action")
        observed = self.decode(lab_wire(seq=3, active=stable, checkpoint=checkpoint, effects=1 << 2))
        changed = asyncio.run(prepare_successor(self.service, observed, control(observed, goal=2), stable, language="en"))
        child, _ = self.backend.archive.lookup(validate_payload(changed)["package_sha256"])
        self.assertEqual(child.nodes[:checkpoint], parent.nodes[:checkpoint])
        self.assertEqual(child.revision, 3)
        self.assertIn((4, (2,)), {(n.capability, n.arguments) for n in child.nodes[checkpoint:]})

    def test_native_committed_outcome_changes_followup_and_never_repeats_installation(self):
        backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "followups", world_id="fixture", capability_mask=1022)
        initial = self.decode(lab_wire())
        candidate = backend(initial, slot=0, language="en", trainer_context=trainer_context_from_snapshot(initial,
            scope=self.scope, observed_at=1790000000))
        old = wrap_records(candidate.records, serial=1, instance_id=b"f"*16, program_revision=1)
        parent, _ = backend.archive.lookup(validate_payload(old)["package_sha256"])
        followups = []
        for index, (installed, next_action) in enumerate(((5, 7), (6, 7), (6, 8), (6, 9))):
            node = next(n.id for n in parent.nodes if n.capability == installed and n.op == "action")
            raw = bytearray(lab_wire(seq=2+index, active=old, effects=1 << node, flags=95, condition=installed-4))
            if next_action != 9:
                struct.pack_into("<II", raw, 7*4, 75, 2)
                struct.pack_into("<I", raw, 19*4, 0xB3 if next_action == 7 else 0xB4)
            captured = self.decode(bytes(raw))
            event = bytearray(ring(epoch=1, mutation=2, serial=1, instance=bytes.fromhex(captured.storage.slots[0].instance_id)))
            struct.pack_into("<I", event, 64+20, node)
            struct.pack_into("<I", event, 64+24, 3)
            struct.pack_into("<I", event, 64+28, 1)
            struct.pack_into("<II", event, 64+52, 1, node)
            backend.record_history(captured.storage, decode_ring(bytes(event)), "isolated")
            context = (training_context(captured, self.scope) if next_action == 9 else
                       trainer_context_from_snapshot(captured, scope=self.scope, observed_at=1790000000))
            result = backend(captured, slot=1, language="en", trainer_context=context)
            followup, _ = backend.archive.lookup(result.records.program_sha256)
            followups.append(followup)
            self.assertIn(("observe", installed), {(n.op, n.capability) for n in followup.nodes})
            self.assertNotIn(("action", installed), {(n.op, n.capability) for n in followup.nodes})
            self.assertIn(("action", next_action), {(n.op, n.capability) for n in followup.nodes})
        # Three paired useful followups: marker/sensor evidence, HP/PP need,
        # and PP care/native-authenticated practice availability.
        for first, second in zip(followups, followups[1:]):
            self.assertNotEqual(first, second)

    def test_keep_sample_constraint_refuses_before_any_sdk_call(self):
        old = self.initial()
        current = self.decode(lab_wire(seq=2, active=old))
        with self.assertRaisesRegex(ValueError, "sample_constraint_unavailable"):
            asyncio.run(prepare_successor(self.service, current, control(current, goal=3), old, language="en"))
        self.assertEqual(self.backend.offline_model._calls, 2)
        self.assertEqual(self.service.db.execute("SELECT count(*) FROM qualification_versions").fetchone()[0], 0)

    def test_eight_successful_native_goal_negotiations_change_methods(self):
        cases = (("unread_stable", 7, (1,)), ("unread_sensor", 7, (2,)),
                 ("read_stable", 71, (1,)), ("read_sensor", 71, (2,)),
                 ("another_method", 71, (0,)), ("stable_then_sensor", 71, (1, 2)),
                 ("sensor_then_stable", 71, (2, 1)), ("retained_preliminary", 7, (1, 2)))
        for name, initial_flags, goals in cases:
            with self.subTest(name=name):
                backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / name, world_id="fixture")
                first = self.decode(lab_wire(flags=initial_flags))
                ctx = trainer_context_from_snapshot(first, scope=self.scope, observed_at=1790000000)
                previous = backend(first, slot=0, language="en", trainer_context=ctx)
                for index, goal in enumerate(goals):
                    wire = wrap_records(previous.records, serial=1, instance_id=b"n"*16, program_revision=previous.revision)
                    parent, _ = backend.archive.lookup(previous.records.program_sha256)
                    retained = name == "retained_preliminary" and index == 1
                    checkpoint = 3 if retained else 0
                    current = self.decode(lab_wire(seq=index+2, active=wire, checkpoint=checkpoint,
                        effects=1 << 2 if retained else 0, flags=71 if retained else initial_flags))
                    ctx = trainer_context_from_snapshot(current, scope=self.scope, observed_at=1790000000)
                    selected = backend.successor(current, slot=0, language="en", trainer_context=ctx,
                        package_sha256=previous.records.program_sha256, checkpoint=checkpoint,
                        committed_effect_mask=current.storage.slots[0].committed_effects, goal=goal)
                    child, _ = backend.archive.lookup(selected.records.program_sha256)
                    self.assertEqual(child.nodes[:checkpoint], parent.nodes[:checkpoint])
                    self.assertNotEqual(selected.records.program_sha256, previous.records.program_sha256)
                    actions = {n.capability for n in future_program(child, checkpoint).nodes if n.op == "action"}
                    self.assertIn(6 if goal == 2 else 5, actions)
                    self.assertNotIn(5 if goal == 2 else 6, actions)
                    previous = selected

    def test_training_uses_actual_native_eligibility_and_build_mask(self):
        captured = self.decode(lab_wire())
        ctx = training_context(captured, self.scope)
        self.assertIn("training_available", ctx.progress.equipment)
        # An old exact-build capability mask cannot opt into new training.
        old = self.backend(captured, slot=0, language="en", trainer_context=ctx)
        old_program, _ = self.backend.archive.lookup(old.records.program_sha256)
        self.assertNotIn(9, {n.capability for n in old_program.nodes})
        backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "training", world_id="fixture", capability_mask=1022)
        candidate = backend(captured, slot=0, language="en", trainer_context=ctx)
        program, _ = backend.archive.lookup(candidate.records.program_sha256)
        self.assertEqual(len(program.nodes[0].choices), 3)
        self.assertIn((9, (0,)), {(n.capability, n.arguments) for n in program.nodes})
        self.assertTrue(candidate.eligibility.needs_training)
        self.assertFalse(candidate.eligibility.available(captured))
        self.assertTrue(candidate.eligibility.available(captured, ctx))
        later = self.decode(lab_wire(seq=2))
        unavailable = training_context(later, self.scope, available=False)
        result = backend(later, slot=0, language="en", trainer_context=unavailable)
        program, _ = backend.archive.lookup(result.records.program_sha256)
        self.assertNotIn(9, {n.capability for n in program.nodes})

    def test_keep_sample_can_choose_native_training_instead_of_consuming_sample(self):
        backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / "resource-change", world_id="fixture", capability_mask=1022)
        first = self.decode(lab_wire())
        previous = backend(first, slot=0, language="en", trainer_context=training_context(first, self.scope))
        old = wrap_records(previous.records, serial=1, instance_id=b"t"*16, program_revision=1)
        current = self.decode(lab_wire(seq=2, active=old))
        result = backend.successor(current, slot=0, language="en", trainer_context=training_context(current, self.scope),
            package_sha256=previous.records.program_sha256, checkpoint=0, committed_effect_mask=0, goal=3)
        program, _ = backend.archive.lookup(result.records.program_sha256)
        self.assertEqual({n.capability for n in program.nodes if n.op == "action"}, {9})
        self.assertEqual(program.nodes[-1].outcome, "training")
        self.assertEqual(current.sample_available, 1)  # Host proposals do not mutate economy.

    def test_six_composed_graphs_each_have_three_actual_kinds_across_three_consequences(self):
        cases = (("install_stable", 1, None), ("install_sensor", 2, None),
                 ("adaptive_hp", 1, 7), ("adaptive_pp", 1, 8),
                 ("sample_preserving_practice", 1, 9), ("post_install_practice", 2, 9))
        signatures, outcomes = set(), set()
        for name, first_goal, adaptation in cases:
            with self.subTest(name=name):
                backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.root / name,
                    world_id="fixture", capability_mask=1022)
                initial = self.decode(lab_wire(flags=7))
                ctx = trainer_context_from_snapshot(initial, scope=self.scope, observed_at=1790000000)
                proposed = backend(initial, slot=0, language="en", trainer_context=ctx)
                old = wrap_records(proposed.records, serial=1, instance_id=b"c"*16, program_revision=1)
                current = self.decode(lab_wire(seq=2, active=old, flags=7))
                ctx = trainer_context_from_snapshot(current, scope=self.scope, observed_at=1790000000)
                narrowed = backend.successor(current, slot=0, language="en", trainer_context=ctx,
                    package_sha256=proposed.records.program_sha256, checkpoint=0, committed_effect_mask=0, goal=first_goal)
                parent, parent_registry = backend.archive.lookup(narrowed.records.program_sha256)
                if adaptation is None:
                    program, registry, boundary = parent, parent_registry, 0
                else:
                    checkpoint = next(n.id for n in parent.nodes if n.op == "checkpoint")
                    committed = sum(1 << n.id for n in parent.nodes[:checkpoint] if n.op == "action")
                    installed = first_goal == 2
                    wire = wrap_records(narrowed.records, serial=1, instance_id=b"c"*16, program_revision=narrowed.revision)
                    raw = bytearray(lab_wire(seq=3, active=wire, checkpoint=checkpoint, effects=committed,
                                            flags=95 if installed else 71, condition=2 if installed else 0))
                    if adaptation in {7, 8}:
                        struct.pack_into("<II", raw, 7*4, 75, 2)
                        struct.pack_into("<I", raw, 19*4, 0xB3 if adaptation == 7 else 0xB4)
                    captured = self.decode(bytes(raw))
                    ctx = (training_context(captured, self.scope) if adaptation == 9 else
                           trainer_context_from_snapshot(captured, scope=self.scope, observed_at=1790000000))
                    revised = backend.successor(captured, slot=0, language="en", trainer_context=ctx,
                        package_sha256=narrowed.records.program_sha256, checkpoint=checkpoint,
                        committed_effect_mask=committed, goal=3 if adaptation == 9 and not installed else 0)
                    program, registry = backend.archive.lookup(revised.records.program_sha256)
                    self.assertEqual(program.nodes[:checkpoint], parent.nodes[:checkpoint])
                    boundary = checkpoint
                # Retained prefix capabilities remain bound to the exact prior
                # accepted registry; only the newly admitted suffix uses the new
                # registry. No filler steps are inserted to increase this count.
                prior = {c.id: c.kind for c in parent_registry.capabilities}
                future = {c.id: c.kind for c in registry.capabilities}
                kinds = {(prior if n.id < boundary else future)[n.capability]
                         for n in program.nodes if n.capability}
                self.assertGreaterEqual(len(kinds), 3, (name, kinds))
                signatures.add(structure_signature(program))
                outcomes.add(program.nodes[-1].outcome)
        self.assertEqual(len(signatures), 6)
        self.assertEqual(outcomes, {"installation", "care", "training"})

    def test_actual_hns_tcp_with_native_ring_suffix(self):
        old = self.initial()
        raw = lab_wire(seq=2, active=old)
        captured = self.decode(raw)
        request = "HNS1|REQ|2|en|isolated|0|" + raw.hex() + "|" + control(captured).hex() + "|" + old.hex()
        request += "|controller|" + ring(epoch=1, mutation=2, serial=1,
                                           instance=bytes.fromhex(captured.storage.slots[0].instance_id)).hex()
        supplement = bytearray(2244)
        struct.pack_into("<8I", supplement, 0, 0x31535854, 1, 2244, 2, 1, 100, 0, 0)
        supplement[32:48] = b"s" * 16
        request += "|" + supplement.hex() + "\n"
        self.assertGreater(len(request), 16384)
        async def run():
            server = await asyncio.start_server(self.service.handle, "127.0.0.1", 0, limit=24576)
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
                writer.write(request.encode())
                await writer.drain()
                result = (await asyncio.wait_for(reader.readline(), 10)).decode()
                writer.close()
                await writer.wait_closed()
                return result
            finally:
                server.close()
                await server.wait_closed()
        reply = asyncio.run(run())
        self.assertTrue(reply.startswith("HNS1|PROGRAM|2|"), reply)
        self.assertEqual(validate_payload(bytes.fromhex(reply.strip().split("|")[4]))["revision"], 2)

    def test_background_successor_reentry_keeps_one_job_and_exact_retained_candidate(self):
        old = self.initial()
        self.backend.background_candidates = True
        captured = self.decode(lab_wire(seq=2, active=old))
        async def run():
            self.assertIsNone(await self.service.successor_for_transport(captured, control(captured), old, language="en"))
            self.assertIsNone(await self.service.successor_for_transport(captured, control(captured), old, language="en"))
            await asyncio.gather(*self.service.background_tasks.values())
            calls = self.backend.offline_model._calls
            current = self.decode(lab_wire(seq=3, active=old))
            candidate = await self.service.successor_for_transport(current, control(current), old, language="en")
            self.assertEqual(validate_payload(candidate)["revision"], 2)
            self.assertEqual(self.backend.offline_model._calls, calls)
            self.assertEqual(len(self.service.background_tasks), 1)
            self.assertEqual(self.service.resolve(current, slot=0, language="en"), old)
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
