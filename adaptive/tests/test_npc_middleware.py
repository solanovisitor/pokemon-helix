"""Real installed Deep Agents graph; fake models and forbidden network only."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from game_agents.npc_middleware import (
    DeepAgentNpcResponder, NpcContextMiddleware, NpcMiddlewareContext,
    NpcPersonalityMiddleware, create_shared_npc_runtime,
)
from game_agents.npc_personality import PersonalityCatalog
from game_agents.player_context import (
    PlayerContextError, GROUNDING_TEXT, DIALOGUE_AUTHORITY, build_human_message, inspect_human_message, snapshot_for_event,
)
from tests.test_player_context import NOW, event


class OfflineModel(BaseChatModel):
    model_name: str = "fixture/npc"
    max_retries: int = 0
    _calls: list = PrivateAttr(default_factory=list)
    _tool_reply: bool = PrivateAttr(default=False)

    @property
    def _llm_type(self):
        return "helix-offline-test"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._calls.append((deepcopy(messages), deepcopy(kwargs)))
        if self._tool_reply:
            answer = AIMessage(content="", tool_calls=[{"name": "read_file", "args": {"file_path": "/private.txt"}, "id": "x"}])
        else:
            answer = AIMessage(content="Compare your observation with one clear prediction.")
        return ChatResult(generations=[ChatGeneration(message=answer)])


class NpcMiddlewareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog = PersonalityCatalog.create(self.root / "personalities.json", world_id="test-world", seed=20260921)
        self.model = OfflineModel()

    def snapshot(self, current, **updates):
        return snapshot_for_event(current, branch_id="main", revision=1, observed_at=NOW,
            personality_profile=self.catalog.select(current.npc_id), **updates)

    def runtime(self, **options):
        result = create_shared_npc_runtime(self.root / "runtime", chat_model=self.model, model_id=self.model.model_name,
            personality_catalog=self.catalog, clock=lambda: NOW, **options)
        self.addCleanup(result.close)
        return result

    def test_real_shared_sdk_middleware_injects_distinct_pinned_profiles_for_all_six_npcs(self):
        runtime = self.runtime()
        hashes = set()
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden")):
            for npc_id in ("ivo", "reception", "geneticist", "nursery", "mira", "ada"):
                current = event(npc_id=npc_id)
                response = runtime.invoke(current, self.snapshot(current))
                self.assertEqual(response["result"]["npc_id"], npc_id)
                messages, kwargs = self.model._calls[-1]
                self.assertIsInstance(messages[-1], HumanMessage)
                context = inspect_human_message(messages[-1])["context"]
                self.assertEqual(context["npc_personality"]["npc_id"], npc_id)
                self.assertNotIn("voice", context["npc_persona"])
                hashes.add(context["npc_personality"]["profile_sha256"])
                system = str(messages[0].content)
                self.assertIn(GROUNDING_TEXT, system)
                self.assertIn(DIALOGUE_AUTHORITY, system)
                self.assertIn(context["npc_personality"]["profile_sha256"], system)
                self.assertFalse(kwargs.get("tools"))
        self.assertEqual(len(hashes), 6)
        self.assertEqual(len(self.model._calls), 6)
        self.assertEqual(runtime.responder.context_middleware.model_calls, 6)
        self.assertFalse(any("Summarization" in name for name in runtime.responder.graph.get_graph().nodes))
        self.assertLessEqual(runtime.responder.registered_scaffolding_tools, {"read_file"})

    def test_additive_native_ids_preserve_four_existing_roles(self):
        from game_agents.personas import NPC_IDS
        from game_agents.service import LangGraphRuntime
        self.assertEqual(NPC_IDS, {1: "ivo", 2: "reception", 3: "geneticist", 4: "nursery",5:"mira",6:"ada"})
        for native_id,npc in ((5,"mira"),(6,"ada")):
            current = event(npc_id=npc)
            self.assertEqual(current.request().npc,native_id)
            legacy = LangGraphRuntime(memory_path=self.root / (npc + ".sqlite3"))
            self.assertEqual(legacy.invoke(current)['route'],'npc')
        self.assertEqual(event(npc_id="ivo").request().npc, 1)

    def test_replay_does_not_reenter_deep_agents_and_new_profile_cannot_rebind(self):
        runtime = self.runtime()
        current = event()
        snap = self.snapshot(current)
        first = runtime.invoke(current, snap)
        self.assertEqual(runtime.invoke(current, snap), first)
        other = PersonalityCatalog.create(self.root / "other.json", world_id="test-world", seed=5)
        changed = snapshot_for_event(current, branch_id="main", revision=1, observed_at=NOW,
            personality_profile=other.select(current.npc_id))
        with self.assertRaisesRegex(PlayerContextError, "personality_binding_mismatch"):
            runtime.invoke(current, changed)
        self.assertEqual(len(self.model._calls), 1)

    def test_new_shared_harness_requires_pinned_catalog_and_snapshot_profile(self):
        with self.assertRaisesRegex(PlayerContextError, "npc_pinned_personality_required"):
            create_shared_npc_runtime(self.root / "empty", chat_model=self.model, model_id="fixture/npc")
        runtime = self.runtime()
        missing = snapshot_for_event(event(), branch_id="main", revision=1, observed_at=NOW)
        with self.assertRaisesRegex(PlayerContextError, "personality_binding_mismatch"):
            runtime.invoke(event(), missing)
        self.assertEqual(self.model._calls, [])

    def test_cross_world_profile_refuses_before_model(self):
        runtime = self.runtime()
        current = event(world_id="other-world")
        with self.assertRaisesRegex(PlayerContextError, "personality_scope_mismatch"):
            runtime.invoke(current, self.snapshot(current))
        self.assertEqual(self.model._calls, [])

    def test_one_model_call_no_tool_execution_even_when_model_requests_it(self):
        self.model._tool_reply = True
        runtime = self.runtime()
        current = event()
        with self.assertRaisesRegex(PlayerContextError, "context_outcome_unknown"):
            runtime.invoke(current, self.snapshot(current))
        with self.assertRaisesRegex(PlayerContextError, "context_outcome_unknown"):
            runtime.invoke(current, self.snapshot(current))
        self.assertEqual(len(self.model._calls), 1)
        middleware = runtime.responder.context_middleware
        with self.assertRaisesRegex(PlayerContextError, "npc_tools_not_authorized"):
            middleware.wrap_tool_call(None, lambda _: self.fail("tool executed"))
        async def denied():
            with self.assertRaisesRegex(PlayerContextError, "npc_tools_not_authorized"):
                await middleware.awrap_tool_call(None, lambda _: self.fail("tool executed"))
        asyncio.run(denied())

    def test_async_real_sdk_runs_same_middleware_and_stable_personality(self):
        runtime = self.runtime()
        current = event()
        snap = self.snapshot(current)
        human = build_human_message(current, snap, now=NOW, personality_profile=self.catalog.select(current.npc_id))
        personality = SystemMessage(content=[{"type": "text", "text": "Pinned personality fixture.",
                                              "cache_control": {"type": "ephemeral"}}])
        context = NpcMiddlewareContext(human, personality, self.model.model_name)
        async def invoke():
            return await runtime.responder.graph.ainvoke({"messages": [HumanMessage(content="placeholder")]},
                context=context, config={"recursion_limit": 12})
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden")):
            result = asyncio.run(invoke())
        self.assertIsInstance(result["messages"][-1], AIMessage)
        self.assertEqual(len(self.model._calls), 1)
        self.assertEqual(self.model._calls[0][0][-1], human)
        self.assertIn("Pinned personality fixture.", str(self.model._calls[0][0][0].content))
        self.assertIn("cache_control", str(self.model._calls[0][0][0].content))

    def test_openrouter_cache_controls_are_per_request_scoped_without_changing_real_model(self):
        runtime = self.runtime(openrouter_transport=True)
        first = event()
        runtime.invoke(first, self.snapshot(first))
        second = event(sequence=2)
        second_snap = snapshot_for_event(second, branch_id="main", revision=2, observed_at=NOW,
            personality_profile=self.catalog.select(second.npc_id))
        runtime.invoke(second, second_snap)
        other = event(player_id="other")
        runtime.invoke(other, self.snapshot(other))
        settings = [entry[1] for entry in self.model._calls]
        self.assertEqual(settings[0]["extra_body"]["session_id"], settings[1]["extra_body"]["session_id"])
        self.assertNotEqual(settings[0]["extra_body"]["session_id"], settings[2]["extra_body"]["session_id"])
        self.assertEqual(settings[0]["extra_headers"]["X-OpenRouter-Cache"], "true")
        self.assertEqual(settings[0]["extra_body"]["provider"]["sort"], "latency")
        self.assertNotIn("cache_control", settings[0]["extra_body"])
        self.assertEqual(self.model.model_name, "fixture/npc")

    def test_middleware_profile_registration_does_not_change_producer_profile(self):
        from deepagents import HarnessProfile, register_harness_profile
        from deepagents.profiles.harness.harness_profiles import _get_harness_profile
        register_harness_profile("openai:fixture/npc", HarnessProfile(system_prompt_suffix="Existing producer."))
        before = _get_harness_profile("openai:fixture/npc")
        self.runtime()
        self.assertEqual(_get_harness_profile("openai:fixture/npc"), before)

    def test_missing_context_and_model_retries_fail_before_call(self):
        responder = DeepAgentNpcResponder(self.model, model_id=self.model.model_name)
        with self.assertRaises(PlayerContextError):
            responder.graph.invoke({"messages": [HumanMessage(content="unbound")]}, config={"recursion_limit": 12})
        self.assertEqual(self.model._calls, [])
        with self.assertRaisesRegex(PlayerContextError, "npc_model_retries_not_allowed"):
            DeepAgentNpcResponder(OfflineModel(max_retries=1), model_id="fixture/npc")


if __name__ == "__main__":
    unittest.main()
