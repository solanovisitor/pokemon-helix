import asyncio
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import struct
import threading
import unittest
from unittest.mock import patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.quest_program_live import live_director_backend
from tests.planner_live_fixtures import config, Http, deny_external_network
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload
from game_agents.quest_program import LocalizedText, Node, QuestProgram
from tests.test_quest_program_acceptance_corpus import native_case
from tests.test_quest_program_service import BUILD, snapshot


class InjectedExternalModel(BaseChatModel):
    max_retries: int = 0
    _calls: int = PrivateAttr(default=0)
    _hold: object = PrivateAttr(default=None)
    _entered: object = PrivateAttr(default_factory=threading.Event)
    _fail: bool = PrivateAttr(default=False)

    @property
    def _llm_type(self):
        return "injected-external-test"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._calls += 1
        self._entered.set()
        if self._hold is not None:
            if not self._hold.wait(5):
                raise ValueError("test_release_timeout")
        if self._fail:
            raise ValueError("test_unknown_provider_outcome")
        dossier = json.loads(next(m.content for m in messages if isinstance(m, HumanMessage)))
        if not isinstance(messages[-1], ToolMessage):
            call = {"name": "read_capability_catalog", "args": {}, "id": "catalog"}
        else:
            # The injected model composes its own graph, different from the
            # deterministic four-node care fixture, using the actual catalog.
            program = QuestProgram(program_id="external:care", origin="generated", build_sha256=BUILD,
                capability_pack_sha256=dossier["capability_pack_sha256"], nodes=(
                    Node(id=0, op="action", capability=7, arguments=(0,), next=1,
                         text=LocalizedText(en="Recover before fieldwork.", pt="Recupere antes do campo.")),
                    Node(id=1, op="end", outcome="care", text=LocalizedText(en="Ready for the next trip.", pt="Pronto para a viagem."))))
            call = {"name": "QuestProgram", "args": program.model_dump(mode="json"), "id": "program"}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=[call]))])


class LoopAffineExternalModel(InjectedExternalModel):
    _owner: object = PrivateAttr(default=None)
    _closed_on_owner: bool = PrivateAttr(default=False)

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        owner = (threading.get_ident(), asyncio.get_running_loop())
        if self._owner is None:
            self._owner = owner
        if self._owner != owner or self._owner[1].is_closed():
            raise RuntimeError("async_provider_client_changed_loop")
        return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)

    async def aclose(self):
        self._closed_on_owner = self._owner == (threading.get_ident(), asyncio.get_running_loop())


class LiveQualificationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(deny_external_network())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.manifest = self.path / "build.json"
        self.manifest.write_text(json.dumps({"rom_sha256": BUILD, "helix_dynamic_capabilities": 510}))
        self.model = InjectedExternalModel()
        self.scope = NativeContextScope(world_id="fixture", session_id="live-test")

    def backend(self, **updates):
        backend = live_director_backend(**({"manifest_path": self.manifest, "state_dir": self.path / "planner",
            "world_id": "fixture", "model": "test/explicit-model", "max_external_attempts": 1,
            "api_key": "non-secret-test-key", "chat_model": self.model,
            "live_config": config(), "permission_gate": lambda: 1, "http_client": Http()} | updates))
        self.addCleanup(backend.close)
        return backend

    def test_actual_sdk_external_path_compiles_own_graph_and_budget_survives_restart(self):
        with patch("httpx.Client.send", side_effect=AssertionError("network forbidden")), patch("httpx.AsyncClient.send", side_effect=AssertionError("network forbidden")):
            backend = self.backend()
            captured = native_case(seq=1)
            context = trainer_context_from_snapshot(captured, scope=self.scope, observed_at=20000 * 86400)
            candidate = backend(captured, slot=0, language="en", trainer_context=context)
            program, _ = backend.archive.lookup(candidate.records.program_sha256)
            self.assertEqual((program.origin, len(program.nodes)), ("generated", 2))
            self.assertEqual(self.model._calls, 2)
            self.model = InjectedExternalModel()
            restarted = self.backend()
            self.assertEqual(restarted(captured, slot=0, language="en", trainer_context=context), candidate)
            self.assertEqual(self.model._calls, 0)
            later = native_case(seq=2)
            with self.assertRaisesRegex(ValueError, "external_planner_budget_exhausted"):
                restarted(later, slot=0, language="en", trainer_context=trainer_context_from_snapshot(later,
                    scope=self.scope, observed_at=20000 * 86400))
            self.assertEqual(self.model._calls, 0)
            self.manifest.write_text(self.manifest.read_text() + "\n")
            with self.assertRaisesRegex(ValueError, "project_manifest_changed"):
                restarted(captured, slot=0, language="en", trainer_context=context)

    def test_live_configuration_requires_model_budget_and_credential(self):
        for values, error in (({"model": None}, "explicit_project_model_required"),
                              ({"max_external_attempts": 0}, "explicit_project_attempt_budget_required"),
                              ({"api_key": None}, "explicit_project_credential_required")):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, error):
                self.backend(**values)
        self.assertEqual(self.model._calls, 0)

    def test_external_injected_model_serves_same_async_hdy_protocol(self):
        adapter = NativeContextAdapter(self.path / "context.sqlite", scope=self.scope, clock=lambda: 20000 * 86400)
        self.addCleanup(adapter.close)
        service = QualificationService(self.path / "wire.sqlite", build_sha256=BUILD, backend=self.backend(), context_adapter=adapter)
        self.addCleanup(service.close)
        captured = native_case(seq=1)
        async def run():
            self.assertIsNone(await service.resolve_for_transport(captured, slot=0, language="en"))
            self.assertIsNone(await service.resolve_for_transport(captured, slot=0, language="en"))
            await asyncio.gather(*service.background_tasks.values())
            return await service.resolve_for_transport(captured, slot=0, language="en")
        with patch("httpx.Client.send", side_effect=AssertionError("network forbidden")), patch("httpx.AsyncClient.send", side_effect=AssertionError("network forbidden")):
            payload = asyncio.run(run())
        self.assertEqual(validate_payload(payload)["node_count"], 2)
        self.assertEqual(len(service.db.execute("SELECT * FROM qualification_payloads").fetchall()), 2)

    def test_pending_tcp_returns_before_model_and_reentry_reuses_same_job(self):
        adapter = NativeContextAdapter(self.path / "context.sqlite", scope=self.scope, clock=lambda: 20000 * 86400)
        self.addCleanup(adapter.close)
        service = QualificationService(self.path / "wire.sqlite", build_sha256=BUILD, backend=self.backend(), context_adapter=adapter)
        self.addCleanup(service.close)
        self.model._hold = threading.Event()
        def request(sequence):
            raw = bytearray(snapshot(seq=sequence))
            struct.pack_into("<II", raw, 7 * 4, 75, 2)
            struct.pack_into("<I", raw, 19 * 4, 0xB3)
            return f"HDY1|REQ|{sequence}|en|corpus|0|{raw.hex()}\n".encode()
        async def run():
            server = await asyncio.start_server(service.handle, "127.0.0.1", 0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            try:
                writer.write(request(1)); await writer.drain()
                self.assertEqual(await asyncio.wait_for(reader.readline(), 1), b"HDY1|UNAVAILABLE|1|planning_pending\n")
                self.assertTrue(await asyncio.to_thread(self.model._entered.wait, 3))
                writer.write(request(2)); await writer.drain()
                self.assertEqual(await asyncio.wait_for(reader.readline(), 1), b"HDY1|UNAVAILABLE|2|planning_pending\n")
                self.assertEqual(len(service.background_tasks), 1)
                self.model._hold.set()
                await asyncio.gather(*service.background_tasks.values())
                writer.write(request(3)); await writer.drain()
                reply = await asyncio.wait_for(reader.readline(), 1)
                self.assertTrue(reply.startswith(b"HDY1|PROGRAM|3|"), reply)
                self.assertEqual(self.model._calls, 2)
                self.assertEqual(service.db.execute("SELECT state FROM qualification_jobs").fetchone()[0], "complete")
            finally:
                self.model._hold.set()
                await asyncio.gather(*service.background_tasks.values())
                writer.close(); await writer.wait_closed()
                server.close(); await server.wait_closed()
        with patch("httpx.Client.send", side_effect=AssertionError("network forbidden")), patch("httpx.AsyncClient.send", side_effect=AssertionError("network forbidden")):
            asyncio.run(run())

    def test_unknown_background_job_survives_restart_without_paid_retry(self):
        adapter = NativeContextAdapter(self.path / "context.sqlite", scope=self.scope, clock=lambda: 20000 * 86400)
        self.addCleanup(adapter.close)
        self.model._fail = True
        service = QualificationService(self.path / "wire.sqlite", build_sha256=BUILD, backend=self.backend(), context_adapter=adapter)
        async def fail():
            self.assertIsNone(await service.resolve_for_transport(native_case(seq=1), slot=0, language="en"))
            await asyncio.gather(*service.background_tasks.values())
        asyncio.run(fail())
        self.assertEqual(service.db.execute("SELECT state FROM qualification_jobs").fetchone()[0], "unknown")
        service.close()
        self.model = InjectedExternalModel()
        restarted = QualificationService(self.path / "wire.sqlite", build_sha256=BUILD, backend=self.backend(), context_adapter=adapter)
        self.addCleanup(restarted.close)
        with self.assertRaisesRegex(ValueError, "planning_outcome_unknown"):
            asyncio.run(restarted.resolve_for_transport(native_case(seq=2), slot=0, language="en"))
        self.assertEqual(self.model._calls, 0)

    def test_provider_async_client_keeps_one_owned_loop_across_jobs_and_close(self):
        self.model = LoopAffineExternalModel()
        backend = self.backend(max_external_attempts=2)
        for sequence in (1, 2):
            # Two independent histories may receive this injected care response;
            # a repeated method in one history now has its own refusal contract.
            captured = replace(native_case(seq=sequence),branch_id='loop-test-'+str(sequence))
            context = trainer_context_from_snapshot(captured, scope=self.scope, observed_at=20000 * 86400)
            # Generic service workers can differ, but the retained async client
            # must always run on its own persistent loop.
            async def run():
                return await asyncio.to_thread(backend, captured, slot=0, language="en", trainer_context=context)
            self.assertIsNotNone(asyncio.run(run()))
        self.assertEqual(self.model._calls, 4)
        self.assertFalse(self.model._owner[1].is_closed())
        backend.close()
        self.assertTrue(self.model._closed_on_owner)
        self.assertTrue(self.model._owner[1].is_closed())

    def test_complete_job_cannot_bypass_missing_locale_and_eligibility_cache(self):
        adapter = NativeContextAdapter(self.path / "context.sqlite", scope=self.scope, clock=lambda: 20000 * 86400)
        self.addCleanup(adapter.close)
        service = QualificationService(self.path / "wire.sqlite", build_sha256=BUILD, backend=self.backend(), context_adapter=adapter)
        self.addCleanup(service.close)
        async def complete():
            self.assertIsNone(await service.resolve_for_transport(native_case(seq=1), slot=0, language="en"))
            await asyncio.gather(*service.background_tasks.values())
        asyncio.run(complete())
        service.db.execute("DELETE FROM qualification_payloads WHERE locale='pt-BR'")
        raw = bytearray(snapshot(seq=2, locale=1))
        struct.pack_into("<II", raw, 7 * 4, 75, 2)
        struct.pack_into("<I", raw, 19 * 4, 0xB3)
        struct.pack_into("<I", raw, 128 + 5 * 4, 12)  # Current HP no longer needs the old care plan.
        captured = decode_snapshot(bytes(raw), BUILD, "corpus")
        with self.assertRaisesRegex(ValueError, "completed_planning_payload_missing"):
            asyncio.run(service.resolve_for_transport(captured, slot=0, language="pt-BR"))
        self.assertEqual(self.model._calls, 2)


if __name__ == "__main__":
    unittest.main()
