"""Synthetic graph/admission/campaign proof; never native gameplay acceptance."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import tempfile
import unittest

from game_agents.quest_program import (
    AdmissionContext, CapabilityRegistry, Choice, LocalizedText, Node, ProgramError,
    QuestProgram, admit, canonical, compile_records, digest, fixture_context,
    fixture_plan, fixture_registry, negotiate_fixture, parse, propose_program, structure_signature,
)
from game_agents.quest_program_store import ObservedReceipt, ProgramStore, Scope


FAMILIES = ("marker", "sensor", "care_training", "replay_training", "application_choice", "care_choice")


class QuestProgramTests(unittest.TestCase):
    def setUp(self):
        self.context, self.registry = fixture_context(), fixture_registry()
        self.program = fixture_plan(self.context)

    def mutate(self, fn):
        value = self.program.model_dump(mode="json")
        fn(value)
        return value

    def test_six_graphs_three_consequences_and_real_capability_kinds(self):
        signatures, consequences = set(), set()
        for family in FAMILIES:
            program = fixture_plan(self.context, family=family)
            admission = admit(program, self.registry, self.context)
            signatures.add(structure_signature(program))
            consequences.update(admission.consequence_classes)
            self.assertGreaterEqual(len(admission.capability_kinds), 3)
            self.assertEqual(program, fixture_plan(self.context, family=family))
        self.assertEqual(len(signatures), 6)
        self.assertEqual(consequences, {"installation", "care", "training"})

    def test_prose_and_generated_ids_do_not_count_as_diversity(self):
        changed = self.mutate(lambda x: x.update(program_id="other"))
        changed["nodes"][0]["text"] = {"en": "Look at the water.", "pt": "Veja a água."}
        self.assertEqual(structure_signature(self.program), structure_signature(changed))

    def test_cycles_dangling_unreachable_nodes_and_early_exits_are_refused(self):
        mutations = [lambda p: p["nodes"][1].update(next=0),
                     lambda p: p["nodes"][1].update(next=30),
                     lambda p: p["nodes"][0].update(next=2),
                     lambda p: p["nodes"][0].update(next=255),
                     lambda p: p["nodes"][0].update(id=2),
                     lambda p: p.update(entry=True), lambda p: p.update(schema_version=True)]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                admit(self.mutate(mutation), self.registry, self.context)

    def test_unknown_code_controls_and_unproved_capabilities_fail_closed(self):
        for mutation in [lambda p: p["nodes"][0].update(capability=42),
                         lambda p: p["nodes"][0].update(script="write_memory"),
                         lambda p: p["nodes"][0]["text"].update(en="{CALL}"),
                         lambda p: p["nodes"][0]["text"].update(pt="a\u0301"),
                         lambda p: p["nodes"][0]["text"].update(en="🐚"),
                         lambda p: p["nodes"][0]["text"].update(en="W" * 31)]:
            with self.assertRaises(ValueError):
                admit(self.mutate(mutation), self.registry, self.context)
        registry = self.registry.model_dump(mode="json")
        registry["capabilities"][0]["proof"] = "unproved"
        registry = parse(CapabilityRegistry, registry)
        changed = self.mutate(lambda p: p.update(capability_pack_sha256=registry.sha256))
        with self.assertRaisesRegex(ValueError, "unproved_capability"):
            admit(changed, registry, self.context)

    def test_exact_build_pack_arguments_and_terminal_evidence_are_required(self):
        for mutation in [lambda p: p.update(build_sha256="f" * 64),
                         lambda p: p.update(capability_pack_sha256="f" * 64),
                         lambda p: p["nodes"][0].update(arguments=[12]),
                         lambda p: p["nodes"][-1].update(outcome="training")]:
            with self.assertRaises(ValueError):
                admit(self.mutate(mutation), self.registry, self.context)

    def test_resource_projection_is_never_mutated_and_empty_unknown_both_refuse(self):
        original = self.context.model_dump(mode="json")
        admit(self.program, self.registry, self.context)
        self.assertEqual(self.context.model_dump(mode="json"), original)
        for resources in ({"medium": 0}, {}):
            context = parse(AdmissionContext, {**original, "resources": resources})
            with self.assertRaisesRegex(ValueError, "unavailable_resource_path"):
                admit(self.program, self.registry, context)

    def test_branch_costs_are_path_specific_and_all_choices_are_feasible(self):
        # Two alternative assays require one medium total, never both paths.
        program = fixture_plan(fixture_context(medium=1), family="application_choice")
        self.assertEqual(admit(program, self.registry, fixture_context(medium=1)).paths_checked, 2)
        with self.assertRaisesRegex(ValueError, "unavailable_resource_path"):
            admit(program, self.registry, fixture_context(medium=0))

    def test_boxed_or_fainted_companion_cannot_prepare_or_train(self):
        for facts in [("reader",), ("reader", "companion_present", "training_unlocked")]:
            context = fixture_context(facts=facts)
            with self.assertRaisesRegex(ValueError, "missing_capability_prerequisite"):
                fixture_plan(context)
            with self.assertRaises(ValueError):
                fixture_plan(context, family="replay_training")

    def test_negotiation_changes_cost_method_or_consequence_in_eight_cases(self):
        cases = [("marker", "less_combat", 0), ("sensor", "care", 0),
                 ("care_training", "exploration", 1), ("replay_training", "less_combat", 1),
                 ("application_choice", "combat", 1), ("care_choice", "combat", 0),
                 ("marker", "exploration", 1), ("sensor", "exploration", 1)]
        for previous, preference, limit in cases:
            with self.subTest(previous=previous, preference=preference):
                old = fixture_plan(self.context, family=previous)
                new = negotiate_fixture(self.context, previous_family=previous, preference=preference, medium_limit=limit)
                self.assertNotEqual(structure_signature(old), structure_signature(new))
                if preference == "less_combat":
                    self.assertNotIn(9, [n.capability for n in new.nodes])
                if limit == 0:
                    self.assertNotIn(4, [n.capability for n in new.nodes])

    def test_compiler_records_match_c_abi_offsets_eos_and_locales(self):
        program = fixture_plan(self.context, family="application_choice")
        for language in ("en", "pt-BR"):
            records = compile_records(program, self.registry, self.context, language=language, mode="synthetic_fixture")
            self.assertEqual(len(records.node_bytes), len(program.nodes) * 16)
            for index, node in enumerate(program.nodes):
                op, cap, nxt, alternate, offset, size, arg, condition, start, count, reserved = struct.unpack_from(
                    "<BBBBHHHHHBB", records.node_bytes, index * 16)
                self.assertEqual(cap, node.capability)
                self.assertEqual(nxt, node.next)
                self.assertEqual(records.text_bytes[offset + size - 1], 0xFF)
                self.assertEqual(count, len(node.choices))
                self.assertEqual(reserved, 0)
                if not count:
                    self.assertEqual(start, 0)
                for at in range(start, start + count):
                    target, zero, label, length, zero2 = struct.unpack_from("<BBHHH", records.choice_bytes, at * 8)
                    self.assertGreater(target, index)
                    self.assertEqual((zero, zero2), (0, 0))
                    self.assertEqual(records.text_bytes[label + length - 1], 0xFF)

    def test_native_defaults_refuse_fixture_evidence_but_fixture_origin_is_not_a_proof_claim(self):
        with self.assertRaisesRegex(ValueError, "synthetic_cannot_enter_native"):
            compile_records(self.program, self.registry, self.context)
        changed = self.mutate(lambda p: p.update(origin="fixture"))
        with self.assertRaisesRegex(ValueError, "unproved_capability"):
            compile_records(changed, self.registry, self.context)

    def test_constructed_models_duplicate_keys_and_extra_arguments_cannot_bypass(self):
        broken = QuestProgram.model_construct(**{**self.program.__dict__, "entry": True})
        with self.assertRaises(ValueError):
            admit(broken, self.registry, self.context)
        with self.assertRaisesRegex(ValueError, "duplicate_json_key"):
            parse(QuestProgram, '{"schema_version":1,"schema_version":2}')
        long = self.mutate(lambda p: p["nodes"][0].update(arguments=[0, 0]))
        with self.assertRaises(ValueError):
            compile_records(long, self.registry, self.context, mode="synthetic_fixture")

    def test_fake_producer_can_change_graph_but_never_admit_its_own_effect_claim(self):
        received = []
        def producer(**request):
            received.append(request)
            return fixture_plan(self.context, family="application_choice").model_dump(mode="json")
        program, admission = propose_program(self.context, self.registry, producer=producer)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["context"]["authority"], "proposal_only")
        self.assertEqual(received[0]["schema"], QuestProgram)
        self.assertNotEqual(structure_signature(program), structure_signature(self.program))
        self.assertEqual(admission.paths_checked, 2)
        def impossible(**request):
            value = self.program.model_dump(mode="json")
            value["nodes"][-1]["outcome"] = "training"
            return value
        with self.assertRaisesRegex(ValueError, "unevidenced_outcome"):
            propose_program(self.context, self.registry, producer=impossible)


class ProgramStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "programs.sqlite3"
        self.receipts = {}
        self.registry, self.context = fixture_registry(), fixture_context()
        self.scope = Scope(world_id="world", trainer_id="trainer", history_id="history", branch_id="main",
                           build_sha256=self.registry.build_sha256)
        self.store = ProgramStore(self.path, mode="synthetic_fixture", receipt_reader=self.receipts.__getitem__)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def start(self, name="quest", family="marker", instance=0):
        program = fixture_plan(self.context, family=family, instance=instance)
        self.store.publish(program, self.registry, self.context)
        self.store.activate(name, digest(program), self.scope, self.context,
                            save_generation=0, save_head_sha256="0" * 64)
        return program

    def observed(self, name, program, *, pause=False, choice=0, result="success"):
        state = self.store.instance(name)
        node = program.nodes[state["node_id"]]
        seq = state["sequence"] + 1
        identity = digest([name, seq])
        receipt = ObservedReceipt(receipt_id=identity, authority="synthetic_fixture", scope=self.scope,
            instance_id=name, program_sha256=digest(program), sequence=seq,
            save_generation=seq, save_head_sha256=digest(["save", name, seq]), node_id=node.id,
            event="pause" if pause else node.op, result="cancelled" if pause else result,
            choice_id=choice if node.op == "choice" and not pause else None)
        self.receipts[identity] = receipt
        return identity

    def test_immutable_packages_and_no_host_inventory(self):
        program = self.start()
        other = program.model_dump(mode="json")
        other["nodes"][0]["text"]["en"] = "Look at the water."
        with self.assertRaisesRegex(ValueError, "immutable_program_conflict"):
            self.store.publish(other, self.registry, self.context)
        self.assertNotIn("inventory", self.store.instance("quest"))

    def test_saved_receipts_mirror_once_after_lost_ack_and_restart(self):
        program = self.start()
        receipt = self.observed("quest", program)
        first = self.store.observe(receipt)
        self.assertEqual(first["node_id"], 1)
        self.store.close()
        self.store = ProgramStore(self.path, mode="synthetic_fixture", receipt_reader=self.receipts.__getitem__)
        self.assertEqual(first, self.store.observe(receipt))
        self.assertEqual(self.store.stats()["retained_receipts"], 1)

    def test_cancel_and_unavailable_keep_node_without_claimed_completion(self):
        program = self.start()
        self.store.observe(self.observed("quest", program, pause=True))
        self.assertEqual(self.store.instance("quest")["node_id"], 0)
        self.store.observe(self.observed("quest", program, result="unavailable"))
        self.assertEqual(self.store.instance("quest")["node_id"], 0)
        self.assertEqual(self.store.instance("quest")["outcomes"], [])

    def test_replaying_an_old_saved_receipt_cannot_expose_future_progress(self):
        program = self.start()
        first_receipt = self.observed("quest", program)
        first = self.store.observe(first_receipt)
        later = self.store.observe(self.observed("quest", program))
        self.assertNotEqual(first["node_id"], later["node_id"])
        self.assertEqual(self.store.observe(first_receipt), first)
        self.assertEqual(self.store.at_saved_head("quest", scope=self.scope,
                                                save_head_sha256=first["save_head_sha256"]), first)
        self.assertEqual(self.store.instance("quest"), later)

    def test_wrong_branch_rollback_unsaved_and_foreign_authority_refused(self):
        program = self.start()
        identity = self.observed("quest", program)
        valid = self.receipts[identity].model_dump(mode="json")
        for edit in [lambda p: p["scope"].update(branch_id="copy"),
                     lambda p: p.update(saved=False), lambda p: p.update(authority="local_native_observation"),
                     lambda p: p.update(sequence=2), lambda p: p.update(node_id=1)]:
            bad = deepcopy(valid)
            edit(bad)
            self.receipts[identity] = bad
            with self.assertRaises(ValueError):
                self.store.observe(identity)
        self.receipts[identity] = valid
        self.store.observe(identity)
        second = self.observed("quest", program)
        bad = self.receipts[second].model_dump(mode="json")
        bad["save_generation"] = 0
        self.receipts[second] = bad
        with self.assertRaisesRegex(ValueError, "saved_generation_regressed"):
            self.store.observe(second)

    def test_two_active_capacity_archive_rehydrates_only_same_saved_branch(self):
        self.start("one", instance=1)
        self.start("two", instance=2)
        with self.assertRaisesRegex(ValueError, "resident_instance_capacity"):
            self.start("three", instance=3)
        self.store.archive("one", scope=self.scope, save_head_sha256="0" * 64)
        self.start("three", instance=3)
        with self.assertRaisesRegex(ValueError, "resident_instance_capacity"):
            self.store.rehydrate("one", scope=self.scope, save_generation=0, save_head_sha256="0" * 64)
        self.store.archive("three", scope=self.scope, save_head_sha256="0" * 64)
        wrong = parse(Scope, {**self.scope.model_dump(mode="json"), "branch_id": "old"})
        with self.assertRaisesRegex(ValueError, "rehydration_head_mismatch"):
            self.store.rehydrate("one", scope=wrong, save_generation=0, save_head_sha256="0" * 64)
        self.assertEqual(self.store.rehydrate("one", scope=self.scope, save_generation=0,
                                            save_head_sha256="0" * 64)["status"], "active")

    def test_native_store_needs_observer_and_cannot_reopen_fixture_mode(self):
        self.store.close()
        with self.assertRaisesRegex(ValueError, "store_mode_binding_mismatch"):
            ProgramStore(self.path, mode="native")
        self.store = ProgramStore(self.path, mode="synthetic_fixture")
        with self.assertRaisesRegex(ValueError, "native_observer_required"):
            self.store.observe("a" * 64)

    def test_512_interactions_64_completions_two_concurrent_instances_bounded_residency(self):
        interactions = 0
        for pair in range(32):
            programs = {f"quest:{2 * pair + i}": self.start(f"quest:{2 * pair + i}",
                family=FAMILIES[(2 * pair + i) % len(FAMILIES)], instance=2 * pair + i) for i in range(2)}
            self.assertEqual(self.store.stats()["active_instances"], 2)
            for name, program in programs.items():
                # Two deliberate cancellations per quest distinguish attempts
                # from effects and put this campaign beyond 512 interactions.
                for _ in range(3):
                    self.store.observe(self.observed(name, program, pause=True))
                    interactions += 1
                while self.store.instance(name)["status"] != "complete":
                    self.store.observe(self.observed(name, program, choice=pair % 2))
                    interactions += 1
                    self.assertLessEqual(self.store.stats()["resident_recent"], 32)
        stats = self.store.stats()
        self.assertGreaterEqual(interactions, 512)
        self.assertEqual(stats["retained_receipts"], interactions)
        self.assertEqual(stats["completed_instances"], 64)
        self.assertEqual(stats["active_instances"], 0)
        self.assertEqual(stats["resident_recent"], 0)
        # A duplicate old receipt cannot reopen history or replay an effect.
        receipt = next(iter(self.receipts))
        self.store.observe(receipt)
        self.assertEqual(self.store.stats(), stats)


if __name__ == "__main__":
    unittest.main()
