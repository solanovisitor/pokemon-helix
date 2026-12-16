-- Separate native event/retirement channel. Connections are opened explicitly,
-- never by the emulator's frame callback. Native code alone retires saved slots.
if dynamicHistoryStop then dynamicHistoryStop() end
local cfg=assert(DYNAMIC_HISTORY_CONFIG,"Missing history bootstrap")
local function ram(n,size) return type(n)=="number" and n%4==0 and n>=0x02000000 and n+size<=0x02040000 end
local function pointer(n) return ram(n,4) or type(n)=="number" and n%4==0 and n>=0x03000000 and n+4<=0x03008000 end
assert(ram(cfg.mailbox,256) and ram(cfg.ring,1088) and pointer(cfg.saveblockptr),"Invalid history addresses")
assert(cfg.storage_offset==15568,"Unsupported storage offset")
assert(type(cfg.descriptor)=="number" and cfg.descriptor>=0x08000000 and cfg.descriptor+64<=0x0A000000,"Invalid history descriptor")
for _,v in ipairs({cfg.branch,cfg.session}) do assert(type(v)=="string" and #v<=80 and v:match("^[A-Za-z0-9_-]+$"),"Invalid history scope") end
assert(type(cfg.port)=="number" and cfg.port%1==0 and cfg.port>=1024 and cfg.port<=65535,"Invalid history port")
local function sameRom() return (emu:checksum(C.CHECKSUM.CRC32):gsub(".",function(c)return string.format("%02x",c:byte())end))==cfg.rom_crc32 end
assert(sameRom(),"ROM mismatch")
local version=cfg.version or 1
assert(version==1 or version==2 or version==3,"Unsupported history version")
local protocol="HHR"..version
local expected={1,256,1088,64,16,64,112,116,12,52,0x31524848,0x31524548,48,64,80,1}
if version==2 then expected={2,256,1088,64,16,64,112,256,12,52,0x31524848,0x31524548,48,64,80,4} end
if version==3 then expected={3,256,1088,64,16,64,112,256,12,52,0x31524848,0x31524548,48,64,80,5} end
for i,v in ipairs(expected) do assert(emu:read32(cfg.descriptor+(i-1)*4)==v,"Unsupported history ABI") end
local connection,incoming,outgoing=nil,"",""
local running=true
local callbacksOwned={}
local capture,command,previousFrame,cached,lastSent,lastResponse,lastControl,pendingControl
local resetNumber=0
HELIX_HISTORY_SCRIPT_GENERATION=(HELIX_HISTORY_SCRIPT_GENERATION or 0)+1
local incarnation=cfg.session.."-"..HELIX_HISTORY_SCRIPT_GENERATION
local session=incarnation.."-0"
local waiting=false
local function stopConnection()
    if connection then connection:close() end
    connection=nil;incoming="";outgoing="";waiting=false;command=nil;capture=nil
    if version>=2 and emu:read32(cfg.mailbox+12)~=0 and emu:read32(cfg.mailbox+12)~=2 then
        emu:write32(cfg.mailbox+12,5) -- cancellation only; never save/effect authority
    end
    pendingControl=nil;lastControl=nil
end
function dynamicHistoryConnect()
    stopConnection()
    if not running or not sameRom() then return false end
    -- mGBA 0.10.5 closes again during GC without invalidating the old FD.
    -- Finalize closed wrappers before the OS can reuse their descriptors.
    collectgarbage("collect")
    connection=socket.connect("127.0.0.1",cfg.port)
    return connection~=nil
end
function dynamicHistoryStop()
    stopConnection();running=false;cached=nil
    for _,id in ipairs(callbacksOwned) do callbacks:remove(id) end
    callbacksOwned={}
end
function dynamicHistoryContext()
    if not cached or emu:read32(cfg.ring+12)~=cached.publication or emu:read32(cfg.ring+52)~=cached.publication
        or emu:read32(cfg.ring+24)~=cached.epoch then return nil end
    return session,cached.hex
end
local function hexAt(address,size)
    local result={}
    for i=0,size-1 do result[#result+1]=string.format("%02x",emu:read8(address+i)) end
    return table.concat(result)
end
local function response(line)
    local unavailable=line:match("^"..protocol.."|UNAVAILABLE|(%d+)$")
    if unavailable then
        if version>=2 and pendingControl==tonumber(unavailable) and emu:read32(cfg.mailbox+16)==pendingControl then
            emu:write32(cfg.mailbox+12,5)
        end
        pendingControl=nil;waiting=false;return
    end
    local control=line:match("^"..protocol.."|CONTROL|([a-f0-9]+)$")
    local hex=control or line:match("^"..protocol.."|RETIRE|([a-f0-9]+)$")
    if hex then
        if #hex~=512 then stopConnection();return end
        local state=emu:read32(cfg.mailbox+12)
        if control then
            if version<2 or state~=3 or not pendingControl or emu:read32(cfg.mailbox+16)~=pendingControl then
                waiting=false;pendingControl=nil;return
            end
        elseif version>=2 and (state==3 or state==4) then waiting=false;return end
        if state==1 then stopConnection();return end
        -- The request includes exact store/instance/content/receipt/generation
        -- bindings and CRC. Publish state last after bounded partial writes.
        emu:write32(cfg.mailbox+12,0)
        command={hex=hex,written=0,sequence=control and pendingControl or nil};pendingControl=nil;waiting=false;return
    end
    if line:match("^"..protocol.."|ACK|%d+$") then waiting=false;return end
    stopConnection()
end
local function frame()
    if not running then return end
    local now=emu:currentFrame()
    if previousFrame and now<previousFrame then
        stopConnection();cached=nil;lastSent=nil;lastResponse=nil;resetNumber=resetNumber+1;session=incarnation.."-"..resetNumber
    end
    previousFrame=now
    if command and command.sequence and emu:read32(cfg.mailbox+16)~=command.sequence then command=nil end
    if command then
        if version>=2 and emu:read32(cfg.mailbox+12)==5 then command=nil;return end
        local last=math.min(command.written+128,256)
        for i=command.written,last-1 do
            if i<12 or i>=16 then emu:write8(cfg.mailbox+i,tonumber(command.hex:sub(i*2+1,i*2+2),16)) end
        end
        command.written=last
        if last==256 then emu:write32(cfg.mailbox+12,1);command=nil end
    end
    -- Publish a response before sending another observation. A lost result never
    -- causes the host to manufacture success or issue a second retirement.
    local resultSeq=emu:read32(cfg.mailbox+16)
    local resultKey=emu:read32(cfg.ring+24)..":"..resultSeq..":"..emu:read32(cfg.mailbox+20)..":"..emu:read32(cfg.mailbox+120)
    if connection and not waiting and #outgoing==0 and emu:read32(cfg.mailbox+12)==2 and resultKey~=lastResponse then
        outgoing=protocol.."|RESULT|"..session.."|"..cfg.branch.."|"..hexAt(cfg.mailbox,256).."\n"
        lastResponse=resultKey;waiting=true
    end
    local publication=emu:read32(cfg.ring+12)
    local epoch=emu:read32(cfg.ring+24)
    local store=emu:read32(cfg.saveblockptr)+cfg.storage_offset
    if not capture and publication%2==0 and publication>0 and emu:read32(cfg.ring)==0x31524548
        and emu:read32(cfg.ring+52)==publication and ram(store,256)
        and (not cached or cached.publication~=publication or cached.epoch~=epoch or cached.storage_crc~=emu:read32(store+36)) then
        capture={publication=publication,epoch=epoch,store=store,storage_crc=emu:read32(store+36),read=0,hex={}}
    end
    if capture then
        if emu:read32(cfg.ring+12)~=capture.publication or emu:read32(cfg.ring+52)~=capture.publication
            or emu:read32(cfg.ring+24)~=capture.epoch
            or store~=capture.store or emu:read32(store+36)~=capture.storage_crc then capture=nil
        else
            local last=math.min(capture.read+128,1344)
            for i=capture.read,last-1 do
                local address=i<1088 and cfg.ring+i or capture.store+i-1088
                capture.hex[#capture.hex+1]=string.format("%02x",emu:read8(address))
            end
            capture.read=last
            if last==1344 then
                local all=table.concat(capture.hex)
                cached={publication=capture.publication,epoch=capture.epoch,storage_crc=capture.storage_crc,hex=all:sub(1,2176),storage=all:sub(2177)}
                capture=nil
            end
        end
    end
    if version>=2 and connection and cached and not waiting and #outgoing==0 and emu:read32(cfg.mailbox+12)==3
        and cached.storage_crc==emu:read32(store+36) and cached.publication==emu:read32(cfg.ring+12)
        and cached.epoch==emu:read32(cfg.ring+24) then
        local sequence=emu:read32(cfg.mailbox+16)
        local identity=emu:read32(cfg.ring+24)..":"..sequence..":"..emu:read32(cfg.mailbox+244)..":"..emu:read32(cfg.mailbox+36)..":"..emu:read32(cfg.mailbox+44)
        if identity~=lastControl then
            outgoing=protocol.."|CONTROL|"..session.."|"..cfg.branch.."|"..cached.hex.."|"..cached.storage.."|"..hexAt(cfg.mailbox,256).."\n"
            lastControl=identity;pendingControl=sequence;waiting=true
        end
    end
    if connection and cached and not waiting and #outgoing==0 and (version==1 or emu:read32(cfg.mailbox+12)<3) then
        local identity=session..":"..cached.epoch..":"..cached.publication..":"..cached.storage_crc
        if identity~=lastSent then
            outgoing=protocol.."|OBS|"..session.."|"..cfg.branch.."|"..cached.hex.."|"..cached.storage.."\n"
            lastSent=identity;waiting=true
        end
    end
    if not connection then return end
    if #outgoing>0 then
        local sent,err=connection:send(outgoing:sub(1,512))
        if sent then outgoing=outgoing:sub(sent+1) elseif err~=socket.ERRORS.AGAIN then stopConnection();return end
    end
    local ready,err=connection:hasdata()
    if err then stopConnection();return end
    if ready then
        local data,readError=connection:receive(512)
        if data then incoming=incoming..data elseif readError~=socket.ERRORS.AGAIN then stopConnection();return end
        if #incoming>4096 then stopConnection();return end
    end
    local newline=incoming:find("\n",1,true)
    if newline then local line=incoming:sub(1,newline-1);incoming=incoming:sub(newline+1);response(line) end
end
callbacksOwned[#callbacksOwned+1]=callbacks:add("frame",frame)
callbacksOwned[#callbacksOwned+1]=callbacks:add("reset",function()
    stopConnection();cached=nil;previousFrame=nil;lastSent=nil;lastResponse=nil
    resetNumber=resetNumber+1;session=incarnation.."-"..resetNumber
end)
callbacksOwned[#callbacksOwned+1]=callbacks:add("stop",dynamicHistoryStop)
callbacksOwned[#callbacksOwned+1]=callbacks:add("crashed",dynamicHistoryStop)
dynamicHistoryConnect()
