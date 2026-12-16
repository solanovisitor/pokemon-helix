"""Live boundary qualification with injected HTTP only; never a provider call."""
import asyncio
from dataclasses import asdict,replace
import json
import os
from pathlib import Path
import sqlite3
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from companion.npc_live import NpcLiveConfig,NpcLiveError,NpcLiveSession,NpcLiveTurn
from companion.npc_game_context import RecentNativeContextReader,parse_native_request
from companion.npc_project_jobs import ProjectRequestBroker
from companion.npc_worker import NpcWorkerError
from companion.settings import SettingsStore
from companion.shared_npc import SharedNpcDialogue
from game_agents.npc_personality import PersonalityCatalog
from test_npc_game_context import fresh_wire,REQUEST,LAUNCH
from test_quest_program_service import BUILD


CONFIG=NpcLiveConfig('test-only','test/model','injected-provider',32768,'1','2',3,'0.1')


class Response:
    status_code=200
    def __init__(self,value):self.value=value;self.content=json.dumps(value).encode()
    def json(self):return self.value


class Http:
    def __init__(self):
        self.owner=threading.get_ident();self.calls=[];self.closed=None;self.before_post=None
        self.catalog={'data':{'id':CONFIG.model,
            'architecture':{'input_modalities':['text'],'output_modalities':['text']},
            'endpoints':[{'tag':CONFIG.provider,'context_length':32768,'status':0,
             'pricing':{'prompt':'0.000001','completion':'0.000002','request':'0','image':'0'}}]}}
        self.response={'choices':[{'finish_reason':'tool_calls','message':{'role':'assistant','content':None,
            'tool_calls':[{'id':'proposal','type':'function','function':{'name':'request_project',
                'arguments':'{"goal":"Find a useful next project."}'}}]}}],'usage':{'cost':0.0001}}
    def get(self,url,**kwargs):
        self.calls.append(('get',threading.get_ident(),url));return Response(self.catalog)
    def post(self,url,**kwargs):
        self.calls.append(('post',threading.get_ident(),kwargs['json']))
        if self.before_post:self.before_post()
        return Response(self.response)
    def close(self):self.closed=threading.get_ident()


class LiveNpcTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.settings=SettingsStore(self.root/'settings.json')
        self.settings.update({'connectivity':'ask'},expected_revision=0)
        self.catalog=PersonalityCatalog.create(self.root/'catalog.json',world_id='local-world',seed=1)
        self.reader=RecentNativeContextReader(self.root/'contexts',self.root/'history',build_sha256=BUILD,
            branch='isolated',launcher_session=LAUNCH,clock=lambda:110)
        self.clients=[];self.config=CONFIG;self.gate=lambda:None
        self.providers=[]
        self.addAsyncCleanup(self.close)

    async def close(self):
        for provider in self.providers:await provider.close()

    async def provider(self):
        def client():
            value=Http();self.clients.append(value);return value
        provider=SharedNpcDialogue(self.root/'runtime',personality_catalog=self.catalog,settings=self.settings,
            save_id='isolated',clock=lambda:110,game_context_reader=self.reader,
            project_broker_factory=lambda:ProjectRequestBroker(self.root/'jobs',build_sha256=BUILD,branch='isolated',clock=lambda:110),
            mode='openrouter',live_config=self.config,live_key='injected-test-key',provider_gate=lambda:self.gate(),live_http_factory=client)
        self.providers.append(provider);await provider.ready();return provider

    async def invoke(self,provider,sequence=1,*,available=True):
        request,capture=parse_native_request(fresh_wire(request=replace(REQUEST,request=sequence),available=available))
        return await provider(request,game_capture=capture)

    def journal(self):
        with sqlite3.connect(self.root/'runtime/npc-live.sqlite3') as db:
            return db.execute('SELECT reserved_nanos,state,actual_nanos FROM live_attempts ORDER BY rowid').fetchall()

    def jobs(self):
        with sqlite3.connect(self.root/'jobs') as db:return db.execute('SELECT count(*) FROM npc_project_jobs').fetchone()[0]

    async def test_actual_sdk_one_call_tools_rate_envelope_and_owned_client_lifetime(self):
        provider=await self.provider();text=await self.invoke(provider)
        self.assertIn('Review a project at the equipment',text)
        client=self.clients[0];posts=[call for call in client.calls if call[0]=='post']
        self.assertEqual(len(posts),1);body=posts[0][2]
        self.assertEqual(body['model'],CONFIG.model);self.assertEqual(body['max_tokens'],128)
        self.assertEqual(body['provider']['max_price'],{'prompt':1.,'completion':2.,'request':0,'image':0})
        self.assertFalse(body['provider']['allow_fallbacks']);self.assertTrue(body['provider']['require_parameters'])
        self.assertEqual(body['provider']['only'],[CONFIG.provider])
        self.assertFalse(body['reasoning']['enabled']);self.assertEqual(len(body['tools']),4)
        self.assertNotIn('cache_control',json.dumps(body));self.assertEqual(self.jobs(),1)
        self.assertEqual(self.journal(),[(CONFIG.reserve_nanos,'responded',100000)])
        self.assertEqual(await self.invoke(provider),text)
        self.assertEqual(len([call for call in client.calls if call[0]=='post']),1)
        await provider.close();self.providers.remove(provider)
        self.assertNotEqual(client.owner,threading.get_ident())
        self.assertEqual(client.closed,client.owner);self.assertTrue(all(call[1]==client.owner for call in client.calls))

    async def test_budget_and_unknown_attempt_persist_across_restart(self):
        self.config=replace(CONFIG,max_calls=1)
        provider=await self.provider();self.clients[0].before_post=lambda:(_ for _ in ()).throw(TimeoutError())
        with self.assertRaises(NpcWorkerError):await self.invoke(provider)
        self.assertEqual(self.journal(),[(CONFIG.reserve_nanos,'unknown',None)])
        await provider.close();self.providers.remove(provider)
        provider=await self.provider()
        with self.assertRaises(NpcWorkerError):await self.invoke(provider)
        with self.assertRaises(NpcWorkerError):await self.invoke(provider,2)
        self.assertEqual(len(self.journal()),1)
        self.assertFalse(any(call[0]=='post' for call in self.clients[1].calls));self.assertEqual(self.jobs(),0)

    async def test_currency_ceiling_cannot_be_reset_by_changed_budget_id(self):
        self.config=replace(CONFIG,max_total_usd='0.034')
        provider=await self.provider();await self.invoke(provider)
        with self.assertRaises(NpcWorkerError):await self.invoke(provider,2)
        self.assertEqual(len(self.journal()),1)
        await provider.close();self.providers.remove(provider)
        self.config=replace(self.config,budget_id='attempted-reset')
        with self.assertRaises(NpcLiveError):await self.provider()
        failed=self.providers.pop()
        with self.assertRaises(NpcWorkerError):await failed.close()
        self.assertEqual(self.clients[-1].owner,self.clients[-1].closed)

    async def test_revocation_after_provider_return_prevents_tool_effect_and_memory_publication(self):
        provider=await self.provider()
        self.clients[0].before_post=lambda:self.settings.update({'connectivity':'offline'},expected_revision=1)
        with self.assertRaises(NpcWorkerError):await self.invoke(provider)
        self.assertEqual(self.jobs(),0);self.assertEqual(self.journal()[0][1],'unknown')
        with sqlite3.connect(self.root/'runtime/context.sqlite3') as db:
            self.assertEqual(db.execute('SELECT status FROM dispatches').fetchall(),[('unknown',)])

    async def test_credential_gate_revoked_after_response_also_blocks_tools(self):
        provider=await self.provider()
        def revoke():self.gate=lambda:(_ for _ in ()).throw(ValueError('configuration changed'))
        self.clients[0].before_post=revoke
        with self.assertRaises(NpcWorkerError):await self.invoke(provider)
        self.assertEqual(self.jobs(),0)

    async def test_cancellation_retains_worker_lease_and_blocks_late_tool(self):
        provider=await self.provider();entered=threading.Event();release=threading.Event()
        self.clients[0].before_post=lambda:(entered.set(),release.wait(timeout=3))
        task=asyncio.create_task(self.invoke(provider))
        try:
            await asyncio.to_thread(entered.wait,2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
            with self.assertRaises(NpcWorkerError):await self.invoke(provider,2)
        finally:release.set()
        await provider.close();self.providers.remove(provider)
        self.assertEqual(self.jobs(),0);self.assertEqual(self.journal()[0][1],'unknown')

    async def test_expired_deadline_after_provider_result_cannot_enqueue_or_publish(self):
        provider=await self.provider();now=[0.]
        class Turn(NpcLiveTurn):
            def __init__(self):super().__init__(clock=lambda:now[0])
        self.clients[0].before_post=lambda:now.__setitem__(0,8.)
        with patch('companion.npc_live.NpcLiveTurn',Turn),self.assertRaises(NpcWorkerError):await self.invoke(provider)
        self.assertEqual(self.jobs(),0);self.assertEqual(self.journal()[0][1],'unknown')

    async def test_missing_fresh_capture_and_model_catalog_drift_fail_before_paid_dispatch(self):
        provider=await self.provider()
        with self.assertRaises(NpcWorkerError):await self.invoke(provider,available=False)
        self.assertEqual(self.clients[0].calls,[])
        self.clients[0].catalog['data']['endpoints'][0]['context_length']=32769
        with self.assertRaises(NpcWorkerError):await self.invoke(provider,2)
        self.assertFalse(any(call[0]=='post' for call in self.clients[0].calls));self.assertEqual(self.journal(),[])

    async def test_provider_cost_above_envelope_trips_durable_fault(self):
        provider=await self.provider();self.clients[0].response['usage']['cost']=1
        with self.assertRaises(NpcWorkerError):await self.invoke(provider)
        with self.assertRaises(NpcWorkerError):await self.invoke(provider,2)
        self.assertEqual(sum(call[0]=='post' for call in self.clients[0].calls),1)
        self.assertEqual(self.jobs(),0)

    async def test_endpoint_rate_fee_cache_and_conditional_unknowns_refuse_before_post(self):
        provider=await self.provider();client=self.clients[0]
        original=json.loads(json.dumps(client.catalog))
        changes=({'pricing':{'prompt':'0.000002','completion':'0.000002'}},
                 {'pricing':{'prompt':'0.000001','completion':'0.000002','request':'0.01'}},
                 {'supports_implicit_caching':True},
                 {'pricing':{'prompt':'0.000001','completion':'0.000002','overrides':[{'prompt':'0.1'}]}},
                 {'tag':'other-provider'})
        for sequence,change in enumerate(changes,1):
            client.catalog=json.loads(json.dumps(original));client.catalog['data']['endpoints'][0].update(change)
            with self.subTest(change=change),self.assertRaises(NpcWorkerError):await self.invoke(provider,sequence)
        self.assertFalse(any(call[0]=='post' for call in client.calls));self.assertEqual(self.journal(),[])

    async def test_revoke_then_reenable_is_still_a_changed_permission_revision(self):
        provider=await self.provider()
        def change():
            self.settings.update({'connectivity':'offline'},expected_revision=1)
            self.settings.update({'connectivity':'ask'},expected_revision=2)
        self.clients[0].before_post=change
        with self.assertRaises(NpcWorkerError):await self.invoke(provider)
        self.assertEqual(self.jobs(),0)

    async def test_real_module_live_cli_starts_idle_without_any_provider_dispatch(self):
        config=self.root/'envelope.json';config.write_text(json.dumps(asdict(CONFIG)))
        with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
        command=[sys.executable,'-m','companion','--port',str(port),'--mode','openrouter','--model',CONFIG.model,
            '--npc-runtime','shared','--npc-personalities',str(self.root/'catalog.json'),
            '--npc-live-config',str(config),'--settings',str(self.root/'settings.json'),
            '--save-id','isolated','--memory-db',str(self.root/'cli/memory.sqlite'),
            '--npc-context-store',str(self.root/'cli/context'),'--npc-context-history',str(self.root/'cli/history'),
            '--npc-context-build',BUILD,'--npc-context-branch','isolated','--npc-context-session',LAUNCH]
        process=subprocess.Popen(command,env={**os.environ,'OPENROUTER_API_KEY':'explicit-test-no-dispatch'},
            stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+15
            while True:
                if process.poll() is not None:self.fail(process.stderr.read()[-500:])
                try:connection=socket.create_connection(('127.0.0.1',port),timeout=.2);break
                except OSError:
                    if time.monotonic()>deadline:self.fail('shared live CLI failed to listen')
                    await asyncio.sleep(.02)
            connection.close();process.terminate();self.assertEqual(process.wait(timeout=3),0)
            with sqlite3.connect(self.root/'cli/shared-npc/npc-live.sqlite3') as db:
                self.assertEqual(db.execute('SELECT count(*) FROM live_attempts').fetchone()[0],0)
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=3)
            process.stderr.close()


class LiveConfigurationTests(unittest.TestCase):
    def test_explicit_complete_config_and_cli_refuses_without_currency_envelope(self):
        self.assertEqual(CONFIG.reserve_nanos,33024000)
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'live.json';path.write_text(json.dumps(asdict(CONFIG)))
            self.assertEqual(NpcLiveConfig.load(path),CONFIG)
            for changed in ({'max_calls':True},{'max_total_usd':'NaN'},{'context_token_ceiling':0},{'prompt_usd_per_million':1}):
                with self.subTest(changed=changed),self.assertRaises(NpcLiveError):replace(CONFIG,**changed)
            result=subprocess.run([sys.executable,'-m','companion','--mode','openrouter','--npc-runtime','shared',
                '--npc-personalities','missing','--model',CONFIG.model],capture_output=True,text=True)
            self.assertEqual(result.returncode,2);self.assertIn('--npc-live-config',result.stderr)

    def test_elapsed_lease_rejects_dispatch(self):
        now=[10.];turn=NpcLiveTurn(clock=lambda:now[0],timeout=1)
        turn.check();now[0]=11.
        with self.assertRaises(NpcLiveError):turn.check()
