"""Typed public field/opponent wire, fixture decisions and transport invalidation."""
from pathlib import Path
import struct
import tempfile
import time
import unittest
from unittest.mock import patch
from companion.jev_field import FieldServer,decode_snapshot,decode_battle_tail,make_request,encode_reply,fnv,MAGIC,MASKS

BUILD='a'*64
SESSION='b'*32

def wire(kind=1, **changes):
    values=dict(sequence=2,request=1,frame=100,deadline=130 if kind in (6,7) else 190,state=345,
        revision=3,garden=0,kind=kind,mask=MASKS[kind],fallback={1:1,2:2,3:5,4:7,5:10,6:11,7:11}[kind],
        recipe=1,condition=0,flags=71 if kind==3 else 0 if kind in (4,5,6,7) else 1,
        policy=1,status=1,namespace=33,profile=44,session=fnv(SESSION.encode()),epoch=1,reserved=0,reserved2=0)
    values.update(changes);v=values
    return (struct.pack('<IIHH5I',v['sequence'],MAGIC,1,80,v['request'],v['frame'],v['deadline'],v['state'],
                fnv(struct.pack('<3H',v['policy'],v['kind'],v['mask'])))
        +struct.pack('<10H',*[v[key] for key in ('revision','garden','kind','mask','fallback','recipe','condition','flags','policy','status')])
        +struct.pack('<7I',*[v[key] for key in ('namespace','profile','session','epoch','reserved','reserved2')],v['sequence']))

def battle():
    def mon(hp,moves,pp):return struct.pack('<2H4H4B8b2H',hp,40,*moves,*pp,*([6]*8),0,0)
    return struct.pack('<4B2H',1,2,7,15,2,0)+mon(30,[33,55,45,0],[35,25,40,0])+mon(35,[33,45,106,129],[35,40,30,20])

def line(raw=None,frame=106,tail=None):
    if raw is None:return f'JEV1|FIELD_IDLE|{BUILD}|{SESSION}|1|{frame}\n'.encode()
    return (f'JEV1|FIELD|{BUILD}|{SESSION}|1|{frame}|'+raw.hex()+('|' + tail.hex() if tail else '')+'\n').encode()

class FieldTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.server=FieldServer(BUILD,'isolated-test',Path(self.temp.name));self.addCleanup(self.server.service.close)
    def answer(self):
        for _ in range(100):
            result=self.server.response()
            if result:return result
            time.sleep(.001)
        self.fail('fixture did not finish')
    def test_all_field_domains_only_native_legal_candidates_and_public_facts(self):
        for kind in range(1,6):
            snapshot=decode_snapshot(wire(kind));request=make_request(snapshot,build=BUILD,branch='branch',session=SESSION)
            self.assertEqual({c.facts['native_id'] for c in request.candidates},{i for i in range(16) if MASKS[kind]&1<<i})
            text=str(request.public_state)
            self.assertNotIn('profile_hash',text);self.assertNotIn('namespace',text);self.assertNotIn('genome',text)
            for candidate in request.candidates:
                reply=encode_reply(snapshot,candidate.id,'fixture');self.assertEqual(len(reply),48)
                self.assertEqual(struct.unpack_from('<H',reply,32)[0],candidate.facts['native_id'])
    def test_battle_tail_has_only_real_public_moves_style_and_exact_legal_candidates(self):
        snapshot=decode_snapshot(wire(6));public=decode_battle_tail(battle(),snapshot)
        request=make_request(snapshot,build=BUILD,branch='branch',session=SESSION,battle=public)
        self.assertEqual(request.context.scope,'battle');self.assertEqual(public['style'],'aggressive')
        self.assertEqual([c.id for c in request.candidates],[f'opponent_move:{i}' for i in range(4)])
        self.assertEqual(request.candidates[3].facts['move']['name_en'],'Swift')
        self.assertNotIn('chosen_action',str(public));self.assertNotIn('rng',str(public))
        self.server.ingest(line(wire(6),tail=battle()));self.assertLess(len(line(wire(6),tail=battle())),512)
        self.assertIn(b'FIELD_RESULT',self.answer())
    def test_player_advice_domain_uses_player_mask_and_facts(self):
        snapshot=decode_snapshot(wire(7,mask=7<<11));tail=bytearray(battle());tail[0]=tail[1]=0
        public=decode_battle_tail(bytes(tail),snapshot)
        request=make_request(snapshot,build=BUILD,branch='branch',session=SESSION,battle=public)
        self.assertEqual([c.id for c in request.candidates],[f'player_move:{i}' for i in range(3)])
        self.assertEqual(request.candidates[1].facts['move']['name_en'],'Water Gun')
        reply=encode_reply(snapshot,'player_move:1','openrouter');self.assertEqual(struct.unpack_from('<2H',reply,32),(12,2))
        with self.assertRaises(ValueError):encode_reply(snapshot,'opponent_move:1','openrouter')
        self.server.ingest(line(wire(7,mask=7<<11),tail=bytes(tail)));self.assertIn(b'FIELD_RESULT',self.answer())
    def test_malformed_torn_unsupported_and_illegal_masks_rejected(self):
        for offset in (0,4,8,10,28,48,64,68,72,76):
            raw=bytearray(wire());raw[offset]^=1
            with self.subTest(offset=offset),self.assertRaises(ValueError):decode_snapshot(bytes(raw))
        for kind,changes in ((1,{'flags':0}),(2,{'mask':1}),(3,{'flags':79}),(4,{'recipe':2}),
                             (5,{'mask':256}),(6,{'deadline':131}),(6,{'flags':1})):
            with self.subTest(kind=kind,changes=changes),self.assertRaises(ValueError):decode_snapshot(wire(kind,**changes))
        for offset in (0,1,2,3,6,8,34,62):
            raw=bytearray(battle());raw[offset]=255
            with self.subTest(offset=offset),self.assertRaises(ValueError):decode_battle_tail(bytes(raw),decode_snapshot(wire(6)))
    def test_tail_scope_must_be_explicit_and_no_extra_fields(self):
        for raw in (line(wire(),tail=battle()),line(wire(6)),line(wire())[:-1],b'x'*513+b'\n',line(wire())+b'\n'):
            with self.subTest(raw=raw[:30]),self.assertRaises(ValueError):self.server.ingest(raw)
            self.server.clear()
    def test_fixture_result_once_and_native_binding_changes_revoke_old_answer(self):
        self.server.ingest(line(wire()));response=self.answer();self.assertIsNone(self.server.response())
        raw=bytes.fromhex(response.rstrip().split(b'|')[5].decode())
        self.assertEqual(struct.unpack_from('<H',raw,34)[0],1)
        self.server.ingest(line(wire(sequence=4,request=2,state=346),112));new=self.answer()
        self.assertNotEqual(response,new)
        self.server.ingest(line(frame=118));self.assertIsNone(self.server.response())
    def test_transport_build_session_epoch_frame_rollback_and_native_lease_mismatch(self):
        self.server.ingest(line(wire()))
        for raw in (line(wire(),106),line(wire(sequence=0),112),line(wire(epoch=2),112),
                    line(wire(session=3),112),line(wire(),112).replace(BUILD.encode(),b'c'*64),
                    line(wire(),112).replace(SESSION.encode(),b'd'*32)):
            with self.subTest(raw=raw[:30]),self.assertRaises(ValueError):self.server.ingest(raw)
        self.server.clear();self.server.ingest(line(wire(sequence=8,request=3),106))
        with self.assertRaises(ValueError):self.server.ingest(line(wire(sequence=6,request=4),112))
    def test_host_lease_expiry_and_idle_heartbeat_never_deliver_old_advice(self):
        self.server.ingest(line(wire()))
        with patch('companion.jev_field.time.monotonic',return_value=self.server.received+.41):
            self.assertIsNone(self.server.response())
        self.server.ingest(line(frame=112));self.assertIsNone(self.server.response())
        self.server.ingest(line(frame=118));self.assertEqual(self.server.last_frame,118)
    def test_reply_never_accepts_free_text_outside_native_ids(self):
        snapshot=decode_snapshot(wire())
        for selection,source in (('teleport','fixture'),('observe_water','bogus'),('opponent_move:0','openrouter')):
            with self.assertRaises(ValueError):encode_reply(snapshot,selection,source)
if __name__=='__main__':unittest.main()
