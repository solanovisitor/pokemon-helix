"""Actual one-call Deep Agents project tools, no emulator/provider/network."""
import json
from pathlib import Path
import sqlite3
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from copy import deepcopy
from dataclasses import replace

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration,ChatResult
from pydantic import PrivateAttr

from companion.npc_game_context import RecentNativeContextReader,parse_native_request
from companion.npc_project_jobs import ProjectRequestBroker
from companion.npc_worker import NpcWorkerError
from companion.settings import SettingsStore
from companion.shared_npc import SharedNpcDialogue
from game_agents.npc_middleware import project_status_text,RequestProjectArguments,PROJECT_TOOLS
from game_agents.npc_personality import PersonalityCatalog
from test_npc_game_context import fresh_wire,REQUEST,LAUNCH
from test_quest_program_service import BUILD


class ToolModel(BaseChatModel):
    model_name:str='fixture/project-tools'
    max_retries:int=0
    _calls:list=PrivateAttr(default_factory=list)
    _reply:list|None=PrivateAttr(default=None)
    @property
    def _llm_type(self):return 'fixture-project-tools'
    def _generate(self,messages,stop=None,run_manager=None,**kwargs):
        self._calls.append((deepcopy(messages),deepcopy(kwargs)))
        from companion.npc_worker import fixture_model
        if self._reply is None:return fixture_model()._generate(messages,stop=stop,**kwargs)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content='',tool_calls=deepcopy(self._reply)))])


class NpcProjectToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.model=ToolModel();self.brokers=[];self.clock=110
        self.reader=RecentNativeContextReader(self.root/'context',self.root/'history',build_sha256=BUILD,
            branch='isolated',launcher_session=LAUNCH,clock=lambda:110)
        def broker():
            value=ProjectRequestBroker(self.root/'jobs.sqlite',build_sha256=BUILD,branch='isolated',clock=lambda:110)
            self.brokers.append(value);return value
        with patch('companion.shared_npc.fixture_model',lambda:self.model):
            self.provider=SharedNpcDialogue(self.root/'runtime',personality_catalog=PersonalityCatalog.create(
                self.root/'catalog.json',world_id='local-world',seed=1),settings=SettingsStore(self.root/'settings.json'),
                save_id='isolated',clock=lambda:self.clock,game_context_reader=self.reader,project_broker_factory=broker)
            await self.provider.ready()
        self.addAsyncCleanup(self.provider.close)

    def jobs(self):
        with sqlite3.connect(self.root/'jobs.sqlite') as db:
            return db.execute('SELECT state,body FROM npc_project_jobs ORDER BY rowid').fetchall()

    async def invoke(self,*,sequence=1,locale=0,utterance='',available=True):
        request,capture=parse_native_request(fresh_wire(request=replace(REQUEST,request=sequence),locale=locale,available=available))
        return await self.provider(request,utterance,game_capture=capture)

    async def test_actual_sdk_request_then_inspect_is_one_call_per_turn_and_preserves_player_source(self):
        # Compatibility: a real model may propose a project in the same turn as
        # an explicit correction; the dedicated fixture now uses its own tool.
        self.model._reply=[{'name':'request_project','args':{'goal':'Find a useful next project.'},'id':'request'}]
        text=await self.invoke(utterance='less combat; keep the sample')
        self.assertEqual(text,project_status_text({'status':'awaiting_native_context'},'en'))
        rows=self.jobs();self.assertEqual(len(rows),1)
        body=json.loads(rows[0][1])['payload'];self.assertEqual(rows[0][0],'awaiting_native_context')
        self.assertEqual(body['intent_source'],'npc_suggestion')
        self.assertEqual(body['player_utterance'],'less combat; keep the sample')
        self.assertTrue(body['avoid_combat']);self.assertEqual(body['resource_limits'],{'prepared_sample':0})
        self.assertEqual(len(self.model._calls),1)
        self.assertEqual(await self.invoke(utterance='less combat; keep the sample'),text)
        self.assertEqual(len(self.model._calls),1)
        tools=self.model._calls[0][1]['tools'];self.assertEqual({t['function']['name'] for t in tools},PROJECT_TOOLS)
        fields={key for t in tools for key in t['function']['parameters'].get('properties',{})}
        self.assertFalse(fields&{'runtime','intent_source','branch','build_sha256','npc_id','player_utterance'})
        self.model._reply=None
        self.assertEqual(await self.invoke(sequence=2),text)
        self.assertEqual(len(self.jobs()),1);self.assertEqual(len(self.model._calls),2)

    async def test_portuguese_tool_status_uses_native_locale_without_second_call(self):
        self.assertEqual(await self.invoke(locale=1),project_status_text({'status':'awaiting_native_context'},'pt-BR'))
        self.assertEqual(json.loads(self.jobs()[0][1])['payload']['language'],'pt-BR')
        self.assertEqual(len(self.model._calls),1)

    async def test_model_goal_is_not_a_declared_player_preference(self):
        self.model._reply=[{'name':'request_project','args':{'goal':'No combat; preserve the sample.',
            'preferred_styles':['care'],'resource_limits':{'prepared_sample':0}},'id':'suggestion'}]
        await self.invoke()
        body=json.loads(self.jobs()[0][1])['payload'];self.assertFalse(body['avoid_combat'])
        self.assertEqual(body['player_utterance'],'');self.assertEqual(body['intent_source'],'npc_suggestion')
        with sqlite3.connect(self.root/'jobs.sqlite') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM project_player_constraints').fetchone()[0],0)

    async def test_explicit_player_correction_and_reset_reach_broker_after_prior_dialogue(self):
        await self.invoke()
        changed=await self.invoke(sequence=2,utterance='menos combate; preservar a amostra')
        self.assertIn('No combat.',changed);self.assertIn('Sample limit: 0.',changed)
        reset=await self.invoke(sequence=3,utterance='redefinir preferências')
        self.assertIn('Preferences reset.',reset);self.assertIn('Combat allowed.',reset)
        self.assertEqual(len(self.model._calls),3);self.assertEqual(len(self.jobs()),1)

    async def test_preference_tools_are_one_call_localized_and_cannot_supply_model_values(self):
        text=await self.invoke(locale=1,utterance='mais exploração; menos combate; preservar a amostra')
        self.assertIn('Preferências atualizadas.',text);self.assertIn('Sem combate.',text)
        self.assertIn('Mais exploração.',text);self.assertEqual(self.jobs(),[])
        self.model._reply=[{'name':'inspect_project_preferences','args':{},'id':'inspect'}]
        viewed=await self.invoke(sequence=2,locale=1)
        self.assertIn('Suas preferências:',viewed);self.assertIn('Limite de amostras: 0.',viewed)
        self.assertEqual(len(self.model._calls),2)
        self.model._reply=[{'name':'correct_project_preferences','args':{'avoid_combat':False},'id':'forged'}]
        with self.assertRaises(NpcWorkerError):await self.invoke(sequence=3,locale=1)
        self.assertEqual(self.jobs(),[])

    async def test_original_player_can_inspect_every_style_without_model_arguments_or_new_jobs(self):
        await self.invoke(locale=1,utterance='mais exploração; menos desafio')
        for sequence,(name,label) in enumerate((('exploração','Exploração'),('combate','Combate'),('cuidado','Cuidado'),
                ('pesquisa','Pesquisa'),('novidade','Novidade'),('desafio','Desafio')),start=2):
            text=await self.invoke(sequence=sequence,locale=1,utterance=f'ver preferência de {name}')
            value=2 if name=='exploração' else -2 if name=='desafio' else 0
            self.assertEqual(text,f'{label}: {value}. Origem: '+('sua declaração.' if value else 'padrão.'))
            self.assertEqual(len(self.model._calls),sequence)
        self.assertEqual(self.jobs(),[])

    async def six_npcs_with_bounded_queue(self,locale):
        language='pt-BR' if locale else 'en'
        for sequence,npc in enumerate((1,2,3,4,5,6),start=1):
            request,capture=parse_native_request(fresh_wire(
                request=replace(REQUEST,request=sequence,npc=npc),locale=locale))
            text=await self.provider(request,game_capture=capture)
            status='awaiting_native_context' if sequence<=4 else 'unavailable'
            self.assertEqual(text,project_status_text({'status':status},language))
        self.assertEqual(len(self.jobs()),4);self.assertEqual(len(self.model._calls),6)
        with sqlite3.connect(self.root/'runtime/context.sqlite3') as db:
            self.assertEqual(db.execute("SELECT count(*) FROM dispatches WHERE status='complete'").fetchone()[0],6)

    async def test_all_six_npcs_complete_with_deterministic_queue_full_status_en(self):
        await self.six_npcs_with_bounded_queue(0)

    async def test_all_six_npcs_complete_with_deterministic_queue_full_status_pt(self):
        await self.six_npcs_with_bounded_queue(1)

    async def native_publication_statuses(self,locale):
        from companion.quest_program_service import decode_snapshot,decode_storage,validate_payload,wrap_records
        from test_quest_program_service import records,snapshot
        from test_native_trainer_context import completed_storage
        language='pt-BR' if locale else 'en'
        await self.invoke(locale=locale)
        initial_request,initial_capture=parse_native_request(fresh_wire(locale=locale))
        initial=self.reader.fresh(initial_request,initial_capture)
        broker=self.brokers[0]
        claimed=broker.claim(initial.context,native_job='e'*64)
        package=wrap_records(records(),serial=1,instance_id=b'i'*16)
        meta=validate_payload(package)
        broker.publish(claimed,instance_id=meta['instance_id'],serial=meta['serial'],package=meta['package_sha256'])
        for sequence,status in ((2,'active'),(3,'completed')):
            request,capture=parse_native_request(fresh_wire(request=replace(REQUEST,request=sequence),locale=locale))
            wire=bytearray(snapshot(seq=sequence,locale=locale,active=package))
            if status=='completed':
                wire[-256:]=completed_storage(package)
                storage=decode_storage(bytes(wire[-256:]))
                struct.pack_into('<II',wire,80,storage.next_serial,storage.mutation_revision)
            native=bytearray(capture.capture);native[64:2976]=wire
            capture=replace(capture,capture=bytes(native))
            immutable=capture.capture
            response=await self.provider(request,game_capture=capture)
            self.assertEqual(response,project_status_text({'status':status},language))
            self.assertEqual(capture.capture,immutable)
            self.assertNotIn('saved',response.casefold());self.assertNotIn('salv',response.casefold())
            decoded=decode_snapshot(bytes(wire),BUILD,'isolated')
            self.assertEqual(decoded.party,decode_snapshot(initial_capture.capture[64:2976],BUILD,'isolated').party)
            self.assertEqual(len(self.model._calls),sequence)
        self.assertEqual(len(self.jobs()),1)
        self.assertEqual(self.jobs()[0][0],'ready')  # Observed status never rewrites the publication.

    async def test_actual_sdk_inspects_native_active_and_completed_en_without_another_call(self):
        await self.native_publication_statuses(0)

    async def test_actual_sdk_inspects_native_active_and_completed_pt_without_another_call(self):
        await self.native_publication_statuses(1)

    async def test_missing_hnc_preserves_plain_dialogue_and_exposes_no_tools(self):
        self.assertEqual(await self.invoke(available=False),'Look at the water before choosing.')
        self.assertEqual(self.jobs(),[]);self.assertFalse(self.model._calls[0][1].get('tools'))

    async def test_historical_observation_never_enables_project_tools(self):
        request,capture=parse_native_request(fresh_wire())
        observation=self.reader.fresh(request,capture)
        retained=observation.model_copy(update={'kind':'recent_native_observation',
            'native_capture_sha256':None,'request_session':None,'request_epoch':None,'request_sequence':None})
        with patch.object(self.reader,'fresh',return_value=retained):
            self.assertEqual(await self.invoke(),'Look at the water before choosing.')
        self.assertEqual(self.jobs(),[]);self.assertFalse(self.model._calls[0][1].get('tools'))

    async def test_stale_native_observation_refuses_before_model_or_broker(self):
        self.clock=141
        with self.assertRaises(NpcWorkerError):await self.invoke()
        self.assertEqual(self.jobs(),[]);self.assertEqual(self.model._calls,[])

    async def test_forged_identity_argument_never_reaches_broker_and_unknown_is_not_retried(self):
        self.model._reply=[{'name':'request_project','args':{'goal':'A useful project.','intent_source':'player_choice'},'id':'forge'}]
        with self.assertRaises(NpcWorkerError):await self.invoke()
        with self.assertRaises(NpcWorkerError):await self.invoke()
        self.assertEqual(self.jobs(),[]);self.assertEqual(len(self.model._calls),1)

    async def test_two_tool_calls_are_rejected_before_either_enqueues(self):
        self.model._reply=[{'name':'request_project','args':{'goal':'A useful project.'},'id':str(i)} for i in range(2)]
        with self.assertRaises(NpcWorkerError):await self.invoke()
        self.assertEqual(self.jobs(),[]);self.assertEqual(len(self.model._calls),1)

    async def test_unknown_tool_cannot_use_registered_sdk_filesystem_scaffolding(self):
        self.model._reply=[{'name':'read_file','args':{'file_path':'/private'},'id':'forge'}]
        with self.assertRaises(NpcWorkerError):await self.invoke()
        self.assertEqual(self.jobs(),[])

    def test_strict_constraints_and_status_copy_are_bounded(self):
        for values in ({'goal':' '},{'goal':'x'*161},{'goal':'A project.','resource_limits':{'prepared_sample':True}},
                {'goal':'A project.','resource_limits':{'money':1}},{'goal':'A project.','preferred_styles':['care']*2}):
            with self.subTest(values=values),self.assertRaises(ValueError):RequestProjectArguments.model_validate(values)
        from companion.protocol import encode_text,CHARMAP
        reverse={value:key for key,value in CHARMAP.items()}
        for status in ('awaiting_native_context','planning','ready','active','paused','completed','unavailable','unknown','expired','not_found'):
            for language in ('en','pt-BR'):
                text=project_status_text({'status':status},language)
                self.assertLessEqual(len(text),123)
                decoded=''.join(reverse.get(byte,' ') for byte in encode_text(text))
                self.assertEqual(' '.join(decoded.split()),text)

    def test_preference_status_fits_native_four_lines_without_clipping_controls(self):
        from game_agents.npc_middleware import preference_status_text
        from companion.protocol import encode_text,CHARMAP
        reverse={value:key for key,value in CHARMAP.items()}
        for language in ('en','pt-BR'):
            for status in ('preferences','preferences_updated','preferences_reset','preferences_unchanged'):
                for limit in (None,0,999):
                    value={'status':status,'language':language,'explicit':{'avoid_combat':False,'sample_limit':limit,
                        'method':3,'style_weights':dict.fromkeys(('exploration','combat','care','research','novelty','challenge'),2)}}
                    text=preference_status_text(value,language)
                    decoded=' '.join(''.join(reverse.get(byte,' ') for byte in encode_text(text)).split())
                    self.assertEqual(decoded,text);self.assertNotIn('...',text)


class NpcProjectCliTests(unittest.TestCase):
    def test_actual_module_cli_enqueues_and_inspects_through_native_tcp(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            PersonalityCatalog.create(root/'catalog.json',world_id='local-world',seed=1)
            with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
            command=[sys.executable,'-m','companion','--port',str(port),'--npc-runtime','shared',
                '--npc-personalities',str(root/'catalog.json'),'--save-id','isolated','--memory-db',str(root/'memory.sqlite'),
                '--npc-context-store',str(root/'context.sqlite'),'--npc-context-history',str(root/'history.sqlite'),
                '--npc-context-build',BUILD,'--npc-context-branch','isolated','--npc-context-session',LAUNCH,
                '--npc-project-store',str(root/'jobs.sqlite')]
            process=subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
            try:
                deadline=time.monotonic()+20
                while True:
                    if process.poll() is not None:self.fail(process.stderr.read()[-500:])
                    try:connection=socket.create_connection(('127.0.0.1',port),timeout=.2);break
                    except OSError:
                        if time.monotonic()>deadline:self.fail('shared project CLI did not become ready')
                        time.sleep(.02)
                with connection:
                    connection.settimeout(5)
                    for sequence in (1,2):
                        connection.sendall(fresh_wire(request=replace(REQUEST,request=sequence),locale=1))
                        response=b''
                        while not response.endswith(b'\n'):
                            part=connection.recv(640)
                            self.assertTrue(part,'connection closed before response');response+=part
                        self.assertIn(b'|OK|',response)
                        from companion.protocol import encode_text
                        expected=encode_text(project_status_text({'status':'awaiting_native_context'},'pt-BR')).hex().encode()
                        self.assertTrue(response.endswith(b'|'+expected+b'\n'))
                with sqlite3.connect(root/'jobs.sqlite') as db:
                    self.assertEqual(db.execute('SELECT state,locale FROM npc_project_jobs').fetchall(),[('awaiting_native_context','pt-BR')])
                with sqlite3.connect(root/'shared-npc/context.sqlite3') as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM dispatches WHERE status='complete'").fetchone()[0],2)
            finally:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
                process.stderr.close()

    def test_cli_requires_explicit_fresh_native_scope_for_project_tools(self):
        result=subprocess.run([sys.executable,'-m','companion','--npc-project-store','/never-created'],capture_output=True,text=True)
        self.assertEqual(result.returncode,2);self.assertIn('all five native context selectors',result.stderr)


if __name__=='__main__':unittest.main()
