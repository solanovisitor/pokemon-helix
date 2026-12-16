"""Actual HNS Lua framing/lease/writes against bounded socket/memory doubles."""
from pathlib import Path
import unittest
from lupa import LuaRuntime
ROOT=Path(__file__).resolve().parents[1]
class SuccessorLuaTests(unittest.TestCase):
    def setUp(self):
        self.lua=LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r'''
        mem={};writes={};ticks=0;inbox="";sent="";connects=0;closed=0
        QUEST_SUCCESSOR_CONFIG={mailbox=0x02000100,dynamic=0x02001000,snapshot=0x02003000,ring=0x02005000,
            descriptor=0x08001000,branch="fixture",port=8896,rom_crc32="01020304"}
        C={CHECKSUM={CRC32=1}};emu={}
        function emu:checksum() return string.char(1,2,3,4) end
        function emu:read8(a) return mem[a] or 0 end
        function emu:read32(a) return self:read8(a)+256*self:read8(a+1)+65536*self:read8(a+2)+16777216*self:read8(a+3) end
        function emu:write8(a,v) mem[a]=v;writes[#writes+1]={a,v} end
        function put32(a,v) for i=0,3 do mem[a+i]=(v>>(i*8))&255 end end
        function emu:write32(a,v) put32(a,v);writes[#writes+1]={a,v} end
        function emu:currentFrame() return ticks end
        local values={1,128,2384,2912,24,12,15568,256,2,32,0x31534e48,600,112,4,3,1}
        for i,v in ipairs(values) do put32(0x08001000+(i-1)*4,v) end
        put32(0x02005018,1)
        callbacks={items={}}
        function callbacks:add(name,func) self.items[name]=func;return name end
        function callbacks:remove(name) self.items[name]=nil end
        socket={ERRORS={AGAIN=99}}
        function socket.connect(host,port)
          assert(host=="127.0.0.1" and port==8896);connects=connects+1
          return {close=function()closed=closed+1 end,
            send=function(_,s)assert(#s<=512);sent=sent..s;return #s end,
            hasdata=function()return #inbox>0 end,
            receive=function(_,n)local s=inbox:sub(1,n);inbox=inbox:sub(n+1);return s end}
        end
        function frames(n) for i=1,n do ticks=ticks+1;callbacks.items.frame() end end
        function request(seq)
            put32(0x02000100,0x31534e48);put32(0x02000104,1);put32(0x02000108,128);put32(0x0200010C,1)
            put32(0x02000110,seq);put32(0x02000114,1);put32(0x02000120,8)
            put32(0x0200100C,seq);put32(0x0200300C,seq)
        end
        function reply(seq) inbox="HNS1|PROGRAM|"..seq.."|"..string.rep("cd",32).."|"..string.rep("ab",2384).."\n" end
        ''')
        self.lua.execute((ROOT/'bridge/quest_successor.lua').read_text())
    def test_full_snapshot_control_old_program_and_context_bound_frame(self):
        self.lua.execute('function dynamicHistoryContext() return "session-1",string.rep("ef",1088) end;request(5);frames(70);assert(#writes==0);assert(connects==1)')
        fields=self.lua.globals().sent.strip().split('|')
        self.assertEqual(fields[:6],['HNS1','REQ','5','en','fixture','1'])
        self.assertEqual([len(x) for x in fields[6:9]],[5824,256,4768]);self.assertEqual(len(fields),11)
    def test_proposal_bytes_publish_last_without_native_acceptance(self):
        self.lua.execute('request(5);frames(65);reply(5);frames(11);assert(emu:read32(0x0200010C)==1);assert(#writes<=256);frames(30);assert(emu:read32(0x0200010C)==2);assert(emu:read32(0x02000170)==0xabababab);assert(#writes==2386);assert(connects==1)')
        for _,row in self.lua.globals().writes.items():
            address=row[1]
            self.assertTrue(0x02001018<=address<0x02001018+2384 or address in (0x0200010C,0x02000170))
    def test_cancel_during_partial_proposal_stops_writes_and_keeps_pin_outside_scratch(self):
        self.lua.execute('request(5);frames(65);reply(5);frames(11);put32(0x0200010C,5);local count=#writes;frames(5);assert(#writes==count);assert(closed==1)')
    def test_other_channel_conflict_and_timeout_never_publish_candidate(self):
        self.lua.execute('request(5);frames(2);put32(0x02001008,1);frames(1);assert(closed==1);assert(emu:read32(0x0200010C)~=2)')
    def test_epoch_change_with_no_pending_keeps_explicit_connection_and_resets_sequence(self):
        self.lua.execute('frames(1);put32(0x02005018,2);frames(1);request(1);frames(65);assert(connects==1 and closed==0);assert(sent:match("HNS1|REQ|1|"))')
    def test_wrong_descriptor_refuses_before_connection(self):
        self.lua.execute('questSuccessorStop();put32(0x08001004,127)')
        with self.assertRaises(Exception):self.lua.execute((ROOT/'bridge/quest_successor.lua').read_text())
        self.assertEqual(self.lua.globals().connects,1)
    def test_optional_exact_supplement_is_preserved(self):
        self.lua.execute('function dynamicHistoryContext() return "session-1",string.rep("ef",1088) end;function trainerSupplementContext(seq,ring) assert(seq==5 and #ring==2176);return string.rep("ab",2244) end;request(5);frames(85)')
        fields=self.lua.globals().sent.strip().split('|');self.assertEqual(len(fields),12);self.assertEqual(len(fields[-1]),4488)
