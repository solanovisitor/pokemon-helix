"""Lua protocol regression tests. Actual mGBA play remains a separate E2E gate.

Run all tests including these with:
uv run --python 3.12 --with lupa==2.6 python -m unittest discover -s tests -v
"""
from __future__ import annotations

from pathlib import Path
from dataclasses import replace
import unittest

from companion.protocol import encode_text, parse_request, response_wire

try:
    from lupa import LuaRuntime
except ImportError:
    LuaRuntime = None


HARNESS = r'''
BRIDGE_CONFIG = {mailbox=0x02000100, port=8765, session=string.rep("a",32), rom_crc32="01020304"}
mem, writes, logs = {}, {}, {}
local base = BRIDGE_CONFIG.mailbox
console = {log=function(self, s) table.insert(logs,s) end}
C = {CHECKSUM={CRC32=0}}
callbacks = {list={}, next=1}
function callbacks:add(event, fn)
  local id=self.next; self.next=id+1; self.list[id]={event,fn}; return id
end
function callbacks:remove(id) self.list[id]=nil end
function fire(event) for _,item in pairs(callbacks.list) do if item[1]==event then item[2]() end end end
emu = {frame=100}
function emu:checksum(_) return string.char(1,2,3,4) end
function emu:read32(a) return mem[a] or 0 end
emu.read16, emu.read8 = emu.read32, emu.read32
function emu:write32(a,v) mem[a]=v; table.insert(writes,{a,v}) end
emu.write16, emu.write8 = emu.write32, emu.write32
function emu:currentFrame() return self.frame end
function emu:clearKeys(mask) self.released=mask end
socket = {ERRORS={AGAIN="again"}}
function socket.connect(host,port)
  sock = {chunks={},sent="",closed=false}
  function sock:close() self.closed=true end
  function sock:send(data)
    local count=math.min(self.sendLimit or #data,#data)
    self.sent=self.sent..data:sub(1,count);return count
  end
  function sock:hasdata() return #self.chunks>0 end
  function sock:receive(max)
    local data=table.remove(self.chunks,1)
    if data=="DISCONNECT" then return nil,"disconnected" end
    if #data>max then table.insert(self.chunks,1,data:sub(max+1)) end
    return data:sub(1,max)
  end
  return sock
end
function setHeader(request, status)
  mem[base]=0x31414247;mem[base+4]=1;mem[base+6]=status or 1
  mem[base+8]=57;mem[base+12]=request or 1;mem[base+16]=1
  mem[base+18]=1;mem[base+20]=1;mem[base+22]=0
end
function tick() emu.frame=emu.frame+1;fire("frame") end
function deliver(data) table.insert(sock.chunks,data) end
function status() return mem[base+6] end
'''


# Model the mGBA 0.10.5 native destructor, not a source-code ordering check.
# Closing releases the numeric descriptor but leaves it in the native object;
# its later finalizer closes that number again, even after another socket reused
# it. Automatic GC is stopped so collection timing is deterministic in tests.
FD_REUSE_HARNESS = r'''
collectgarbage("stop")
nativeState = {open={}, nextOwner=0, finalized=0, victims=0}
local ordinaryConnect = socket.connect
function socket.connect(host,port)
  local current = ordinaryConnect(host,port)
  local fd=1
  while nativeState.open[fd] do fd=fd+1 end
  nativeState.nextOwner=nativeState.nextOwner+1
  local owner=nativeState.nextOwner
  nativeState.open[fd]=owner
  current.native=setmetatable({fd=fd, owner=owner}, {__gc=function(native)
    local replacement=nativeState.open[native.fd]
    if replacement and replacement ~= native.owner then
      nativeState.victims=nativeState.victims+1
    end
    nativeState.open[native.fd]=nil
    nativeState.finalized=nativeState.finalized+1
  end})
  function current:close()
    self.closed=true
    nativeState.open[fd]=nil
    -- The ordinary harness exposes its last socket strongly for inspection.
    -- Drop that test-only root when the adapter disposes this connection.
    if sock == self then sock=nil end
  end
  function current:hasdata()
    if nativeState.open[fd] ~= owner then return nil,"bad descriptor" end
    return #self.chunks>0
  end
  local ordinarySend=current.send
  function current:send(data)
    if nativeState.open[fd] ~= owner then return nil,"bad descriptor" end
    return ordinarySend(self,data)
  end
  return current
end
function currentDescriptorAlive()
  return sock and nativeState.open[sock.native.fd] == sock.native.owner
end
'''


def finalizer_runtime(source: str, setup: str = ""):
    lua = LuaRuntime(encoding=None)
    lua.execute(HARNESS)
    lua.execute(FD_REUSE_HARNESS)
    lua.execute(setup)
    lua.execute(source)
    return lua


@unittest.skipUnless(LuaRuntime is not None, "optional Lua runtime: uv run --with lupa==2.6 ...")
class LuaBridgeTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(encoding=None)
        self.lua.execute(HARNESS)
        self.source = Path(__file__).resolve().parents[1].joinpath("bridge/bridge.lua").read_text()
        self.lua.execute(self.source)
        self.g = self.lua.globals()

    def request(self):
        self.g.setHeader(1, 1)
        self.g.tick()
        return parse_request(self.g.sock.sent)[1]

    def test_real_lua_partial_frames_publish_complete_payload_before_status(self):
        request = self.request()
        payload = encode_text("Ivo: Sua curiosidade me anima.")
        wire = response_wire(request, payload)
        for chunk in (wire[:10], wire[10:-1]):
            self.g.deliver(chunk)
            self.g.tick()
            self.assertEqual(self.g.status(), 1)
        self.g.deliver(wire[-1:])
        self.g.tick()
        self.assertEqual(self.g.status(), 2)
        base = 0x02000100
        self.assertEqual(self.g.mem[base + 22], len(payload))
        self.assertEqual(bytes(self.g.mem[base + 24 + i] for i in range(len(payload))), payload)
        self.assertEqual(self.g.mem[base + 24 + len(payload)], 255)
        last = self.g.writes[len(self.g.writes)]
        self.assertEqual((last[1], last[2]), (base + 6, 2))
        count = len(self.g.writes)
        self.g.deliver(wire)
        self.g.tick()
        self.assertEqual(len(self.g.writes), count)

    def test_cancel_and_state_change_reject_late_response(self):
        request = self.request()
        self.g.mem[0x02000106] = 3
        self.g.tick()
        self.assertIn(b"|CANCEL|", self.g.sock.sent)
        self.g.deliver(response_wire(request, encode_text("late reply")))
        self.g.tick()
        self.assertEqual(self.g.status(), 3)

    def test_voice_ack_requires_rom_acceptance_and_end_cancels_accepted_turn(self):
        self.lua.execute("BRIDGE_CONFIG.conversation_active=0x02000220; mem[0x02000220]=1")
        request = self.request()
        self.g.deliver(response_wire(request, encode_text("accepted reply")))
        self.g.tick()
        self.assertNotIn(b"|ACK|", self.g.sock.sent)
        self.g.mem[0x02000106] = 0  # Actual C accepted validated text.
        self.g.tick()
        self.assertIn(request.wire("ACK"), self.g.sock.sent)
        self.g.tick()
        self.assertEqual(self.g.sock.sent.count(b"|ACK|"), 1)
        self.g.mem[0x02000220] = 0  # Script EndAiDialogue after msgbox closure.
        self.g.tick()
        self.assertIn(request.wire("CANCEL"), self.g.sock.sent)

    def test_reload_cancels_audio_even_after_response_was_accepted(self):
        self.lua.execute("BRIDGE_CONFIG.conversation_active=0x02000220; mem[0x02000220]=1")
        request = self.request()
        self.g.deliver(response_wire(request, encode_text("accepted reply")))
        self.g.tick()
        self.g.mem[0x02000106] = 0
        self.g.tick()
        self.g.fire(b"reset")
        self.g.tick()
        self.assertIn(request.wire("CANCEL"), self.g.sock.sent)

    def test_lab_npc_is_allowlisted_but_unknown_npc_is_rejected(self):
        self.g.setHeader(1, 1)
        self.g.mem[0x02000110] = 3
        self.g.tick()
        self.assertEqual(parse_request(self.g.sock.sent)[1].npc, 3)
        self.g.setHeader(2, 1)
        self.g.mem[0x02000110] = 7
        self.g.tick()
        self.assertEqual(self.g.status(), 4)

    def test_buffered_third_response_drains_without_more_socket_data(self):
        request = self.request()
        payload = encode_text("valid reply")
        combined = (response_wire(replace(request, request=98), encode_text("stale"))
                    + response_wire(replace(request, request=99), encode_text("stale"))
                    + response_wire(request, payload))
        self.assertLess(len(combined), 640)  # All three fit in one socket read.
        self.g.deliver(combined)
        self.g.tick()
        self.assertEqual(self.g.status(), 1)  # Only two frames processed per tick.
        self.assertEqual(len(self.g.sock.chunks), 0)
        self.g.tick()  # There is no new network traffic to wake the parser.
        self.assertEqual(self.g.status(), 2)
        base = 0x02000100
        self.assertEqual(bytes(self.g.mem[base + 24 + i] for i in range(len(payload))), payload)

    def test_invalid_control_payload_falls_back_and_disconnects(self):
        request = self.request()
        wire = response_wire(request, encode_text("ok"))
        wire = wire.rsplit(b"|", 1)[0] + b"|fd01\n"
        self.g.deliver(wire)
        self.g.tick()
        self.assertEqual(self.g.status(), 4)
        self.assertTrue(self.g.sock.closed)

    def test_frame_rollback_discards_pending_even_when_ids_match(self):
        request = self.request()
        self.g.emu.frame = 1
        self.g.deliver(response_wire(request, encode_text("stale")))
        self.g.tick()
        self.assertEqual(self.g.status(), 4)

    def test_disconnect_fallback_and_manual_reconnect_new_session(self):
        request = self.request()
        self.g.bridgeDisconnect()
        self.assertEqual(self.g.status(), 4)
        self.g.bridgeConnect()
        self.g.setHeader(2, 1)
        self.g.tick()
        next_request = parse_request(self.g.sock.sent)[1]
        self.assertNotEqual(request.session, next_request.session)
        self.g.deliver(response_wire(request, encode_text("old socket reply")))
        self.g.tick()
        self.assertEqual(self.g.status(), 1)
        self.g.deliver(response_wire(next_request, encode_text("new reply")))
        self.g.tick()
        self.assertEqual(self.g.status(), 2)

    def test_wrong_rom_never_writes_memory(self):
        lua = LuaRuntime(encoding=None)
        lua.execute(HARNESS)
        lua.execute('BRIDGE_CONFIG.rom_crc32="00000000"')
        with self.assertRaisesRegex(Exception, "ROM differs"):
            lua.execute(self.source)
        self.assertEqual(len(lua.globals().writes), 0)

    def test_reloading_same_bootstrap_does_not_reuse_durable_transport_session(self):
        first = self.request()
        self.lua.execute(self.source)
        second = self.request()
        self.assertNotEqual(first.session, second.session)
        self.assertEqual(first.epoch, second.epoch)
        self.assertEqual(first.request, second.request)

    def test_stop_releases_controls_removes_callbacks_and_rejects_pending(self):
        self.request()
        self.g.bridgeStop()
        self.assertEqual(self.g.status(), 4)
        self.assertEqual(self.g.emu.released, 0x3FF)
        self.assertEqual(list(self.g.callbacks.list.items()), [])

    def test_socket_finalizer_cannot_close_replacement_descriptor(self):
        for operation in ("reconnect", "disconnect", "stop", "reload"):
            with self.subTest(operation=operation):
                lua = finalizer_runtime(self.source)
                g = lua.globals()
                if operation == "reconnect":
                    for _ in range(4):
                        g.bridgeConnect()
                        lua.execute('collectgarbage("collect")')
                        self.assertTrue(g.currentDescriptorAlive())
                elif operation == "reload":
                    lua.execute(self.source)
                else:
                    g.bridgeDisconnect() if operation == "disconnect" else g.bridgeStop()
                    # Also protect a descriptor allocated by an unrelated user
                    # of the emulator, before another bridgeConnect can run.
                    lua.execute('sock=socket.connect("127.0.0.1",9999)')
                lua.execute('collectgarbage("collect")')
                self.assertEqual(g.nativeState.victims, 0)
                self.assertGreater(g.nativeState.finalized, 0)
                self.assertTrue(g.currentDescriptorAlive())
                if operation in ("reconnect", "reload"):
                    g.setHeader(2, 1)
                    g.tick()
                    request = parse_request(g.sock.sent)[1]
                    g.deliver(response_wire(request, encode_text("connection survived")))
                    g.tick()
                    self.assertEqual(g.status(), 2)

    def test_socket_finalizer_model_reproduces_native_double_close(self):
        lua = LuaRuntime(encoding=None)
        lua.execute(HARNESS)
        lua.execute(FD_REUSE_HARNESS)
        lua.execute('socket.connect("127.0.0.1",8765):close(); socket.connect("127.0.0.1",8765)')
        self.assertTrue(lua.globals().currentDescriptorAlive())
        lua.execute('collectgarbage("collect")')
        self.assertEqual(lua.globals().nativeState.victims, 1)
        self.assertFalse(lua.globals().currentDescriptorAlive())


if __name__ == "__main__":
    unittest.main()
