"""Real pinned HTTP adapter; injected replies only, no external network."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_openai._compat import httpx

from companion.openrouter_reasoning import OpenRouterReasoningChat, MAX_REASONING_BYTES
from tests.planner_live_fixtures import deny_external_network


class OpenRouterReasoningTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(deny_external_network())
        self.requests = []
        self.sdk_program = False
        self.reasoning = {'effort': 'low'}
        self.expected_timeout = None
        self.fields = {'reasoning': 'private provider thought',
            'reasoning_content': 'preserve native provider field',
            'reasoning_details': [{'type': 'reasoning.text', 'text': 'private detailed thought',
                'signature': 'opaque-value', 'index': 0}]}

    def send(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        self.assertEqual(str(request.url), 'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(body['max_tokens'], 6144)
        self.assertNotIn('max_completion_tokens', body)
        self.assertEqual(body['reasoning'], self.reasoning)
        if self.expected_timeout is not None:
            self.assertEqual(request.extensions['timeout'], self.expected_timeout)
        self.assertFalse(body['provider']['allow_fallbacks'])
        self.assertEqual(body['provider']['only'], ['inference-net/fp4'])
        self.assertFalse(body['stream'])
        message = {'role': 'assistant', 'content': None,
            'tool_calls': [{'type': 'function', 'id': 'catalog',
                'function': {'name': 'read_capability_catalog', 'arguments': '{}'}}]}
        if len(self.requests) == 1:
            message.update(deepcopy(self.fields))
        else:
            assistant = next(m for m in body['messages'] if m['role'] == 'assistant')
            self.assertEqual({k: assistant[k] for k in self.fields}, self.fields)
            self.assertEqual(assistant['tool_calls'], message['tool_calls'])
            message = {'role': 'assistant', 'content': 'A public result.'}
            if self.sdk_program:
                from game_agents.quest_program import QuestProgram, Node, LocalizedText
                from tests.test_quest_program_service import BUILD
                dossier = json.loads(next(m['content'] for m in body['messages'] if m['role'] == 'user'))
                program = QuestProgram(program_id='external:care', origin='generated', build_sha256=BUILD,
                    capability_pack_sha256=dossier['capability_pack_sha256'], nodes=(
                        Node(id=0, op='action', capability=7, arguments=(0,), next=1,
                            text=LocalizedText(en='Recover before fieldwork.', pt='Recupere antes do campo.')),
                        Node(id=1, op='end', outcome='care', text=LocalizedText(
                            en='Ready for the next trip.', pt='Pronto para a viagem.'))))
                message = {'role': 'assistant', 'content': None, 'tool_calls': [
                    {'type': 'function', 'id': 'program', 'function': {'name': 'QuestProgram',
                        'arguments': json.dumps(program.model_dump(mode='json'))}}]}
        return httpx.Response(200, request=request, json={
            'id': 'injected', 'object': 'chat.completion', 'created': 1,
            'model': 'z-ai/glm-5.3-flash', 'choices': [{'index': 0,
                'finish_reason': 'tool_calls' if 'tool_calls' in message else 'stop', 'message': message}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 8, 'total_tokens': 18,
                'completion_tokens_details': {'reasoning_tokens': 5}, 'cost': 0.0001}})

    def model(self):
        model = OpenRouterReasoningChat(model='z-ai/glm-5.3-flash', api_key='injected-not-a-credential',
            base_url='https://openrouter.ai/api/v1', max_tokens=6144, max_retries=0,
            extra_body={'reasoning': {'effort': 'low'}, 'provider': {'only': ['inference-net/fp4'],
                'allow_fallbacks': False, 'require_parameters': True}},
            http_client=httpx.Client(transport=httpx.MockTransport(self.send), trust_env=False),
            http_async_client=httpx.AsyncClient(transport=httpx.MockTransport(self.send), trust_env=False))
        self.addCleanup(model.root_client.close)
        self.addCleanup(lambda: asyncio.run(model.root_async_client.close()))
        return model

    def assert_private(self, message):
        self.assertEqual(message.content, '')
        for text in ('private provider thought', 'private detailed thought', 'opaque-value'):
            self.assertNotIn(text, repr(message))
            self.assertNotIn(text, message.model_dump_json())
        self.assertEqual(message.usage_metadata['output_token_details']['reasoning'], 5)

    def test_two_http_turns_preserve_fields_without_public_export(self):
        model = self.model()
        first = model.invoke([HumanMessage(content='Read the approved catalog.')])
        self.assert_private(first)
        final = model.invoke([HumanMessage(content='Read the approved catalog.'), first,
            ToolMessage(content='Approved catalog.', tool_call_id='catalog')])
        self.assertEqual(final.content, 'A public result.')
        self.assertEqual(len(self.requests), 2)

    def test_async_http_tool_turn_preserves_private_message_copy(self):
        model = self.model()
        async def run():
            first = await model.ainvoke([HumanMessage(content='Read the approved catalog.')])
            self.assert_private(first)
            final = await model.ainvoke([HumanMessage(content='Read the approved catalog.'),
                first.model_copy(deep=True), ToolMessage(content='Approved catalog.', tool_call_id='catalog')])
            self.assertEqual(final.content, 'A public result.')
        asyncio.run(run())
        self.assertEqual(len(self.requests), 2)

    def test_malformed_or_oversized_reasoning_refuses_without_retry(self):
        for fields in ({'reasoning': {'unexpected': 'shape'}},
                       {'reasoning_details': ['not-an-object']},
                       {'reasoning': 'x' * MAX_REASONING_BYTES}):
            with self.subTest(shape=tuple(fields)):
                self.requests.clear(); self.fields = fields
                with self.assertRaisesRegex(ValueError, 'project_provider_reasoning_'):
                    self.model().invoke([HumanMessage(content='Read the approved catalog.')])
                self.assertEqual(len(self.requests), 1)

    def test_refuses_stream_and_retrying_transport(self):
        model = self.model()
        with self.assertRaisesRegex(ValueError, 'project_provider_transport_bounds'):
            model.invoke([HumanMessage(content='Read.')], stream=True)
        with self.assertRaisesRegex(ValueError, 'project_provider_transport_bounds'):
            OpenRouterReasoningChat(api_key='injected', max_retries=1)
        self.assertEqual(self.requests, [])

    def test_actual_sdk_preserves_tool_reasoning_and_exports_only_admitted_result(self):
        self.sdk_roundtrip()

    def test_live_low_and_legacy_http_timeouts_preserve_sdk_bounds(self):
        for effort, expected in (('low', {'read': 45.0, 'connect': 3.0, 'write': 10.0, 'pool': 3.0}),
                                 (None, {'read': 10, 'connect': 10, 'write': 10, 'pool': 10})):
            with self.subTest(effort=effort):
                self.requests.clear()
                self.reasoning = {'effort': effort} if effort else {'enabled': False}
                self.expected_timeout = expected
                async def injected_send(client, request, **kwargs):
                    return self.send(request)
                # The actual production client and SDK serialize both requests;
                # only network I/O is replaced by injected provider responses.
                with patch.object(httpx.AsyncClient, 'send', new=injected_send):
                    self.sdk_roundtrip(production_client=True, effort=effort)

    def sdk_roundtrip(self, *, production_client=False, effort='low'):
        from companion.planner_live import PlannerLiveConfig
        from companion.quest_program_live import live_director_backend
        from companion.native_trainer_context import NativeContextScope, trainer_context_from_snapshot
        from tests.test_quest_program_acceptance_corpus import native_case
        from tests.test_quest_program_service import BUILD
        from tests.planner_live_fixtures import Http
        self.sdk_program = True
        config = PlannerLiveConfig('reasoning-test', 'z-ai/glm-5.3-flash', 'inference-net/fp4',
            32768, '1', '2', 3, '0.6', reasoning_effort=effort)
        catalog = Http(config)
        catalog.catalog['data']['endpoints'][0]['supported_parameters'] = ['reasoning', 'max_tokens']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / 'build.json'
            manifest.write_text(json.dumps({'rom_sha256': BUILD, 'helix_dynamic_capabilities': 510}))
            backend = live_director_backend(manifest_path=manifest, state_dir=root / 'planner',
                world_id='fixture', model=config.model, max_external_attempts=3,
                api_key='injected-not-a-credential', chat_model=None if production_client else self.model(), live_config=config,
                permission_gate=lambda: 1, http_client=catalog)
            try:
                captured = native_case(seq=1)
                context = trainer_context_from_snapshot(captured, scope=NativeContextScope(
                    world_id='fixture', session_id='test'), observed_at=20000 * 86400)
                result = backend(captured, slot=0, language='en', trainer_context=context)
                self.assertIsNotNone(result)
                self.assertEqual(backend(captured, slot=0, language='en', trainer_context=context), result)
                self.assertEqual(len(self.requests), 2)
                self.assertEqual(len(catalog.calls), 2)
                with sqlite3.connect(root / 'planner/live-budget.sqlite3') as db:
                    self.assertEqual(db.execute('SELECT state FROM project_live_requests').fetchall(), [('published',)])
                    self.assertEqual(db.execute('SELECT state FROM project_live_calls').fetchall(), [('responded',), ('responded',)])
                for path in root.rglob('*'):
                    if path.is_file():
                        for private in (b'private provider thought', b'private detailed thought', b'opaque-value'):
                            self.assertNotIn(private, path.read_bytes(), str(path))
            finally:
                backend.close()


if __name__ == '__main__':
    unittest.main()
