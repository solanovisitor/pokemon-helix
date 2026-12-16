-- HNS1/HNS2 only supply a proposal. Native confirmation alone changes the saved pin.
if questSuccessorStop then questSuccessorStop() end
local cfg=assert(QUEST_SUCCESSOR_CONFIG,"Missing successor bootstrap")
local function ram(n,size) return type(n)=="number" and n%4==0 and n>=0x02000000 and n+size<=0x02040000 end
assert(ram(cfg.mailbox,128) and ram(cfg.dynamic,2408) and ram(cfg.snapshot,2912) and ram(cfg.ring,1088),"Invalid successor addresses")
assert(type(cfg.descriptor)=="number" and cfg.descriptor>=0x08000000 and cfg.descriptor+64<=0x0a000000,"Invalid successor descriptor")
assert(type(cfg.branch)=="string" and #cfg.branch<=80 and cfg.branch:match("^[A-Za-z0-9_-]+$"),"Invalid branch")
assert(type(cfg.port)=="number" and cfg.port%1==0 and cfg.port>=1024 and cfg.port<=65535,"Invalid port")
assert(type(cfg.rom_crc32)=="string" and cfg.rom_crc32:match("^[a-f0-9]+$") and #cfg.rom_crc32==8,"Missing ROM identity")
local version=cfg.version or 1
assert(version==1 or version==2,"Unsupported successor version")
local protocol=version==2 and "HNS2" or "HNS1"
local expected={1,128,2384,2912,24,12,15568,256,2,32,0x31534e48,600,112,4,3,1}
if version==2 then expected={2,128,2384,2912,24,12,15568,256,2,32,0x31534e48,600,112,5,4,2} end
for i,v in ipairs(expected) do assert(emu:read32(cfg.descriptor+(i-1)*4)==v,"Unsupported successor ABI") end
local planning=false
if cfg.planning_descriptor then
    assert(type(cfg.planning_descriptor)=="number" and cfg.planning_descriptor%4==0
        and cfg.planning_descriptor>=0x08000000 and cfg.planning_descriptor+32<=0x0a000000,"Invalid planning descriptor")
    for i,v in ipairs({0x314e4c50,1,32,4,6,2,600,0}) do
        assert(emu:read32(cfg.planning_descriptor+(i-1)*4)==v,"Unsupported planning ABI")
    end
    planning=true
end
local function sameRom() return (emu:checksum(C.CHECKSUM.CRC32):gsub(".",function(c)return string.format("%02x",c:byte())end))==cfg.rom_crc32 end
assert(sameRom(),"ROM mismatch")
local connection,pending,previousFrame,previousEpoch
local incoming,outgoing="",""
local highest=0
local running=true
local callbacksOwned={}
local function current(p)
    return p and emu:read32(cfg.mailbox)==0x31534e48 and emu:read32(cfg.mailbox+4)==version
        and emu:read32(cfg.mailbox+8)==128 and emu:read32(cfg.mailbox+12)==1
        and emu:read32(cfg.mailbox+16)==p.sequence and emu:read32(cfg.mailbox+32)==p.mutation
        and emu:read32(cfg.dynamic+8)==0 and emu:read32(cfg.dynamic+12)==p.sequence
        and emu:read32(cfg.ring+24)==p.epoch
        and (version==1 or emu:read32(cfg.mailbox+124)==p.segment and emu:read32(cfg.mailbox+24)==p.goal)
end
local function disconnect()
    if current(pending) then emu:write32(cfg.mailbox+12,3) end
    if connection then connection:close() end
    connection=nil;pending=nil;incoming="";outgoing=""
end
function questSuccessorConnect()
    disconnect()
    if not running or not sameRom() then return false end
    -- mGBA 0.10.5 closes again during GC without invalidating the old FD.
    -- Finalize closed wrappers before the OS can reuse their descriptors.
    collectgarbage("collect")
    connection=socket.connect("127.0.0.1",cfg.port)
    return connection~=nil
end
function questSuccessorStop()
    disconnect();running=false
    for _,id in ipairs(callbacksOwned) do callbacks:remove(id) end
    callbacksOwned={}
end
local function response(line)
    if not current(pending) then return end
    local sequence,pin,hex,archiveAck
    if version==2 then
        sequence,pin,hex,archiveAck=line:match("^HNS2|PROGRAM|(%d+)|([a-f0-9]+)|([a-f0-9]+)|([01])$")
    else
        sequence,pin,hex=line:match("^HNS1|PROGRAM|(%d+)|([a-f0-9]+)|([a-f0-9]+)$")
    end
    if sequence then
        if tonumber(sequence)~=pending.sequence then return end
        if #pin~=64 or #hex~=4768 then disconnect();return end
        if version==2 and tonumber(archiveAck)~=(pending.goal==4 and 1 or 0) then disconnect();return end
        pending.payload=hex;pending.archiveAck=tonumber(archiveAck);pending.written=0;return
    end
    local reason
    sequence,reason=line:match("^"..protocol.."|UNAVAILABLE|(%d+)|([a-z_]+)$")
    if sequence and tonumber(sequence)==pending.sequence then
        emu:write32(cfg.mailbox+12,planning and reason=="planning_pending" and 6 or 3);pending=nil;return
    end
    disconnect()
end
local function frame()
    if not running then return end
    local now,epoch=emu:currentFrame(),emu:read32(cfg.ring+24)
    if previousFrame and now<previousFrame then disconnect();highest=0 end
    if previousEpoch and epoch~=previousEpoch then
        if pending or #outgoing>0 then disconnect() else incoming="" end
        highest=0
    end
    previousFrame=now;previousEpoch=epoch
    if pending and (not current(pending) or now-pending.started>=570) then disconnect() end
    if emu:read32(cfg.mailbox)==0x31534e48 and emu:read32(cfg.mailbox+12)==1 and not pending then
        local sequence=emu:read32(cfg.mailbox+16)
        if not connection or sequence<=highest or emu:read32(cfg.dynamic+8)~=0
            or emu:read32(cfg.snapshot+12)~=sequence or emu:read32(cfg.mailbox+20)>1
            or emu:read32(cfg.mailbox+4)~=version or emu:read32(cfg.mailbox+8)~=128
            or emu:read32(cfg.mailbox+24)>(version==2 and 4 or 3) then
            emu:write32(cfg.mailbox+12,3);return
        end
        highest=sequence
        local locale=emu:read32(cfg.snapshot+24)
        if locale>1 then emu:write32(cfg.mailbox+12,3);return end
        pending={sequence=sequence,mutation=emu:read32(cfg.mailbox+32),epoch=epoch,started=now,
            slot=emu:read32(cfg.mailbox+20),locale=locale,captured=0,hex={},
            goal=emu:read32(cfg.mailbox+24),segment=emu:read32(cfg.mailbox+124)}
    end
    if pending and pending.captured<5424 then
        local last=math.min(pending.captured+128,5424)
        for i=pending.captured,last-1 do
            local address
            if i<2912 then address=cfg.snapshot+i
            elseif i<3040 then address=cfg.mailbox+i-2912
            else address=cfg.dynamic+24+i-3040 end
            pending.hex[#pending.hex+1]=string.format("%02x",emu:read8(address))
        end
        pending.captured=last
        if last==5424 then
            local all=table.concat(pending.hex)
            local suffix=""
            if dynamicHistoryContext then
                local session,ring=dynamicHistoryContext()
                if session then
                    suffix="|"..session.."|"..ring
                    if trainerSupplementContext then
                        local supplement=trainerSupplementContext(pending.sequence,ring)
                        if supplement then suffix=suffix.."|"..supplement end
                    end
                end
            end
            outgoing=protocol.."|REQ|"..pending.sequence.."|"..(pending.locale==1 and "pt-BR" or "en").."|"..cfg.branch.."|"..pending.slot
                .."|"..all:sub(1,5824).."|"..all:sub(5825,6080).."|"..all:sub(6081)..suffix.."\n"
            pending.hex=nil
        end
    end
    if pending and pending.payload then
        local last=math.min(pending.written+128,2384)
        for i=pending.written,last-1 do emu:write8(cfg.dynamic+24+i,tonumber(pending.payload:sub(i*2+1,i*2+2),16)) end
        pending.written=last
        if last==2384 then
            emu:write32(cfg.mailbox+112,emu:read32(cfg.dynamic+24+72))
            if version==2 then emu:write32(cfg.mailbox+120,pending.archiveAck) end
            emu:write32(cfg.mailbox+12,2);pending=nil
        end
    end
    if not connection then return end
    if #outgoing>0 then
        local count,error=connection:send(outgoing:sub(1,512))
        if count then outgoing=outgoing:sub(count+1) elseif error~=socket.ERRORS.AGAIN then disconnect();return end
    end
    local ready,error=connection:hasdata()
    if error then disconnect();return end
    if ready then
        local data,err=connection:receive(512)
        if data then incoming=incoming..data elseif err~=socket.ERRORS.AGAIN then disconnect();return end
        if #incoming>8192 then disconnect();return end
    end
    local newline=incoming:find("\n",1,true)
    if newline then local line=incoming:sub(1,newline-1);incoming=incoming:sub(newline+1);response(line) end
end
callbacksOwned[#callbacksOwned+1]=callbacks:add("frame",frame)
callbacksOwned[#callbacksOwned+1]=callbacks:add("reset",function()disconnect();highest=0;previousFrame=nil;previousEpoch=nil end)
callbacksOwned[#callbacksOwned+1]=callbacks:add("stop",questSuccessorStop)
callbacksOwned[#callbacksOwned+1]=callbacks:add("crashed",questSuccessorStop)
questSuccessorConnect()
