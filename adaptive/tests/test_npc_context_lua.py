"""Run the dedicated collector plus real GBA1 Lua transport; no emulator launch."""
from pathlib import Path
import struct
import unittest
from lupa import LuaRuntime
from companion.npc_game_context import NPC_CONTEXT_DESCRIPTOR,parse_native_request,RecentNativeContextReader
from test_npc_game_context import fresh_wire,LAUNCH
from test_native_trainer_context import ring
from test_quest_program_service import BUILD
from test_bridge_lua import HARNESS

ROOT=next(p for p in Path(__file__).resolve().parents if (p/'companion/project_launch.py').is_file())
BRIDGE=Path(__file__).resolve().parents[1]/'bridge'


class NpcContextLuaTests(unittest.TestCase):
    def setUp(self):
        self.lua=LuaRuntime(encoding=None)
        self.lua.execute(HARNESS)
        self.lua.execute('''
          function emu:read8(a) reads=reads+1;return mem[a] or 0 end
          function emu:read16(a) return self:read8(a)+256*self:read8(a+1) end
          function emu:read32(a) return self:read16(a)+65536*self:read16(a+2) end
          function put16(a,v) mem[a]=v%256;mem[a+1]=math.floor(v/256)%256 end
          function put32(a,v) put16(a,v%65536);put16(a+2,math.floor(v/65536)) end
          function emu:write16(a,v) put16(a,v);writes[#writes+1]={a,v} end
          function emu:write32(a,v) put32(a,v);writes[#writes+1]={a,v} end
          reads=0
          NPC_CONTEXT_CONFIG={context=0x02008000,descriptor=0x08002000,ring=0x02006000,rom_crc32="01020304"}
        ''')
        mem=self.lua.globals().mem
        for address,data in ((0x08002000,struct.pack('<16I',*NPC_CONTEXT_DESCRIPTOR)),
            (0x02008000,parse_native_request(fresh_wire())[1].capture),(0x02006000,ring())):
            for index,byte in enumerate(data):mem[address+index]=byte
        self.lua.execute((ROOT/'bridge/npc_context.lua').read_text())
        self.lua.execute((BRIDGE/'bridge.lua').read_text())
        self.lua.execute('''
          put32(0x02000100,0x31414247);put16(0x02000104,1);put16(0x02000106,1)
          put32(0x02000108,1);put32(0x0200010c,1);put16(0x02000110,2)
          put16(0x02000112,1);put16(0x02000114,1)
        ''')

    def test_bounded_read_only_collector_and_fragmented_tcp(self):
        sizes=[];reads=[];previous=0
        for _ in range(60):
            self.lua.execute('reads=0;tick()')
            current=len(self.lua.globals().sock.sent)
            sizes.append(current-previous);previous=current
            reads.append(self.lua.globals().reads)
        self.assertLessEqual(max(sizes),512)
        self.assertLessEqual(max(reads),320)
        self.assertEqual(len(self.lua.globals().writes),0)
        request,capture=parse_native_request(self.lua.globals().sock.sent)
        self.assertIsNotNone(capture.history);self.assertIsNone(capture.supplement)
        context=RecentNativeContextReader('/missing','/missing',build_sha256=BUILD,branch='isolated',
            launcher_session=LAUNCH,clock=lambda:110).fresh(request,capture)
        self.assertEqual(context.context.inventory.coins,123)

    def test_changed_native_publication_cannot_publish_a_torn_packet(self):
        self.lua.execute('tick();put32(0x0200800c,3)')
        for _ in range(60):self.lua.execute('tick()')
        self.assertTrue(self.lua.globals().sock.sent.startswith(b'GBA1|REQ|'))
        self.assertNotIn(b'GBC1|',self.lua.globals().sock.sent)

    def test_history_load_rejects_the_prior_capture_before_dispatch(self):
        for _ in range(27):self.lua.execute('tick()')
        self.lua.execute('put32(0x02006018,2)')
        for _ in range(50):self.lua.execute('tick()')
        self.assertTrue(self.lua.globals().sock.sent.startswith(b'GBA1|REQ|'))
        self.assertNotIn(b'GBC1|',self.lua.globals().sock.sent)

    def test_real_bootstrap_reload_preserves_new_collector_and_current_stop_cleans_up(self):
        for _ in range(60):self.lua.execute('tick()')
        first,_=parse_native_request(self.lua.globals().sock.sent)
        self.lua.execute('oldRequest=npcContextRequest;oldBridgeStop=bridgeStop;oldSocket=sock')
        # Exact generated bootstrap order: replace the collector, then the bridge.
        self.lua.execute((ROOT/'bridge/npc_context.lua').read_text())
        self.lua.execute((BRIDGE/'bridge.lua').read_text())
        self.assertTrue(self.lua.globals().oldSocket.closed)
        self.assertIs(self.lua.globals().oldRequest(self.lua.table()),False)
        self.lua.execute('put16(0x02000106,1);put32(0x0200010c,2);put32(0x02008014,2)')
        for _ in range(60):self.lua.execute('tick()')
        wire=self.lua.globals().sock.sent
        self.assertTrue(wire.startswith(b'GBC1|REQ|'),wire[:80])
        request,capture=parse_native_request(wire)
        self.assertEqual(request.request,2)
        self.assertNotEqual(request.session,first.session)
        context=RecentNativeContextReader('/missing','/missing',build_sha256=BUILD,branch='isolated',
            launcher_session=LAUNCH,clock=lambda:110).fresh(request,capture)
        self.assertEqual(context.context.inventory.coins,123)
        self.lua.execute('bridgeStop()')
        self.assertIs(self.lua.globals().npcContextRequest(self.lua.table()),False)
        self.assertEqual(list(self.lua.globals().callbacks.list.items()),[])
        self.assertEqual(self.lua.globals().emu.released,0x3FF)
        self.assertTrue(self.lua.globals().sock.closed)

    def test_old_bridge_stop_does_not_stop_a_replacement_real_collector(self):
        self.lua.execute('oldRequest=npcContextRequest')
        self.lua.execute((ROOT/'bridge/npc_context.lua').read_text())
        self.lua.execute('bridgeStop()')
        self.assertIs(self.lua.globals().oldRequest(self.lua.table()),False)
        h=self.lua.table_from({b'epoch':1,b'request':1,b'npc':2,b'motivation':1,
                              b'quest':1,b'wireIdentity':b'fixture-new-collector'})
        self.assertIsNone(self.lua.globals().npcContextRequest(h))
        self.lua.execute('npcContextStop()')
        self.assertIs(self.lua.globals().npcContextRequest(h),False)

    def test_initial_storage_migration_retains_capture_without_legacy_zero_store_ring(self):
        self.lua.execute('for i=0,15 do mem[0x02006024+i]=0 end')
        for _ in range(60):self.lua.execute('tick()')
        request,capture=parse_native_request(self.lua.globals().sock.sent)
        self.assertIsNone(capture.history)
        self.assertIsNone(capture.supplement)
        context=RecentNativeContextReader('/missing','/missing',build_sha256=BUILD,branch='isolated',
            launcher_session=LAUNCH,clock=lambda:110).fresh(request,capture)
        self.assertEqual(context.context.inventory.coins,123)


if __name__=='__main__':unittest.main()
