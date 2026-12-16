-- HDY1 is separate from GBA1. Only native-validated data enters this mailbox.
-- No input injection, save writes, sockets opened in frame callbacks, or inference.
if questProgramStop then questProgramStop() end
local cfg=assert(QUEST_PROGRAM_CONFIG,"Load the exact-ROM project bootstrap")
local function ram(n,size) return type(n)=="number" and n%4==0 and n>=0x02000000 and n+size<=0x02040000 end
assert(ram(cfg.mailbox,2408) and ram(cfg.snapshot,2912),"Invalid project addresses")
assert(type(cfg.descriptor)=="number" and cfg.descriptor>=0x08000000 and cfg.descriptor+48<=0x0A000000,"Invalid descriptor")
assert(type(cfg.branch)=="string" and #cfg.branch<=80 and cfg.branch:match("^[A-Za-z0-9_-]+$"),"Invalid branch")
assert(type(cfg.port)=="number" and cfg.port%1==0 and cfg.port>=1024 and cfg.port<=65535,"Invalid port")
assert(type(cfg.rom_crc32)=="string" and #cfg.rom_crc32==8 and cfg.rom_crc32:match("^[a-f0-9]+$"),"Missing ROM identity")
local function sameRom()
    return (emu:checksum(C.CHECKSUM.CRC32):gsub(".",function(c)return string.format("%02x",c:byte())end))==cfg.rom_crc32
end
assert(sameRom(),"ROM mismatch")
local capabilities=cfg.capability_mask or 510
assert(capabilities==510 or capabilities==1022 or capabilities==7166,"Unsupported project capabilities")
local expected={1,2408,2912,24,2384,capabilities,15568,256,2,32,1536,600}
for i,v in ipairs(expected) do assert(emu:read32(cfg.descriptor+(i-1)*4)==v,"Unsupported project ABI") end
local planning=false
if cfg.planning_descriptor then
    assert(type(cfg.planning_descriptor)=="number" and cfg.planning_descriptor%4==0
        and cfg.planning_descriptor>=0x08000000 and cfg.planning_descriptor+32<=0x0a000000,"Invalid planning descriptor")
    for i,v in ipairs({0x314e4c50,1,32,4,6,2,600,0}) do
        assert(emu:read32(cfg.planning_descriptor+(i-1)*4)==v,"Unsupported planning ABI")
    end
    planning=true
end
local connection,pending,previousFrame
local incoming,outgoing="",""
local running=true
local callbacksOwned={}
local highest=0
local addr=cfg.mailbox
local function current(p)
    return p and emu:read32(addr)==0x31594448 and emu:read32(addr+4)==1 and emu:read32(addr+8)==1
        and emu:read32(addr+12)==p.sequence and emu:read32(addr+20)==p.revision
end
local function stopConnection()
    if current(pending) then emu:write32(addr+8,3) end
    if connection then connection:close() end
    connection=nil;pending=nil;incoming="";outgoing=""
    collectgarbage("collect")
end
function questProgramConnect()
    stopConnection()
    if not running or not sameRom() then return false end
    connection=socket.connect("127.0.0.1",cfg.port)
    return connection~=nil
end
function questProgramDisconnect()
    stopConnection()
end
function questProgramStop()
    stopConnection();running=false
    for _,id in ipairs(callbacksOwned) do callbacks:remove(id) end
    callbacksOwned={}
end
local function response(line)
    if not current(pending) then return end
    local seq,sha,hex=line:match("^HDY1|PROGRAM|(%d+)|([a-f0-9]+)|([a-f0-9]+)$")
    if seq then
        if tonumber(seq)~=pending.sequence then return end
        if #sha~=64 or #hex~=4768 then stopConnection();return end
        -- Bound scalar decoding and native writes over later frames. The C
        -- interpreter independently verifies CRC, grammar, glyphs and guards.
        pending.payload=hex;pending.written=0
        return
    end
    local failed,reason=line:match("^HDY1|UNAVAILABLE|(%d+)|([a-z_]+)$")
    if failed and tonumber(failed)==pending.sequence then
        emu:write32(addr+8,planning and reason=="planning_pending" and 4 or 3);pending=nil;return
    end
    stopConnection()
end
local function frame()
    if not running then return end
    local now=emu:currentFrame()
    if previousFrame and now<previousFrame then stopConnection() end
    previousFrame=now
    if pending and not current(pending) then stopConnection() end
    if pending and now-pending.started>=570 then stopConnection() end
    if emu:read32(addr)==0x31594448 and emu:read32(addr+8)==1 and not pending then
        local seq=emu:read32(addr+12)
        if not connection or seq<=highest or emu:read32(addr+4)~=1 then emu:write32(addr+8,3);return end
        highest=seq
        local slot=emu:read32(addr+16)
        local language=emu:read32(cfg.snapshot+24)
        if slot>1 or language>1 or emu:read32(cfg.snapshot+12)~=seq then emu:write32(addr+8,3);return end
        pending={sequence=seq,revision=emu:read32(addr+20),started=now,captured=0,hex={},slot=slot,language=language}
    end
    if pending and pending.captured<2912 then
        local last=math.min(pending.captured+128,2912)
        for i=pending.captured,last-1 do pending.hex[#pending.hex+1]=string.format("%02x",emu:read8(cfg.snapshot+i)) end
        pending.captured=last
        if last==2912 then
            local suffix=""
            if dynamicHistoryContext then
                local session,ring=dynamicHistoryContext()
                if session then
                    suffix="|"..session.."|"..ring
                    if trainerSupplementContext then
                        local extra=trainerSupplementContext(pending.sequence,ring)
                        if extra then suffix=suffix.."|"..extra end
                    end
                end
            end
            outgoing="HDY1|REQ|"..pending.sequence.."|"..(pending.language==1 and "pt-BR" or "en").."|"..cfg.branch.."|"..pending.slot.."|"..table.concat(pending.hex)..suffix.."\n"
            pending.hex=nil
        end
    end
    if pending and pending.payload then
        local last=math.min(pending.written+128,2384)
        for i=pending.written,last-1 do emu:write8(addr+24+i,tonumber(pending.payload:sub(i*2+1,i*2+2),16)) end
        pending.written=last
        if last==2384 then emu:write32(addr+8,2);pending=nil end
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
        if #incoming>8192 then stopConnection();return end
    end
    local newline=incoming:find("\n",1,true)
    if newline then local line=incoming:sub(1,newline-1);incoming=incoming:sub(newline+1);response(line) end
end
callbacksOwned[#callbacksOwned+1]=callbacks:add("frame",frame)
callbacksOwned[#callbacksOwned+1]=callbacks:add("reset",function()stopConnection();previousFrame=nil;highest=0 end)
callbacksOwned[#callbacksOwned+1]=callbacks:add("stop",questProgramStop)
callbacksOwned[#callbacksOwned+1]=callbacks:add("crashed",questProgramStop)
questProgramConnect()
