"""Synthetic native-ring/corpus fixtures; no emulated gameplay claim."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).parent))
from test_jev_snapshot import wire,rehash
from test_jev_coach_forecasts import ENGINE,engine_corpus
from companion.jev_coach import EngineCorpusIndex
from companion.jev_replay import *

BUILD=ENGINE['rom_sha256']
SESSION='e'*32

def ring_wire(*,outcome=2,serial=1,count=1):
    raw=bytearray(RING_SIZE)
    struct.pack_into('<IIIHH',raw,0,2,MAGIC,serial,count,RING_SIZE)
    for number in range(serial-count+1,serial+1):
        pos=16+(number-1)%8*EVENT_SIZE
        before=wire();struct.pack_into('<H',before,32,number);rehash(before);raw[pos:pos+196]=before
        result=outcome if number==serial else 0
        struct.pack_into('<I5H2B',raw,pos+196,number,33,33,0 if result==2 else 10,0 if result==1 else 10,number+(result==0),result,1)
    struct.pack_into('<I',raw,1712,2)
    return bytes(raw)

def full_corpus():
    c=engine_corpus();original=c['samples'];c['samples']=[]
    for action in range(4):
        for item in original:
            x=deepcopy(item);x['action_id']=f'move:{action}'
            if action!=2:
                x['self_hp_after']=10 if action==0 else 15
                x['opponent_hp_after']=16 if action==0 else 20
            c['samples'].append(x)
    return c

class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.path=self.root/'engine.json';self.path.write_text(json.dumps(full_corpus()))
        self.index=EngineCorpusIndex([self.path],ENGINE)
    def request(self,raw=None,installed=frozenset(EXERCISES)):
        return make_replay_request(decode_ring(raw or ring_wire(),BUILD),build=BUILD,branch='test',session=SESSION,index=self.index,installed=installed)
    def test_ring_layout_committed_actions_and_bounded_order(self):
        parsed=decode_ring(ring_wire(serial=12,count=8),BUILD)
        self.assertEqual([r['event'].event_id for r in parsed['events']],[f'event:{x}' for x in range(5,13)])
        self.assertEqual(parsed['events'][0]['observed_opponent_action'],'move:0')
        verify_descriptor(struct.pack('<8I',MAGIC,1,RING_SIZE,EVENT_SIZE,8,16,1712,196))
    def test_reject_torn_incomplete_illegal_and_mismatched_turn(self):
        for offset,fmt,value in [(0,'I',3),(12,'H',9),(16+196,'I',9),(16+200,'H',999),(16+202,'H',999),(16+208,'H',7),(16+211,'B',0)]:
            raw=bytearray(ring_wire());struct.pack_into('<'+fmt,raw,offset,value)
            with self.subTest(offset=offset),self.assertRaises(ValueError):decode_ring(bytes(raw),BUILD)
    def test_conditional_comparison_uses_real_legal_alternatives_and_installed_exercise(self):
        request=self.request();self.assertIsNotNone(request)
        self.assertTrue(any(c.facts['alternative']=='move:2' for c in request.candidates))
        for c in request.candidates:
            self.assertEqual(c.facts['assumed_opponent_action'],'move:0');self.assertEqual(c.facts['sample_count'],2)
            self.assertIn(c.facts['exercise_id'],EXERCISES);self.assertGreater(c.facts['conditional_utility_gain'],0)
            self.assertIn('uncertainty',c.explanation_en)
        payload=json.dumps(request.provider_payload('fixture'))
        for private in ('wire_hex','ring_hex','seeds','snapshot_sha256','remaining_duration','gChosenMove'):
            self.assertNotIn('"'+private+'"',payload)
    def test_observed_win_or_loss_does_not_change_conditional_ranking(self):
        loss=self.request();win=self.request(ring_wire(outcome=1))
        self.assertEqual([(c.facts['alternative'],c.facts['conditional_utility_gain']) for c in loss.candidates],[(c.facts['alternative'],c.facts['conditional_utility_gain']) for c in win.candidates])
    def test_no_postduel_offer_without_full_same_engine_paired_coverage(self):
        self.assertIsNone(self.request(ring_wire(outcome=0)))
        self.assertIsNone(self.request(installed=frozenset()))
        for mode in ('missing_action','unpaired','wrong_rom'):
            c=full_corpus()
            if mode=='missing_action':c['samples']=[x for x in c['samples'] if x['action_id']!='move:0']
            elif mode=='unpaired':
                for x in c['samples']:
                    if x['action_id']=='move:2':x['seed']+=1
            else:
                for x in c['samples']:x['engine']['rom_sha256']='f'*64
            self.path.write_text(json.dumps(c));self.index=EngineCorpusIndex([self.path],ENGINE)
            self.assertIsNone(self.request(),mode)
    def test_installed_manifest_pins_enabled_descriptor_to_rom(self):
        rom=self.root/'game.gba';rom.write_bytes(bytes(64)+struct.pack('<8I',1,24,856,4,1,2,65535,1))
        build=sha256(rom.read_bytes()).hexdigest();manifest={'schema_version':'helix-jev-installed-practice-v1','rom_sha256':build,'descriptor_address':0x08000040,'exercise_ids':list(EXERCISES)}
        path=self.root/'installed.json';path.write_text(json.dumps(manifest))
        self.assertEqual(installed_practice(path,rom=rom,build=build),frozenset(EXERCISES))
        rom.write_bytes(bytes(64)+struct.pack('<8I',1,24,856,4,1,2,65535,0));disabled=sha256(rom.read_bytes()).hexdigest();manifest['rom_sha256']=disabled;path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):installed_practice(path,rom=rom,build=disabled)
    def test_file_identity_fixture_source_rollback_and_no_effect_authority(self):
        value={'schema_version':'helix-jev-replay-v1','build_id':BUILD,'session':SESSION,'ring_hex':ring_wire(serial=2,count=2).hex(),'captures':[]}
        path=self.root/'replay.json';path.write_text(json.dumps(value))
        tutor=ReplayTutor(build=BUILD,branch='test',directory=self.root,journal=self.root/'decisions.sqlite',index=self.index,installed=frozenset(EXERCISES));self.addCleanup(tutor.close)
        view=tutor.refresh();self.assertTrue(view['available']);self.assertEqual(view['source'],'fixture');self.assertEqual(view['effect'],'manual_offer_only')
        value['ring_hex']=ring_wire().hex();path.write_text(json.dumps(value));self.assertFalse(tutor.refresh()['available'])
    def test_declared_battle_outcome_without_native_terminal_ko_rejected(self):
        raw=bytearray(ring_wire());struct.pack_into('<H',raw,16+204,10)
        with self.assertRaises(ValueError):decode_ring(bytes(raw),BUILD)

    def test_retained_capture_requires_exact_public_revision_and_bounded_local_file(self):
        before=decode_snapshot(wire())
        capture={'file':'capture-01.ss0','battle_epoch':before['battle_epoch'],'revision':before['revision'],
                 'state_hash':before['state_hash'],'wire_hex':bytes(wire()).hex()}
        value={'schema_version':'helix-jev-replay-v1','build_id':BUILD,'session':SESSION,'ring_hex':ring_wire().hex(),'captures':[capture]}
        (self.root/'replay.json').write_text(json.dumps(value));(self.root/capture['file']).write_bytes(b'synthetic state')
        result=retained_capture(self.root,build=BUILD,event_serial=1)
        self.assertEqual(result['snapshot_sha256'],sha256(b'synthetic state').hexdigest())
        changed=deepcopy(capture);changed['file']='../other.ss0'
        with self.assertRaises(ValueError):validate_captures([changed])
        with self.assertRaises(ValueError):validate_captures([capture,capture])
        changed=deepcopy(capture);changed['state_hash']+=1
        with self.assertRaises(ValueError):validate_captures([changed])

    def test_coach_can_show_postduel_replay_after_move_advice_expires(self):
        from companion.jev_coach import Coach
        (self.root/'replay.json').write_text(json.dumps({'schema_version':'helix-jev-replay-v1','build_id':BUILD,
            'session':SESSION,'ring_hex':ring_wire().hex(),'captures':[]}))
        coach=Coach(BUILD,'test',self.root/'coach',engine_corpora=[self.path],engine_identity=ENGINE,
                    replay_directory=self.root,practice_exercises=frozenset(EXERCISES))
        self.addCleanup(coach.service.close);self.addCleanup(coach.replay.close)
        view=coach.view();self.assertFalse(view['available']);self.assertTrue(view['replay']['available'])
        self.assertEqual(view['replay']['effect'],'manual_offer_only')
