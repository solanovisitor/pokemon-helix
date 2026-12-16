-- HLS1 settings only. No HTTPS, inference, save writes or connects in frames.
-- Use the ROM-specific bootstrap. Explicit reconnect is settingsBridgeConnect().
if settingsBridgeStop then settingsBridgeStop() end
local cfg = assert(BRIDGE_CONFIG, "Load the ROM-specific bootstrap")
local addr = assert(cfg.settings_mailbox, "Missing settings mailbox")
assert(type(addr) == "number" and addr % 1 == 0 and addr >= 0x02000000
    and addr + 48 <= 0x02040000, "Invalid settings mailbox")
local abi = assert(cfg.settings_abi, "Missing settings ABI descriptor; rebuild this ROM")
assert(type(abi) == "number" and abi % 2 == 0 and abi >= 0x08000000
    and abi + 4 <= 0x0A000000, "Invalid settings ABI descriptor")
assert(type(cfg.session) == "string" and cfg.session:match("^[a-f0-9]+$")
    and #cfg.session >= 16 and #cfg.session <= 64, "Invalid settings session")
assert(type(cfg.rom_crc32) == "string" and #cfg.rom_crc32 == 8
    and cfg.rom_crc32:match("^[a-fA-F0-9]+$"), "Missing settings ROM identity")
assert(type(cfg.port) == "number" and cfg.port % 1 == 0
    and cfg.port >= 1024 and cfg.port <= 65535, "Invalid settings port")

local MAGIC, REQUEST, RESPONSE, ERROR = 0x31534C48, 1, 2, 3
local conn, pending, previousFrame
local incoming, outgoing = "", ""
local generation, highestRequest, queried = 0, 0, false
local running, cbids = true, {}
local sessionBase = cfg.session:sub(1, 32) .. string.format("%08x%08x",
    os.time() & 0xFFFFFFFF, math.random(0, 0x7FFFFFFF))
local function log(message) console:log("Helix settings: " .. message) end
local function sameRom()
    local raw = emu:checksum(C.CHECKSUM.CRC32)
    return (raw:gsub(".", function(c) return string.format("%02x", c:byte()) end)) == cfg.rom_crc32:lower()
end
assert(sameRom(), "ROM differs from settings build manifest")
assert(emu:read16(abi) == 1 and emu:read16(abi + 2) == 48,
    "Unsupported settings ABI; rebuild this ROM")

local function header()
    if emu:read32(addr) ~= MAGIC or emu:read16(addr + 4) ~= 1 then return nil end
    local h = {request=emu:read32(addr + 8), operation=emu:read16(addr + 12),
        argument=emu:read16(addr + 14), revision=emu:read32(addr + 16)}
    h.identity = string.format("%u|%u|%u|%u", h.request, h.operation, h.argument, h.revision)
    return h
end
local function stillPending()
    local h = header()
    return pending and h and emu:read16(addr + 6) == REQUEST and h.identity == pending.identity
end
local function publishError()
    if sameRom() and stillPending() then emu:write16(addr + 6, ERROR) end
end
local function closeSocket()
    if conn then conn:close() end
    conn = nil
    -- mGBA 0.10.5 otherwise finalizes the closed fd after a replacement reuses it.
    collectgarbage("collect")
    incoming, outgoing = "", ""
end
local function disconnect(reason)
    publishError()
    pending, queried = nil, false
    closeSocket()
    emu:clearKeys(0x3FF)
    log(reason .. "; device settings unavailable")
end
local function invalidate(reason)
    -- An in-flight action restored by reset/rollback must never be resent.
    if header() and emu:read16(addr + 6) == REQUEST then emu:write16(addr + 6, ERROR) end
    pending, queried = nil, false
    generation, highestRequest = generation + 1, 0
    incoming = ""
    -- A partially sent line cannot be discarded and followed by a fresh line.
    -- Close it; a manual reconnect is required, never a frame-time connect.
    if #outgoing > 0 then closeSocket() end
    log(reason)
end
local function validRequest(h)
    local argumentMax = 0
    if h.operation == 10 then argumentMax = 598
    elseif h.operation == 2 or h.operation == 3 or h.operation == 8
        or h.operation == 11 or h.operation == 13 or h.operation == 14 then argumentMax = 1 end
    return h.request >= 1 and h.request <= 0xFFFFFFFF and h.operation >= 1 and h.operation <= 14
        and h.argument >= 0 and h.argument <= argumentMax
end
local function integer(field, minimum, maximum, signed)
    if #field == 0 or #field > 11 then return nil end
    if not field:match(signed and "^%-?%d+$" or "^%d+$") then return nil end
    local number = tonumber(field)
    if not number or number < minimum or number > maximum then return nil end
    return number
end
local function receiveLine(line)
    if #line > 255 then disconnect("oversized response") return end
    local f = {}
    for field in (line .. "|"):gmatch("(.-)|") do f[#f + 1] = field end
    if #f ~= 18 or f[1] ~= "HLS1" or f[2] ~= "OK" then disconnect("invalid response frame") return end
    if not pending or f[3] ~= pending.session or f[4] ~= string.format("%u", pending.request) or not stillPending() then
        return -- Replies from a previous socket, generation or native request are inert.
    end
    local revision = integer(f[5], 0, 0xFFFFFFFF)
    local connectivity = integer(f[6], 0, 1)
    local account = integer(f[7], 0, 1)
    local microphone = integer(f[8], 0, 4)
    local zone = integer(f[9], 0, 2)
    local offset = integer(f[10], -840, 840, true)
    local minute = integer(f[11], 0, 65535)
    local result = integer(f[12], 0, 4)
    local capabilities = integer(f[13], 0, 7)
    local language = integer(f[14], 0, 1)
    local voice = integer(f[15], 0, 1)
    local timezoneIndex = integer(f[16], 0, 65535)
    local openrouterKey = integer(f[17], 0, 3)
    local elevenlabsKey = integer(f[18], 0, 3)
    if not revision or not connectivity or not account or not microphone or not zone
        or not offset or not minute or (minute > 1439 and minute ~= 65535) or not result or not capabilities or not language
        or not voice or not timezoneIndex or (timezoneIndex > 598 and timezoneIndex ~= 65535)
        or not openrouterKey or not elevenlabsKey
        or (account == 1 and (capabilities & 4) == 0)
        or (pending.operation ~= 1 and revision < pending.revision and result ~= 3) then
        disconnect("invalid response values") return
    end
    -- C sees only a complete validated response. It owns its display and saves.
    emu:write32(addr + 16, revision)
    emu:write16(addr + 20, connectivity)
    emu:write16(addr + 22, account)
    emu:write16(addr + 24, microphone)
    emu:write16(addr + 26, zone)
    emu:write16(addr + 28, offset & 0xFFFF)
    emu:write16(addr + 30, minute)
    emu:write16(addr + 32, result)
    emu:write16(addr + 34, capabilities)
    emu:write16(addr + 36, language)
    emu:write16(addr + 38, 0)
    emu:write16(addr + 40, voice)
    emu:write16(addr + 42, timezoneIndex)
    emu:write16(addr + 44, openrouterKey)
    emu:write16(addr + 46, elevenlabsKey)
    emu:write16(addr + 6, RESPONSE)
    if pending.operation == 1 then queried = true end
    pending = nil
end

function settingsBridgeConnect()
    if not running then return false end
    if not sameRom() then
        pending = nil
        settingsBridgeStop()
        error("Current ROM no longer matches settings build")
    end
    if conn then disconnect("reconnecting") end
    generation, highestRequest, queried = generation + 1, 0, false
    incoming, outgoing = "", ""
    collectgarbage("collect")
    conn = socket.connect("127.0.0.1", cfg.port)
    log(conn and "connected to local preferences" or "companion offline")
    return conn ~= nil
end
function settingsBridgeDisconnect() disconnect("manually disconnected") end
function settingsBridgeStop()
    if not running then return end
    disconnect("stopped")
    running = false
    for _, id in ipairs(cbids) do callbacks:remove(id) end
    cbids = {}
end

local function frame()
    if not running then return end
    local currentFrame = emu:currentFrame()
    if previousFrame and currentFrame < previousFrame then invalidate("frame rollback") end
    previousFrame = currentFrame
    if pending and not stillPending() then
        pending = nil
        if #outgoing > 0 then disconnect("cancelled partial request") end
    end
    if pending and currentFrame - pending.started >= 300 then
        publishError()
        pending = nil
        if #outgoing > 0 then disconnect("request timed out") end
    end
    local h = header()
    if h and emu:read16(addr + 6) == REQUEST then
        if not pending or h.identity ~= pending.identity then
            if h.request < highestRequest then
                invalidate("native request rollback")
            elseif h.request == highestRequest then
                emu:write16(addr + 6, ERROR) -- Reused request, including changed payload.
            else
                highestRequest = h.request
                if not conn or not validRequest(h) or (h.operation ~= 1 and not queried) then
                    emu:write16(addr + 6, ERROR)
                else
                    pending = h
                    pending.session = sessionBase .. "-" .. generation
                    pending.started = currentFrame
                    outgoing = "HLS1|REQ|" .. pending.session .. "|" .. h.identity .. "\n"
                    if #outgoing > 256 then disconnect("oversized request") end
                end
            end
        end
    end
    if not conn then return end
    if #outgoing > 0 then
        local sent, err = conn:send(outgoing)
        if sent then outgoing = outgoing:sub(sent + 1)
        elseif err ~= socket.ERRORS.AGAIN then disconnect("write failed") return end
    end
    local ready, err = conn:hasdata()
    if err then disconnect("transport failed") return end
    if ready then
        local data, readError = conn:receive(256)
        if not data then
            if readError ~= socket.ERRORS.AGAIN then disconnect("host disconnected") end
            return
        end
        incoming = incoming .. data
        if #incoming > 512 then disconnect("receive queue exhausted") return end
    end
    -- At most one complete line and sixteen mailbox writes per frame.
    local pos = incoming:find("\n", 1, true)
    if pos then
        local line = incoming:sub(1, pos - 1)
        incoming = incoming:sub(pos + 1)
        receiveLine(line)
    elseif #incoming > 255 then
        disconnect("unterminated response")
    end
end

cbids[#cbids + 1] = callbacks:add("frame", frame)
cbids[#cbids + 1] = callbacks:add("reset", function()
    if sameRom() then invalidate("emulator reset")
    else pending = nil; settingsBridgeStop() end
    previousFrame = nil
end)
cbids[#cbids + 1] = callbacks:add("stop", settingsBridgeStop)
cbids[#cbids + 1] = callbacks:add("crashed", settingsBridgeStop)
settingsBridgeConnect()
