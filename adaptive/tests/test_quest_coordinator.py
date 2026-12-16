"""V19 host contract tests; these synthetic inputs are not native play evidence."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from game_agents.quest_coordinator import (
    Choice, CoordinatorError, FixtureEnvironment,
    QuestCoordinator, Scope, Text, WorldContextProjection, WorldFact,
    canonical, digest, fixture_context, fixture_definition, run_fixture_demo, verify_fixture_demo,
)


def data(value):
    return value.model_dump(mode="json")


class QuestCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.sqlite3"
        self.coordinator = QuestCoordinator(self.path)
        self.addCleanup(lambda: self.coordinator.close())
        self.context = fixture_context()
        self.coordinator.publish_fixture_context(self.context)
        self.scopes = {}
        self.sequences = {}
        for player in ("alice", "bob"):
            self.scopes[player] = Scope(world_id="fixture-world", player_id=player,
                save_history_id=player + "-history", branch_id="original")
            env = FixtureEnvironment(save_anchor=digest(player + "-save"),
                individual_id=player + "-companion", individual_sha256=digest(player + "-individual"))
            self.coordinator.create_instance(player, self.scopes[player], env)

    def instance(self, player="alice"):
        return self.coordinator.instance(player)

    def move(self, location, player="alice", **changes):
        env = data(self.instance(player).environment)
        env.update(location=location, environment_revision=env["environment_revision"] + 1, **changes)
        return self.coordinator.update_fixture_environment(player, env)

    def request(self, role="observer", player="alice", **changes):
        instance = self.instance(player)
        sequence = self.sequences.get(player, 0) + 1
        self.sequences[player] = sequence
        context = self.coordinator.context(instance.scope.world_id)
        return dict(origin="fixture_player", run_id=f"{player}-turn-{sequence}", instance_id=player,
            scope=data(instance.scope), npc_role=role, language="en",
            expected_revision=instance.progress.revision, context_version=context.context_version,
            context_sha256=digest(data(context)), environment_sha256=digest(data(instance.environment)),
            session=player + "-session", epoch=0, sequence=sequence) | changes

    def ask(self, role="observer", player="alice", *, acknowledge=True):
        packet = self.coordinator.ask_user_question(self.request(role, player))
        if acknowledge:
            self.coordinator.acknowledge_presentation(packet.run_id, digest(data(packet)), self.scopes[player])
        return packet

    def event(self, packet, choice_id, **changes):
        run = self.coordinator._run(packet.run_id)
        return dict(origin="fixture_player", event_id="event:" + packet.run_id,
            instance_id=packet.instance_id, scope=data(packet.scope),
            expected_revision=packet.expected_revision, context_version=packet.context_version,
            context_sha256=packet.context_sha256, environment_sha256=packet.environment_sha256,
            prompt_id=packet.prompt_id, packet_sha256=digest(data(packet)), choice_id=choice_id,
            session=run.request.session, epoch=run.request.epoch, sequence=run.request.sequence) | changes

    def choose(self, packet, choice_id):
        return self.coordinator.choose(self.event(packet, choice_id))

    def prepare_assay(self, player="alice", condition="sheltered", prediction="stable"):
        self.choose(self.ask(player=player), "interest_" + condition)
        self.move("mira", player)
        self.choose(self.ask("researcher", player), "use_plan")
        self.choose(self.ask("researcher", player), "predict_" + prediction)
        return self.ask("researcher", player)

    def knowledge(self, role="observer", player="alice"):
        return self.coordinator.read_npc_knowledge(player, role, scope=self.scopes[player])

    def test_three_roles_share_canonical_progress_without_cross_player_memory(self):
        before_bob = self.instance("bob")
        definition = self.instance().definition_sha256
        packet = self.ask()
        self.assertEqual(packet.tool, "ask_user_question")
        self.assertEqual([choice.label.en for choice in packet.choices],
                         ["Sheltered water", "Exposed water", "Maybe later"])
        self.assertEqual([choice.label.pt for choice in packet.choices],
                         ["Agua abrigada", "Agua exposta", "Mais tarde"])
        self.choose(packet, "interest_exposed")
        for role in ("researcher", "observer", "guide"):
            view = self.knowledge(role)
            self.assertEqual(view["interest"], "exposed")
            self.assertEqual(view["confirmed_facts"], [])
            self.assertEqual(view["definition_sha256"], definition)
        self.assertEqual(len(self.knowledge()["memory"]), 1)
        self.assertEqual(self.knowledge("researcher")["memory"], [])
        self.assertEqual(self.instance("bob"), before_bob)
        self.assertEqual(self.knowledge(player="bob")["memory"], [])
        self.assertEqual(self.instance("bob").definition_sha256, definition)
        with self.assertRaisesRegex(CoordinatorError, "scope_mismatch"):
            self.coordinator.read_npc_knowledge("bob", "observer", scope=self.scopes["alice"])

    def test_interview_intent_and_hypothesis_do_not_record_observation(self):
        packet = self.prepare_assay(condition="exposed", prediction="stable")
        instance = self.instance()
        self.assertEqual(instance.progress.status, "active")
        self.assertEqual(instance.progress.hypothesis, "stable")
        self.assertEqual(instance.progress.confirmed_facts, ())
        self.assertEqual(instance.environment.medium, 1)
        self.assertIn("one medium", packet.question.en)
        result = self.choose(packet, "run_assay")
        self.assertEqual(result["assay"]["values"], [46, 50, 54])
        self.assertFalse(result["assay"]["prediction_match"])
        self.assertEqual(result["consumed_medium"], 1)
        self.assertEqual(self.instance().progress.outcome, "sensitive")
        for role in ("researcher", "observer", "guide"):
            fact = self.knowledge(role)["confirmed_facts"][0]
            self.assertEqual(fact["kind"], "confirmed_fact")
            self.assertEqual(fact["evidence_id"], result["event_id"])

    def test_two_players_finish_different_conditions_without_effect_leakage(self):
        alice = self.prepare_assay()
        bob = self.prepare_assay("bob", "exposed", "sensitive")
        result_a = self.choose(alice, "run_assay")
        self.assertEqual(self.instance("bob").environment.medium, 1)
        self.assertEqual(self.instance("bob").progress.status, "active")
        result_b = self.choose(bob, "run_assay")
        self.assertEqual(result_a["assay"]["values"], [10, 11, 13])
        self.assertEqual(result_b["assay"]["values"], [46, 50, 54])
        self.assertNotEqual(result_a["scope"], result_b["scope"])
        self.assertEqual(self.instance().environment.medium, 0)
        self.assertEqual(self.instance("bob").environment.medium, 0)

    def test_one_prompt_yield_requires_display_acknowledgement(self):
        request = self.request()
        packet = self.coordinator.ask_user_question(request)
        self.assertEqual(self.coordinator.ask_user_question(request), packet)
        self.assertEqual(self.coordinator.pending("alice").delivery_status, "generated_unconfirmed")
        self.assertFalse(packet.allow_free_text)
        self.assertEqual(packet.cancel_button, "B")
        self.assertEqual(packet.after_delivery, "yield_until_player_input")
        with self.assertRaisesRegex(CoordinatorError, "no_presented_prompt"):
            self.choose(packet, "interest_sheltered")
        with self.assertRaisesRegex(CoordinatorError, "speaker_busy"):
            self.coordinator.ask_user_question(self.request())
        self.coordinator.acknowledge_presentation(packet.run_id, digest(data(packet)), self.scopes["alice"])
        self.choose(packet, "interest_sheltered")
        self.assertIsNone(self.coordinator.pending("alice"))
        self.assertEqual(self.coordinator._db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)

    def test_wait_and_restart_never_auto_select_or_advance(self):
        packet = self.ask()
        state = self.instance()
        raw = self.coordinator._db.execute("SELECT payload FROM conversations").fetchone()[0]
        for _ in range(5):
            self.assertEqual(self.coordinator.pending("alice").packet, packet)
        self.coordinator.close()
        self.coordinator = QuestCoordinator(self.path)
        self.assertEqual(self.coordinator.pending("alice").packet, packet)
        self.assertEqual(self.instance(), state)
        self.assertEqual(self.coordinator._db.execute("SELECT payload FROM conversations").fetchone()[0], raw)

    def test_cancel_and_resume_at_every_stage_preserve_medium(self):
        initial = self.instance()
        self.choose(self.ask(), "B")
        self.assertEqual(self.instance(), initial)
        self.choose(self.ask(), "interest_sheltered")
        self.move("mira")
        accepted = self.instance()
        self.choose(self.ask("researcher"), "leave")
        self.assertEqual(self.instance(), accepted)
        self.choose(self.ask("researcher"), "use_plan")
        self.choose(self.ask("researcher"), "predict_stable")
        prepared = self.instance()
        self.choose(self.ask("researcher"), "B")
        self.assertEqual(self.instance(), prepared)
        final = self.choose(self.ask("researcher"), "run_assay")
        self.assertEqual(final["consumed_medium"], 1)
        self.assertIsNone(final["next_prompt"])
        self.assertFalse(final["native_save_acknowledged"])

    def test_exact_replay_after_restart_or_context_change_is_idempotent(self):
        packet = self.prepare_assay()
        event = self.event(packet, "run_assay")
        result = self.coordinator.choose(event)
        self.coordinator.close()
        self.coordinator = QuestCoordinator(self.path)
        before = self.instance()
        self.coordinator.publish_fixture_context(data(self.context) | {
            "context_version": 1, "previous_sha256": digest(data(self.context)),
            "director_plan_ref": "fixture-plan-1", "confirmed_event_head": "fixture-head-1"})
        self.assertEqual(self.coordinator.choose(event), result)
        self.assertEqual(self.instance(), before)
        for change in ({"choice_id": "leave"}, {"scope": data(self.scopes["bob"])},
                       {"packet_sha256": "0" * 64}, {"event_id": "different-event"}):
            with self.subTest(change=change), self.assertRaises(CoordinatorError):
                self.coordinator.choose(event | change)
            self.assertEqual(self.instance(), before)

    def test_prompt_scope_revision_context_packet_and_sequence_are_bound(self):
        packet = self.ask()
        event = self.event(packet, "interest_sheltered")
        before = self.instance()
        invalid = (
            {"scope": data(self.scopes["bob"])}, {"expected_revision": 1},
            {"context_version": 1}, {"context_sha256": "0" * 64},
            {"environment_sha256": "0" * 64}, {"prompt_id": "different-prompt"},
            {"packet_sha256": "0" * 64}, {"session": "different-session"},
            {"epoch": 1}, {"sequence": 100}, {"choice_id": "run_assay"},
            {"origin": "model"}, {"expected_revision": True}, {"free_text": "do something"},
        )
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(CoordinatorError):
                self.coordinator.choose(event | change)
            self.assertEqual(self.instance(), before)
        self.assertEqual(self.coordinator.choose(event)["effect"], "interview_intent")

    def test_world_projection_is_append_only_and_invalidates_only_presentation(self):
        packet = self.prepare_assay()
        before = self.instance()
        fact = WorldFact(fact_id="fixture-probe", kind="confirmed_fact", evidence_id="fixture-observation",
            npc_scope=("observer",), text=Text(en="The test board is dry.", pt="A placa de teste esta seca."))
        projection = data(self.context) | {"context_version": 1,
            "previous_sha256": digest(data(self.context)), "facts": [data(fact)]}
        self.coordinator.publish_fixture_context(projection)
        self.assertEqual(self.instance(), before)
        self.assertIsNone(self.coordinator.pending("alice"))
        self.assertEqual(self.coordinator._run(packet.run_id).delivery_status, "stale")
        with self.assertRaisesRegex(CoordinatorError, "stale_context"):
            self.choose(packet, "run_assay")
        self.assertEqual(self.knowledge()["world_facts"], [data(fact)])
        self.assertEqual(self.knowledge("guide")["world_facts"], [])
        altered = deepcopy(projection)
        altered.update(context_version=2, previous_sha256=digest(projection), facts=[])
        with self.assertRaisesRegex(CoordinatorError, "fact_rewrite"):
            self.coordinator.publish_fixture_context(altered)
        self.assertEqual(self.choose(self.ask("researcher"), "run_assay")["consumed_medium"], 1)

    def test_context_version_replay_conflict_and_chain(self):
        self.assertEqual(self.coordinator.publish_fixture_context(self.context), digest(data(self.context)))
        with self.assertRaisesRegex(CoordinatorError, "context_conflict"):
            self.coordinator.publish_fixture_context(data(self.context) | {"director_plan_ref": "changed"})
        for update in ({"context_version": 2}, {"context_version": 1, "previous_sha256": "0" * 64}):
            with self.subTest(update=update), self.assertRaisesRegex(CoordinatorError, "context_chain"):
                self.coordinator.publish_fixture_context(data(self.context) | update)

    def test_assay_revalidates_save_individual_map_inventory_and_prerequisites(self):
        self.prepare_assay()
        good = data(self.instance().environment)
        bad_inputs = (
            ({"save_anchor": "0" * 64}, "save_mismatch"),
            ({"individual_id": "other-companion"}, "individual_unavailable"),
            ({"individual_sha256": "0" * 64}, "individual_unavailable"),
            ({"individual_occurrences": 2}, "individual_unavailable"),
            ({"individual_occurrences": 0}, "individual_unavailable"),
            ({"availability": "boxed"}, "individual_unavailable"),
            ({"availability": "fainted"}, "individual_unavailable"),
            ({"availability": "missing"}, "individual_unavailable"),
            ({"reader": False}, "inventory_unavailable"),
            ({"medium": 0}, "inventory_unavailable"),
            ({"field_guide": False}, "inventory_unavailable"),
        )
        for changes, message in bad_inputs:
            with self.subTest(changes=changes):
                self.coordinator.update_fixture_environment("alice", good | changes | {
                    "environment_revision": self.instance().environment.environment_revision + 1
                })
                # Reissue against the now-current snapshot to exercise immediate
                # effect validation as well as stale-prompt validation.
                packet = self.ask("researcher")
                before = self.instance()
                with self.assertRaisesRegex(CoordinatorError, message):
                    self.choose(packet, "run_assay")
                self.assertEqual(self.instance(), before)

    def test_location_or_inventory_changes_stale_an_already_presented_prompt(self):
        for changes in ({"location": "elsewhere"}, {"location": "mira", "medium": 0}):
            with self.subTest(changes=changes):
                if self.instance().progress.status == "offered":
                    packet = self.prepare_assay()
                else:
                    self.move("mira", medium=1)
                    packet = self.ask("researcher")
                self.move(**changes)
                before = self.instance()
                with self.assertRaisesRegex(CoordinatorError, "stale_environment"):
                    self.choose(packet, "run_assay")
                self.assertEqual(self.instance(), before)

    def test_receipt_failure_rolls_back_consumption_progress_and_conversation(self):
        packet = self.prepare_assay()
        event = self.event(packet, "run_assay")
        before = self.instance()
        run = self.coordinator.pending("alice")
        self.coordinator._db.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON events "
            "BEGIN SELECT RAISE(ABORT, 'fixture interruption'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.coordinator.choose(event)
        self.assertEqual(self.instance(), before)
        self.assertEqual(self.coordinator.pending("alice"), run)
        self.coordinator._db.execute("DROP TRIGGER fail_receipt")
        self.assertEqual(self.coordinator.choose(event)["consumed_medium"], 1)
        self.assertEqual(self.instance().environment.medium, 0)

    def test_concurrent_exact_event_delivery_has_one_transactional_effect(self):
        event = self.event(self.prepare_assay(), "run_assay")

        def worker():
            store = QuestCoordinator(self.path)
            try:
                return store.choose(event)
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = list(pool.map(lambda _: worker(), range(2)))
        self.assertEqual(a, b)
        self.assertEqual(self.instance().environment.medium, 0)
        self.assertEqual(self.coordinator._db.execute("SELECT count(*) FROM events WHERE "
            "instance='alice' AND id=?", (event["event_id"],)).fetchone()[0], 1)

    def test_explicit_checkpoint_rollback_and_copied_save_are_separate_histories(self):
        packet = self.prepare_assay()
        checkpoint = self.coordinator.save_fixture_checkpoint("alice", "before-assay")
        original_event = self.event(packet, "run_assay")
        self.coordinator.choose(original_event)
        completed = self.instance()
        rollback_scope = data(self.scopes["alice"]) | {"branch_id": "rollback"}
        rollback = self.coordinator.fork_fixture_branch("alice", "before-assay", "rollback", rollback_scope)
        self.scopes["rollback"] = rollback.scope
        self.assertEqual(rollback.environment.medium, 1)
        self.assertEqual(rollback.progress.status, "active")
        self.assertEqual(rollback.parent_checkpoint_sha256, checkpoint)
        self.assertEqual(self.knowledge("observer", "rollback")["memory"], [])
        with self.assertRaises(CoordinatorError):
            self.coordinator.choose(original_event | {"instance_id": "rollback", "scope": rollback_scope})
        self.choose(self.ask("researcher", "rollback"), "run_assay")
        self.assertEqual(self.instance(), completed)
        self.assertEqual(self.instance("rollback").environment.medium, 0)
        copied_scope = data(self.scopes["alice"]) | {"save_history_id": "explicit-copy", "player_id": "copy"}
        copy = self.coordinator.fork_fixture_branch("alice", "before-assay", "copy", copied_scope)
        self.assertEqual(copy.environment.medium, 1)
        self.assertEqual(self.instance(), completed)

    def test_completed_checkpoint_cannot_repeat_assay_and_cannot_replace_checkpoint(self):
        self.choose(self.prepare_assay(), "run_assay")
        self.coordinator.save_fixture_checkpoint("alice", "done")
        fork = self.coordinator.fork_fixture_branch("alice", "done", "after-reset",
            data(self.scopes["alice"]) | {"branch_id": "after-reset"})
        self.scopes["after-reset"] = fork.scope
        packet = self.ask("researcher", "after-reset")
        self.assertEqual({choice.id for choice in packet.choices}, {"review_notes", "leave"})
        self.assertEqual(self.choose(packet, "review_notes")["consumed_medium"], 0)
        self.move("ivo")
        with self.assertRaisesRegex(CoordinatorError, "checkpoint_conflict"):
            self.coordinator.save_fixture_checkpoint("alice", "done")

    def test_definition_is_immutable_shared_content_not_player_state(self):
        definition = fixture_definition()
        with self.assertRaises(ValueError):
            definition.title.en = "Changed"
        self.assertIsInstance(definition.npcs, tuple)
        exported = data(definition)
        self.assertFalse(set(exported) & {"player_id", "individual_id", "progress", "memory", "scope"})
        before = self.instance().definition_sha256
        self.choose(self.ask(), "interest_sheltered")
        self.assertEqual(self.instance().definition_sha256, before)
        self.assertEqual(self.coordinator._db.execute("SELECT count(*) FROM definitions").fetchone()[0], 1)

    def test_damaged_definition_or_instance_is_refused_without_regeneration(self):
        row = self.coordinator._db.execute("SELECT * FROM definitions").fetchone()
        altered = json.loads(row["payload"])
        altered["medium_cost"] = 2
        self.coordinator._db.execute("UPDATE definitions SET payload=?", (canonical(altered),))
        with self.assertRaisesRegex(CoordinatorError, "damaged_record"):
            self.instance()
        self.assertEqual(self.coordinator._db.execute("SELECT payload FROM definitions").fetchone()[0], canonical(altered))

    def test_fixed_copy_and_numeric_boundaries_reject_bad_inputs_generically(self):
        for words in ("Proceed", "Select this very long option"):
            with self.subTest(words=words), self.assertRaises(ValueError):
                Choice(id="bad", label=Text(en=words, pt="Mais tarde"))
        for value in ("X" * 33, "bad$control", "line one\nline two\nline three"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Text(en=value, pt="Mais tarde")
        with self.assertRaisesRegex(CoordinatorError, "invalid_input"):
            self.coordinator.ask_user_question(self.request() | {"sequence": True})
        with self.assertRaisesRegex(CoordinatorError, "invalid_input"):
            self.coordinator.update_fixture_environment("alice", data(self.instance().environment) | {"medium": True})
        with self.assertRaisesRegex(CoordinatorError, "invalid_input"):
            self.coordinator.publish_fixture_context(data(self.context) | {"private_profile": "not approved"})

    def test_turn_budget_and_stale_sequence_never_advance_the_quest(self):
        request = self.request()
        packet = self.coordinator.ask_user_question(request)
        self.coordinator.acknowledge_presentation(packet.run_id, digest(data(packet)), self.scopes["alice"])
        self.choose(packet, "B")
        with self.assertRaisesRegex(CoordinatorError, "stale_turn_sequence"):
            self.coordinator.ask_user_question(request | {"run_id": "different-id"})
        before = self.instance()
        with patch("game_agents.quest_coordinator.MAX_TURNS", 1):
            with self.assertRaisesRegex(CoordinatorError, "turn_budget"):
                self.coordinator.ask_user_question(self.request())
        self.assertEqual(self.instance(), before)

    def test_fixture_does_not_call_model_or_native_adapter(self):
        with patch("socket.socket", side_effect=AssertionError("fixture network forbidden")):
            result = self.choose(self.prepare_assay(), "run_assay")
        self.assertEqual(result["origin"], "synthetic_fixture")
        self.assertEqual(result["assay"]["model"], "helix-indicator-hill-v1")
        self.assertFalse(result["native_save_acknowledged"])

    def test_compare_again_requires_explicit_new_condition_and_yields(self):
        self.choose(self.ask(), "interest_sheltered")
        self.move("mira")
        packet = self.ask("researcher")
        self.assertEqual([choice.label.en for choice in packet.choices],
                         ["Use my plan", "Compare again", "Leave now"])
        result = self.choose(packet, "compare_again")
        self.assertIsNone(result["next_prompt"])
        self.assertEqual(self.instance().progress.interest, "none")
        self.assertEqual(self.instance().environment.medium, 1)
        self.choose(self.ask("researcher"), "interest_exposed")
        self.assertTrue(self.instance().progress.condition_confirmed)
        self.choose(self.ask("researcher"), "predict_sensitive")
        result = self.choose(self.ask("researcher"), "run_assay")
        self.assertEqual(result["assay"]["values"], [46, 50, 54])

    def test_full_demo_semantic_verification_keeps_retained_files_unchanged(self):
        output = Path(self.temp.name) / "demo"
        report = run_fixture_demo(output)
        before = {path.name: path.read_bytes() for path in output.iterdir()}
        self.assertEqual(verify_fixture_demo(output)["status"], "verified")
        self.assertEqual(before, {path.name: path.read_bytes() for path in output.iterdir()})
        self.assertEqual(report["provider_requests"], 0)
        self.assertEqual(report["consumed_medium_total"], 2)
        with self.assertRaises(FileExistsError):
            run_fixture_demo(output)

    def test_full_demo_rejects_rehashed_false_claims_and_changed_database(self):
        output = Path(self.temp.name) / "demo"
        original = run_fixture_demo(output)
        report = deepcopy(original)
        report["native_quest_played"] = True
        (output / "report.json").write_text(canonical(report))
        with self.assertRaisesRegex(CoordinatorError, "demo_semantic_mismatch"):
            verify_fixture_demo(output)
        (output / "report.json").write_text(canonical(original))
        database = sqlite3.connect(output / "fixture.sqlite3")
        database.execute("DELETE FROM events WHERE instance='bob'")
        database.commit()
        database.close()
        from hashlib import sha256
        original["database_sha256"] = sha256((output / "fixture.sqlite3").read_bytes()).hexdigest()
        (output / "report.json").write_text(canonical(original))
        with self.assertRaisesRegex(CoordinatorError, "demo_database_mismatch"):
            verify_fixture_demo(output)


if __name__ == "__main__":
    unittest.main()
