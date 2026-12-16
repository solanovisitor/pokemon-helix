from dataclasses import replace
from pathlib import Path
import struct,tempfile,unittest,zlib
from game_agents.quest_program import LocalizedText,fixture_registry,fixture_context,digest,parse,fixture_plan,_compile
from game_agents.quest_segments import QuestSegment,SegmentNode,EpisodeProgram,admit_episode,admit_segment,compile_segment,legacy_segment_reference
from companion.quest_program_service import SavedSlot,StorageSnapshot,decode_snapshot,wrap_records,validate_payload
from companion.quest_segment_service import SegmentService,storage_bytes
from companion.dynamic_history import NativeHistoryStore,NativeRing
from companion.archive_chain import project_archives
from companion.archive_operations import operation_commitment,checkpoint_bytes,decode_checkpoint,V5_SEGMENT_SEAL,suspended_candidate
BUILD=fixture_registry().build_sha256
COPY=LocalizedText(en='Observe the current state.',pt='Observe o estado atual.')
def episode(cost_each=False):
 registry=fixture_registry();segments=[]
 for ordinal in range(3):
  nodes=[]
  for i in range(10):
   cap,arg=(3,1) if ordinal==1 and i==0 and not cost_each else (1,0)
   nodes.append(SegmentNode(id=i,op='observe',capability=cap,arguments=(arg,),text=COPY,next=i+1))
  cap=4 if ordinal==0 or cost_each else 5 if ordinal==1 else 7
  nodes.append(SegmentNode(id=10,op='action',capability=cap,arguments=(1 if cap==4 else 0,),text=COPY,next=11))
  nodes.append(SegmentNode(id=11,op='checkpoint',text=COPY,next=12))
  nodes.append(SegmentNode(id=12,op='action' if cost_each and ordinal==2 else 'observe',capability=7 if cost_each and ordinal==2 else 1,arguments=(0,),text=COPY,next=13))
  nodes.append(SegmentNode(id=13,op='end' if ordinal==2 else 'next_segment',text=COPY,outcome='care' if ordinal==2 else 'none'))
  segments.append(QuestSegment(episode_id='generated:episode',program_id='generated:part:'+str(ordinal),revision=ordinal+1,segment_ordinal=ordinal,final=ordinal==2,origin='synthetic_fixture',build_sha256=BUILD,capability_pack_sha256=registry.sha256,nodes=tuple(nodes)))
 return EpisodeProgram(episode_id='generated:episode',promised_outcomes=('care',) if cost_each else ('installation','care'),segments=tuple(segments))
def storage(package,ordinal=0,head='00'*16,count=0,mutation=2):
 active=SavedSlot(1,'11'*16,package,1,ordinal+1,13,1<<10,mutation,0,ordinal)
 empty=SavedSlot(0,'00'*16,'00'*32,0,0,0,0,0,0,pending_effect=0)
 return StorageSnapshot('22'*16,10,mutation,mutation,2,(active,empty),5,head,count)
def snapshot(store,seq=1,language='en'):
 # Reuse unchanged valid TGX fixture, then replace its CRC-protected storage.
 from tests.test_quest_program_service import snapshot as wire
 raw=bytearray(wire(seq=seq));struct.pack_into('<I',raw,4*4,store.saved_generation);struct.pack_into('<I',raw,6*4,int(language=='pt-BR'));struct.pack_into("<II",raw,20*4,store.next_serial,store.mutation_revision);raw[-256:]=storage_bytes(store)
 return decode_snapshot(bytes(raw),BUILD,'branch-a')
def control(snap,goal=4):
 s=snap.storage.slots[0];raw=bytearray(128)
 struct.pack_into('<12I',raw,0,0x31534e48,2,128,1,snap.sequence,0,goal,s.checkpoint,snap.storage.mutation_revision,s.receipt_revision,snap.storage.saved_generation,s.revision)
 raw[48:64]=bytes.fromhex(snap.storage.store_id);raw[64:96]=bytes.fromhex(s.package_sha256);raw[96:112]=bytes.fromhex(s.instance_id);struct.pack_into('<I',raw,124,s.segment_ordinal)
 return bytes(raw)
def ring(s):return NativeRing(2,0,1,0,s.saved_generation,s.store_id,(),digest(['ring',s.archive_head]),2)
class SegmentedEpisodeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.history=NativeHistoryStore(Path(self.tmp.name)/'segments.sqlite3',build_sha256=BUILD,capability_mask=1022);self.addCleanup(self.history.close)
  self.context=fixture_context(medium=3);self.service=SegmentService(self.history,context_factory=lambda *_:self.context,max_model_attempts=3);self.ep=episode()
 def initial(self):return self.service.create_episode(branch='branch-a',store_id='22'*16,serial=1,instance_id='11'*16,request_id='episode-1',context=self.context,registry=fixture_registry(),producer=lambda **_:self.ep)
 def test_successor_budget_is_durable_and_old_history_can_bind_it_once(self):
  with self.assertRaisesRegex(ValueError,'segment_successor_configuration_changed'):
   SegmentService(self.history,context_factory=lambda *_:self.context,max_model_attempts=3,max_successor_attempts=4)
  self.history.db.execute('DROP TABLE segment_successor_config');self.history.db.commit()
  SegmentService(self.history,context_factory=lambda *_:self.context,max_model_attempts=3,max_successor_attempts=4)
  with self.assertRaisesRegex(ValueError,'segment_successor_configuration_changed'):
   SegmentService(self.history,context_factory=lambda *_:self.context,max_model_attempts=3,max_successor_attempts=5)
 def transition(self,store,seq=1,language='en'):
  snap=snapshot(store,seq,language);scope=self.service.scope('branch-a',store.store_id,1,'11'*16);old=self.service.payload(scope,store.slots[0].package_sha256,language)[0]
  return snap,self.service.prepare(snap,control(snap),old,language=language,session_id='session-a',ring=ring(store))
 def test_legacy_qpg1_exact_adapter(self):
  old=fixture_plan(self.context);raw=wrap_records(_compile(old,'en'),serial=1,instance_id='11'*16)
  self.assertEqual(legacy_segment_reference(old)['program_sha256'],digest(old));self.assertEqual(validate_payload(raw)['segment_ordinal'],0)
  damaged=bytearray(raw);struct.pack_into('<I',damaged,76,1);damaged[72:76]=bytes(4);struct.pack_into('<I',damaged,72,zlib.crc32(damaged))
  with self.assertRaises(ValueError):validate_payload(bytes(damaged))
 def test_42_nodes_cumulative_costs_and_both_locales(self):
  self.assertEqual(admit_episode(self.ep,fixture_registry(),self.context)['segments'],3);self.assertEqual(sum(len(s.nodes) for s in self.ep.segments),42)
  for s in self.ep.segments:
   for language in ('en','pt-BR'):
    raw=wrap_records(compile_segment(s,language),serial=1,instance_id='11'*16,program_revision=s.revision)
    self.assertEqual(len(raw),2384);self.assertEqual(validate_payload(raw)['segment_ordinal'],s.segment_ordinal)
  with self.assertRaisesRegex(ValueError,'unavailable_resource_path'):admit_episode(episode(True),fixture_registry(),fixture_context(medium=2))
  admit_episode(episode(True),fixture_registry(),fixture_context(medium=3))
 def test_next_cannot_complete_or_rename_segment(self):
  s=self.ep.segments[0]
  for changed in ({'final':True},{'segment_ordinal':1},{'nodes':s.nodes[:-1]+(s.nodes[-1].model_copy(update={'outcome':'care'}),)}):
   with self.assertRaises(ValueError):parse(QuestSegment,s.model_copy(update=changed))
  self.assertEqual(admit_segment(s,fixture_registry(),self.context).outcomes,())
 def test_seal_before_ack_native_acceptance_only_and_rollback(self):
  first=self.initial();current=storage(validate_payload(first)['package_sha256'])
  # Current observed native facts independently confirm the first segment's preparation.
  self.context=fixture_context(medium=2,facts=fixture_context().facts+('prepared_stable','water_observed'))
  snap,next_raw=self.transition(current)
  self.assertEqual(self.service.response_ack(snap,control(snap),next_raw),1);self.assertEqual(self.service.observe(snap),())
  self.assertEqual(self.transition(current)[1],next_raw);self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],1)
  head=operation_commitment(current,current.slots[0],V5_SEGMENT_SEAL);following=storage(validate_payload(next_raw)['package_sha256'],1,head,1,3)
  self.assertEqual(self.service.observe(snapshot(following,2))[0]['segment_ordinal'],1)
  projection=project_archives(self.history.db,storage=following,branch='branch-a',build_sha256=BUILD)
  self.assertEqual(projection.completed_instances,());self.assertEqual(projection.inactive_instances,());self.assertEqual(len(projection.sealed_segments),1)
  self.assertIsNone(suspended_candidate(self.history.db,storage=following,branch='branch-a',build_sha256=BUILD));self.assertEqual(self.service.observe(snapshot(current,3)),())
 def test_decline_then_ordinary_save_reuses_package_but_acks_exact_baseline(self):
  initial=self.initial();s=storage(validate_payload(initial)['package_sha256'])
  self.context=fixture_context(medium=2,facts=fixture_context().facts+('prepared_stable','water_observed'))
  snap,one=self.transition(s)
  saved=replace(s,saved_generation=11)
  later,two=self.transition(saved,2)
  self.assertEqual(one,two)
  self.assertEqual(self.service.response_ack(later,control(later),two),1)
  self.assertEqual(self.service.response_ack(snap,control(snap),one),1)
  self.assertEqual(self.history.db.execute('SELECT count(*) FROM segment_transitions').fetchone()[0],2)
  accepted=storage(validate_payload(two)['package_sha256'],1,operation_commitment(saved,saved.slots[0],V5_SEGMENT_SEAL),1,3)
  self.assertEqual(self.service.observe(snapshot(accepted,3))[0]['segment_ordinal'],1)
 def test_three_segments_same_node_retains_distinct_masks(self):
  initial=self.initial();s0=storage(validate_payload(initial)['package_sha256'])
  self.context=fixture_context(medium=2,facts=fixture_context().facts+('prepared_stable','water_observed','stable'))
  _,p1=self.transition(s0);h1=operation_commitment(s0,s0.slots[0],V5_SEGMENT_SEAL);s1=storage(validate_payload(p1)['package_sha256'],1,h1,1,3)
  _,p2=self.transition(s1,2);h2=operation_commitment(s1,s1.slots[0],V5_SEGMENT_SEAL);s2=storage(validate_payload(p2)['package_sha256'],2,h2,2,4)
  self.assertEqual(self.service.observe(snapshot(s2,3))[0]['segment_ordinal'],2)
  rows=self.history.db.execute('SELECT checkpoint FROM native_archive_operations ORDER BY ordinal').fetchall()
  slots=[decode_checkpoint(bytes.fromhex(r[0]),source_version=5) for r in rows]
  self.assertEqual([(s.segment_ordinal,s.committed_effects) for s in slots],[(0,1<<10),(1,1<<10)])
  self.assertEqual(project_archives(self.history.db,storage=s2,branch='branch-a',build_sha256=BUILD).completed_instances,())
 def test_unsafe_boundary_fails_without_archive(self):
  raw=self.initial();s=storage(validate_payload(raw)['package_sha256'])
  cases=(replace(s,saved_mutation_revision=1),replace(s,slots=(replace(s.slots[0],checkpoint=11),s.slots[1])),replace(s,slots=(replace(s.slots[0],pending_effect=12,pending_binding=1,pending_token=1),s.slots[1])))
  for value in cases:
   with self.assertRaises(ValueError):self.transition(value)
  self.assertEqual(self.history.db.execute('SELECT count(*) FROM native_archives').fetchone()[0],0)
 def test_unknown_attempt_durable_no_retry(self):
  calls=[]
  def fail(**_):calls.append(1);raise TimeoutError('uncertain')
  args=dict(branch='branch-a',store_id='22'*16,serial=1,instance_id='11'*16,request_id='unknown',context=self.context,registry=fixture_registry(),producer=fail)
  with self.assertRaises(TimeoutError):self.service.create_episode(**args)
  with self.assertRaisesRegex(ValueError,'outcome_unknown'):self.service.create_episode(**args)
  self.assertEqual(calls,[1]);self.assertEqual(self.history.db.execute('SELECT count(*) FROM segment_jobs').fetchone()[0],1)
 def test_explicit_legacy_raw_domain_and_v5_reserved_field(self):
  s=storage('33'*32);legacy=replace(s,version=4);raw=checkpoint_bytes(s.slots[0]);self.assertEqual(raw[84:],bytes(12))
  self.assertEqual(decode_checkpoint(raw,source_version=4).segment_ordinal,0)
  v5=replace(s,slots=(replace(s.slots[0],segment_ordinal=1,revision=2),s.slots[1]));v5raw=checkpoint_bytes(v5.slots[0])
  self.assertEqual(v5raw[84:88],struct.pack('<I',1))
  with self.assertRaises(ValueError):decode_checkpoint(v5raw,source_version=4)
  self.assertNotEqual(operation_commitment(legacy,legacy.slots[0],2),operation_commitment(s,s.slots[0],0x502))
if __name__=='__main__':unittest.main()
