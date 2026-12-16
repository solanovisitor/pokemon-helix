"""Independent adversarial coordinator review; synthetic host data only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
import warnings

from game_agents import quest_coordinator as q


def data(value):
    return value.model_dump(mode="json")


class IndependentCoordinatorReview(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "review.sqlite3"
        self.store = q.QuestCoordinator(self.path)
        self.addCleanup(self.store.close)
        self.scope = q.Scope(world_id="review-world", player_id="review-player",
                             save_history_id="review-history", branch_id="original")
        self.store.publish_fixture_context(q.fixture_context(self.scope.world_id))
        self.store.create_instance("review-instance", self.scope, q.FixtureEnvironment(
            save_anchor=q.digest("review-save"), individual_id="review-companion",
            individual_sha256=q.digest("review-individual")))
        self.sequence = 0

    def packet(self, role="observer"):
        state = self.store.instance("review-instance")
        context = self.store.context(self.scope.world_id)
        self.sequence += 1
        packet = self.store.ask_user_question(q.TurnRequest(
            run_id=f"review-turn-{self.sequence}", instance_id=state.instance_id, scope=self.scope,
            npc_role=role, expected_revision=state.progress.revision,
            context_version=context.context_version, context_sha256=q.digest(data(context)),
            environment_sha256=q.digest(data(state.environment)), session="review-session", epoch=0,
            sequence=self.sequence))
        self.store.acknowledge_presentation(packet.run_id, q.digest(data(packet)), self.scope)
        return packet

    def event(self, packet, choice, event_id=None):
        return q.PlayerEvent(event_id=event_id or f"event:{packet.run_id}", instance_id=packet.instance_id,
            scope=packet.scope, expected_revision=packet.expected_revision,
            context_version=packet.context_version, context_sha256=packet.context_sha256,
            environment_sha256=packet.environment_sha256, prompt_id=packet.prompt_id,
            packet_sha256=q.digest(data(packet)), choice_id=choice,
            session="review-session", epoch=0, sequence=int(packet.run_id.rsplit("-", 1)[1]))

    def prepared(self):
        self.store.choose(self.event(self.packet(), "interest_sheltered"))
        old = self.store.instance("review-instance").environment
        self.store.update_fixture_environment("review-instance", data(old) | {
            "location": "mira", "environment_revision": old.environment_revision + 1})
        self.store.choose(self.event(self.packet("researcher"), "use_plan"))
        self.store.choose(self.event(self.packet("researcher"), "predict_stable"))
        return self.packet("researcher")

    def test_distinct_concurrent_events_can_commit_one_medium_only(self):
        packet = self.prepared()
        candidates = [self.event(packet, "run_assay", name) for name in ("race-a", "race-b")]

        def choose(event):
            store = q.QuestCoordinator(self.path)
            try:
                try:
                    return store.choose(event)
                except q.CoordinatorError as error:
                    return {"refused": str(error)}
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(choose, candidates))
        self.assertEqual(sum(result.get("consumed_medium", 0) for result in results), 1)
        self.assertEqual(sum(result.get("refused") == "stale_revision" for result in results), 1)
        state = self.store.instance("review-instance")
        self.assertEqual((state.environment.medium, state.progress.status), (0, "completed"))
        self.assertEqual(self.store._db.execute(
            "SELECT count(*) FROM events WHERE id IN ('race-a','race-b')").fetchone()[0], 1)

    def test_old_exact_receipt_cannot_resolve_a_new_pending_question(self):
        event = self.event(self.prepared(), "run_assay")
        original = self.store.choose(event)
        packet = self.packet("researcher")
        waiting = self.store.pending("review-instance")
        state = self.store.instance("review-instance")
        self.assertEqual(self.store.choose(event), original)
        self.assertEqual(self.store.pending("review-instance"), waiting)
        self.assertEqual(self.store.instance("review-instance"), state)
        self.assertEqual(self.store.choose(self.event(packet, "review_notes"))["consumed_medium"], 0)

    def test_constructed_model_cannot_bypass_scalar_or_scope_validation(self):
        event = self.event(self.packet(), "interest_sheltered")
        before = self.store.instance("review-instance")
        for changes in ({"expected_revision": True}, {"sequence": "1"},
                        {"scope": data(self.scope) | {"player_id": "other-player"}},
                        {"origin": "model"}, {"choice_id": "run_assay"}):
            with self.subTest(changes=changes), warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                forged = event.model_copy(update=changes)
                with self.assertRaises(q.CoordinatorError):
                    self.store.choose(forged)
                self.assertEqual(self.store.instance("review-instance"), before)
                self.assertIsNotNone(self.store.pending("review-instance"))

    def test_duplicate_event_payload_conflict_preserves_new_pending_question(self):
        first = self.event(self.packet(), "interest_sheltered")
        self.store.choose(first)
        second_packet = self.packet()
        second = self.event(second_packet, "interest_exposed", first.event_id)
        before = self.store.instance("review-instance")
        waiting = self.store.pending("review-instance")
        with self.assertRaisesRegex(q.CoordinatorError, "event_conflict"):
            self.store.choose(second)
        self.assertEqual(self.store.instance("review-instance"), before)
        self.assertEqual(self.store.pending("review-instance"), waiting)


if __name__ == "__main__":
    unittest.main()
