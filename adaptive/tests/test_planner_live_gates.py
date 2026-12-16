"""Planner currency/consent proof with injected providers, never network spending."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr
from companion.planner_live import PlannerLiveConfig, PlannerLiveGate, configured_permission
from companion.quest_program_live import live_director_backend
from companion.settings import SettingsStore
from tests.planner_live_fixtures import config, Http, deny_external_network
from tests.test_quest_program_live import InjectedExternalModel
from tests.test_quest_program_acceptance_corpus import native_case
from companion.native_trainer_context import NativeContextScope, trainer_context_from_snapshot
from tests.test_quest_program_service import BUILD

DISPATCH={'request_sha256':'a'*64,'max_model_calls':4,'max_output_tokens':6144,'deadline_seconds':60}
PUBLICATION={'request_sha256':'a'*64,'program_sha256':'b'*64}

class HookModel(InjectedExternalModel):
    _hook=PrivateAttr(default=None)
    def _generate(self,*args,**kwargs):
        response=super()._generate(*args,**kwargs)
        if self._hook is not None:self._hook()
        return response

class PlannerEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(deny_external_network())
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.revision=1;self.now=0
        self.http=Http();self.config=config();self.manifest_ok=True
        self.addCleanup(patch.stopall)
        patch('httpx.Client.send',side_effect=AssertionError('provider network forbidden')).start()
        patch('httpx.AsyncClient.send',side_effect=AssertionError('provider network forbidden')).start()
        patch('httpx2.Client.send',side_effect=AssertionError('provider network forbidden')).start()
        patch('httpx2.AsyncClient.send',side_effect=AssertionError('provider network forbidden')).start()

    def gate(self,**kwargs):
        def manifest():
            if not self.manifest_ok:raise ValueError('manifest_changed')
        gate=PlannerLiveGate(self.root/'budget.sqlite',config=self.config,key='injected-key',
            permission_gate=lambda:self.revision,manifest_gate=manifest,http_client=self.http,
            clock=lambda:self.now,**kwargs)
        self.addCleanup(gate.close);return gate

    def rows(self,table):
        with sqlite3.connect(self.root/'budget.sqlite') as db:return db.execute('SELECT * FROM '+table).fetchall()

    def respond(self,gate,cost=None):
        identity=gate.before_call({'max_tokens':6144})
        gate.after_call(identity,AIMessage(content='bounded data',response_metadata={
            'token_usage':{} if cost is None else {'cost':cost}}))

    def test_full_four_call_reserve_and_exact_cache_republication(self):
        self.assertEqual(self.config.call_nanos,45_056_000)
        self.assertEqual(self.config.reserve_nanos,180_224_000)
        gate=self.gate();gate('dispatch',DISPATCH)
        for _ in range(4):self.respond(gate)
        with self.assertRaisesRegex(ValueError,'model_call_limit'):gate.before_call({})
        gate('publication',PUBLICATION);gate('publication',PUBLICATION)
        self.assertEqual(self.rows('project_live_requests')[0][2:],(180_224_000,'published','b'*64))
        self.assertEqual(len(self.rows('project_live_calls')),4)
        gate.close();restarted=self.gate();restarted('publication',PUBLICATION)
        self.revision=2
        with self.assertRaisesRegex(ValueError,'permission_changed'):restarted('publication',PUBLICATION)

    def test_low_reasoning_requires_endpoint_support_and_cannot_override_or_reset(self):
        self.config=replace(self.config,reasoning_effort='low')
        self.assertEqual(self.config.provider_options()['reasoning'],{'effort':'low'})
        gate=self.gate();gate('dispatch',DISPATCH)
        with self.assertRaisesRegex(ValueError,'parameters_unavailable'):gate.before_call({})
        self.assertEqual(self.rows('project_live_calls'),[])
        self.http.catalog['data']['endpoints'][0]['supported_parameters']=['reasoning','max_tokens']
        for kwargs in ({'reasoning':{'effort':'high'}},{'reasoning_effort':'high'}):
            with self.assertRaisesRegex(ValueError,'provider_options_changed'):gate.before_call(kwargs)
        self.respond(gate)
        self.assertEqual(self.rows('project_live_requests')[0][2],self.config.reserve_nanos)
        gate.close();self.config=replace(self.config,reasoning_effort=None)
        with self.assertRaisesRegex(ValueError,'budget_configuration_changed'):self.gate()

    def test_legacy_configuration_and_spent_ledger_keep_disabled_reasoning(self):
        legacy=asdict(self.config);legacy.pop('reasoning_effort')
        path=self.root/'legacy.json';path.write_text(json.dumps(legacy))
        self.assertEqual(PlannerLiveConfig.load(path),self.config)
        self.assertEqual(self.config.provider_options()['reasoning'],{'enabled':False})
        gate=self.gate();gate('dispatch',DISPATCH);gate.close()
        body=json.loads(self.rows('project_live_config')[0][1])
        self.assertEqual(body['config'],legacy)
        restarted=self.gate()
        with self.assertRaisesRegex(ValueError,'attempt_not_repeatable'):restarted('dispatch',DISPATCH)
        for effort in ('high','none',False,{},[]):
            with self.assertRaisesRegex(ValueError,'reasoning_invalid'):
                replace(self.config,reasoning_effort=effort)

    def test_uncertain_call_and_restart_never_retry_or_refund(self):
        gate=self.gate();gate('dispatch',DISPATCH);gate.before_call({})
        with self.assertRaisesRegex(ValueError,'outcome_unknown'):gate.before_call({})
        gate.close()
        restarted=self.gate()
        with self.assertRaisesRegex(ValueError,'attempt_not_repeatable'):restarted('dispatch',DISPATCH)
        with self.assertRaisesRegex(ValueError,'owned_request'):restarted('publication',PUBLICATION)
        self.assertEqual(self.rows('project_live_requests')[0][2:],(180_224_000,'unknown',None))
        self.assertEqual(self.rows('project_live_calls')[0][2:],("unknown",None))

    def test_currency_can_exhaust_before_request_cap_and_config_cannot_reset_ledger(self):
        self.config=replace(self.config,max_total_usd='0.2')
        gate=self.gate();gate('dispatch',DISPATCH);gate.close()
        restarted=self.gate()
        with self.assertRaisesRegex(ValueError,'budget_exhausted'):
            restarted('dispatch',dict(DISPATCH,request_sha256='c'*64))
        self.config=config()
        with self.assertRaisesRegex(ValueError,'budget_configuration_changed'):self.gate()
        self.assertTrue(self.http.closed)

    def test_each_dispatch_rechecks_model_limit_lease_and_unchanged_permission(self):
        gate=self.gate()
        with self.assertRaisesRegex(ValueError,'planner_limits_changed'):
            gate('dispatch',dict(DISPATCH,max_output_tokens=6145))
        gate('dispatch',DISPATCH)
        self.now=61
        with self.assertRaisesRegex(ValueError,'lease_expired'):gate.before_call({})
        self.now=0;self.revision=2
        with self.assertRaisesRegex(ValueError,'permission_changed'):gate.before_call({})
        self.revision=1;self.manifest_ok=False
        with self.assertRaisesRegex(ValueError,'manifest_changed'):gate.before_call({})
        self.assertEqual(self.http.calls,[])

    def test_provider_metadata_price_context_provider_and_extra_fees_fail_before_model(self):
        def changes(data):
            endpoint=data['endpoints'][0]
            return [(data,'id','wrong/model'),(endpoint,'tag','wrong-provider'),
                (endpoint,'context_length',32769),(endpoint,'status',1),
                (endpoint['pricing'],'completion','0.000003'),
                (endpoint['pricing'],'request','0.01'),
                (endpoint['pricing'],'overrides',[{'condition':'unknown'}]),
                (endpoint,'supports_implicit_caching',True)]
        for index in range(8):
            with self.subTest(index=index):
                self.http=Http();gate=self.gate();gate('dispatch',dict(DISPATCH,request_sha256=sha256(str(index).encode()).hexdigest()))
                obj,key,value=changes(self.http.catalog['data'])[index];obj[key]=value
                with self.assertRaises(ValueError):gate.before_call({})
                self.assertEqual(self.rows('project_live_calls'),[])
                gate.close()
                (self.root/'budget.sqlite').unlink()

    def test_catalog_can_revoke_and_bad_options_cannot_bypass_envelope(self):
        gate=self.gate();gate('dispatch',DISPATCH)
        for option in ({'max_tokens':6145},{'extra_body':{}},{'model':'other'},{'stream':True}):
            with self.assertRaisesRegex(ValueError,'provider_options_changed'):gate.before_call(option)
        self.http.hook=lambda:setattr(self,'revision',2)
        with self.assertRaises(ValueError):gate.before_call({})
        self.assertEqual(self.rows('project_live_calls'),[])

    def test_observed_cost_overrun_is_durable_fault_not_refund(self):
        gate=self.gate();gate('dispatch',DISPATCH)
        with self.assertRaisesRegex(ValueError,'cost_envelope_fault'):self.respond(gate,'0.046')
        gate.close();restarted=self.gate()
        with self.assertRaisesRegex(ValueError,'cost_envelope_fault'):
            restarted('dispatch',dict(DISPATCH,request_sha256='c'*64))
        self.assertEqual(self.rows('project_live_requests')[0][2],180_224_000)

    def test_revocation_after_all_model_calls_still_prevents_publication(self):
        gate=self.gate();gate('dispatch',DISPATCH);self.respond(gate)
        self.revision=2
        with self.assertRaisesRegex(ValueError,'permission_changed'):gate('publication',PUBLICATION)
        self.assertEqual(self.rows('project_live_requests')[0][3],'unknown')
        self.revision=1;self.manifest_ok=False
        with self.assertRaisesRegex(ValueError,'manifest_changed'):gate('publication',PUBLICATION)
        self.assertEqual(len(self.rows('project_live_calls')),1)

    def test_duplicate_and_unexpected_configuration_fields_and_no_secrets_persist(self):
        path=self.root/'config.json';path.write_text(json.dumps(asdict(config())))
        self.assertEqual(PlannerLiveConfig.load(path),config())
        for data in (path.read_text().replace('"planner-test"','"planner-test", "budget_id":"again"'),
                     json.dumps(asdict(config())|{'unknown':True})):
            path.write_text(data)
            with self.assertRaises(ValueError):PlannerLiveConfig.load(path)
        gate=self.gate();gate('dispatch',DISPATCH)
        self.assertNotIn(b'injected-key',(self.root/'budget.sqlite').read_bytes())

    def test_settings_key_config_changes_and_restart_credential_revision(self):
        path=self.root/'config.json';path.write_text(json.dumps(asdict(config())))
        settings_path=self.root/'settings.json';settings=SettingsStore(settings_path)
        settings.update({'connectivity':'ask'},expected_revision=0)
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'test-key-one'}):
            _,permission=configured_permission(settings_path=settings_path,config_path=path,
                api_key='test-key-one',model=config().model)
            first=permission()
            with patch.dict(os.environ,{'OPENROUTER_API_KEY':'test-key-two'}):
                with self.assertRaisesRegex(ValueError,'credential_changed'):permission()
                _,other=configured_permission(settings_path=settings_path,config_path=path,
                    api_key='test-key-two',model=config().model)
                self.assertNotEqual(first,other())
            path.write_text(path.read_text()+'\n')
            with self.assertRaisesRegex(ValueError,'configuration_changed'):permission()
            path.write_text(json.dumps(asdict(config())))
            settings.update({'connectivity':'offline'},expected_revision=1)
            with self.assertRaisesRegex(ValueError,'permission_unavailable'):permission()


class PlannerSdkGateTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(deny_external_network())
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.revision=1
        self.manifest=self.root/'build.json';self.manifest.write_text(json.dumps({'rom_sha256':BUILD,'helix_dynamic_capabilities':510}))
        self.model=HookModel();self.http=Http()
        self.addCleanup(patch.stopall)
        patch('httpx.Client.send',side_effect=AssertionError('provider network forbidden')).start()
        patch('httpx.AsyncClient.send',side_effect=AssertionError('provider network forbidden')).start()
        patch('httpx2.Client.send',side_effect=AssertionError('provider network forbidden')).start()
        patch('httpx2.AsyncClient.send',side_effect=AssertionError('provider network forbidden')).start()

    def backend(self,**kwargs):
        result=live_director_backend(manifest_path=self.manifest,state_dir=self.root/'planner',world_id='fixture',
            model=config().model,max_external_attempts=3,api_key='injected-key',chat_model=self.model,
            live_config=config(),permission_gate=lambda:self.revision,http_client=self.http,**kwargs)
        self.addCleanup(result.close);return result

    def call(self,backend,sequence=1):
        captured=native_case(seq=sequence)
        context=trainer_context_from_snapshot(captured,scope=NativeContextScope(world_id='fixture',session_id='test'),observed_at=20000*86400)
        return backend(captured,slot=0,language='en',trainer_context=context)

    def test_real_sdk_uses_two_individually_checked_calls_one_full_reservation(self):
        backend=self.backend();result=self.call(backend)
        self.assertIsNotNone(result);self.assertEqual(self.model._calls,2);self.assertEqual(len(self.http.calls),2)
        with sqlite3.connect(self.root/'planner/live-budget.sqlite3') as db:
            self.assertEqual(db.execute('SELECT reserved_nanos,state FROM project_live_requests').fetchone(),(180_224_000,'published'))
            self.assertEqual(db.execute('SELECT state FROM project_live_calls').fetchall(),[('responded',),('responded',)])
        self.assertEqual(self.call(backend),result);self.assertEqual(self.model._calls,2)

    def test_revocation_after_first_response_prevents_second_call_and_publication(self):
        self.model._hook=lambda:setattr(self,'revision',2)
        backend=self.backend()
        with self.assertRaisesRegex(ValueError,'outcome_unknown'):self.call(backend)
        self.assertEqual(self.model._calls,1)
        with sqlite3.connect(self.root/'planner/live-budget.sqlite3') as db:
            self.assertEqual(db.execute('SELECT state FROM project_live_requests').fetchone(),('unknown',))
        self.revision=1
        with self.assertRaisesRegex(ValueError,'outcome_unknown'):self.call(backend)
        self.assertEqual(self.model._calls,1)

    def test_actual_provider_adapter_request_filters_usage_and_no_retry(self):
        from langchain_openai._compat import httpx
        from game_agents.quest_program import QuestProgram,Node,LocalizedText
        requests=[]
        async def send(client,request,**kwargs):
            body=json.loads(request.content);requests.append(body)
            self.assertEqual(str(request.url),'https://openrouter.ai/api/v1/chat/completions')
            self.assertEqual(body['model'],config().model)
            self.assertEqual(body.get('max_tokens',body.get('max_completion_tokens')),6144)
            self.assertEqual(body['provider']['only'],['injected-provider'])
            self.assertEqual(body['provider']['max_price'],{'prompt':1.,'completion':2.,'request':0,'image':0})
            self.assertFalse(body['provider']['allow_fallbacks']);self.assertFalse(body['reasoning']['enabled'])
            self.assertTrue(body['provider']['require_parameters'])
            self.assertFalse(body['stream'])
            dossier=json.loads(next(m['content'] for m in body['messages'] if m['role']=='user'))
            if len(requests)==1:
                name,args='read_capability_catalog',{}
            else:
                program=QuestProgram(program_id='external:care',origin='generated',build_sha256=BUILD,
                    capability_pack_sha256=dossier['capability_pack_sha256'],nodes=(
                        Node(id=0,op='action',capability=7,arguments=(0,),next=1,
                            text=LocalizedText(en='Recover before fieldwork.',pt='Recupere antes do campo.')),
                        Node(id=1,op='end',outcome='care',text=LocalizedText(en='Ready for the next trip.',pt='Pronto para a viagem.'))))
                name,args='QuestProgram',program.model_dump(mode='json')
            reply={'id':'injected','object':'chat.completion','created':1,'model':config().model,
                'choices':[{'index':0,'finish_reason':'tool_calls','message':{'role':'assistant','content':None,
                    'tool_calls':[{'type':'function','id':'fixture','function':{'name':name,'arguments':json.dumps(args)}}]}}],
                'usage':{'prompt_tokens':50,'completion_tokens':25,'total_tokens':75,'cost':0.0001}}
            return httpx.Response(200,json=reply,request=request)
        self.model=None
        with patch('httpx2.AsyncClient.send',new=send):
            backend=self.backend();self.assertIsNotNone(self.call(backend))
        self.assertEqual(len(requests),2)
        with sqlite3.connect(self.root/'planner/live-budget.sqlite3') as db:
            self.assertEqual(db.execute('SELECT actual_nanos FROM project_live_calls').fetchall(),[(100_000,),(100_000,)])
        backend.close()
        failures=[]
        async def unavailable(client,request,**kwargs):
            failures.append(1)
            return httpx.Response(503,json={'error':{'message':'injected unavailable'}},request=request)
        with patch('httpx2.AsyncClient.send',new=unavailable):
            other=self.backend()
            with self.assertRaisesRegex(ValueError,'outcome_unknown'):self.call(other,sequence=2)
        self.assertEqual(len(failures),1)

    def test_cli_initialization_requires_settings_and_config_without_provider_call(self):
        from companion.quest_program_service import main,QualificationService
        args=['service','--candidate-build',str(self.manifest),'--live-director-qualification',
            '--model',config().model,'--max-external-attempts','1','--store',str(self.root/'service.sqlite')]
        with patch.object(sys,'argv',args),self.assertRaisesRegex(ValueError,'currency_and_consent'):
            main()
        path=self.root/'config.json';path.write_text(json.dumps(asdict(config())))
        settings=self.root/'settings.json';SettingsStore(settings).update({'connectivity':'ask'},expected_revision=0)
        async def no_serve(self,**kwargs):
            self_test.assertEqual(self.backend.live_gate.config,config())
        self_test=self
        with patch.object(sys,'argv',args+['--live-config',str(path),'--settings',str(settings)]),\
             patch.dict(os.environ,{'OPENROUTER_API_KEY':'injected-key'}),patch.object(QualificationService,'serve',new=no_serve):
            main()

    def test_actual_episode_sdk_uses_same_reservation_and_cached_publication(self):
        from game_agents.quest_episode_producer import SharedEpisodeProducer,OfflineEpisodeModel
        from game_agents.npc_personality import PersonalityCatalog
        from game_agents.quest_program import fixture_registry
        from game_agents.quest_program_producer import ProjectionRules
        from tests.test_quest_episode_producer import episode,trainer
        gate=PlannerLiveGate(self.root/'episode-budget',config=config(),key='test-key',permission_gate=lambda:self.revision,
            manifest_gate=lambda:None,http_client=self.http)
        model=OfflineEpisodeModel(episode(generated=True))
        catalog=PersonalityCatalog.create(self.root/'personalities.json',world_id='fixture',seed=1)
        producer=SharedEpisodeProducer(self.root/'episodes.sqlite',chat_model=gate.model(model),model_id=config().model,
            personality_catalog=catalog,mode='external',external_gate=gate,max_external_attempts=2)
        self.addCleanup(producer.close)
        result=producer.produce('one',trainer(),fixture_registry(),ProjectionRules(item_resources={'medium':13}))
        self.assertEqual(len(result.episode.segments),2);self.assertEqual(model._calls,2)
        self.assertEqual(result,producer.produce('one',trainer(),fixture_registry(),ProjectionRules(item_resources={'medium':13})))
        self.assertEqual(model._calls,2)

    def test_explicit_segmented_backend_keeps_same_gate_and_limits(self):
        backend=self.backend(segmented=True)
        self.assertTrue(backend.segmented)
        self.assertIs(backend.producer.external_gate,backend.shared_runtime)
        self.assertIs(backend.ordinary_director.producer.external_gate,backend.shared_runtime)
        self.assertIs(backend.shared_runtime.gate,backend.live_gate)
        self.assertEqual(backend.producer.max_external_attempts,3)
        self.assertEqual(backend.shared_runtime.limit,3)
        self.assertEqual(backend.producer.mode,'external')
        self.assertEqual(self.model._calls,0)

if __name__=='__main__':unittest.main()
