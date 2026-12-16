-- mGBA 0.10.5. Load the generated, ROM-specific bootstrap, not this file directly.
-- https://mgba.io/docs/scripting.html + upstream 0.10.5 sockettest.lua.
-- HTTPS and inference run in Python. Each frame does at most one nonblocking
-- socket read/write and bounded mailbox work. Connections happen only on load
-- or an explicit bridgeConnect() console command, never in a frame callback.
if bridgeStop then bridgeStop() end
local cfg = assert(BRIDGE_CONFIG, "Load the generated hack bridge bootstrap")
assert(type(cfg.mailbox) == "number" and cfg.mailbox >= 0x02000000
    and cfg.mailbox + 264 <= 0x02040000, "Invalid mailbox address")
assert(type(cfg.session) == "string" and cfg.session:match("^[a-f0-9]+$")
    and #cfg.session >= 16 and #cfg.session <= 64, "Invalid bridge session")
assert(type(cfg.rom_crc32) == "string" and #cfg.rom_crc32 == 8, "Missing ROM identity")
assert(type(cfg.port) == "number" and cfg.port >= 1024 and cfg.port <= 65535, "Invalid port")
assert(cfg.conversation_active == nil or (type(cfg.conversation_active) == "number"
    and cfg.conversation_active >= 0x02000000 and cfg.conversation_active <= 0x0203FFFE),
    "Invalid conversation status address")

local MAGIC, VERSION = 0x31414247, 1
local REQUEST, RESPONSE, ERROR = 1, 2, 4
local addr = cfg.mailbox
local conn, pending, lastIdentity, lastEpoch
local activeResponse
local outgoing, incoming = "", ""
local generation, previousFrame = 0, nil
-- A bootstrap can be loaded repeatedly after resets or a new scripting context.
-- Give each adapter instance its own transport base; durable save identity lives
-- in the host configuration and must not reuse an old transport generation.
local sessionBase = cfg.session:sub(1, 32) .. string.format("%08x%08x", os.time() & 0xFFFFFFFF, math.random(0, 0x7FFFFFFF))
local cbids = {}
local running = true
-- The bootstrap replaces the collector before reloading this bridge. Teardown
-- must release this instance's collector, never the replacement global closure.
local stopNpcContext = npcContextStop

local function log(message) console:log("Ivo bridge: " .. message) end
local function sameRom()
    local raw = emu:checksum(C.CHECKSUM.CRC32)
    local actual = (raw:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
    return actual == cfg.rom_crc32:lower()
end
assert(sameRom(), "ROM differs from build manifest; rebuild and reload its bootstrap")

local function header()
    if emu:read32(addr) ~= MAGIC or emu:read16(addr + 4) ~= VERSION then return nil end
    local h = {epoch=emu:read32(addr + 8), request=emu:read32(addr + 12),
        npc=emu:read16(addr + 16), motivation=emu:read16(addr + 18), quest=emu:read16(addr + 20)}
    h.identity = string.format("%u|%u|%u|%u|%u", h.epoch, h.request, h.npc, h.motivation, h.quest)
    return h
end
local function stillPending(p)
    local h = header()
    return p and h and emu:read16(addr + 6) == REQUEST and h.identity == p.identity
end
local function publishError()
    if stillPending(pending) then emu:write16(addr + 6, ERROR) end
end
local function queue(line)
    local limit=npcContextRequest and 28672 or 1280
    if #outgoing + #line > limit then return false end
    outgoing = outgoing .. line
    return true
end
local function cancel()
    if pending and conn then queue("GBA1|CANCEL|" .. pending.wireIdentity .. "\n") end
    if activeResponse and conn then queue("GBA1|CANCEL|" .. activeResponse.wireIdentity .. "\n") end
    pending = nil
    activeResponse = nil
end
local function disconnect(reason)
    publishError()
    cancel()
    if conn then conn:close() end
    conn = nil
    -- mGBA 0.10.5 closes this native fd again in its finalizer. Reclaim the
    -- closed wrapper now, before any replacement connection can reuse the fd.
    collectgarbage("collect")
    outgoing, incoming = "", ""
    emu:clearKeys(0x3FF)
    log(reason .. "; authored dialogue remains available. Reconnect with bridgeConnect().")
end
local function invalidate(reason)
    -- Reset/load invalidates in-flight text even if a save-state restored its IDs.
    publishError()
    cancel()
    generation = generation + 1
    lastIdentity, lastEpoch = nil, nil
    incoming = ""
    log(reason .. "; pending reply discarded")
end
-- Exact reviewed Portuguese Latin glyphs; never widen this to a byte range.
local portugueseGlyph = {
    [0x01]=true, [0x02]=true, [0x03]=true, [0x04]=true, [0x06]=true, [0x07]=true,
    [0x0A]=true, [0x0E]=true, [0x0F]=true, [0x12]=true, [0x16]=true, [0x17]=true,
    [0x18]=true, [0x19]=true, [0x1B]=true, [0x1C]=true, [0x1F]=true, [0x23]=true,
    [0x24]=true, [0x27]=true, [0x2F]=true, [0x5A]=true, [0x68]=true, [0x6F]=true,
}
local function allowed(byte)
    return byte == 0 or (byte >= 0xA1 and byte <= 0xAE)
        or byte == 0xB4 or byte == 0xB8 or byte == 0xBA
        or (byte >= 0xBB and byte <= 0xEE) or byte == 0xF0 or byte == 0xFE or byte == 0xFB
        or portugueseGlyph[byte] == true
end
local function decode(hex)
    if #hex < 2 or #hex > 478 or #hex % 2 ~= 0 or hex:find("[^a-f0-9]") then return nil end
    local bytes, column, line, page = {}, 0, 1, 1
    for pair in hex:gmatch("..") do
        local byte = tonumber(pair, 16)
        if not allowed(byte) then return nil end
        if byte == 0xFE then
            if column == 0 or line ~= 1 then return nil end
            line, column = 2, 0
        elseif byte == 0xFB then
            if column == 0 or page ~= 1 then return nil end
            page, line, column = 2, 1, 0
        else
            column = column + 1
            if column > 30 then return nil end
        end
        bytes[#bytes + 1] = byte
    end
    if column == 0 then return nil end
    return bytes
end
local function receiveLine(line)
    if #line > 639 then disconnect("oversized response") return end
    local fields = {}
    for field in (line .. "|"):gmatch("(.-)|") do fields[#fields + 1] = field end
    if #fields ~= 9 or fields[1] ~= "GBA1" then disconnect("invalid response frame") return end
    local identity = table.concat(fields, "|", 3, 8)
    if not pending or identity ~= pending.wireIdentity or not stillPending(pending) then
        log("stale or duplicate reply ignored")
        return
    end
    if fields[2] == "ERROR" and fields[9] == "" then
        publishError()
        pending = nil
        log("provider unavailable; authored fallback")
        return
    end
    local bytes = fields[2] == "OK" and decode(fields[9]) or nil
    if not bytes then disconnect("invalid response payload") return end
    -- Publish status last: the ROM never sees a partial response or UTF-8.
    for i, byte in ipairs(bytes) do emu:write8(addr + 23 + i, byte) end
    emu:write8(addr + 24 + #bytes, 0xFF)
    emu:write16(addr + 22, #bytes)
    emu:write16(addr + 6, RESPONSE)
    log("reply published for request " .. pending.request)
    activeResponse = pending
    pending = nil
end

function bridgeConnect()
    if not running then log("reload the bootstrap to restart") return false end
    if conn then disconnect("reconnecting") end
    assert(sameRom(), "Current ROM no longer matches the bridge build")
    generation = generation + 1
    lastIdentity = nil
    collectgarbage("collect") -- Also retire wrappers from a previously loaded adapter.
    local err
    conn, err = socket.connect("127.0.0.1", cfg.port)
    if individualBridgeConnect then individualBridgeConnect() end
    if labBridgeConnect then labBridgeConnect() end
    if not conn then log("companion offline; authored dialogue remains available") return false end
    log("connected to local companion on port " .. cfg.port)
    return true
end

function bridgeDisconnect()
    disconnect("manually disconnected")
    if individualBridgeDisconnect then individualBridgeDisconnect() end
    if labBridgeDisconnect then labBridgeDisconnect() end
end

function bridgeStop()
    if not running then return end
    publishError()
    cancel()
    running = false
    if conn then conn:close() end
    conn = nil
    collectgarbage("collect")
    for _, id in ipairs(cbids) do callbacks:remove(id) end
    cbids = {}
    emu:clearKeys(0x3FF)
    log("stopped; injected controls released")
    if individualBridgeStop then individualBridgeStop() end
    if labBridgeStop then labBridgeStop() end
    if stopNpcContext then stopNpcContext() end
end

local function frame()
    if not running then return end
    local frameNumber = emu:currentFrame()
    if previousFrame and frameNumber < previousFrame then invalidate("frame rollback/save-state load") end
    previousFrame = frameNumber
    local h = header()
    if activeResponse then
        if not h or h.identity ~= activeResponse.identity
            or (cfg.conversation_active and emu:read16(cfg.conversation_active) == 0) then
            if conn then queue("GBA1|CANCEL|" .. activeResponse.wireIdentity .. "\n") end
            activeResponse = nil
        elseif cfg.conversation_active and emu:read16(addr + 6) == 0 and not activeResponse.acknowledged then
            activeResponse.acknowledged = true
            if conn then queue("GBA1|ACK|" .. activeResponse.wireIdentity .. "\n") end
        end
    end
    if pending and not stillPending(pending) then cancel() end
    if h and emu:read16(addr + 6) == REQUEST then
        if lastEpoch and lastEpoch ~= h.epoch then invalidate("ROM session changed") end
        lastEpoch = h.epoch
        if h.identity ~= lastIdentity then
            lastIdentity = h.identity
            if h.epoch == 0 or h.request == 0 or h.npc < 1 or h.npc > 6 or h.motivation > 2 or h.quest > 3 then
                emu:write16(addr + 6, ERROR)
            elseif not conn then
                emu:write16(addr + 6, ERROR)
            else
                pending = h
                pending.wireIdentity = sessionBase .. "-" .. generation .. "|" .. h.identity
                if npcContextRequest then
                    pending.waitingContext=true
                    pending.contextStarted=frameNumber
                elseif not queue("GBA1|REQ|" .. pending.wireIdentity .. "\n") then
                    disconnect("send queue exhausted")
                else
                    log("request " .. h.request .. " queued")
                end
            end
        end
    end
    if pending and pending.waitingContext then
        local context=npcContextRequest(pending)
        if context~=nil or frameNumber-pending.contextStarted>=60 then
            pending.waitingContext=false
            local line=context and ("GBC1|REQ|"..pending.wireIdentity.."|"..context.."\n")
                or ("GBA1|REQ|"..pending.wireIdentity.."\n")
            if not queue(line) then disconnect("send queue exhausted") return end
            log("request "..pending.request.." queued")
        end
    end
    if not conn then return end
    if #outgoing > 0 then
        local sent, err = conn:send(outgoing:sub(1,512))
        if sent then outgoing = outgoing:sub(sent + 1)
        elseif err ~= socket.ERRORS.AGAIN then disconnect("transport write failed") return end
    end
    local ready, err = conn:hasdata()
    if err then disconnect("transport failed") return end
    if ready then
        local data, readError = conn:receive(640)
        if not data then
            if readError ~= socket.ERRORS.AGAIN then disconnect("companion disconnected") end
            return
        end
        incoming = incoming .. data
        if #incoming > 1280 then disconnect("receive queue exhausted") return end
    end
    -- Drain buffered frames even when no new socket bytes arrive. One TCP read
    -- may contain more than two replies; work remains bounded on every frame.
    for _ = 1, 2 do
        local pos = incoming:find("\n", 1, true)
        if not pos then break end
        local line = incoming:sub(1, pos - 1)
        incoming = incoming:sub(pos + 1)
        receiveLine(line)
        if not conn then break end
    end
end

cbids[#cbids + 1] = callbacks:add("frame", frame)
cbids[#cbids + 1] = callbacks:add("reset", function() invalidate("emulator reset") previousFrame = nil end)
cbids[#cbids + 1] = callbacks:add("stop", bridgeStop)
cbids[#cbids + 1] = callbacks:add("crashed", bridgeStop)
bridgeConnect()
