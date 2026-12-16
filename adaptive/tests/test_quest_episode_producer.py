"""Actual Deep Agents episode tools with injected offline models; no provider calls."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from game_agents.npc_personality import PersonalityCatalog
from game_agents.quest_program import LocalizedText, fixture_registry, digest
from game_agents.quest_program_producer import PlannerIntent, ProjectionRules
from game_agents.quest_episode_producer import (
    SharedEpisodeProducer, OfflineEpisodeModel, episode_structure_signature,
)
from game_agents.quest_segments import EpisodeProgram, QuestSegment, SegmentNode
from game_agents.trainer_context import Progress, Preference
from test_trainer_game_context import context, provenance, inventory, event


def episode(*, extra_cost=False, generated=False):
    registry=fixture_registry()
    text=LocalizedText(en="Use the approved method.",pt="Use o método aprovado.")
    def node(index,op,cap=0,arg=0,next=255,outcome="none"):
        return SegmentNode(id=index,op=op,capability=cap,
            arguments=(arg,) if cap else (),text=text,next=next,outcome=outcome)
    parts=[(node(0,"observe",1,next=1),node(1,"action",4,1,next=2),node(2,"next_segment")),
        ((node(0,"action",4,1,next=1),) if extra_cost else ())]
    shift=int(extra_cost)
    parts[1] += (node(shift,"observe",3,1,next=shift+1),
        node(shift+1,"action",5,next=shift+2),node(shift+2,"end",outcome="installation"))
    return EpisodeProgram(episode_id="fixture:episode",promised_outcomes=("installation",),
        segments=tuple(QuestSegment(episode_id="fixture:episode",program_id=f"fixture:part:{i}",
            revision=i+1,segment_ordinal=i,final=i==1,
            origin="generated" if generated else "synthetic_fixture",
            build_sha256=registry.build_sha256,capability_pack_sha256=registry.sha256,nodes=nodes)
            for i,nodes in enumerate(parts)))


def trainer(*,quantity=1,revision=1,epoch=1,session="session:1",**updates):
    registry=fixture_registry()
    return context(provenance=provenance(build_sha256=registry.build_sha256,
        capability_manifest_sha256=registry.sha256,revision=revision,native_epoch=epoch,session_id=session),
        inventory=inventory(quantity),progress=Progress(equipment=("reader",)),**updates)


class BadToolModel(OfflineEpisodeModel):
    def _generate(self,messages,**kwargs):
        self._calls += 1
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="",tool_calls=[
            {"name":"write_file","args":{"file_path":"/tmp/forbidden","content":"no"},"id":"bad"}]))])


class LoopModel(OfflineEpisodeModel):
    def _generate(self,messages,**kwargs):
        self._calls += 1
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="",tool_calls=[
            {"name":"read_capability_catalog","args":{},"id":f"repeat-{self._calls}"}]))])


class AffineModel(OfflineEpisodeModel):
    _owner=PrivateAttr(default=None)
    _closed_owner=PrivateAttr(default=None)
    async def _agenerate(self,messages,**kwargs):
        owner=(threading.get_ident(),asyncio.get_running_loop())
        if self._owner is None:self._owner=owner
        if self._owner!=owner:raise RuntimeError("provider loop changed")
        await asyncio.sleep(0)
        return self._generate(messages,**kwargs)
    async def aclose(self):
        self._closed_owner=(threading.get_ident(),asyncio.get_running_loop())
        if self._owner is not None and self._closed_owner!=self._owner:raise RuntimeError("wrong close loop")


class EpisodeProducerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.registry=fixture_registry();self.rules=ProjectionRules(item_resources={"medium":13})
        self.catalog=PersonalityCatalog.create(self.root/"personalities.json",world_id="fixture",seed=20260922)

    def producer(self,model=None,*,path="planner.sqlite3",**kwargs):
        self.model=model or OfflineEpisodeModel(episode())
        result=SharedEpisodeProducer(self.root/path,chat_model=self.model,model_id=self.model.model_name,
            personality_catalog=self.catalog,**kwargs)
        self.addCleanup(result.close)
        return result

    def call(self,producer,request="one",state=None,**kwargs):
        return producer.produce(request,state or trainer(),self.registry,self.rules,**kwargs)

    def test_actual_sdk_catalog_then_typed_episode_and_cross_segment_admission(self):
        with patch.object(socket.socket,"connect",side_effect=AssertionError("network forbidden")):
            producer=self.producer();result=self.call(producer)
        self.assertEqual((self.model._calls,self.model._catalog_calls),(2,1))
        self.assertEqual(result.episode,episode())
        self.assertEqual(result.admission.segments,2)
        self.assertEqual(result.admission.outcomes,("installation",))
        self.assertEqual(result.admission.mode,"synthetic_fixture")
        self.assertEqual(result.source,"offline_sdk_fixture")
        self.assertEqual(len(result.request_sha256),64)

    def test_exact_retry_and_restart_return_immutable_episode_without_model(self):
        first=self.producer();result=self.call(first)
        self.assertEqual(self.call(first),result);self.assertEqual(self.model._calls,2)
        first.close()
        other=OfflineEpisodeModel(episode(extra_cost=True));second=self.producer(other)
        self.assertEqual(self.call(second),result);self.assertEqual(other._calls,0)
        with self.assertRaisesRegex(ValueError,"request_rebinding"):
            self.call(second,intent=PlannerIntent(goal="A different goal."))

    def test_cumulative_resource_shortfall_is_unknown_and_never_retried(self):
        producer=self.producer(OfflineEpisodeModel(episode(extra_cost=True)))
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):self.call(producer)
        calls=self.model._calls
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):self.call(producer)
        self.assertEqual(self.model._calls,calls)
        with sqlite3.connect(producer.path) as db:
            self.assertEqual(db.execute("SELECT status,result FROM planner_requests").fetchone(),("unknown",None))
        producer.close();new=self.producer(OfflineEpisodeModel(episode()))
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):self.call(new)
        self.assertEqual(self.model._calls,0)

    def test_forbidden_later_action_refused_and_resource_correction_changes_feasibility(self):
        blocked=self.producer()
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):
            self.call(blocked,intent=PlannerIntent(forbidden_actions=((5,(0,)),)))
        allowed=self.producer(OfflineEpisodeModel(episode(extra_cost=True)),path="cost.sqlite3")
        result=self.call(allowed,state=trainer(quantity=2))
        self.assertEqual(result.admission.segments,2)
        denied=self.producer(OfflineEpisodeModel(episode(extra_cost=True)),path="limit.sqlite3")
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):
            self.call(denied,state=trainer(quantity=2),intent=PlannerIntent(resource_limits={"medium":1}))

    def test_full_episode_cannot_replace_accepted_negotiation(self):
        producer=self.producer()
        with self.assertRaisesRegex(ValueError,"requires_segment_boundary"):
            self.call(producer,intent=PlannerIntent(task="negotiate"))
        self.assertEqual(self.model._calls,0)

    def test_forbidden_filesystem_and_unbounded_tool_loop_cannot_publish(self):
        for model in (BadToolModel(),LoopModel()):
            with self.subTest(model=model._llm_type):
                producer=self.producer(model,path=type(model).__name__+".sqlite3")
                with self.assertRaisesRegex(ValueError,"outcome_unknown"):self.call(producer)
                self.assertLessEqual(model._calls,4)
                with sqlite3.connect(producer.path) as db:
                    self.assertEqual(db.execute("SELECT status FROM planner_requests").fetchone()[0],"unknown")

    def test_new_native_epoch_can_start_low_revision_without_resetting_old_scope(self):
        producer=self.producer();self.call(producer,state=trainer(revision=100))
        with self.assertRaisesRegex(ValueError,"stale_context"):
            self.call(producer,"stale",trainer(revision=1))
        self.call(producer,"continued",trainer(revision=1,epoch=2,session="session:2"))
        self.assertEqual(self.model._calls,4)
        with sqlite3.connect(producer.path) as db:self.assertEqual(db.execute("SELECT count(*) FROM planner_scopes").fetchone()[0],2)

    def test_scoped_preferences_and_cancelled_events_stay_observations(self):
        seen=[]
        model=OfflineEpisodeModel(candidate_factory=lambda dossier:(seen.append(deepcopy(dossier)),episode())[1])
        producer=self.producer(model)
        private=event(knowledge_scope="npc_local",npc_id="ivo",provenance=trainer().provenance)
        state=trainer(recent_events=(private,),preferences=(Preference(key="combat",weight=2,source="inferred",evidence_event_ids=(private.event_id,)),))
        self.call(producer,state=state,npc_id="ada")
        self.assertEqual(seen[0]["trainer"]["preferences"],[])
        self.assertEqual(seen[0]["trainer"]["recent_events"],[])
        self.assertEqual(seen[0]["gameplay_authority"],"none")

    def test_episode_signature_ignores_prose_but_preserves_cost_method(self):
        one=episode();raw=one.model_dump(mode="json")
        raw['segments'][0]['nodes'][0]['text']={"en":"Check current evidence.","pt":"Confira a evidência."}
        self.assertEqual(episode_structure_signature(one),episode_structure_signature(raw))
        self.assertNotEqual(episode_structure_signature(one),episode_structure_signature(episode(extra_cost=True)))

    def test_external_injection_retains_one_provider_loop_and_persistent_attempt_cap(self):
        gates=[];model=AffineModel(episode(generated=True))
        producer=self.producer(model,mode="external",external_gate=lambda *args:gates.append(args),max_external_attempts=2)
        self.call(producer);self.call(producer,"two",trainer(revision=2))
        owner=model._owner
        self.assertNotEqual(owner[0],threading.get_ident())
        self.assertEqual([x[0] for x in gates],["dispatch","publication","dispatch","publication"])
        producer.close();self.assertEqual(model._closed_owner,owner);self.assertTrue(owner[1].is_closed())
        later=AffineModel(episode(generated=True))
        restarted=self.producer(later,mode="external",external_gate=lambda *args:gates.append(args),max_external_attempts=2)
        with self.assertRaisesRegex(ValueError,"budget_exhausted"):
            self.call(restarted,"three",trainer(revision=3))
        self.assertEqual(later._calls,0)
        self.assertIsNone(later._owner)

    def test_external_publication_revocation_stays_unknown(self):
        def gate(stage,details):
            if stage=="publication":raise ValueError("consent revoked")
        producer=self.producer(OfflineEpisodeModel(episode(generated=True)),mode="external",external_gate=gate,max_external_attempts=1)
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):self.call(producer)
        calls=self.model._calls
        with self.assertRaisesRegex(ValueError,"outcome_unknown"):self.call(producer)
        self.assertEqual(self.model._calls,calls)


if __name__=="__main__":unittest.main()
