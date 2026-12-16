"""Verified native observations reach the actual shared NPC model as public data."""
import json
import asyncio
from pathlib import Path
import tempfile
import struct
import subprocess
import socket
import sys
import time
from dataclasses import replace
import unittest
from unittest.mock import patch

from companion.dynamic_history import NativeHistoryStore
from companion.native_trainer_context import NativeContextAdapter
from companion.npc_game_context import RecentNativeContextReader,parse_native_request,NativeDialogueCapture
from companion.protocol import Request
from companion.quest_program_service import decode_snapshot
from companion.settings import SettingsStore
from companion.shared_npc import SharedNpcDialogue
from companion.trainer_supplement import decode_supplement
from game_agents.npc_personality import PersonalityCatalog
from game_agents.player_context import inspect_human_message
from test_native_trainer_context import ring
from test_quest_program_service import BUILD,snapshot
from test_trainer_supplement import supplement_wire

LAUNCH="a"*32
REQUEST=Request(LAUNCH+"b"*16+"-1",1,1,2,1,1)


def observed(root):
    history=NativeHistoryStore(root/"history.sqlite",build_sha256=BUILD)
    native=history.observe(ring(),branch="isolated",session=LAUNCH+"-123-1")
    adapter=NativeContextAdapter(root/"contexts.sqlite",clock=lambda:100)
    decoded=decode_snapshot(snapshot(),BUILD,"isolated")
    adapter.observe(decoded,session_id=LAUNCH+"-123-1",ring=native,
        supplement=decode_supplement(supplement_wire(),decoded,native_epoch=1))
    adapter.close();history.close()


def fresh_wire(*,available=True,request=REQUEST,locale=0):
    body=bytearray(3244)
    struct.pack_into('<16I',body,0,0x31434e48,1,3244,2,request.epoch,request.request,request.npc,
                     request.motivation,request.quest,request.request,1,4,100,int(available),0,2)
    supplement=bytearray(supplement_wire())
    struct.pack_into('<I',supplement,12,request.request);struct.pack_into('<I',supplement,64+16,request.request)
    if available:
        body[64:2976]=snapshot(seq=request.request,locale=locale)
        body[2976:]=supplement[64:332]
    return (b'GBC1|REQ|'+b'|'.join(request.wire().strip().split(b'|')[2:])+b'|'+body.hex().encode()+b'|'
        +(ring().hex().encode() if available else b'-')+b'|'
        +(supplement.hex().encode() if available else b'-')+b'\n')


class NativeNpcContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_native_locale_defaults_and_explicit_override_reach_actual_model(self):
        for override,available,locale,expected in ((None,True,1,'pt-BR'),(None,True,0,'en'),
                ('en-US',True,1,'en'),(None,False,1,'en')):
            with self.subTest(override=override,available=available),tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                reader=RecentNativeContextReader(root/'context',root/'history',build_sha256=BUILD,
                    branch='isolated',launcher_session=LAUNCH,clock=lambda:110)
                provider=SharedNpcDialogue(root/'runtime',personality_catalog=PersonalityCatalog.create(
                    root/'catalog.json',world_id='local-world',seed=1),settings=SettingsStore(root/'settings.json'),
                    save_id='fixture',clock=lambda:110,game_context_reader=reader,language=override)
                request,capture=parse_native_request(fresh_wire(locale=locale,available=available))
                try:
                    text=await provider(request,game_capture=capture)
                    self.assertEqual(text,'Observe a água antes de escolher.' if expected=='pt-BR'
                                     else 'Look at the water before choosing.')
                finally:await provider.close()

    def test_real_module_cli_serves_mira_and_ada_from_fresh_native_context(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            PersonalityCatalog.create(root/'catalog.json',world_id='local-world',seed=1)
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
            command=[sys.executable,'-m','companion','--port',str(port),'--npc-runtime','shared',
                '--npc-personalities',str(root/'catalog.json'),'--save-id','isolated','--memory-db',str(root/'memory.sqlite'),
                '--npc-context-store',str(root/'context.sqlite'),'--npc-context-history',str(root/'history.sqlite'),
                '--npc-context-build',BUILD,'--npc-context-branch','isolated','--npc-context-session',LAUNCH]
            process=subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
            try:
                deadline=time.monotonic()+30
                while True:
                    if process.poll() is not None:self.fail('shared module CLI failed: '+process.stderr.read()[-500:])
                    try:
                        connection=socket.create_connection(('127.0.0.1',port),timeout=.2);break
                    except OSError:
                        if time.monotonic()>deadline:self.fail('shared module CLI did not become ready')
                        time.sleep(.05)
                with connection:
                    connection.settimeout(10)
                    for sequence,npc in ((1,5),(2,6)):
                        connection.sendall(fresh_wire(request=replace(REQUEST,request=sequence,npc=npc)))
                        reply=b''
                        while not reply.endswith(b'\n'):reply+=connection.recv(640)
                        self.assertIn(b'|OK|',reply)
                        self.assertIn(f'|{npc}|1|1|'.encode(),reply)
            finally:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
                process.stderr.close()

    def test_fresh_request_exact_native_binding_and_explicit_unknown(self):
        reader=RecentNativeContextReader('/missing/context','/missing/history',build_sha256=BUILD,
            branch='isolated',launcher_session=LAUNCH,clock=lambda:110)
        request,capture=parse_native_request(fresh_wire())
        value=reader.fresh(request,capture)
        self.assertEqual(value.kind,'fresh_native_request')
        self.assertEqual(value.context.party[0].hp,10)
        self.assertEqual(value.context.inventory.coins,123)
        self.assertTrue(value.context.jev.public()['committed_replay'])
        unknown=reader.fresh(*parse_native_request(fresh_wire(available=False)))
        self.assertIsNone(unknown)
        missing_events=reader.fresh(request,NativeDialogueCapture(capture.capture,None,None))
        self.assertIn('events',missing_events.context.unavailable_domains)
        self.assertIsNone(missing_events.context.jev)
        self.assertEqual(missing_events.context.inventory.coins,123)
        legacy_history=bytearray(capture.history);legacy_history[36:52]=bytes(16)
        migrated=reader.fresh(request,NativeDialogueCapture(capture.capture,bytes(legacy_history),capture.supplement))
        self.assertEqual(migrated.context.inventory.coins,123)
        self.assertIn('events',migrated.context.unavailable_domains)
        self.assertIsNone(migrated.context.jev)
        for offset in (16,20,24,28,32,36,44,60,64+12,2976+16):
            body=bytearray(capture.capture);body[offset]^=1
            with self.subTest(offset=offset),self.assertRaises(ValueError):
                reader.fresh(request,NativeDialogueCapture(bytes(body),capture.history,capture.supplement))

    async def test_real_socket_extended_frame_reaches_actual_shared_model(self):
        from companion.server import Companion
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            reader=RecentNativeContextReader(root/'context',root/'history',build_sha256=BUILD,
                branch='isolated',launcher_session=LAUNCH,clock=lambda:110)
            captured=[];proof=[]
            import companion.shared_npc as module
            original=module.fixture_model
            def model():
                result=original();old=result._generate
                def generate(messages,*args,**kwargs):
                    captured.append(inspect_human_message(messages[-1])['context'])
                    return old(messages,*args,**kwargs)
                object.__setattr__(result,'_generate',generate);return result
            with patch.object(module,'fixture_model',model):
                provider=SharedNpcDialogue(root/'runtime',personality_catalog=PersonalityCatalog.create(
                    root/'catalog.json',world_id='local-world',seed=1),settings=SettingsStore(root/'settings.json'),
                    save_id='fixture',clock=lambda:110,game_context_reader=reader,context_observer=lambda **data:proof.append(data))
                await provider.ready()
                service=Companion(lambda r:'unused',async_provider=provider,log=lambda *a,**k:None)
                server=await asyncio.start_server(service.handle,'127.0.0.1',0,limit=14336)
                try:
                    r,w=await asyncio.open_connection('127.0.0.1',server.sockets[0].getsockname()[1])
                    w.write(fresh_wire());await w.drain()
                    response=await asyncio.wait_for(r.readline(),8)
                    self.assertIn(b'|OK|',response)
                    w.write(fresh_wire());await w.drain()
                    self.assertEqual(await asyncio.wait_for(r.readline(),1),response)
                    self.assertEqual(len(captured),1)
                    w.close();await w.wait_closed()
                finally:
                    if 'w' in locals():w.close();await w.wait_closed()
                    server.close();await server.wait_closed();await provider.close()
            view=captured[0]['trainer_game_observation']
            self.assertTrue(view['is_current_request_capture'])
            self.assertEqual(view['context']['inventory']['coins'],123)
            self.assertEqual(view['context']['inventory']['dependencies'],[{'item_id':77,'quantity':1}])
            self.assertEqual(view['context']['declared_playstyle']['value'],'caring')
            self.assertFalse(view['is_save_acknowledgement'])
            self.assertNotIn('snapshot_wire_hex',json.dumps(captured))
            self.assertEqual(len(proof),1)
            self.assertEqual(proof[0]['stage'],'dispatch_started')
            self.assertEqual(proof[0]['context_sha256'],captured[0]['binding']['context_sha256'])
            from hashlib import sha256
            self.assertEqual(proof[0]['native_capture_sha256'],sha256(parse_native_request(fresh_wire())[1].capture).hexdigest())
            self.assertEqual(proof[0]['npc_scope'],'reception')
            self.assertNotIn('items',proof[0]);self.assertNotIn('prompt',proof[0]);self.assertNotIn('player_id',proof[0])
    def test_read_only_scope_age_epoch_and_missing_journal(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            reader=RecentNativeContextReader(root/"contexts.sqlite",root/"history.sqlite",
                build_sha256=BUILD,branch="isolated",launcher_session=LAUNCH,clock=lambda:110)
            self.assertIsNone(reader.read(REQUEST));self.assertEqual(list(root.iterdir()),[])
            observed(root)
            self.assertIsNone(reader.read(REQUEST))  # No correlation between independent epoch counters.
            reader.fresh(*parse_native_request(fresh_wire()))
            before={path.name:path.read_bytes() for path in root.iterdir()}
            value=reader.read(REQUEST)
            self.assertEqual(value.kind,"recent_native_observation")
            self.assertEqual(value.context.party[0].hp,10)
            self.assertEqual(value.context.inventory.quantity(77,include_pc=True),6)
            self.assertEqual(before,{path.name:path.read_bytes() for path in root.iterdir()})
            self.assertIsNone(reader.read(Request("b"*32+"-1",1,1,2,1,1)))
            self.assertIsNone(reader.read(Request(REQUEST.session,2,1,2,1,1)))
            reader.clock=lambda:131
            self.assertIsNone(reader.read(REQUEST))
            reader.clock=lambda:110
            history=NativeHistoryStore(root/"history.sqlite",build_sha256=BUILD)
            history.observe(ring(epoch=2),branch="isolated",session=LAUNCH+"-123-1")
            history.close()
            self.assertIsNone(reader.read(REQUEST))

    async def test_actual_shared_model_receives_public_context_and_historical_label(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);observed(root)
            reader=RecentNativeContextReader(root/"contexts.sqlite",root/"history.sqlite",
                build_sha256=BUILD,branch="isolated",launcher_session=LAUNCH,clock=lambda:110)
            reader.fresh(*parse_native_request(fresh_wire()))
            captured=[]
            import companion.shared_npc as module
            original=module.fixture_model
            def model():
                result=original();old=result._generate
                def generate(messages,*args,**kwargs):
                    captured.append(inspect_human_message(messages[-1])["context"])
                    return old(messages,*args,**kwargs)
                object.__setattr__(result,"_generate",generate);return result
            with patch.object(module,"fixture_model",model):
                provider=SharedNpcDialogue(root/"runtime",personality_catalog=PersonalityCatalog.create(
                    root/"catalog.json",world_id="local-world",seed=1),settings=SettingsStore(root/"settings.json"),
                    save_id="fixture",clock=lambda:110,game_context_reader=reader)
                try:
                    await provider.ready()
                    await provider(REQUEST)
                finally:await provider.close()
            view=captured[0]["trainer_game_observation"]
            self.assertEqual(view["kind"],"recent_native_observation")
            self.assertFalse(view["is_current_request_capture"])
            self.assertFalse(view["is_save_acknowledgement"])
            self.assertEqual(view["context"]["party"][0]["hp"],10)
            self.assertTrue(view["context"]["jev"]["committed_replay"])
            text=json.dumps(captured[0])
            self.assertNotIn("snapshot_wire_hex",text);self.assertNotIn("replay_ring_hex",text)
            self.assertLessEqual(len(json.dumps(captured[0],separators=(",",":")).encode()),16384)


if __name__=="__main__":unittest.main()
