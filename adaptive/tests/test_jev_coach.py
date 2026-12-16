"""Loopback coach transport tests; synthetic snapshots, no emulator/gameplay claim."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent))
from test_jev_snapshot import wire, rehash
from test_decisions import SlowProvider, config
from companion.decisions import DecisionError, OpenRouterProvider
from companion.jev_coach import Coach, make_request, parser, selected_provider

BUILD='a'*64
SESSION='b'*32


def line(raw=None,frame=100,epoch=1,session=SESSION,build=BUILD):
    return f'JEV1|SNAP|{build}|{session}|{epoch}|{frame}|{bytes(raw or wire()).hex()}\n'.encode()


class CoachTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.coach=Coach(BUILD,'test-branch',self.temp.name)
    def tearDown(self):
        self.coach.service.close();self.temp.cleanup()

    def test_public_recommendation_and_selected_factual_explanation(self):
        self.coach.ingest(line())
        view=self.coach.view()
        self.assertTrue(view['available'])
        self.assertEqual(view['result']['source'],'fixture')
        self.assertEqual(view['result']['selected_id'],'move:2')
        self.assertIn('Confusion',view['result']['explanation_en'])
        self.assertIn('Confusão',view['result']['explanation_pt'])
        self.assertFalse(view['forecast']['available'])
        payload=self.coach.request.provider_payload('fixture')
        serialized=json.dumps(payload)
        for key in ('battle_epoch','wire_sha256','session','save_branch','disabled_move','encored_move','resolved'):
            self.assertNotIn('"'+key+'"',serialized)
        self.assertEqual(payload['state']['public_state']['rng'],'unknown')
        self.assertEqual(payload['state']['public_state']['opponent_next_action'],'unknown')

    def test_pp_candidate_and_revision_change_invalidates_old_suggestion(self):
        self.coach.ingest(line())
        old_ticket=self.coach.ticket
        raw=wire();raw[64+26]=0;raw[50]=raw[64+50]=11
        struct.pack_into('<I',raw,16,2);struct.pack_into('<I',raw,0,4);struct.pack_into('<I',raw,192,4)
        rehash(raw)
        self.coach.ingest(line(raw,frame=106))
        self.assertNotEqual(self.coach.ticket,old_ticket)
        self.assertNotEqual(self.coach.result.selected_id,'move:2')
        self.assertNotIn('move:2',[c.id for c in self.coach.request.candidates])
        self.assertEqual(self.coach.request.context.revision,2)

    def test_unavailable_preserves_native_only_and_lease_expiry_clears_result(self):
        self.coach.ingest(line())
        self.coach.received-=.6
        self.assertFalse(self.coach.view()['available'])
        self.assertIsNone(self.coach.result)
        self.assertIsNone(self.coach.request)
        raw=wire();raw[48]=2;raw[50]=raw[51]=raw[114]=raw[178]=0
        struct.pack_into('<I',raw,16,2);struct.pack_into('<I',raw,28,4);rehash(raw)
        self.coach.ingest(line(raw,frame=106))
        self.assertFalse(self.coach.view()['available'])
        self.assertEqual(self.coach.result.source,'native')
        self.assertIsNone(self.coach.result.selected_id)

    def test_wire_malformed_rom_abi_and_torn_snapshot_refused(self):
        wrong_abi=wire();struct.pack_into('<H',wrong_abi,8,2)
        torn=wire();struct.pack_into('<I',torn,192,4)
        for value in [line()[:-1],line()+line(),b'x'*1025,line(build='c'*64),line(epoch=0),line(epoch=2**32),
                      line(frame=2**32),line(session='wrong'),line().replace(b'JEV1',b'GBA1'),line(wrong_abi),line(torn),
                      line().replace(b'|SNAP|',b'|APPLY|'),line().replace(b'|100|',b'|-1|')]:
            with self.subTest(value=value[:50]),self.assertRaises(ValueError):self.coach.ingest(value)
        self.assertIsNone(self.coach.request)

    def test_replay_rollback_session_and_epoch_change_refused(self):
        self.coach.ingest(line(frame=100))
        before=self.coach.received
        for value in [line(frame=100),line(frame=99),line(frame=106,epoch=2),line(frame=106,session='c'*32)]:
            with self.assertRaises(ValueError):self.coach.ingest(value)
        self.assertEqual(self.coach.received,before)
        self.coach.ingest(line(frame=106))
        self.assertEqual(self.coach.count,1)

    def test_input_snapshot_public_allowlist_instead_of_passthrough(self):
        from companion.jev_snapshot import decode_snapshot
        snapshot=decode_snapshot(wire())
        snapshot['future_rng']=123
        snapshot['hidden_opponent_move']=4
        snapshot['battlers'][1]['secret_duration']=3
        with patch('companion.jev_snapshot.decode_snapshot',return_value=snapshot):
            _,request=make_request(wire(),build=BUILD,branch='test',session=SESSION,adapter_epoch=1)
        public=json.dumps(request.public_state)
        self.assertNotIn('future_rng',public)
        self.assertNotIn('hidden_opponent_move',public)
        self.assertNotIn('secret_duration',public)

    def test_corpus_is_bounded_across_restart(self):
        path=Path(self.temp.name)/'corpus.jsonl';path.write_text('{}\n'*256)
        other=Coach(BUILD,'test-branch',self.temp.name)
        try:
            other.ingest(line())
            self.assertEqual(path.read_bytes().count(b'\n'),256)
        finally:other.service.close()

    def test_live_selection_requires_explicit_limits_and_dedicated_key(self):
        base=['--build-manifest','build.json','--save-branch','test','--output','local']
        args=parser().parse_args(base)
        with patch.dict('os.environ',{'OPENROUTER_API_KEY':'must-not-read'}):
            self.assertIsNone(selected_provider(args))
            with self.assertRaises(DecisionError):selected_provider(parser().parse_args(base+['--mode','openrouter']))
            flags=['--mode','openrouter','--model','typesafe/jev-1.13','--deadline','.75','--max-calls','1',
                   '--max-input-tokens','4096','--max-total-usd','.001','--reserve-per-call-usd','.001','--budget-id','test']
            with self.assertRaises(DecisionError):selected_provider(parser().parse_args(base+flags))
        with patch.dict('os.environ',{'HELIX_JEV_OPENROUTER_API_KEY':'synthetic'}):
            self.assertIsInstance(selected_provider(parser().parse_args(base+flags)),OpenRouterProvider)


class CoachSocketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.coach=Coach(BUILD,'test',self.temp.name)
        self.server=await asyncio.start_server(self.coach.connection,'127.0.0.1',0,limit=1024)
        self.port=self.server.sockets[0].getsockname()[1]
        self.http=await asyncio.start_server(self.coach.http,'127.0.0.1',0,limit=4096)
        self.web_port=self.http.sockets[0].getsockname()[1]
        self.reader,self.writer=await asyncio.open_connection('127.0.0.1',self.port)
        await asyncio.sleep(.01)
    async def asyncTearDown(self):
        self.writer.close();await self.writer.wait_closed()
        self.server.close();self.http.close()
        await self.server.wait_closed();await self.http.wait_closed();await asyncio.sleep(.02)
        self.coach.service.close();self.temp.cleanup()

    async def test_partial_message_full_publication_and_disconnect(self):
        payload=line()
        self.writer.write(payload[:80]);await self.writer.drain();await asyncio.sleep(.01)
        self.assertFalse(self.coach.view()['available'])
        self.writer.write(payload[80:]);await self.writer.drain();await asyncio.sleep(.01)
        self.assertTrue(self.coach.view()['available'])
        self.writer.close();await self.writer.wait_closed();await asyncio.sleep(.01)
        self.assertFalse(self.coach.view()['available'])
        self.assertIsNone(self.coach.active)

    async def test_second_connection_cannot_replace_active_context(self):
        self.writer.write(line());await self.writer.drain();await asyncio.sleep(.01)
        reader,writer=await asyncio.open_connection('127.0.0.1',self.port)
        self.assertEqual(await asyncio.wait_for(reader.read(),1),b'')
        self.assertTrue(self.coach.view()['available'])
        writer.close();await writer.wait_closed()

    async def test_wrong_rom_and_oversized_wire_close_connection(self):
        self.writer.write(line(build='c'*64));await self.writer.drain()
        self.assertEqual(await asyncio.wait_for(self.reader.read(),1),b'')
        reader,writer=await asyncio.open_connection('127.0.0.1',self.port)
        writer.write(b'x'*2048+b'\n');await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(),1),b'')
        writer.close();await writer.wait_closed()
        self.assertFalse(self.coach.view()['available'])

    async def test_http_is_read_only_no_control_endpoint(self):
        self.writer.write(line());await self.writer.drain();await asyncio.sleep(.01)
        for path,status in [('/state',b'200 OK'),('/',b'200 OK'),('/apply?move=2',b'404 Not Found')]:
            reader,writer=await asyncio.open_connection('127.0.0.1',self.web_port)
            writer.write(f'GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n'.encode());await writer.drain()
            data=await asyncio.wait_for(reader.read(),1);self.assertIn(status,data)
            if path=='/state':
                body=json.loads(data.split(b'\r\n\r\n',1)[1]);self.assertTrue(body['available'])
                self.assertIn(b'no-store',data)
            writer.close();await writer.wait_closed()
        self.assertEqual(self.coach.result.source,'fixture')

    async def test_partial_deadline_discards_advice_and_releases_connection(self):
        self.writer.write(line()[:20]);await self.writer.drain()
        self.assertEqual(await asyncio.wait_for(self.reader.read(),1.2),b'')
        self.assertIsNone(self.coach.active)
        self.assertFalse(self.coach.view()['available'])


if __name__=='__main__':unittest.main()
