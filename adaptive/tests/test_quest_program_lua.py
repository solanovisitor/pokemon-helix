"""Real Lua bridge execution against bounded fake mGBA/socket interfaces."""
from pathlib import Path
import unittest
from lupa import LuaRuntime

ROOT=Path(__file__).resolve().parents[1]


class QuestProgramLuaTests(unittest.TestCase):
    def setUp(self):
        self.lua=LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r'''
        mem={}; writes={}; ticks=0; inbox=""; sent=""; connects=0; closed=0
        QUEST_PROGRAM_CONFIG={mailbox=0x02001000,snapshot=0x02003000,descriptor=0x08001000,
                              branch="fixture",port=8896,rom_crc32="01020304"}
        C={CHECKSUM={CRC32=1}}
        emu={}
        function emu:checksum() return string.char(1,2,3,4) end
        function emu:read8(a) return mem[a] or 0 end
        function emu:read32(a) return self:read8(a)+256*self:read8(a+1)+65536*self:read8(a+2)+16777216*self:read8(a+3) end
        function emu:write8(a,v) mem[a]=v;writes[#writes+1]={a,v} end
        function put32(a,v) for i=0,3 do mem[a+i]=(v>>(i*8))&255 end end
        function emu:write32(a,v) put32(a,v);writes[#writes+1]={a,v} end
        function emu:currentFrame() return ticks end
        local values={1,2408,2912,24,2384,510,15568,256,2,32,1536,600}
        for i,v in ipairs(values) do put32(0x08001000+(i-1)*4,v) end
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
        function request(sequence)
          put32(0x02001000,0x31594448);put32(0x02001004,1);put32(0x02001008,1)
          put32(0x0200100C,sequence);put32(0x02001010,0);put32(0x02001014,7)
          put32(0x0200300C,sequence);put32(0x02003018,0)
        end
        function frames(n) for i=1,n do ticks=ticks+1;callbacks.items.frame() end end
        ''')
        self.lua.execute((ROOT/'bridge/quest_program.lua').read_text())

    def run_lua(self,text): self.lua.execute(text)

    def test_capture_is_bounded_and_never_opens_socket_in_frame(self):
        self.run_lua('request(1);frames(35);assert(connects==1);assert(sent:match("^HDY1|REQ|1|en|fixture|0|[a-f0-9]+\\n$"));assert(#sent==5849)')

    def test_partial_response_is_not_published_until_all_bytes_written(self):
        self.run_lua('request(1);frames(35);inbox="HDY1|PROGRAM|1|"..string.rep("a",64).."|"..string.rep("ab",2384).."\\n";frames(12);assert(emu:read32(0x02001008)==1);frames(20);assert(emu:read32(0x02001008)==2);assert(emu:read8(0x02001018+2383)==171)')

    def test_cancel_during_publication_cannot_publish_ready(self):
        self.run_lua('request(1);frames(35);inbox="HDY1|PROGRAM|1|"..string.rep("a",64).."|"..string.rep("ab",2384).."\\n";frames(12);put32(0x02001008,0);frames(30);assert(emu:read32(0x02001008)==0);assert(closed==1)')

    def test_stale_sequence_cannot_publish(self):
        self.run_lua('request(3);frames(35);inbox="HDY1|PROGRAM|2|"..string.rep("a",64).."|"..string.rep("ab",2384).."\\n";frames(40);assert(emu:read32(0x02001008)==1)')

    def test_revision_change_disconnects(self):
        self.run_lua('request(1);frames(2);put32(0x02001014,8);frames(2);assert(closed==1);assert(#sent==0)')

    def test_malformed_reply_fails_without_partial_program(self):
        self.run_lua('request(1);frames(35);inbox="HDY1|PROGRAM|1|a|ab\\n";frames(2);assert(emu:read32(0x02001008)==3);assert(emu:read8(0x02001018)==0)')

    def test_timeout_reset_and_stop_release_only_owned_resources(self):
        self.run_lua('request(1);frames(575);assert(emu:read32(0x02001008)==3);assert(connects==1);questProgramConnect();callbacks.items.reset();assert(closed==2);questProgramStop();assert(next(callbacks.items)==nil)')

    def test_wrong_descriptor_fails_before_connect(self):
        self.run_lua('questProgramStop();put32(0x08001004,1)')
        with self.assertRaises(Exception): self.lua.execute((ROOT/'bridge/quest_program.lua').read_text())
        self.assertEqual(self.lua.globals().connects,1)
