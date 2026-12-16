"""Injected external-model contracts through the real local SDK, no paid calls.

The response graphs intentionally differ from runtime fixtures. This proves
authoring freedom and admission plumbing, not an actual model's game quality.
"""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from companion.field_research import CAPABILITY_MASK
from companion.native_trainer_context import NativeContextAdapter, NativeContextScope, trainer_context_from_snapshot
from companion.npc_project_jobs import ProjectRequest
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import QualificationService, decode_snapshot, validate_payload
from companion.quest_segment_backend import segmented_qualification_backend
from companion.planner_composition import SharedPlannerRuntime
from game_agents.quest_program import CapabilityRegistry, LocalizedText, Node, Choice, QuestProgram, parse, digest
from game_agents.quest_segments import EpisodeProgram, QuestSegment, SegmentNode
from tests.test_field_research import research_wire
from tests.test_quest_program_director_backend import training_context
from tests.test_quest_program_service import BUILD
from tests.test_segment_backend import captured
from tests import test_segmented_world_continuation as continuation_fixtures


class AuthoredModel(BaseChatModel):
    model_name: str = 'test/injected-external-author'
    max_retries: int = 0
    _calls: list = PrivateAttr(default_factory=list)
    _loops: set = PrivateAttr(default_factory=set)
    _closed: int = PrivateAttr(default=0)
    _bad: bool = PrivateAttr(default=False)

    @property
    def _llm_type(self): return 'injected-external-author'

    async def aclose(self): self._closed += 1

    async def _agenerate(self,messages,stop=None,run_manager=None,**kwargs):
        self._loops.add(id(asyncio.get_running_loop()))
        return self._generate(messages,stop=stop,run_manager=run_manager,**kwargs)

    def _generate(self,messages,stop=None,run_manager=None,**kwargs):
        dossier = json.loads(next(m.content for m in messages if isinstance(m,HumanMessage)))
        self._calls.append(dossier)
        if not isinstance(messages[-1],ToolMessage):
            call = dict(name='read_capability_catalog',args={},id='inspect-native-capabilities')
        else:
            registry = parse(CapabilityRegistry,dossier['capabilities'])
            text = lambda en,pt:LocalizedText(en=en,pt=pt)
            if 'episode' in dossier['schema']:
                rows = [dict(op='checkpoint',text=text('A personal field question.','Uma pergunta do campo.')),
                    dict(op='action',capability=3,arguments=(0,),text=text('Compare the evidence.','Compare as evidências.')),
                    dict(op='action',capability=4,arguments=(2,),text=text('Test an exposed signal.','Teste um sinal exposto.')),
                    dict(op='action',capability=6,arguments=(0,),text=text('Mark changes for later.','Marque mudanças para depois.')),
                    dict(op='end',outcome='installation',text=text('A new trail question awaits.','A trilha tem outra pergunta.'))]
                outcome='installation'
                if dossier['intent']['resource_limits'].get('prepared_sample')==0:
                    rows=[dict(op='observe',capability=2,arguments=(0,),text=text('Study our next route.','Estude a próxima rota.')),
                          dict(op='action',capability=9,arguments=(0,),text=text('Practice before exploring.','Treine antes de explorar.')),
                          dict(op='end',outcome='training',text=text('Ready for another crossing.','Pronto para outra travessia.'))]
                    outcome='training'
                nodes = tuple(SegmentNode(id=i,**r,**({'next':i+1} if i<len(rows)-1 else {})) for i,r in enumerate(rows))
                segment = QuestSegment(episode_id='model:question',program_id='model:signal',revision=1,
                    segment_ordinal=0,final=True,origin='generated',build_sha256=registry.build_sha256,
                    capability_pack_sha256=registry.sha256,nodes=nodes)
                result = EpisodeProgram(episode_id='model:question',promised_outcomes=(outcome,),segments=(segment,))
            else:
                cap = 12 if self._bad or 12 in {c.id for c in registry.capabilities} else 11
                alternate = 'routes' in dossier['intent']['player_utterance']
                observed = 1 if 1 in {c.id for c in registry.capabilities} else 2
                installed = 5 if 5 in {c.id for c in registry.capabilities} else 6
                if alternate:
                    nodes = (Node(id=0,op='choice',text=text('Choose your evidence.','Escolha sua evidência.'),choices=(
                        Choice(id=0,label=text('Follow water','Seguir a água'),next=1),
                        Choice(id=1,label=text('Read the device','Ler o dispositivo'),next=2))),
                        Node(id=1,op='observe',capability=observed,arguments=(0,),text=text('Read the local clues.','Leia as pistas locais.'),next=3),
                        Node(id=2,op='observe',capability=installed,arguments=(0,),text=text('Review your earlier work.','Confira seu trabalho anterior.'),next=3),
                        Node(id=3,op='action',capability=cap,arguments=(0,),text=text('Prepare for our next trip.','Prepare a próxima viagem.'),next=4),
                        Node(id=4,op='end',outcome='resource',text=text('A supply with a real cost.','Um recurso com custo real.')))
                else:
                    nodes = (Node(id=0,op='observe',capability=observed,arguments=(0,),text=text('Read the local clues.','Leia as pistas locais.'),next=1),
                        Node(id=1,op='action',capability=cap,arguments=(0,),text=text('Prepare for our next trip.','Prepare a próxima viagem.'),next=2),
                        Node(id=2,op='end',outcome='resource',text=text('A supply with a real cost.','Um recurso com custo real.')))
                result = QuestProgram(program_id='model:authored',origin='generated',build_sha256=registry.build_sha256,
                    capability_pack_sha256=registry.sha256,nodes=nodes)
            call = dict(name=type(result).__name__,args=result.model_dump(mode='json'),id='authored-response')
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content='',tool_calls=[call]))])


class ExternalAuthoringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name);self.model = AuthoredModel();self.phases=[]
        self.backend = director_qualification_backend(build_sha256=BUILD,state_dir=self.path/'director',
            world_id='fixture',capability_mask=CAPABILITY_MASK,chat_model=self.model,model_id=self.model.model_name,
            external_gate=lambda *args:self.phases.append(args),max_external_attempts=8)
        self.addCleanup(self.backend.close)
        self.scope = NativeContextScope(world_id='fixture',session_id='external-author')

    def selected(self,raw,request=None):
        snapshot=decode_snapshot(raw,BUILD,'isolated')
        return self.backend(snapshot,slot=0,language='en',trainer_context=trainer_context_from_snapshot(
            snapshot,scope=self.scope,observed_at=1790000000),project_request=request)

    def request(self,utterance):
        return ProjectRequest(job_id=digest(utterance),npc_id='ada',language='en',goal='Investigate supplies for our next crossing.',
            preferred_styles=('exploration','research'),resource_limits={},avoid_combat=True,player_utterance=utterance)

    def test_external_model_authors_distinct_graphs_and_receives_player_goal_without_template_selection(self):
        with patch('companion.field_research.offers',side_effect=AssertionError('fixture template called')), patch(
                'companion.quest_program_director_backend.pack_offers',side_effect=AssertionError('template packing called')):
            first=self.selected(research_wire(),self.request('Follow this water with my companion.'))
            second=self.selected(research_wire(seq=2),self.request('Give me routes based on the evidence I collected.'))
        a,_=self.backend.archive.lookup(first.records.program_sha256)
        b,_=self.backend.archive.lookup(second.records.program_sha256)
        self.assertEqual([n.op for n in a.nodes],['observe','action','end'])
        self.assertEqual(b.nodes[0].op,'choice');self.assertEqual(len(b.nodes[0].choices),2)
        self.assertNotEqual(first.records.program_sha256,second.records.program_sha256)
        dossier=self.model._calls[-1]
        self.assertEqual(dossier['intent']['player_utterance'],'Give me routes based on the evidence I collected.')
        self.assertEqual(dossier['intent']['goal'],'Investigate supplies for our next crossing.')
        self.assertEqual(dossier['role'],'ada')
        self.assertNotIn('program',dossier)
        self.assertIn(11,{c['id'] for c in dossier['capabilities']['capabilities']})
        self.assertEqual(dossier['admission']['resources']['founder_first_move_pp'],12)

    def test_cosmetic_repetition_and_unavailable_actions_are_refused_without_synthetic_fallback(self):
        self.selected(research_wire())
        with self.assertRaisesRegex(ValueError,'authored_requires_new_method'):
            self.selected(research_wire(seq=2))
        calls=len(self.model._calls)
        with self.assertRaisesRegex(ValueError,'no_feasible_candidate'):
            self.selected(research_wire(seq=3,pp=1))
        self.assertEqual(len(self.model._calls),calls)
        self.model._bad=True
        with self.assertRaisesRegex(ValueError,'planner_outcome_unknown'):
            self.selected(research_wire(seq=4),self.request('An impossible processing request.'))
        calls=len(self.model._calls)
        with self.assertRaisesRegex(ValueError,'planner_outcome_unknown'):
            self.selected(research_wire(seq=4),self.request('An impossible processing request.'))
        self.assertEqual(len(self.model._calls),calls)

    def test_accepted_pin_survives_spent_cost_without_regeneration(self):
        adapter=NativeContextAdapter(self.path/'context.sqlite',scope=self.scope);self.addCleanup(adapter.close)
        service=QualificationService(self.path/'wire.sqlite',build_sha256=BUILD,backend=self.backend,
            context_adapter=adapter,capability_mask=CAPABILITY_MASK);self.addCleanup(service.close)
        first=decode_snapshot(research_wire(),BUILD,'isolated')
        raw=asyncio.run(service.resolve_for_transport(first,slot=0,language='en'))
        current=decode_snapshot(research_wire(seq=2,active=raw,pp=10,cargo=1,checkpoint=2,effects=1<<1),BUILD,'isolated')
        calls=len(self.model._calls)
        self.assertEqual(asyncio.run(service.resolve_for_transport(current,slot=0,language='en')),raw)
        self.assertEqual(len(self.model._calls),calls)

    def test_native_need_change_allows_honest_renewal_without_claiming_new_mechanics(self):
        first=self.selected(research_wire())
        second=self.selected(research_wire(seq=2,processed=1))
        self.assertEqual(first.records.program_sha256,second.records.program_sha256)
        with self.backend.runtime.connect() as db:
            rows=db.execute('SELECT novel,reason FROM authored_publications ORDER BY rowid').fetchall()
        self.assertEqual(rows,[(1,'new_method'),(0,'renewed_native_need')])
        calls=len(self.model._calls)
        self.selected(research_wire(seq=2,processed=1))
        with self.assertRaisesRegex(ValueError,'planner_stale_context'):
            self.selected(research_wire())
        self.assertEqual(len(self.model._calls),calls)
        with self.assertRaisesRegex(ValueError,'authored_requires_new_method_or_changed_need'):
            self.selected(research_wire(seq=3,processed=1))

    def test_explicit_method_preference_reaches_author_without_selecting_its_graph(self):
        snapshot=decode_snapshot(research_wire(),BUILD,'isolated')
        context=trainer_context_from_snapshot(snapshot,scope=self.scope,observed_at=1790000000)
        self.backend.runtime.correct(context,goal=2,control_id='prefer-sensitive-method')
        self.selected(research_wire(),self.request('Prepare supplies for this crossing.'))
        intent=self.model._calls[-1]['intent']
        self.assertIn('Player prefers a change sensor when feasible.',intent['goal'])
        self.assertEqual(intent['player_utterance'],'Prepare supplies for this crossing.')


class SharedExternalContinuityTests(unittest.TestCase):
    # Reuse native wire helpers, not the fixture backend's test cases.
    decode = continuation_fixtures.SegmentedWorldContinuationTests.decode
    research = continuation_fixtures.SegmentedWorldContinuationTests.research
    resolve = continuation_fixtures.SegmentedWorldContinuationTests.resolve

    def setUp(self):
        continuation_fixtures.SegmentedWorldContinuationTests.setUp(self)
        self.service.close();self.backend.close()
        self.model=AuthoredModel();self.phases=[]
        self.backend=segmented_qualification_backend(build_sha256=BUILD,state_dir=self.path/'external',world_id='fixture',
            capability_mask=CAPABILITY_MASK,chat_model=self.model,model_id=self.model.model_name,
            external_gate=lambda *args:self.phases.append(args),max_external_attempts=3)
        self.addCleanup(self.backend.close)
        self.service=QualificationService(self.path/'external.sqlite',build_sha256=BUILD,backend=self.backend,
            context_adapter=self.adapter,history_store=self.history,capability_mask=CAPABILITY_MASK)
        self.addCleanup(self.service.close)

    def test_external_episode_and_later_resources_share_three_attempts_one_loop_and_one_close(self):
        async def exercise():
            episode=await self.resolve(self.decode(captured()))
            self.assertEqual(validate_payload(episode)['format_version'],2)
            final=self.decode(captured(payload=episode,seq=2,flags=95,condition=2,checkpoint=4,effects=14,status=2))
            field=self.research(3,serial=2,final_slot=final.storage.slots[0],condition=2)
            culture=await self.resolve(field,slot=1)
            self.assertEqual(validate_payload(culture)['format_version'],1)
            lab=self.research(4,serial=3,final_slot=final.storage.slots[0],condition=2,cargo=1,field=False)
            food=await self.resolve(lab,slot=1)
            self.assertEqual(validate_payload(food)['format_version'],1)
            attempts=[phase for phase,_ in self.phases if phase=='dispatch']
            self.assertEqual(len(attempts),3);self.assertEqual(len(self.model._loops),1)
            self.assertIs(self.backend.producer._owned_loop,self.backend.ordinary_director.producer._owned_loop)
            calls=len(self.model._calls)
            with self.assertRaisesRegex(ValueError,'external_planner_budget_exhausted'):
                await self.resolve(self.research(5,serial=4,final_slot=final.storage.slots[0],condition=2,processed=1),slot=1)
            self.assertEqual(len(self.model._calls),calls)
            self.backend.close();self.assertEqual(self.model._closed,1)
            self.backend.close();self.assertEqual(self.model._closed,1)
        asyncio.run(exercise())

    def test_external_episode_can_choose_training_without_sample_from_full_catalog(self):
        snapshot=self.decode(captured())
        context=training_context(snapshot,self.adapter.scope)
        self.backend.runtime.correct(context,goal=2,control_id='explicit-sensitive')
        request=ProjectRequest(job_id=digest('training-before-exploration'),npc_id='ada',language='en',
            goal='Prepare my companion for the next crossing.',preferred_styles=('combat','exploration'),
            resource_limits={'prepared_sample':0},avoid_combat=False,
            player_utterance='Practice first, and keep my research sample.')
        candidate=self.backend(snapshot,slot=0,language='en',trainer_context=context,project_request=request)
        self.assertEqual({c.id for c in candidate.registry.capabilities},{1,2,3,4,5,6,9})
        self.assertEqual(candidate.episode.promised_outcomes,('training',))
        self.assertEqual([n.capability for n in candidate.episode.segments[0].nodes],[2,9,0])
        self.assertTrue(candidate.eligibility.needs_training)
        unavailable=training_context(snapshot,self.adapter.scope,available=False)
        self.assertFalse(candidate.eligibility.available(snapshot,unavailable))
        intent=self.model._calls[-1]['intent']
        self.assertEqual(intent['resource_limits'],{'prepared_sample':0})
        self.assertIn('Player prefers a change sensor when feasible.',intent['goal'])
        self.assertEqual(intent['player_utterance'],request.player_utterance)
        calls=len(self.model._calls)
        repeated=self.backend(snapshot,slot=0,language='en',trainer_context=context,project_request=request)
        self.assertEqual(repeated.records,candidate.records)
        self.assertEqual(len(self.model._calls),calls)


class SharedAttemptLedgerTests(unittest.TestCase):
    def test_factory_imports_original_v1_episode_attempts_before_any_schema_can_dispatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            with sqlite3.connect(root/'episodes.sqlite3') as db:
                db.execute('CREATE TABLE planner_settings(key TEXT PRIMARY KEY,value TEXT)')
                db.execute("INSERT INTO planner_settings VALUES('external_started','1')")
            model=AuthoredModel();calls=[]
            backend=segmented_qualification_backend(build_sha256=BUILD,state_dir=root,world_id='fixture',
                capability_mask=CAPABILITY_MASK,chat_model=model,model_id=model.model_name,
                external_gate=lambda *args:calls.append(args),max_external_attempts=1)
            try:
                snapshot=decode_snapshot(captured(),BUILD,'isolated')
                with self.assertRaisesRegex(ValueError,'external_planner_budget_exhausted'):
                    backend(snapshot,slot=0,language='en',trainer_context=trainer_context_from_snapshot(snapshot,
                        scope=NativeContextScope(world_id='fixture',session_id='legacy'),observed_at=1790000000))
                self.assertEqual(model._calls,[]);self.assertEqual(calls,[])
            finally:backend.close()

    def test_schema_switch_restart_and_migration_cannot_reset_spent_attempts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);prior=root/'episodes.sqlite3'
            with sqlite3.connect(prior) as db:
                db.execute('CREATE TABLE planner_settings(key TEXT PRIMARY KEY,value TEXT)')
                db.execute("INSERT INTO planner_settings VALUES('external_started','2')")
            calls=[]
            def pool(limit=3):
                return SharedPlannerRuntime(root/'shared.sqlite3',build=BUILD,model='test/model',max_attempts=limit,
                    gate=lambda *args:calls.append(args),prior_producers=(prior,))
            first=pool();first('dispatch',{'request_sha256':'a'*64})
            self.assertEqual(len(calls),1)
            with self.assertRaisesRegex(ValueError,'external_planner_budget_exhausted'):
                pool()('dispatch',{'request_sha256':'b'*64})
            with self.assertRaisesRegex(ValueError,'shared_planner_configuration_changed'):
                pool(4)
            # Exact publication checks forward to the original gate without
            # claiming another attempt, even after the total is exhausted.
            pool()('publication',{'request_sha256':'a'*64,'program_sha256':'c'*64})
            self.assertEqual(len(calls),2)

    def test_failed_or_uncertain_gate_keeps_its_shared_attempt(self):
        with tempfile.TemporaryDirectory() as temporary:
            def revoked(*_):raise ValueError('revoked')
            path=Path(temporary)/'shared.sqlite3'
            first=SharedPlannerRuntime(path,build=BUILD,model='test/model',max_attempts=1,gate=revoked)
            with self.assertRaisesRegex(ValueError,'revoked'):
                first('dispatch',{'request_sha256':'a'*64})
            restarted=SharedPlannerRuntime(path,build=BUILD,model='test/model',max_attempts=1,gate=lambda *_:None)
            with self.assertRaisesRegex(ValueError,'external_planner_budget_exhausted'):
                restarted('dispatch',{'request_sha256':'b'*64})


if __name__=='__main__':unittest.main()
