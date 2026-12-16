"""Actual SDK→ordinary HDY admission→HNS2; native observations are test fixtures."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from companion.quest_segment_backend import segmented_qualification_backend,qualification_episode,lab_registry
from companion.quest_program_service import QualificationService,decode_snapshot,decode_storage,validate_payload,MAX_LINE
from companion.quest_segment_service import storage_bytes
from companion.native_trainer_context import NativeContextAdapter,NativeContextScope
from companion.dynamic_history import NativeHistoryStore,decode_ring
from companion.archive_operations import operation_commitment,V5_SEGMENT_SEAL
from game_agents.quest_segments import parse_episode,admit_episode
from tests.test_quest_program_director_backend import lab_wire
from tests.test_quest_program_service import BUILD


def captured(*,payload=None,ordinal=0,revision=1,seq=1,flags=7,condition=0,checkpoint=0,effects=0,
             head='00'*16,count=0,mutation=1,status=1,saved_mutation=None):
    raw=bytearray(lab_wire(seq=seq,active=payload,flags=flags,condition=condition))
    store=decode_storage(bytes(raw[-256:]))
    slots=store.slots
    if payload:slots=(replace(slots[0],segment_ordinal=ordinal,revision=revision,checkpoint=checkpoint,
                      committed_effects=effects,receipt_revision=mutation,status=status,outcome=1 if status==2 else 0),slots[1])
    store=replace(store,version=5,slots=slots,mutation_revision=mutation,saved_mutation_revision=mutation if saved_mutation is None else saved_mutation,
                  archive_head=head,archive_count=count)
    raw[-256:]=storage_bytes(store)
    struct.pack_into('<II',raw,80,store.next_serial,store.mutation_revision)
    return bytes(raw)


def events(snapshot):
    raw=bytearray(1088)
    struct.pack_into('<9I',raw,0,0x31524548,2,1088,2,0,0,1,0,snapshot.save_counter)
    raw[36:52]=bytes.fromhex(snapshot.storage.store_id);struct.pack_into('<I',raw,52,2)
    return bytes(raw)


def control(snapshot,goal=4):
    storage=snapshot.storage;slot=storage.slots[0];raw=bytearray(128)
    struct.pack_into('<12I',raw,0,0x31534e48,2,128,1,snapshot.sequence,0,goal,slot.checkpoint,
        storage.mutation_revision,slot.receipt_revision,storage.saved_generation,slot.revision)
    raw[48:64]=bytes.fromhex(storage.store_id);raw[64:96]=bytes.fromhex(slot.package_sha256)
    raw[96:112]=bytes.fromhex(slot.instance_id);struct.pack_into('<I',raw,124,slot.segment_ordinal)
    return bytes(raw)


class SegmentedBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)
        self.backend=segmented_qualification_backend(build_sha256=BUILD,state_dir=self.path/'backend',world_id='fixture')
        self.addCleanup(self.backend.close)
        self.adapter=NativeContextAdapter(self.path/'context.sqlite3',scope=NativeContextScope(world_id='fixture',session_id='test'),clock=lambda:1790000000)
        self.addCleanup(self.adapter.close)
        self.history=NativeHistoryStore(self.path/'history.sqlite3',build_sha256=BUILD,capability_mask=1022)
        self.addCleanup(self.history.close)
        self.service=QualificationService(self.path/'service.sqlite3',build_sha256=BUILD,backend=self.backend,
            context_adapter=self.adapter,history_store=self.history,capability_mask=1022)
        self.addCleanup(self.service.close)
    def decode(self,raw):return decode_snapshot(raw,BUILD,'isolated')

    def test_actual_sdk_initial_socket_then_two_saved_native_boundaries_no_preseed(self):
        async def exercise():
            server=await asyncio.start_server(self.service.handle,'127.0.0.1',0,limit=MAX_LINE)
            async with server:
                reader,writer=await asyncio.open_connection('127.0.0.1',server.sockets[0].getsockname()[1])
                self.addCleanup(writer.close)
                async def exchange(fields):
                    writer.write(('|'.join(fields)+'\n').encode());await writer.drain()
                    return (await asyncio.wait_for(reader.readline(),10)).decode().strip().split('|')
                try:
                    raw=captured();snapshot=self.decode(raw)
                    fields=await exchange(['HDY1','REQ','1','en','isolated','0',raw.hex(),'session',events(snapshot).hex()])
                    self.assertEqual(fields[:3],['HDY1','PROGRAM','1']);payload=bytes.fromhex(fields[4]);initial=payload
                    self.assertEqual(self.backend.offline_model._calls,2)
                    meta=validate_payload(payload);self.assertEqual((meta['format_version'],meta['segment_ordinal']),(2,0))
                    episodes=self.history.db.execute('SELECT body FROM segment_episodes').fetchall()
                    self.assertEqual(len(episodes),1);episode=parse_episode(episodes[0][0])
                    self.assertEqual([len(s.nodes) for s in episode.segments],[15]*3)
                    # Both choices visit exactly one branch observation: 13 nodes per segment.
                    self.assertEqual(sum(len(s.nodes)-2 for s in episode.segments),39)
                    self.assertEqual([[n.capability for n in s.nodes if n.op=='action'] for s in episode.segments],[[3],[4],[5]])
                    head='00'*16
                    for ordinal,flags in ((0,71),(1,79)):
                        raw=captured(payload=payload,ordinal=ordinal,revision=ordinal+1,seq=ordinal+2,flags=flags,
                            condition=int(ordinal==1),checkpoint=14,effects=1<<10,head=head,count=ordinal,mutation=ordinal+3)
                        observed=self.decode(raw);old=payload
                        fields=await exchange(['HNS2','REQ',str(observed.sequence),'en','isolated','0',raw.hex(),
                            control(observed).hex(),old.hex(),'session',events(observed).hex()])
                        self.assertEqual(fields[:3],['HNS2','PROGRAM',str(observed.sequence)]);self.assertEqual(fields[-1],'1')
                        payload=bytes.fromhex(fields[4]);meta=validate_payload(payload)
                        self.assertEqual((meta['segment_ordinal'],meta['revision']),(ordinal+1,ordinal+2))
                        self.assertEqual(self.service.segment_service.observe(observed),() if ordinal==0 else
                            ({'serial':1,'instance_id':meta['instance_id'],'segment_ordinal':1,
                              'package_sha256':validate_payload(old)['package_sha256'],'episode_completed':False,'source':'current_native_snapshot'},))
                        head=operation_commitment(observed.storage,observed.storage.slots[0],V5_SEGMENT_SEAL)
                    final=self.decode(captured(payload=payload,ordinal=2,revision=3,seq=4,flags=95,condition=1,
                        checkpoint=14,effects=1<<10,head=head,count=2,mutation=7,status=2))
                    self.assertTrue(self.service.segment_service.observe(final)[0]['episode_completed'])
                    with self.assertRaisesRegex(ValueError,'completed_slot_requires_archive'):
                        self.service.resolve(final,slot=0,language='en')
                    self.assertEqual(self.backend.offline_model._calls,2)
                    self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],2)
                    rollback=self.decode(captured(payload=initial,seq=5,checkpoint=0,mutation=2))
                    self.assertEqual(self.service.resolve(rollback,slot=0,language='en'),initial)
                    self.assertEqual(self.service.segment_service.observe(rollback),())
                finally:
                    writer.close();await writer.wait_closed()
        asyncio.run(exercise())

    def test_new_hns2_transport_preserves_qpg1_mechanical_director_negotiation(self):
        from companion.quest_program_director_backend import director_qualification_backend
        legacy=director_qualification_backend(build_sha256=BUILD,state_dir=self.path/'legacy',world_id='fixture')
        if hasattr(legacy,'close'):self.addCleanup(legacy.close)
        service=QualificationService(self.path/'legacy.sqlite3',build_sha256=BUILD,backend=legacy,
            context_adapter=self.adapter,history_store=self.history,capability_mask=1022)
        self.addCleanup(service.close)
        async def exercise():
            old=await service.resolve_for_transport(self.decode(captured(flags=71)),slot=0,language='en')
            self.assertEqual(validate_payload(old)['format_version'],1)
            raw=captured(payload=old,seq=2,flags=71,mutation=2);snapshot=self.decode(raw)
            server=await asyncio.start_server(service.handle,'127.0.0.1',0,limit=MAX_LINE)
            async with server:
                reader,writer=await asyncio.open_connection('127.0.0.1',server.sockets[0].getsockname()[1])
                try:
                    writer.write(('|'.join(['HNS2','REQ','2','en','isolated','0',raw.hex(),control(snapshot,2).hex(),old.hex()])+'\n').encode())
                    await writer.drain();fields=(await asyncio.wait_for(reader.readline(),10)).decode().strip().split('|')
                    self.assertEqual(fields[:3],['HNS2','PROGRAM','2']);self.assertEqual(fields[-1],'0')
                    new=bytes.fromhex(fields[4]);meta=validate_payload(new)
                    self.assertEqual((meta['format_version'],meta['segment_ordinal'],meta['revision']),(1,0,2))
                    program,_=legacy.archive.lookup(meta['package_sha256'])
                    self.assertIn(6,{n.capability for n in program.nodes if n.op=='action'})
                    self.assertNotIn(5,{n.capability for n in program.nodes if n.op=='action'})
                    self.assertEqual(service.resolve(snapshot,slot=0,language='en'),old)
                finally:writer.close();await writer.wait_closed()
        asyncio.run(exercise())

    def test_unsaved_or_changed_native_prerequisite_does_not_publish_next(self):
        initial=asyncio.run(self.service.resolve_for_transport(self.decode(captured()),slot=0,language='en'))
        wrong=self.decode(captured(payload=initial,seq=2,flags=7,checkpoint=14,effects=1<<10,mutation=3))
        with self.assertRaisesRegex(ValueError,'missing_capability_prerequisite'):
            self.service.segment_service.prepare(wrong,control(wrong),initial,language='en',session_id='session',ring=decode_ring(events(wrong)))
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],0)
        self.assertEqual(self.backend.offline_model._calls,2)

    def successor(self,snapshot,initial,goal):
        return asyncio.run(self.service.successor_for_transport(snapshot,control(snapshot,goal),initial,
            language=snapshot.language,session_id='session',ring=decode_ring(events(snapshot))))

    def segment(self,snapshot,payload):
        slot=snapshot.storage.slots[0]
        scope=self.service.segment_service.scope(snapshot.branch_id,snapshot.storage.store_id,slot.serial,slot.instance_id)
        return self.service.segment_service.payload(scope,validate_payload(payload)['package_sha256'],snapshot.language)[1]

    def test_qpg2_sdk_negotiation_changes_preparation_and_later_installation_without_accepting(self):
        initial=asyncio.run(self.service.resolve_for_transport(self.decode(captured()),slot=0,language='en'))
        snapshot=self.decode(captured(payload=initial,seq=2,checkpoint=3,mutation=3))
        old=self.segment(snapshot,initial)
        revised=self.successor(snapshot,initial,2);new=self.segment(snapshot,revised)
        self.assertEqual((new.revision,new.segment_ordinal),(2,0))
        self.assertEqual(new.nodes[:3],old.nodes[:3]);self.assertEqual(self.backend.offline_model._calls,4)
        self.assertEqual(self.service.resolve(snapshot,slot=0,language='en'),initial)
        self.assertEqual(self.service.segment_service.response_ack(snapshot,control(snapshot,2),revised),0)
        self.assertEqual(self.successor(snapshot,initial,2),revised)
        self.assertEqual(self.backend.offline_model._calls,4)
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],0)
        # Native acceptance/execution is simulated here; actual effects belong to ROM validation.
        self.assertEqual([(n.capability,n.arguments) for n in new.nodes if n.op=='action'],[(3,(0,)),(4,(2,))])
        compared=sum(1<<n.id for n in new.nodes if n.op=='action')
        boundary=self.decode(captured(payload=revised,seq=3,revision=2,flags=79,condition=2,checkpoint=len(new.nodes)-1,
            effects=compared,mutation=4))
        preparation=self.successor(boundary,revised,4);next_segment=self.segment(boundary,preparation)
        self.assertEqual((next_segment.revision,next_segment.segment_ordinal),(3,1))
        self.assertEqual([n.capability for n in next_segment.nodes if n.op=='action'],[])
        head=operation_commitment(boundary.storage,boundary.storage.slots[0],V5_SEGMENT_SEAL)
        second=self.decode(captured(payload=preparation,ordinal=1,revision=3,seq=4,flags=79,condition=2,
            checkpoint=len(next_segment.nodes)-1,effects=0,head=head,count=1,mutation=5))
        installed=self.successor(second,preparation,4);final=self.segment(second,installed)
        self.assertEqual((final.revision,final.segment_ordinal),(4,2))
        self.assertEqual([(n.capability,n.arguments) for n in final.nodes if n.op=='action'],[(6,(0,))])
        self.assertEqual(self.backend.offline_model._calls,4)

    def second_segment(self):
        initial=asyncio.run(self.service.resolve_for_transport(self.decode(captured()),slot=0,language='en'))
        boundary=self.decode(captured(payload=initial,seq=2,flags=71,checkpoint=14,effects=1<<10,mutation=3))
        following=self.successor(boundary,initial,4)
        head=operation_commitment(boundary.storage,boundary.storage.slots[0],V5_SEGMENT_SEAL)
        return following,head

    def test_qpg2_keep_sample_uses_new_controlled_evidence_without_repeating_external_cost(self):
        initial,head=self.second_segment()
        snapshot=self.decode(captured(payload=initial,ordinal=1,revision=2,seq=3,flags=79,condition=1,
            checkpoint=9,head=head,count=1,mutation=4))
        self.assertEqual(snapshot.sample_available,0)
        original=self.segment(snapshot,initial)
        revised=self.successor(snapshot,initial,3);new=self.segment(snapshot,revised)
        self.assertEqual(new.nodes[:9],original.nodes[:9])
        self.assertNotIn(4,[n.capability for n in new.nodes[9:]])
        self.assertEqual(self.backend.offline_model._calls,4)
        self.assertEqual(self.service.resolve(snapshot,slot=0,language='en'),initial)
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],1)
        boundary=self.decode(captured(payload=revised,ordinal=1,revision=3,seq=4,flags=79,condition=1,
            checkpoint=len(new.nodes)-1,head=head,count=1,mutation=5))
        final=self.segment(boundary,self.successor(boundary,revised,4))
        self.assertEqual([n.capability for n in final.nodes if n.op=='action'],[5])

    def test_qpg2_missing_sample_refuses_then_changed_evidence_can_replan(self):
        initial,head=self.second_segment()
        snapshot=self.decode(captured(payload=initial,ordinal=1,revision=2,seq=3,flags=71,checkpoint=9,
            head=head,count=1,mutation=4))
        # Synthetic unavailable-resource projection. TGX1 itself couples sample
        # expenditure to controlled evidence; the preceding test uses that wire.
        snapshot=replace(snapshot,sample_available=0)
        with self.assertRaisesRegex(ValueError,'sample_constraint_unavailable'):
            self.successor(snapshot,initial,3)
        self.assertEqual(self.backend.offline_model._calls,2)
        with self.assertRaisesRegex(ValueError,'unavailable_resource_path'):
            self.successor(snapshot,initial,2)
        self.assertEqual(self.backend.offline_model._calls,2)
        recovered=self.decode(captured(payload=initial,ordinal=1,revision=2,seq=4,flags=79,condition=2,
            checkpoint=9,head=head,count=1,mutation=5))
        revised=self.successor(recovered,initial,3)
        self.assertNotIn(4,[n.capability for n in self.segment(recovered,revised).nodes[9:]])
        self.assertEqual(self.backend.offline_model._calls,4)

    def test_qpg2_cannot_rewrite_completed_protocol_or_spend_sample_twice(self):
        initial,head=self.second_segment()
        snapshot=self.decode(captured(payload=initial,ordinal=1,revision=2,seq=3,flags=79,condition=1,
            checkpoint=13,effects=1<<10,head=head,count=1,mutation=4))
        with self.assertRaisesRegex(ValueError,'goal_conflicts_with_completed_test'):
            self.successor(snapshot,initial,2)
        self.assertEqual(self.backend.offline_model._calls,2)
        original=self.segment(snapshot,initial)
        revised=self.successor(snapshot,initial,3);new=self.segment(snapshot,revised)
        self.assertEqual(new.nodes[:13],original.nodes[:13]);self.assertEqual(new.nodes[10],original.nodes[10])
        self.assertEqual((new.segment_ordinal,new.revision),(1,3))
        self.assertNotIn(4,[n.capability for n in new.nodes[13:]])

    def test_episode_successor_rejects_changed_history_promises_and_infeasible_later_installation(self):
        from companion.quest_segment_backend import negotiated_episode,native_admission
        from game_agents.quest_segments import admit_episode_successor
        initial,head=self.second_segment()
        snapshot=self.decode(captured(payload=initial,ordinal=1,revision=2,seq=3,flags=71,
            checkpoint=3,head=head,count=1,mutation=4))
        parent=self.segment(snapshot,initial)
        old=parse_episode(self.history.db.execute('SELECT body FROM segment_episodes').fetchone()[0])
        context=native_admission(snapshot,None,registry=self.backend.registry)
        good=negotiated_episode(old,parent,context,checkpoint=3,goal=2)
        def check(proposed):
            return admit_episode_successor(old,proposed,self.backend.registry,context,segment_ordinal=1,
                checkpoint=3,committed_effect_mask=0,goal=2)
        check(good)
        with self.assertRaisesRegex(ValueError,'episode_successor_commitment_changed'):
            check(good.model_copy(update={'promised_outcomes':('care',)}))
        changed=good.segments[0].model_copy(update={'program_id':'changed:history'})
        with self.assertRaisesRegex(ValueError,'episode_successor_commitment_changed'):
            check(good.model_copy(update={'segments':(changed,)+good.segments[1:]}))
        last=good.segments[-1]
        changed=last.model_copy(update={'nodes':tuple(n.model_copy(update={'capability':5})
            if n.capability==6 else n for n in last.nodes)})
        with self.assertRaisesRegex(ValueError,'segment_successor_goal'):
            check(good.model_copy(update={'segments':good.segments[:-1]+(changed,)}))

    def test_qpg2_background_sdk_does_not_block_and_rechecks_resources(self):
        initial=asyncio.run(self.service.resolve_for_transport(self.decode(captured()),slot=0,language='en'))
        snapshot=self.decode(captured(payload=initial,seq=2,checkpoint=3,mutation=3))
        self.backend.background_candidates=True
        async def exercise():
            self.assertIsNone(await self.service.successor_for_transport(snapshot,control(snapshot,2),initial,
                language='en',session_id='session',ring=decode_ring(events(snapshot))))
            await asyncio.gather(*self.service.background_tasks.values())
            result=await self.service.successor_for_transport(snapshot,control(snapshot,2),initial,
                language='en',session_id='session',ring=decode_ring(events(snapshot)))
            self.assertIsNotNone(result)
            depleted=replace(snapshot,sample_available=0)
            with self.assertRaisesRegex(ValueError,'unavailable_resource_path'):
                self.service.segment_service.validate_successor_response(depleted,control(depleted,2),initial,result,
                    language='en',session_id='session',ring=decode_ring(events(depleted)))
        asyncio.run(exercise())

    def test_unsaved_normal_checkpoint_can_negotiate_but_cannot_seal_segment(self):
        initial=asyncio.run(self.service.resolve_for_transport(self.decode(captured()),slot=0,language='en'))
        snapshot=self.decode(captured(payload=initial,seq=2,checkpoint=3,mutation=3,saved_mutation=1))
        self.assertNotEqual(snapshot.storage.mutation_revision,snapshot.storage.saved_mutation_revision)
        proposed=self.successor(snapshot,initial,2)
        self.assertEqual(validate_payload(proposed)['revision'],2)
        self.assertEqual(self.service.resolve(snapshot,slot=0,language='en'),initial)
        self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],0)
        boundary=self.decode(captured(payload=initial,seq=3,checkpoint=14,flags=71,effects=1<<10,
            mutation=4,saved_mutation=1))
        with self.assertRaisesRegex(ValueError,'segment_boundary_not_saved'):
            self.successor(boundary,initial,4)

    def test_new_native_release_mask_keeps_lab_registry_scoped(self):
        backend=segmented_qualification_backend(build_sha256=BUILD,state_dir=self.path/'new-release',world_id='fixture',capability_mask=7166)
        self.addCleanup(backend.close)
        self.assertEqual({c.id for c in backend.registry.capabilities},{1,2,3,4,5,6})

    def test_sdk_bytes_pass_real_c_review_consent_prefix_and_saved_receipts_in_both_locales(self):
        root=Path(__file__).resolve().parents[1];binary=self.path/'replanning'
        sources=['helix_content_storage.c','helix_quest_program.c','helix_quest_successor.c','helix_dynamic_history.c']
        command=['cc','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all',
            '-DHELIX_CONTENT_STORAGE_HOST','-I',str(root/'gameplay/native')]
        command += [str(root/'gameplay/native'/name) for name in sources]
        command += [str(root/'tests/segment_replanning_harness.c'),'-o',str(binary)]
        compiled=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(compiled.returncode,0,compiled.stderr)
        initial=asyncio.run(self.service.resolve_for_transport(self.decode(captured()),slot=0,language='en'))
        observed=self.decode(captured(payload=initial,seq=2,checkpoint=3,mutation=3))
        proposed=self.successor(observed,initial,2)
        slot=observed.storage.slots[0];scope=self.service.segment_service.scope('isolated',observed.storage.store_id,slot.serial,slot.instance_id)
        for locale in ('en','pt-BR'):
            old=self.service.segment_service.payload(scope,slot.package_sha256,locale)[0]
            new=self.service.segment_service.payload(scope,validate_payload(proposed)['package_sha256'],locale)[0]
            for name,data in (('store',storage_bytes(observed.storage)),('old',old),('new',new)):
                (self.path/name).write_bytes(data)
            result=subprocess.run([str(binary),*(str(self.path/name) for name in ('store','old','new')),'2'],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_verified_jev_wire_survives_manifest_binding_and_reaches_real_sdk(self):
        from hashlib import sha256
        from companion.quest_segment_backend import bind_context
        from game_agents.trainer_context import JevContext,TrainerGameContext
        from test_jev_r5 import training_wire
        from test_jev_replay import ring_wire
        snapshot=self.decode(captured())
        context=self.adapter.observe(snapshot)
        values={name:getattr(context,name) for name in type(context).model_fields}
        wire=bytes(training_wire(turn=1));replay=ring_wire(outcome=1)
        values['jev']=JevContext(snapshot_sha256=sha256(wire).hexdigest(),snapshot_wire_hex=wire.hex(),decoder='jev-r5',
            replay_ring_hex=replay.hex(),build_sha256=BUILD,current_state_available=False)
        values['unavailable_domains']=tuple(name for name in context.unavailable_domains if name!='jev')
        rich=TrainerGameContext.model_validate(values)
        self.assertNotIn('snapshot_wire_hex',rich.model_dump()['jev'])
        bound=bind_context(rich,self.backend.registry)
        self.assertEqual(bound.jev.snapshot_wire_hex,wire.hex());self.assertEqual(bound.jev.replay_ring_hex,replay.hex())
        self.assertEqual(bound.jev.public(),rich.jev.public())
        candidate=self.backend(snapshot,slot=0,language='en',trainer_context=rich)
        self.assertEqual(candidate.episode.segments[0].segment_ordinal,0)
        self.assertEqual(self.backend.offline_model._calls,2)

    def test_episode_exploration_has_one_global_budget(self):
        from game_agents.quest_program import AdmissionContext,LocalizedText
        from game_agents.quest_segments import QuestSegment,SegmentNode,SegmentChoice,EpisodeProgram
        registry=lab_registry(BUILD);copy=LocalizedText(en='Review this evidence.',pt='Confira esta evidência.')
        common=dict(episode_id='bounded',origin='synthetic_fixture',build_sha256=BUILD,capability_pack_sha256=registry.sha256)
        rows=[]
        for ordinal in range(63):
            nodes=(SegmentNode(id=0,op='choice',text=copy,choices=(SegmentChoice(id=0,label=LocalizedText(en='Prepare',pt='Preparar'),next=1),
                   SegmentChoice(id=1,label=LocalizedText(en='Observe',pt='Observar'),next=2))),
                   SegmentNode(id=1,op='action',capability=4,arguments=(1,),text=copy,next=3),
                   SegmentNode(id=2,op='observe',capability=1,arguments=(0,),text=copy,next=3),
                   SegmentNode(id=3,op='next_segment',text=copy))
            rows.append(QuestSegment(**common,program_id='bounded:'+str(ordinal),revision=ordinal+1,segment_ordinal=ordinal,final=False,nodes=nodes))
        rows.append(QuestSegment(**common,program_id='bounded:63',revision=64,segment_ordinal=63,final=True,nodes=(
            SegmentNode(id=0,op='action',capability=5,arguments=(0,),text=copy,next=1),
            SegmentNode(id=1,op='end',text=copy,outcome='installation'))))
        context=AdmissionContext(context_sha256='c'*64,build_sha256=BUILD,
            facts=('at_lab','companion_ready','field_observations','inconclusive','controlled_stable'),resources={'prepared_sample':999})
        with self.assertRaisesRegex(ValueError,'episode_exploration_budget'):
            admit_episode(EpisodeProgram(episode_id='bounded',promised_outcomes=('installation',),segments=tuple(rows)),registry,context)

    def test_duplicate_episode_json_keys_are_rejected(self):
        episode=qualification_episode(lab_registry(BUILD),episode_id='test')
        raw=episode.model_dump_json().replace('"schema_version":2','"schema_version":2,"schema_version":2',1)
        with self.assertRaisesRegex(ValueError,'duplicate_json_key'):parse_episode(raw)

if __name__=='__main__':unittest.main()
