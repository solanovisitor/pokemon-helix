"""Renewable local proposals; fixture receipts are never native proof."""
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.messages import HumanMessage

from game_agents.npc_personality import PersonalityCatalog
from game_agents.quest_offer_director import LocalOfferDirector, OfferTrigger, ProgressEvidence
from game_agents.quest_program import admit, digest, fixture_plan, fixture_registry, structure_signature
from game_agents.quest_program_producer import (
    DeepAgentQuestProducer, ProducedProgram, ProjectionRules, trainer_admission_context,
)
from game_agents.trainer_context import Preference
from tests.test_quest_program_producer import OfflinePlanner, trainer
from tests.test_trainer_game_context import context, event, inventory

FAMILIES = {"exploration": "marker", "research": "sensor", "care": "care_choice",
            "combat": "care_training", "novelty": "application_choice", "challenge": "replay_training"}


class StylePlanner(OfflinePlanner):
    def _generate(self, messages, *args, **kwargs):
        payload = json.loads(next(m.content for m in messages if isinstance(m, HumanMessage)))
        self._family = FAMILIES[payload["intent"]["preferred_styles"][0]]
        return super()._generate(messages, *args, **kwargs)


class FixtureProducer:
    def __init__(self):
        self.calls = []
        self.forced = None

    def produce(self, request, ctx, registry, rules, *, npc_id, intent):
        self.calls.append(intent)
        projected = trainer_admission_context(ctx, registry, rules, intent=intent, npc_id=npc_id)
        family = self.forced or FAMILIES[intent.preferred_styles[0]]
        if intent.task == "followup":
            family = "care_choice" if intent.observed_outcomes == ("installation",) else "replay_training"
        program = fixture_plan(projected, family=family, instance=len(self.calls), registry=registry)
        return ProducedProgram(program=program, admission=admit(program, registry, projected),
            request_sha256=digest(request), npc_id=npc_id, model_id="fixture/director-test",
            source="offline_sdk_fixture", structure_sha256=structure_signature(program))


class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = fixture_registry()
        self.rules = ProjectionRules(item_resources={"medium": 13})
        self.ctx = trainer(self.registry)
        self.producer = FixtureProducer()
        self.receipts = {}

    def director(self, **updates):
        return LocalOfferDirector(self.root / "offers.sqlite3", producer=self.producer,
            registry=self.registry, projection_rules=self.rules, progress_reader=self.receipts.get, **updates)

    def trigger(self, n=1):
        return OfferTrigger(trigger_id=f"request:{n}", kind="requested")

    def evidence(self, offer, *, complete=True, head=None):
        program = offer.proposal.program
        nodes = tuple(n.id for n in program.nodes if n.op != "choice") if complete else (0,)
        value = ProgressEvidence(evidence_id=digest({"offer": offer.offer_id, "complete": complete}),
            authority="synthetic_fixture", history_scope=self.ctx.provenance.history_scope,
            build_sha256=self.registry.build_sha256, program_sha256=digest(program),
            save_head_sha256=head or self.ctx.provenance.save_head_sha256,
            save_generation=self.ctx.provenance.save_generation, completed_nodes=nodes,
            receipt_ids=(digest(offer.offer_id),), outcome=program.nodes[-1].outcome if complete else "none",
            complete=complete)
        self.receipts[value.evidence_id] = value
        return value.evidence_id

    def test_real_sdk_director_produces_three_distinct_typed_offers_without_network(self):
        model = StylePlanner()
        catalog = PersonalityCatalog.create(self.root / "personalities.json", world_id="fixture", seed=99)
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden")):
            self.producer = DeepAgentQuestProducer(self.root / "planner.sqlite3", chat_model=model,
                model_id=model.model_name, personality_catalog=catalog)
            director = self.director()
            result = director.replenish(self.ctx, trigger=self.trigger())
        self.assertEqual(result.attempts, 3)
        self.assertEqual(len(model._calls), 6)
        offers = director.available(self.ctx)
        self.assertEqual(len({o.proposal.structure_sha256 for o in offers}), 3)
        self.assertEqual({o.style for o in offers}, {"exploration", "research", "care"})

    def test_event_and_daily_jobs_idempotent_and_raw_deltas_cannot_trigger(self):
        director = self.director()
        first = director.replenish(self.ctx, trigger=self.trigger())
        self.assertEqual(director.replenish(self.ctx, trigger=self.trigger()), first)
        self.assertEqual(len(self.producer.calls), 3)
        with self.assertRaisesRegex(ValueError, "trigger_requires_observed_event"):
            director.replenish(self.ctx, trigger=OfferTrigger(trigger_id="event", kind="event", event_id="missing"))
        actual = event(provenance=self.ctx.provenance, event_id="installation:1")
        with_event = context(**{**self.ctx.model_dump(), "recent_events": (actual,)})
        result = director.replenish(with_event, trigger=OfferTrigger(trigger_id="event1", kind="event", event_id=actual.event_id))
        self.assertEqual(result.attempts, 0)
        self.assertEqual(result, director.replenish(with_event, trigger=OfferTrigger(trigger_id="event2", kind="event", event_id=actual.event_id)))
        day = self.ctx.provenance.observed_at // 86400
        director.replenish(self.ctx, trigger=OfferTrigger(trigger_id="daily", kind="daily", utc_day=day))
        with self.assertRaisesRegex(ValueError, "daily_trigger_clock_mismatch"):
            director.replenish(self.ctx, trigger=OfferTrigger(trigger_id="future", kind="daily", utc_day=day+1))

    def test_duplicate_topology_ignores_rephrasing_and_is_bounded(self):
        self.producer.forced = "marker"
        director = self.director()
        result = director.replenish(self.ctx, trigger=self.trigger())
        self.assertEqual((len(result.offer_ids), result.attempts, result.duplicates), (1, 6, 5))
        offered = director.available(self.ctx)[0]
        director.select(self.ctx, offered.offer_id, decision="decline")
        resumed = self.director().replenish(self.ctx, trigger=self.trigger(2), allow_repeats=True)
        self.assertTrue(resumed.unavailable)
        self.assertEqual(resumed.duplicates, 6)  # installations cannot be renewable rewards

    def test_resource_change_expires_only_unaccepted_offer_and_preferences_correct_ranking(self):
        director = self.director()
        director.replenish(self.ctx, trigger=self.trigger())
        accepted = director.select(self.ctx, director.available(self.ctx)[0].offer_id, decision="accept")
        director.correct_preference(self.ctx, key="care", weight=2, revision=1)
        self.assertEqual(director.available(self.ctx)[0].style, "care")
        director.correct_preference(self.ctx, key="care", weight=-2, revision=2)
        self.assertEqual(director.available(self.ctx)[0].style, "research")
        depleted = trainer(self.registry, revision=2, quantity=0)
        self.assertEqual([o.style for o in director.available(depleted)], ["care"])
        self.assertEqual(director.stats(depleted), {"accepted": 1, "offered": 1, "obsolete": 1})
        self.assertEqual(director._read(accepted.offer_id, digest(self.ctx.provenance.history_scope)).proposal, accepted.proposal)
        with self.assertRaisesRegex(ValueError, "director_context_regressed"):
            director.available(self.ctx)

    def test_two_accepted_limit_and_observed_completion_frees_capacity(self):
        director = self.director()
        director.replenish(self.ctx, trigger=self.trigger())
        offers = director.available(self.ctx)
        for offer in offers[:2]:
            director.select(self.ctx, offer.offer_id, decision="accept")
        with self.assertRaisesRegex(ValueError, "accepted_offer_capacity"):
            director.select(self.ctx, offers[2].offer_id, decision="accept")
        with self.assertRaisesRegex(ValueError, "progress_current_head_mismatch"):
            director.complete(self.ctx, offers[0].offer_id, evidence_id=self.evidence(offers[0], head="0"*64))
        director.complete(self.ctx, offers[0].offer_id, evidence_id=self.evidence(offers[0]))
        director.select(self.ctx, offers[2].offer_id, decision="accept")

    def test_negotiation_preserves_pin_and_completed_effects_and_refuses_native_replace(self):
        director = self.director()
        director.replenish(self.ctx, trigger=self.trigger())
        parent = director.select(self.ctx, director.available(self.ctx)[0].offer_id, decision="accept")
        receipt = self.evidence(parent)
        successor = director.successor(self.ctx, parent.offer_id, request_id="negotiation:1", evidence_id=receipt,
            goal="Use less material and avoid combat.", preference="care", resource_limits={"medium": 0})
        self.assertEqual(successor.status, "successor_pending")
        self.assertEqual(successor.parent_offer_id, parent.offer_id)
        self.assertEqual(successor.retained_receipt_ids, self.receipts[receipt].receipt_ids)
        self.assertEqual(self.producer.calls[-1].resource_limits, {"medium": 0})
        self.assertEqual(self.producer.calls[-1].forbidden_actions, ((5, (0,)),))
        self.assertNotEqual(successor.proposal.structure_sha256, parent.proposal.structure_sha256)
        self.assertEqual(director._read(parent.offer_id, digest(parent.history_scope)).proposal, parent.proposal)
        with self.assertRaisesRegex(ValueError, "native_successor_activation_unqualified"):
            director.activate_successor(successor.offer_id)
        self.producer.forced = "marker"
        with self.assertRaisesRegex(ValueError, "mechanical_change|retained_effect"):
            director.successor(self.ctx, parent.offer_id, request_id="negotiate-repeat", evidence_id=receipt,
                goal="Keep the completed installation.", preference="exploration")

    def test_observed_outcome_produces_causal_different_followups(self):
        director = self.director()
        director.replenish(self.ctx, trigger=self.trigger())
        offers = director.available(self.ctx)
        followups = []
        for parent in (offers[0], offers[2]):
            director.select(self.ctx, parent.offer_id, decision="accept")
            receipt = self.evidence(parent)
            director.complete(self.ctx, parent.offer_id, evidence_id=receipt)
            followups.append(director.successor(self.ctx, parent.offer_id, request_id="followup:"+parent.style,
                evidence_id=receipt, goal="Choose a useful next project after the observed outcome.", task="followup"))
        self.assertNotEqual(followups[0].proposal.structure_sha256, followups[1].proposal.structure_sha256)
        self.assertEqual({c.observed_outcomes for c in self.producer.calls if c.task == "followup"}, {("installation",), ("care",)})

    def test_campaign_archive_has_no_lifetime_instance_cap(self):
        self.producer.forced = "care_choice"
        director = self.director(target_offers=1, max_attempts=1)
        for number in range(70):
            result = director.replenish(self.ctx, trigger=self.trigger(number), allow_repeats=True)
            offer = director.available(self.ctx)[0]
            self.assertEqual(offer.repeated_method, number > 0)
            director.select(self.ctx, offer.offer_id, decision="accept")
            director.complete(self.ctx, offer.offer_id, evidence_id=self.evidence(offer))
        self.assertEqual(self.director(target_offers=1, max_attempts=1).stats(self.ctx), {"completed": 70})

    def test_new_incarnation_restarts_revision_and_expires_unsaved_proposals(self):
        director = self.director()
        old = trainer(self.registry, revision=100)
        director.replenish(old, trigger=self.trigger())
        resumed = context(**{**self.ctx.model_dump(), "provenance":
            self.ctx.provenance.model_copy(update={"native_epoch": 2})})
        self.assertEqual(director.available(resumed), ())
        self.assertEqual(director.stats(resumed), {"obsolete": 3})

    def test_private_and_unseen_preferences_never_rank_another_npcs_offers(self):
        private = event(provenance=self.ctx.provenance, event_id="ivo:private",
                        knowledge_scope="npc_local", npc_id="ivo")
        observed = context(**{**self.ctx.model_dump(), "recent_events": (private,), "preferences": (
            Preference(key="care", weight=2, source="explicit", knowledge_scope="npc_local", npc_id="ivo"),
            Preference(key="combat", weight=2, source="inferred", evidence_event_ids=(private.event_id,)),
            Preference(key="challenge", weight=2, source="inferred", evidence_event_ids=("unseen",)),
        )})
        director = self.director(target_offers=1)
        first = director.replenish(observed, trigger=self.trigger(), npc_id="ivo")
        second = director.replenish(observed, trigger=self.trigger(), npc_id="ada")
        self.assertNotEqual(first.trigger_sha256, second.trigger_sha256)
        self.assertEqual(director.available(observed, npc_id="ivo")[0].style, "care")
        self.assertEqual(director.available(observed, npc_id="ada")[0].style, "exploration")
        self.assertTrue(set(first.offer_ids).isdisjoint(second.offer_ids))
        self.assertTrue(all(o.proposal.npc_id == "ada" for o in director.available(observed, npc_id="ada")))
        self.assertEqual(director.available(observed), ())

    def test_request_binding_and_daily_replay_cannot_return_obsolete_offers(self):
        director = self.director()
        director.replenish(self.ctx, trigger=self.trigger())
        with self.assertRaisesRegex(ValueError, "director_trigger_binding_changed"):
            director.replenish(self.ctx, trigger=self.trigger(), allow_repeats=True)
        day = self.ctx.provenance.observed_at // 86400
        trigger = OfferTrigger(trigger_id="daily", kind="daily", utc_day=day)
        first = director.replenish(self.ctx, trigger=trigger)
        depleted = trainer(self.registry, revision=2, quantity=0)
        replay = director.replenish(depleted, trigger=trigger)
        self.assertEqual(len(first.offer_ids), 3)
        self.assertEqual(len(replay.offer_ids), 1)
        self.assertEqual(director.available(depleted)[0].style, "care")

    def test_trigger_identity_is_bound_to_loaded_save_and_native_incarnation(self):
        director = self.director(target_offers=1)
        first = director.replenish(self.ctx, trigger=self.trigger())
        resumed = context(**{**self.ctx.model_dump(), "provenance": self.ctx.provenance.model_copy(
            update={"native_epoch": 2, "save_head_sha256": "9" * 64})})
        second = director.replenish(resumed, trigger=self.trigger())
        self.assertNotEqual(first.trigger_sha256, second.trigger_sha256)
        self.assertTrue(set(first.offer_ids).isdisjoint(second.offer_ids))


if __name__ == "__main__":
    unittest.main()
