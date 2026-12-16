-- JEV1 external coach: read-only snapshots. No input injection or game writes.
-- mGBA 0.10.5. HTTPS/calculation happen only in the bounded Python worker.
if decisionsStop then decisionsStop() end
local cfg=assert(DECISIONS_CONFIG,'Load the ROM-specific decisions bootstrap')
assert(type(cfg.address)=='number' and cfg.address%4==0 and cfg.address>=0x02000000 and cfg.address+196<=0x02040000)
assert(type(cfg.descriptor)=='number' and cfg.descriptor%4==0 and cfg.descriptor>=0x08000000 and cfg.descriptor+64<=0x0A000000)
assert(type(cfg.build_id)=='string' and cfg.build_id:match('^[a-f0-9]+$') and #cfg.build_id==64)
assert(type(cfg.rom_crc32)=='string' and cfg.rom_crc32:match('^[a-f0-9]+$') and #cfg.rom_crc32==8)
assert(type(cfg.session)=='string' and cfg.session:match('^[a-f0-9]+$') and #cfg.session==32)
assert(type(cfg.port)=='number' and cfg.port%1==0 and cfg.port>=1024 and cfg.port<=65535)
local expected={0x3156454A,1,196,64,64,128,192,24,28,32,48,50,12,16,20,1}
for i,v in ipairs(expected) do assert(emu:read32(cfg.descriptor+(i-1)*4)==v,'Wrong JEV1 ABI') end
local function sameRom()
    return (emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c) return string.format('%02x',string.byte(c)) end))==cfg.rom_crc32
end
assert(sameRom(),'Wrong Jev ROM')
local connection, outgoing, epoch, lastFrame, lastRevision, ticks = nil,'',0,nil,nil,0
local running=true
local resetPending=false
local owned={}
local function close()
    if connection then connection:close() end
    connection=nil; outgoing=''; lastRevision=nil
    collectgarbage('collect')
end
local function invalidate()
    epoch=epoch+1; lastRevision=nil; outgoing=''
    if epoch>0xffffffff then running=false end
    -- Dropping TCP invalidates immediately. Reconnect only explicitly, not from a frame.
    close()
end
function decisionsConnect()
    resetPending=false
    close();assert(running,'Stopped JEV1 adapter');assert(sameRom(),'Wrong Jev ROM');epoch=epoch+1
    assert(epoch<=0xffffffff,'JEV1 epoch exhausted');lastFrame=nil
    connection=socket.connect('127.0.0.1',cfg.port)
    return connection~=nil
end
function decisionsStop()
    running=false;close()
    for _,id in ipairs(owned) do callbacks:remove(id) end
    owned={}
end
local function frame()
    if resetPending then resetPending=false;invalidate();lastFrame=nil;return end
    if not running or not connection then return end
    local frame=emu:currentFrame()
    if lastFrame and frame<=lastFrame then invalidate();lastFrame=frame;return end
    lastFrame=frame;ticks=ticks+1
    if ticks%6~=0 then return end
    -- Observe peer shutdown before writing again. This endpoint is read-only;
    -- any received bytes are invalid rather than executable commands.
    local readable,readError=connection:hasdata()
    if readable then
        local received,receiveError=connection:receive(1)
        if received or receiveError~=socket.ERRORS.AGAIN then invalidate();return end
    elseif readable==nil and readError~=socket.ERRORS.AGAIN then invalidate();return end
    if ticks%60==0 and not sameRom() then invalidate();return end
    local addr=cfg.address
    local seq=emu:read32(addr)
    local magic=emu:read32(addr+4)
    -- Before the first covered move menu the zeroed EWRAM slot is unpublished.
    if (seq==0 and magic==0) or seq%2==1 then return end
    if magic~=0x3156454A or emu:read16(addr+8)~=1 or emu:read16(addr+10)~=196 then invalidate();return end
    local bytes=emu:readRange(addr,196)
    if #bytes~=196 or emu:read32(addr)~=seq or emu:read32(addr+192)~=seq then return end
    -- A complete update every 100 ms also provides a liveness lease for the UI.
    local hex=(bytes:gsub('.',function(c) return string.format('%02x',string.byte(c)) end))
    local line='JEV1|SNAP|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..frame..'|'..hex..'\n'
    if #outgoing+#line>2048 then invalidate();return end
    outgoing=outgoing..line
    local sent,err=connection:send(outgoing)
    if sent then
        if type(sent)~='number' or sent%1~=0 or sent<0 or sent>#outgoing then invalidate();return end
        outgoing=outgoing:sub(sent+1)
    elseif err~=socket.ERRORS.AGAIN then invalidate() end
end
owned[#owned+1]=callbacks:add('frame',frame)
-- Reset can be nested inside emu:reset(); keep this callback Lua-only. The
-- first safe frame (or explicit Connect) disposes TCP before any new traffic.
owned[#owned+1]=callbacks:add('reset',function() resetPending=true;outgoing='';lastRevision=nil end)
owned[#owned+1]=callbacks:add('stop',decisionsStop)
owned[#owned+1]=callbacks:add('crashed',decisionsStop)
decisionsConnect()
console:log('JEV1 read-only coach loaded; reconnect after reset with decisionsConnect().')
