-- Separate bounded art channel. No inference, disk access or connect in frames.
if individualBridgeStop then individualBridgeStop() end
local cfg = assert(BRIDGE_CONFIG)
local addr = assert(cfg.individual_mailbox, "Missing individual mailbox")
assert(type(addr) == "number" and addr >= 0x02000000 and addr + 2164 <= 0x02040000)
local MAGIC, REQUEST, RESPONSE, ERROR = 0x31495541, 1, 2, 4
local conn, pending, staged, lastIdentity, previousFrame, lastEpoch
local incoming, outgoing = "", ""
local generation, running, callbacksOwned = 0, true, {}
local sessionBase = cfg.session:sub(1,32) .. string.format("%08x%08x", os.time() & 0xFFFFFFFF, math.random(0,0x7FFFFFFF))
local function log(s) console:log("Lumifin bridge: " .. s) end
local function sameRom()
    local raw = emu:checksum(C.CHECKSUM.CRC32)
    return (raw:gsub(".", function(c) return string.format("%02x",c:byte()) end)) == cfg.rom_crc32:lower()
end
assert(sameRom(), "ROM differs from build manifest")
local function hexAt(offset, length)
    local parts = {}
    for i=0,length-1 do parts[#parts+1] = string.format("%02x",emu:read8(addr+offset+i)) end
    return table.concat(parts)
end
local function header()
    if emu:read32(addr) ~= MAGIC or emu:read16(addr+4) ~= 1 then return nil end
    local h = {epoch=emu:read32(addr+8), request=emu:read32(addr+12), operation=emu:read16(addr+16)}
    h.identity = string.format("%u|%u|%u|",h.epoch,h.request,h.operation) .. hexAt(20,12) .. "|" .. hexAt(32,16) .. "|" .. hexAt(48,32)
    return h
end
local function stillPending()
    local h = header()
    return pending and h and emu:read16(addr+6) == REQUEST and h.identity == pending.identity
end
local function publishError()
    if stillPending() then emu:write16(addr+6,ERROR) end
end
local function queue(s)
    if #outgoing + #s > 640 then return false end
    outgoing = outgoing .. s
    return true
end
local function cancel()
    if pending and conn then queue("AUR1|CANCEL|" .. pending.wireIdentity .. "\n") end
    pending, staged = nil, nil
end
local function disconnect(reason)
    publishError(); cancel()
    if conn then conn:close() end
    conn = nil
    -- Drain mGBA 0.10.5's second native close before an fd can be reused.
    collectgarbage("collect")
    incoming, outgoing = "", ""
    emu:clearKeys(0x3FF)
    log(reason .. "; saved artwork remains available")
end
local function invalidate(reason)
    publishError(); cancel()
    generation = generation + 1
    lastIdentity, lastEpoch, incoming = nil, nil, ""
    log(reason)
end
local function receiveLine(line)
    if #line > 4607 then disconnect("oversized art frame") return end
    local fields = {}
    for field in (line .. "|"):gmatch("(.-)|") do fields[#fields+1] = field end
    if #fields ~= 11 or fields[1] ~= "AUR1" then disconnect("invalid art frame") return end
    if not pending or table.concat(fields,"|",3,9) ~= pending.wireIdentity or not stillPending() then return end
    if fields[2] == "MISS" or fields[2] == "CORRUPT" or fields[2] == "MISMATCH" or fields[2] == "ERROR" then
        if fields[10] ~= "00000000" or fields[11] ~= "" then disconnect("invalid failure frame") return end
        publishError(); pending, staged = nil, nil
        return
    end
    if staged then return end -- Duplicate must never restart a partial upload.
    local crc, hex = fields[10], fields[11]
    if fields[2] ~= "OK" or #crc ~= 8 or crc:find("[^a-f0-9]") or #hex ~= 4160 or hex:find("[^a-f0-9]") then
        disconnect("invalid art payload") return
    end
    staged = {hex=hex, crc=tonumber(crc,16), offset=0}
end
function individualBridgeConnect()
    if not running then return false end
    if conn then disconnect("reconnecting") end
    assert(sameRom(), "Current ROM no longer matches bridge")
    generation = generation + 1
    lastIdentity = nil
    collectgarbage("collect")
    conn = socket.connect("127.0.0.1",cfg.port)
    log(conn and "connected to immutable art cache" or "cache offline")
    return conn ~= nil
end
function individualBridgeDisconnect() disconnect("manually disconnected") end
function individualBridgeStop()
    if not running then return end
    disconnect("stopped")
    running = false
    for _,id in ipairs(callbacksOwned) do callbacks:remove(id) end
    callbacksOwned = {}
end
local function frame()
    local currentFrame = emu:currentFrame()
    if previousFrame and currentFrame < previousFrame then invalidate("frame rollback") end
    previousFrame = currentFrame
    if pending and not stillPending() then cancel() end
    local h = header()
    if h and emu:read16(addr+6) == REQUEST then
        if lastEpoch and lastEpoch ~= h.epoch then invalidate("ROM epoch changed") end
        lastEpoch = h.epoch
        if h.identity ~= lastIdentity then
            lastIdentity = h.identity
            if not conn or h.epoch == 0 or h.request == 0 or (h.operation ~= 1 and h.operation ~= 2) then
                emu:write16(addr+6,ERROR)
            else
                pending = h
                pending.wireIdentity = sessionBase .. "-" .. generation .. "|" .. h.identity
                if not queue("AUR1|REQ|" .. pending.wireIdentity .. "\n") then disconnect("send queue exhausted") end
            end
        end
    end
    if not conn then return end
    if #outgoing > 0 then
        local sent, err = conn:send(outgoing)
        if sent then outgoing = outgoing:sub(sent+1)
        elseif err ~= socket.ERRORS.AGAIN then disconnect("write failed") return end
    end
    local ready, err = conn:hasdata()
    if err then disconnect("transport failed") return end
    if ready then
        local data, readError = conn:receive(512)
        if not data then
            if readError ~= socket.ERRORS.AGAIN then disconnect("cache disconnected") end
            return
        end
        incoming = incoming .. data
        if #incoming > 9216 then disconnect("receive queue exhausted") return end
    end
    -- One line and at most 128 GBA byte writes per frame, including buffered data.
    local pos = incoming:find("\n",1,true)
    if pos then
        local line = incoming:sub(1,pos-1)
        incoming = incoming:sub(pos+1)
        receiveLine(line)
    elseif #incoming > 4607 then disconnect("unterminated art frame") return end
    if staged and stillPending() then
        local stop = math.min(staged.offset+128,2080)
        for i=staged.offset,stop-1 do
            emu:write8(addr+84+i,tonumber(staged.hex:sub(i*2+1,i*2+2),16))
        end
        staged.offset = stop
        if stop == 2080 then
            emu:write16(addr+18,2080)
            emu:write32(addr+80,staged.crc)
            emu:write16(addr+6,RESPONSE) -- ROM independently validates identity/CRC/palette.
            pending, staged = nil, nil
            log("complete sprite published")
        end
    end
end
callbacksOwned[#callbacksOwned+1] = callbacks:add("frame",frame)
callbacksOwned[#callbacksOwned+1] = callbacks:add("reset",function() invalidate("emulator reset"); previousFrame=nil end)
callbacksOwned[#callbacksOwned+1] = callbacks:add("stop",individualBridgeStop)
callbacksOwned[#callbacksOwned+1] = callbacks:add("crashed",individualBridgeStop)
individualBridgeConnect()
