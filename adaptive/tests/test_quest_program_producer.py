"""Actual Deep Agents SDK and typed tools using an offline injected model."""
from copy import deepcopy
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from game_agents.npc_personality import PersonalityCatalog
from game_agents.quest_program import AdmissionContext, CapabilityRegistry, fixture_plan, fixture_registry, parse
from game_agents.quest_program_producer import (
    CompletedActionRule, DeepAgentQuestProducer, PlannerIntent, ProjectionRules, trainer_admission_context,
)
from game_agents.trainer_context import Progress
from tests.test_trainer_game_context import context, event, inventory, provenance


def trainer(registry, *, revision=1, quantity=2):
    return context(provenance=provenance(build_sha256=registry.build_sha256,
        capability_manifest_sha256=registry.sha256, revision=revision), inventory=inventory(quantity),
        progress=Progress(equipment=("reader", "training_unlocked", "hp_station", "pp_station")))


class OfflinePlanner(BaseChatModel):
    model_name: str = "fixture/quest-planner"
    max_retries: int = 0
    _calls: list = PrivateAttr(default_factory=list)
    _family: str = PrivateAttr(default="marker")
    _forbidden: bool = PrivateAttr(default=False)
    _loop: bool = PrivateAttr(default=False)
    _generated: bool = PrivateAttr(default=False)

    @property
    def _llm_type(self):
        return "helix-program-fixture"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._calls.append((deepcopy(messages), deepcopy(kwargs)))
        if self._forbidden:
            call = {"name": "read_file", "args": {"file_path": "/private"}, "id": "forged"}
        elif self._loop or not isinstance(messages[-1], ToolMessage):
            call = {"name": "read_trainer_inventory", "args": {"item_ids": [13]}, "id": "read-items"}
        else:
            payload = json.loads(next(m.content for m in messages if isinstance(m, HumanMessage)))
            projected = parse(AdmissionContext, payload["admission"])
            catalog = parse(CapabilityRegistry, payload["capabilities"])
            program = fixture_plan(projected, family=self._family, registry=catalog)
            if self._generated:
                program = program.model_copy(update={"origin": "generated"})
            call = {"name": "QuestProgram", "args": program.model_dump(mode="json"), "id": "program"}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=[call]))])


class QuestProducerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.registry = fixture_registry()
        self.rules = ProjectionRules(item_resources={"medium": 13})
        self.catalog = PersonalityCatalog.create(self.root / "personalities.json", world_id="fixture", seed=20260922)
        self.model = OfflinePlanner()

    def producer(self, **updates):
        return DeepAgentQuestProducer(self.root / "planner.sqlite3", chat_model=self.model,
            model_id=self.model.model_name, personality_catalog=self.catalog, **updates)

    def test_real_sdk_tool_context_structured_graph_and_independent_admission(self):
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden")):
            producer = self.producer()
            result = producer.produce("request:1", trainer(self.registry), self.registry, self.rules)
        self.assertEqual(len(self.model._calls), 2)
        self.assertEqual(result.admission.mode, "synthetic_fixture")
        self.assertEqual(result.source, "offline_sdk_fixture")
        messages, config = self.model._calls[-1]
        self.assertEqual(config["max_tokens"], 6144)
        tool = next(m for m in messages if isinstance(m, ToolMessage))
        self.assertEqual(json.loads(tool.content)["items"], [{"item_id": 13, "quantity": 2}])
        first = json.loads(next(m.content for m in messages if isinstance(m, HumanMessage)))
        self.assertEqual(first["gameplay_authority"], "none")
        self.assertIn("Expression-only personality", messages[0].content)

    def test_same_graph_shared_by_roles_and_replay_survives_restart(self):
        producer = self.producer()
        hashes = set()
        for index, npc in enumerate(("ivo", "reception", "geneticist", "nursery", "mira", "ada")):
            result = producer.produce(f"request:{index}", trainer(self.registry), self.registry, self.rules, npc_id=npc)
            payload = json.loads(next(m.content for m in self.model._calls[-1][0] if isinstance(m, HumanMessage)))
            hashes.add(payload["personality_sha256"])
        self.assertEqual(len(hashes), 6)
        calls = len(self.model._calls)
        self.assertEqual(self.producer().produce("request:5", trainer(self.registry), self.registry, self.rules, npc_id="ada"), result)
        self.assertEqual(len(self.model._calls), calls)

    def test_request_rebinding_stale_context_and_unknown_attempt_do_not_retry(self):
        producer = self.producer()
        producer.produce("first", trainer(self.registry), self.registry, self.rules)
        with self.assertRaisesRegex(ValueError, "planner_request_rebinding"):
            producer.produce("first", trainer(self.registry, quantity=1), self.registry, self.rules)
        producer.produce("newer", trainer(self.registry, revision=2), self.registry, self.rules)
        with self.assertRaisesRegex(ValueError, "planner_stale_context"):
            producer.produce("older", trainer(self.registry), self.registry, self.rules)
        self.model._forbidden = True
        with self.assertRaisesRegex(ValueError, "planner_outcome_unknown"):
            producer.produce("unknown", trainer(self.registry, revision=2), self.registry, self.rules)
        calls = len(self.model._calls)
        with self.assertRaisesRegex(ValueError, "planner_outcome_unknown"):
            self.producer().produce("unknown", trainer(self.registry, revision=2), self.registry, self.rules)
        self.assertEqual(len(self.model._calls), calls)

    def test_model_call_budget_is_enforced_by_actual_sdk(self):
        self.model._loop = True
        with self.assertRaisesRegex(ValueError, "planner_outcome_unknown"):
            self.producer().produce("loop", trainer(self.registry), self.registry, self.rules)
        self.assertEqual(len(self.model._calls), 4)

    def test_inventory_limits_change_feasibility_and_cannot_make_missing_domain_zero(self):
        base = trainer(self.registry)
        limited = trainer_admission_context(base, self.registry, self.rules,
                                            intent=PlannerIntent(resource_limits={"medium": 0}))
        self.assertEqual(limited.resources, {"medium": 0})
        unavailable = context(provenance=base.provenance, inventory=None, unavailable_domains=("inventory", "jev"))
        self.assertEqual(trainer_admission_context(unavailable, self.registry, self.rules).resources, {})

    def test_retained_effect_must_not_be_executed_again(self):
        intent = PlannerIntent(task="negotiate", retained_program_sha256="a" * 64,
            retained_effect_receipts=("b" * 64,), forbidden_actions=((5, (0,)),))
        with self.assertRaisesRegex(ValueError, "planner_outcome_unknown"):
            self.producer().produce("duplicate-effect", trainer(self.registry), self.registry, self.rules, intent=intent)

    def test_external_mode_requires_explicit_gate_and_persisted_budget(self):
        with self.assertRaisesRegex(ValueError, "external_planner_budget_gate_required"):
            self.producer(mode="external")
        self.assertEqual(self.model._calls, [])

    def test_explicit_external_budget_persists_and_publication_gate_covers_replay(self):
        phases = []
        revoked = False
        def gate(phase, binding):
            phases.append(phase)
            if revoked:
                raise ValueError("external_gate_revoked")
        self.model._generated = True
        producer = self.producer(mode="external", external_gate=gate, max_external_attempts=1)
        result = producer.produce("external:first", trainer(self.registry), self.registry, self.rules)
        self.assertEqual(result.source, "external_sdk_candidate")
        self.assertEqual(phases, ["dispatch", "publication"])
        restarted = self.producer(mode="external", external_gate=gate, max_external_attempts=1)
        with self.assertRaisesRegex(ValueError, "external_planner_budget_exhausted"):
            restarted.produce("external:second", trainer(self.registry), self.registry, self.rules)
        self.assertEqual(len(self.model._calls), 2)
        revoked = True
        with self.assertRaisesRegex(ValueError, "external_gate_revoked"):
            restarted.produce("external:first", trainer(self.registry), self.registry, self.rules)
        self.assertEqual(len(self.model._calls), 2)

    def test_new_native_incarnation_can_restart_sequence_without_reusing_request(self):
        producer = self.producer()
        older = trainer(self.registry, revision=100)
        producer.produce("old-incarnation", older, self.registry, self.rules)
        resumed = trainer(self.registry)
        resumed = context(**{**resumed.model_dump(), "provenance":
            resumed.provenance.model_copy(update={"native_epoch": 2})})
        result = producer.produce("new-incarnation", resumed, self.registry, self.rules)
        self.assertEqual(result.source, "offline_sdk_fixture")
        self.assertEqual(len(self.model._calls), 4)
        with self.assertRaisesRegex(ValueError, "planner_request_rebinding"):
            producer.produce("old-incarnation", resumed, self.registry, self.rules)

    def test_prompt_upgrade_preserves_spending_and_unknown_request_tombstones(self):
        self.model._forbidden = True
        settings = dict(mode="external", external_gate=lambda *args: None, max_external_attempts=1)
        producer = self.producer(**settings)
        with self.assertRaisesRegex(ValueError, "planner_outcome_unknown"):
            producer.produce("uncertain", trainer(self.registry), self.registry, self.rules)
        with sqlite3.connect(producer.path) as db:
            config = json.loads(db.execute("SELECT value FROM planner_settings WHERE key='config'").fetchone()[0])
            config["prompt"] = "helix-shared-program-planner-v1"
            from game_agents.quest_program import canonical
            db.execute("UPDATE planner_settings SET value=? WHERE key='config'", (canonical(config),))
            before = db.execute("SELECT * FROM planner_requests").fetchall()
        restarted = self.producer(**settings)
        with sqlite3.connect(producer.path) as db:
            self.assertEqual(db.execute("SELECT * FROM planner_requests").fetchall(), before)
            self.assertEqual(db.execute("SELECT value FROM planner_settings WHERE key='external_started'").fetchone()[0], "1")
        with self.assertRaisesRegex(ValueError, "external_planner_budget_exhausted"):
            restarted.produce("another", trainer(self.registry), self.registry, self.rules)
        self.assertEqual(len(self.model._calls), 1)
        producer.close()
        restarted.close()

    def test_action_prerequisite_requires_actual_action_and_exact_instance(self):
        base = trainer(self.registry)
        rules = ProjectionRules(completed_action_facts={"verified_action":
            CompletedActionRule(action_id="node:1", quest_instance_id="instance:1")})
        for kind, phase, instance, expected in (
            ("action", "completed", "instance:1", True),
            ("action", "completed", "instance:2", False),
            ("action", "cancelled", "instance:1", False),
            ("choice", "completed", "instance:1", False),
            ("acceptance", "completed", "instance:1", False),
            ("state_delta", "observed", "instance:1", False),
        ):
            observed = event(provenance=base.provenance, action_id="node:1", kind=kind,
                             phase=phase, quest_instance_id=instance)
            ctx = context(**{**base.model_dump(), "recent_events": (observed,)})
            self.assertEqual("verified_action" in trainer_admission_context(ctx, self.registry, rules).facts,
                             expected, (kind, phase, instance))


if __name__ == "__main__":
    unittest.main()
