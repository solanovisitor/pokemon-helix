"""Real project bridges against mGBA 0.10.5's close/GC descriptor lifetime.

Upstream src/script/socket.c closes an FD both explicitly and in its destructor,
without invalidating the stored FD. src/script/engines/lua.c keeps _s after close.
The double models that behavior and OS reuse, not an idempotent socket close.
"""
from pathlib import Path
import unittest

from lupa import LuaRuntime

ROOT = Path(__file__).resolve().parents[1]
BRIDGES = ("dynamic_history", "quest_successor", "quest_program")


class ProjectSocketLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(r'''
        collectgarbage("stop") -- Control finalization to reproduce FD reuse.
        mem={};ticks=0;writes=0
        C={CHECKSUM={CRC32=1}};emu={}
        function emu:checksum() return string.char(1,2,3,4) end
        function emu:read8(a) return mem[a] or 0 end
        function emu:read32(a) return self:read8(a)+256*self:read8(a+1)+65536*self:read8(a+2)+16777216*self:read8(a+3) end
        function emu:write8(a,v) mem[a]=v;writes=writes+1 end
        function put32(a,v) for i=0,3 do mem[a+i]=(v>>(i*8))&255 end end
        function emu:write32(a,v) put32(a,v);writes=writes+1 end
        function emu:currentFrame() return ticks end
        local function descriptor(a,values) for i,v in ipairs(values) do put32(a+(i-1)*4,v) end end
        DYNAMIC_HISTORY_CONFIG={mailbox=0x02001000,ring=0x02002000,saveblockptr=0x03000100,
            storage_offset=15568,descriptor=0x08001000,branch="fixture",session="process",port=8896,rom_crc32="01020304"}
        QUEST_SUCCESSOR_CONFIG={mailbox=0x02003000,dynamic=0x02004000,snapshot=0x02006000,ring=0x02002000,
            descriptor=0x08001100,branch="fixture",port=8896,rom_crc32="01020304"}
        QUEST_PROGRAM_CONFIG={mailbox=0x02004000,snapshot=0x02006000,descriptor=0x08001200,
            branch="fixture",port=8896,rom_crc32="01020304"}
        descriptor(0x08001000,{1,256,1088,64,16,64,112,116,12,52,0x31524848,0x31524548,48,64,80,1})
        descriptor(0x08001100,{1,128,2384,2912,24,12,15568,256,2,32,0x31534e48,600,112,4,3,1})
        descriptor(0x08001200,{1,2408,2912,24,2384,510,15568,256,2,32,1536,600})
        callbacks={items={},next=0}
        function callbacks:add(name,f) self.next=self.next+1;self.items[self.next]={name,f};return self.next end
        function callbacks:remove(id) self.items[id]=nil end
        function frames(n)
            for i=1,n do ticks=ticks+1;for id=1,callbacks.next do
                local cb=callbacks.items[id];if cb and cb[1]=="frame" then cb[2]() end
            end end
        end
        owners={};staleCloses=0;connects=0;polls=0;forcedError=nil
        socket={ERRORS={AGAIN="temporary failure"}}
        local function closeNative(s)
            if owners[s.fd] and owners[s.fd]~=s.id then staleCloses=staleCloses+1 end
            owners[s.fd]=nil -- mGBA 0.10.5 does not invalidate s.fd here.
        end
        function socket.connect(host,port)
            assert(host=="127.0.0.1" and port==8896)
            connects=connects+1
            local fd=10;while owners[fd] do fd=fd+1 end
            owners[fd]=connects
            local native=setmetatable({fd=fd,id=connects,close=closeNative},{__gc=closeNative})
            local s={_s=native}
            function s:close() callbacks:remove(self.cb);self._s:close() end
            function s:hasdata()
                polls=polls+1
                if forcedError then return nil,forcedError end
                if owners[self._s.fd]~=self._s.id then return nil,"unknown error" end
                return false
            end
            function s:send(data) return #data end
            function s:receive() return nil,socket.ERRORS.AGAIN end
            -- The real wrapper registers a callback retaining its socket.
            s.cb=callbacks:add("frame",function() s:hasdata() end)
            return s
        end
        function healthy(expected)
            local n=0;for _ in pairs(owners) do n=n+1 end
            assert(staleCloses==0,"a stale destructor closed a reused descriptor")
            assert(n==expected,"an active socket was unexpectedly closed")
        end
        ''')

    def load(self, name):
        self.lua.execute((ROOT / "bridge" / (name + ".lua")).read_text())

    def test_reconnect_each_supplement_before_descriptor_reuse(self):
        for name, connect in (("dynamic_history", "dynamicHistoryConnect"),
                              ("quest_successor", "questSuccessorConnect")):
            with self.subTest(channel=name):
                self.setUp()
                self.load(name)
                self.lua.execute(f'{connect}();collectgarbage("collect");frames(2);healthy(1);assert(connects==2)')

    def test_three_channel_reconnect_order_keeps_all_channels_alive(self):
        for name in BRIDGES:
            self.load(name)
        self.lua.execute('''
            for i=1,3 do
                dynamicHistoryConnect();questSuccessorConnect();questProgramConnect()
                collectgarbage("collect");frames(2);healthy(3)
            end
            assert(connects==12 and writes==0)
        ''')

    def test_script_reload_and_stop_release_only_owned_sockets(self):
        for name in BRIDGES:
            self.load(name)
        for name in BRIDGES:
            self.load(name)
            self.lua.execute('collectgarbage("collect");frames(1);healthy(3)')
        self.lua.execute('questSuccessorStop();collectgarbage("collect");healthy(2);dynamicHistoryStop();questProgramStop();collectgarbage("collect");healthy(0)')

    def test_actual_poll_error_still_refuses_and_never_opens_in_frame(self):
        for name in BRIDGES:
            self.load(name)
        self.lua.execute('forcedError="unknown error";frames(2);collectgarbage("collect");healthy(0);assert(connects==3 and writes==0)')


if __name__ == "__main__":
    unittest.main()
