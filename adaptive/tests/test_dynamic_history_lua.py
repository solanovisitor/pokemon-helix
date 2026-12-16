"""Execute the supplemental Lua bridge against bounded emulator/socket doubles."""
from pathlib import Path
import unittest
from lupa import LuaRuntime
from test_native_trainer_context import ring
from test_quest_program_service import storage

ROOT=Path(__file__).resolve().parents[1]


class DynamicHistoryLuaTests(unittest.TestCase):
    def setUp(self):
        self.lua=LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r'''
        mem={};writes={};ticks=0;inbox="";sent="";connects=0;closed=0
        DYNAMIC_HISTORY_CONFIG={mailbox=0x02001000,ring=0x02003000,saveblockptr=0x02000100,
            storage_offset=15568,descriptor=0x08001000,branch="fixture",session="process",port=8896,rom_crc32="01020304"}
        C={CHECKSUM={CRC32=1}};emu={}
        function emu:checksum() return string.char(1,2,3,4) end
        function emu:read8(a) return mem[a] or 0 end
        function emu:read32(a) return self:read8(a)+256*self:read8(a+1)+65536*self:read8(a+2)+16777216*self:read8(a+3) end
        function emu:write8(a,v) mem[a]=v;writes[#writes+1]={a,v} end
        function put32(a,v) for i=0,3 do mem[a+i]=(v>>(i*8))&255 end end
        function emu:write32(a,v) put32(a,v);writes[#writes+1]={a,v} end
        function emu:currentFrame() return ticks end
        local values={1,256,1088,64,16,64,112,116,12,52,0x31524848,0x31524548,48,64,80,1}
        for i,v in ipairs(values) do put32(0x08001000+(i-1)*4,v) end
        put32(0x02000100,0x02008000)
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
        ''')
        mem=self.lua.globals().mem
        for i,b in enumerate(ring()):mem[0x02003000+i]=b
        for i,b in enumerate(storage()):mem[0x02008000+15568+i]=b
        self.lua.execute((ROOT/'bridge/dynamic_history.lua').read_text())

    def test_capture_and_socket_work_are_bounded_and_context_is_exact(self):
        self.lua.execute('frames(17);assert(connects==1);assert(#writes==0);assert(sent:match("^HHR1|OBS|process%-1%-0|fixture|[a-f0-9]+|[a-f0-9]+\\n$"));local s,h=dynamicHistoryContext();assert(s=="process-1-0" and #h==2176)')

    def test_torn_ring_never_publishes_context_or_sends_frame(self):
        self.lua.execute('frames(2);put32(0x0200300C,7);frames(20);assert(#sent==0);assert(dynamicHistoryContext()==nil)')

    def test_retirement_state_is_published_last_with_at_most_128_bytes_per_frame(self):
        self.lua.execute('frames(17);inbox="HHR1|RETIRE|"..string.rep("ab",256).."\\n";frames(2);assert(emu:read32(0x0200100C)==0);frames(1);assert(emu:read32(0x0200100C)==0);assert(#writes==125);frames(1);assert(emu:read32(0x0200100C)==1);assert(#writes==254);assert(connects==1)')

    def test_reset_discards_context_and_requires_explicit_reconnect(self):
        self.lua.execute('frames(17);callbacks.items.reset();frames(17);assert(closed==1);assert(connects==1);dynamicHistoryConnect();frames(17);local s,h=dynamicHistoryContext();assert(s=="process-1-1");assert(connects==2)')

    def test_wrong_descriptor_fails_before_any_new_connection(self):
        self.lua.execute('dynamicHistoryStop();put32(0x08001004,255)')
        with self.assertRaises(Exception):self.lua.execute((ROOT/'bridge/dynamic_history.lua').read_text())
        self.assertEqual(self.lua.globals().connects,1)

    def test_same_publication_after_ordinary_load_invalidates_cached_epoch(self):
        self.lua.execute('frames(17);inbox="HHR1|ACK|1\\n";frames(1);sent="";put32(0x02003018,2);assert(dynamicHistoryContext()==nil);frames(17);assert(#sent>0);local s,h=dynamicHistoryContext();assert(h:sub(49,56)=="02000000")')

    def test_previous_response_cannot_be_read_during_partial_new_command(self):
        self.lua.execute('frames(17);put32(0x0200100C,2);put32(0x02001010,88);inbox="HHR1|RETIRE|"..string.rep("ab",256).."\\n";frames(2);sent="";frames(1);assert(emu:read32(0x0200100C)==0);assert(not sent:match("HHR1|RESULT"));frames(1);assert(emu:read32(0x0200100C)==1)')

    def test_script_reload_has_new_incarnation_and_iwram_save_pointer_is_valid(self):
        self.lua.execute('frames(17);DYNAMIC_HISTORY_CONFIG.saveblockptr=0x03001000;put32(0x03001000,0x02008000)')
        self.lua.execute((ROOT/'bridge/dynamic_history.lua').read_text())
        self.lua.execute('frames(17);local s,h=dynamicHistoryContext();assert(s=="process-2-0");assert(#h==2176)')


class DynamicHistoryV2LuaTests(DynamicHistoryLuaTests):
    def setUp(self):
        super().setUp()
        self.lua.execute("dynamicHistoryStop();DYNAMIC_HISTORY_CONFIG.version=2;put32(0x08001000,2);put32(0x0800101c,256);put32(0x0800103c,4);writes={};sent='';inbox=''")
        self.lua.execute((ROOT/'bridge/dynamic_history.lua').read_text())

    # The inherited old-ABI transport assertions deliberately remain in the
    # v1 class; these scenarios inspect the explicitly advertised new ABI.
    def test_capture_and_socket_work_are_bounded_and_context_is_exact(self):
        self.lua.execute('frames(20);assert(sent:match("^HHR2|OBS|"));assert(#writes==0)')

    def control(self):
        self.lua.execute(r'''frames(20);inbox="HHR2|ACK|1\n";frames(2);sent="";
          put32(0x02001000,0x31524848);put32(0x02001004,2);put32(0x02001008,256);
          put32(0x02001010,71);put32(0x02001014,3);put32(0x020010F4,9);put32(0x0200100C,3);
          frames(12);assert(sent:match("^HHR2|CONTROL|"));assert(emu:read32(0x0200100C)==3)''')

    def test_retirement_state_is_published_last_with_at_most_128_bytes_per_frame(self):
        self.control()
        self.lua.execute(r'''local bytes={};for i=0,255 do bytes[#bytes+1]=string.format("%02x",emu:read8(0x02001000+i)) end;
          inbox="HHR2|CONTROL|"..table.concat(bytes).."\n";writes={};frames(2);
          assert(emu:read32(0x0200100C)==0);frames(1);assert(#writes==125);frames(1);
          assert(#writes==254 and emu:read32(0x0200100C)==1)''')

    def test_reset_discards_context_and_requires_explicit_reconnect(self):
        self.control();self.lua.execute('callbacks.items.reset();assert(emu:read32(0x0200100C)==5);assert(dynamicHistoryContext()==nil)')

    def test_wrong_descriptor_fails_before_any_new_connection(self):
        self.lua.execute('dynamicHistoryStop();put32(0x0800101c,116)')
        old=self.lua.globals().connects
        with self.assertRaises(Exception):self.lua.execute((ROOT/'bridge/dynamic_history.lua').read_text())
        self.assertEqual(self.lua.globals().connects,old)

    def test_same_publication_after_ordinary_load_invalidates_cached_epoch(self):
        self.control();self.lua.execute(r'''inbox="HHR2|UNAVAILABLE|71\n";frames(1);assert(emu:read32(0x0200100C)==5);
          put32(0x0200100C,0);put32(0x02003018,2);assert(dynamicHistoryContext()==nil);frames(20);assert(sent:match("HHR2|OBS|"))''')

    def test_previous_response_cannot_be_read_during_partial_new_command(self):
        self.control();self.lua.execute(r'''put32(0x0200100C,0);inbox="HHR2|CONTROL|"..string.rep("00",256).."\n";
          frames(4);assert(emu:read32(0x0200100C)==0);assert(#writes==0)''')

    def test_script_reload_has_new_incarnation_and_iwram_save_pointer_is_valid(self):
        self.control();self.lua.execute('DYNAMIC_HISTORY_CONFIG.saveblockptr=0x03001000;put32(0x03001000,0x02008000)')
        self.lua.execute((ROOT/'bridge/dynamic_history.lua').read_text())
        self.lua.execute('assert(emu:read32(0x0200100C)==5);frames(20);local s,h=dynamicHistoryContext();assert(#h==2176)')

    def test_proof_next_link_same_sequence_sends_new_control(self):
        self.control();self.lua.execute(r'''inbox="HHR2|ACK|71\n";frames(1);sent="";
          put32(0x020010F4,8);put32(0x02001024,42);put32(0x0200102c,1);frames(12);
          assert(sent:match("^HHR2|CONTROL|"))''')

    def test_reply_from_old_sequence_cannot_publish_after_next_native_request(self):
        self.control();self.lua.execute(r'''put32(0x02001010,72);inbox="HHR2|CONTROL|"..string.rep("00",256).."\n";
          frames(3);assert(#writes==0);assert(emu:read32(0x0200100C)==3)''')

if __name__=='__main__':unittest.main()
