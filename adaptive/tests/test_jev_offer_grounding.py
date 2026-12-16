"""Paired committed replay -> actual SDK offer methods; no tactical execution."""
from dataclasses import replace
import json
from pathlib import Path
import struct
import tempfile
import unittest

from companion.native_trainer_context import NativeContextScope
from companion.npc_project_jobs import ProjectRequest
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import decode_snapshot
from game_agents.jev_offer_grounding import replay_offer_evidence
from game_agents.quest_program import structure_signature,digest
from game_agents.trainer_context import JevContext,TrainerGameContext
from test_quest_program_director_backend import lab_wire,training_context
from test_quest_program_service import BUILD
from test_jev_replay import ring_wire


def with_replay(context,outcome,*,training=False):
    values={name:getattr(context,name) for name in type(context).model_fields}
    replay=bytearray(ring_wire(outcome=outcome))
    if training:
        from test_jev_r5 import training_wire
        replay[16:212]=bytes(training_wire(turn=1))
        struct.pack_into('<I5H2B',replay,212,1,182,182,0 if outcome==2 else 10,
                         0 if outcome==1 else 10,1+(outcome==0),outcome,1)
    values['jev']=JevContext(snapshot_sha256=None,snapshot_wire_hex=None,decoder='jev-r5',
        replay_ring_hex=replay.hex(),build_sha256=BUILD,current_state_available=False)
    values['unavailable_domains']=tuple(x for x in context.unavailable_domains if x!='jev')
    return TrainerGameContext.model_validate(values)


class JevOfferGroundingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.scope=NativeContextScope(world_id='fixture',session_id='controller')
        raw=bytearray(lab_wire())
        # Fresh TGX shows the restored party: full HP and PP, independently of
        # the replay's faint. This is a synthetic native-wire fixture.
        struct.pack_into('<I',raw,128+5*4,12)
        struct.pack_into('<I',raw,128+10*4,1|(35<<16))
        self.snapshot=decode_snapshot(bytes(raw),BUILD,'isolated')
        self.context=training_context(self.snapshot,self.scope)
        self.backends=[]
        self.addCleanup(lambda:[b.close() for b in self.backends])

    def backend(self,name,mask=1022):
        b=director_qualification_backend(build_sha256=BUILD,state_dir=self.root/name,world_id='fixture',capability_mask=mask)
        self.backends.append(b);return b

    def program(self,backend,context,**kwargs):
        result=backend(self.snapshot,slot=0,language='en',trainer_context=context,**kwargs)
        return backend.archive.lookup(result.records.program_sha256)[0]

    @staticmethod
    def actions(program):return {n.capability for n in program.nodes if n.op=='action'}

    def test_paired_committed_faint_changes_actual_method_graph_and_reaches_model_intent(self):
        loss,win=with_replay(self.context,2),with_replay(self.context,1)
        self.assertEqual(loss.party,win.party)
        losing=self.backend('loss');winning=self.backend('win')
        from langchain_core.messages import HumanMessage
        captured=[];original=losing.offline_model._generate
        def capture(messages,*args,**kwargs):
            captured.append(json.loads(next(m.content for m in messages if isinstance(m,HumanMessage))))
            return original(messages,*args,**kwargs)
        object.__setattr__(losing.offline_model,'_generate',capture)
        first=self.program(losing,loss);second=self.program(winning,win)
        self.assertIn(9,self.actions(first));self.assertIn(5,self.actions(first));self.assertNotIn(6,self.actions(first))
        self.assertIn('training',{n.outcome for n in first.nodes if n.op=='end'})
        self.assertNotIn(9,self.actions(second));self.assertIn(4,self.actions(second))
        self.assertNotEqual(structure_signature(first),structure_signature(second))
        self.assertIn('jev.self_faints',captured[0]['intent']['observed_outcomes'])
        self.assertIn([6,[0]],captured[0]['intent']['forbidden_actions'])
        self.assertNotIn('assay',str(captured[0]['intent']['observed_outcomes']))
        self.assertEqual(captured[0]['trainer']['jev']['committed_replay'][-1]['observed_result'],'self_faints')
        self.assertEqual(loss.party,self.context.party)

    def test_restored_current_hp_pp_do_not_inherit_replay_damage_or_predict_a_win(self):
        loss=with_replay(self.context,2);evidence=replay_offer_evidence(loss)
        self.assertEqual(evidence.observed_result,'self_faints')
        self.assertFalse(evidence.current_hp_care);self.assertFalse(evidence.current_pp_care)
        self.assertTrue(evidence.current_companion_ready)
        self.assertTrue(evidence.event_sha256)
        self.assertEqual(evidence.outcome_fact,'jev.self_faints')
        self.assertFalse(loss.jev.forecast_available)

    def test_existing_r5_training_replay_produces_the_same_supported_followup_policy(self):
        first=self.program(self.backend('r5loss'),with_replay(self.context,2,training=True))
        second=self.program(self.backend('r5win'),with_replay(self.context,1,training=True))
        self.assertIn(9,self.actions(first));self.assertNotIn(9,self.actions(second))
        evidence=with_replay(self.context,2,training=True).jev.public()
        self.assertEqual(evidence['committed_replay'][-1]['chosen_action_id'],'move:3')
        self.assertNotIn('rng',str(evidence));self.assertNotIn('opponent_next_action',str(evidence))

    def test_model_cannot_ignore_replay_method_restriction_and_retry_its_invalid_candidate(self):
        practice=self.program(self.backend('practice-source'),with_replay(self.context,2))
        backend=self.backend('forbidden-candidate');original=backend.offline_model._generate
        def wrong_candidate(messages,*args,**kwargs):
            backend.offline_model._candidate=practice
            return original(messages,*args,**kwargs)
        object.__setattr__(backend.offline_model,'_generate',wrong_candidate)
        with self.assertRaisesRegex(ValueError,'planner_outcome_unknown'):
            self.program(backend,with_replay(self.context,1))
        calls=backend.offline_model._calls
        with self.assertRaises(ValueError):self.program(backend,with_replay(self.context,1))
        self.assertEqual(backend.offline_model._calls,calls)

    def test_missing_or_nonterminal_replay_preserves_prior_three_methods(self):
        for name,context in (('missing',self.context),('nonterminal',with_replay(self.context,0))):
            with self.subTest(name=name):
                self.assertIsNone(replay_offer_evidence(context))
                program=self.program(self.backend(name),context)
                self.assertEqual(len(program.nodes[0].choices),3)
                self.assertIn(9,self.actions(program))

    def test_native_gate_and_exact_build_mask_still_limit_replay_practice(self):
        for name,context,mask in (('old-mask',with_replay(self.context,2),510),
                ('native-false',with_replay(training_context(self.snapshot,self.scope,available=False),2),1022)):
            with self.subTest(name=name):
                program=self.program(self.backend(name,mask),context)
                self.assertNotIn(9,self.actions(program));self.assertIn(4,self.actions(program))

    def test_explicit_combat_and_sample_choices_dominate_default_replay_recommendation(self):
        request=ProjectRequest(job_id='c'*64,npc_id='geneticist',language='en',goal='Practice again.',
            preferred_styles=('combat',),resource_limits={},avoid_combat=False,player_utterance='')
        for outcome in (1,2):
            context=with_replay(self.context,outcome)
            program=self.program(self.backend('explicit'+str(outcome)),context,project_request=request)
            self.assertIn(9,self.actions(program));self.assertIn(4,self.actions(program))
        avoid=replace(request,job_id='d'*64,preferred_styles=('research',),avoid_combat=True)
        program=self.program(self.backend('avoid'),with_replay(self.context,2),project_request=avoid)
        self.assertNotIn(9,self.actions(program))

    def test_unknown_current_party_and_active_battle_never_claim_restoration(self):
        loss=with_replay(self.context,2)
        values={name:getattr(loss,name) for name in type(loss).model_fields}
        values['party']=None;values['unavailable_domains']+=('party',)
        values['selected_companion']=loss.selected_companion.model_copy(update={'location':'unknown','individual_id':None})
        unknown=TrainerGameContext.model_validate(values)
        self.assertIsNone(replay_offer_evidence(unknown).current_companion_ready)
        values={name:getattr(loss,name) for name in type(loss).model_fields}
        values['location']=loss.location.model_copy(update={'mode':'battle'})
        self.assertIsNone(replay_offer_evidence(TrainerGameContext.model_validate(values)))

    def test_changed_replay_cannot_rebind_same_producer_request_or_accepted_package(self):
        backend=self.backend('immutable');loss=with_replay(self.context,2)
        first=self.program(backend,loss)
        self.assertEqual(self.program(backend,loss),first)
        with self.assertRaises(ValueError):self.program(backend,with_replay(self.context,1))
        retained,_=backend.archive.lookup(digest(first))
        self.assertEqual(retained,first)

    def test_invalid_commits_and_wrong_build_are_rejected_before_grounding(self):
        raw=bytearray(ring_wire());raw[16+211]=0
        with self.assertRaises(ValueError):
            JevContext(snapshot_sha256=None,snapshot_wire_hex=None,decoder='jev-r5',replay_ring_hex=raw.hex(),
                build_sha256=BUILD,current_state_available=False)
        loss=with_replay(self.context,2)
        values={name:getattr(loss,name) for name in type(loss).model_fields}
        values['jev']=loss.jev.model_copy(update={'build_sha256':'b'*64})
        with self.assertRaises(ValueError):TrainerGameContext.model_validate(values)
