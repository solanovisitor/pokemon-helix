-- Optional HNC1 observation. Dedicated ROM-owned bytes are read, never written.
if npcContextStop then npcContextStop() end
local cfg=assert(NPC_CONTEXT_CONFIG,"Missing NPC context configuration")
assert(type(cfg.context)=="number" and cfg.context%4==0 and cfg.context>=0x02000000 and cfg.context+3244<=0x02040000,"Invalid NPC context address")
assert(type(cfg.descriptor)=="number" and cfg.descriptor%4==0 and cfg.descriptor>=0x08000000 and cfg.descriptor+64<=0x0A000000,"Invalid NPC context descriptor")
assert(type(cfg.ring)=="number" and cfg.ring%4==0 and cfg.ring>=0x02000000 and cfg.ring+1088<=0x02040000,"Invalid NPC history address")
assert((emu:checksum(C.CHECKSUM.CRC32):gsub(".",function(c)return string.format("%02x",c:byte())end))==cfg.rom_crc32,"NPC context ROM mismatch")
local descriptor={1,3244,64,2912,2976,268,12,60,16,20,36,40,44,0x31434e48,1,0}
for i,v in ipairs(descriptor) do assert(emu:read32(cfg.descriptor+(i-1)*4)==v,"Unsupported NPC context descriptor") end
local running,capture=true,nil
local function hexAt(address,count)
    local result={}
    for i=0,count-1 do result[#result+1]=string.format("%02x",emu:read8(address+i)) end
    return table.concat(result)
end
local function word(raw,offset)
    local result=0
    for i=0,3 do result=result+tonumber(raw:sub((offset+i)*2+1,(offset+i)*2+2),16)*256^i end
    return result
end
local function bound(h,publication)
    return emu:read32(cfg.context)==0x31434e48 and emu:read32(cfg.context+4)==1
        and emu:read32(cfg.context+8)==3244 and emu:read32(cfg.context+12)==publication
        and publication>0 and publication%2==0 and emu:read32(cfg.context+60)==publication
        and emu:read32(cfg.context+16)==h.epoch and emu:read32(cfg.context+20)==h.request
        and emu:read32(cfg.context+24)==h.npc and emu:read32(cfg.context+28)==h.motivation
        and emu:read32(cfg.context+32)==h.quest
end
function npcContextRequest(h)
    if not running then return false end
    if not capture or capture.identity~=h.wireIdentity then
        local publication=emu:read32(cfg.context+12)
        if not bound(h,publication) then capture=nil;return false end
        capture={identity=h.wireIdentity,publication=publication,read=0,parts={},historyRead=0,historyParts={}}
    end
    if not bound(h,capture.publication) then capture=nil;return false end
    if capture.read<3244 then
        local amount=math.min(128,3244-capture.read)
        capture.parts[#capture.parts+1]=hexAt(cfg.context+capture.read,amount)
        capture.read=capture.read+amount
        if capture.read<3244 then return nil end
        capture.raw=table.concat(capture.parts)
        if word(capture.raw,52)==0 then local result=capture.raw.."|-|-";capture=nil;return result end
        if word(capture.raw,52)~=1 then capture=nil;return false end
        return nil
    end
    local epoch,publication=word(capture.raw,40),word(capture.raw,44)
    if emu:read32(cfg.ring+24)~=epoch then capture=nil;return false end
    local coherent=epoch>0 and publication>0 and publication%2==0 and emu:read32(cfg.ring+24)==epoch
        and emu:read32(cfg.ring+12)==publication and emu:read32(cfg.ring+52)==publication
    if not coherent then local result=capture.raw.."|-|-";capture=nil;return result end
    local amount=math.min(128,1088-capture.historyRead)
    capture.historyParts[#capture.historyParts+1]=hexAt(cfg.ring+capture.historyRead,amount)
    capture.historyRead=capture.historyRead+amount
    if capture.historyRead<1088 then return nil end
    if not bound(h,capture.publication) or emu:read32(cfg.ring+12)~=publication
        or emu:read32(cfg.ring+52)~=publication or emu:read32(cfg.ring+24)~=epoch then capture=nil;return false end
    local history=table.concat(capture.historyParts)
    -- Storage migration can precede the first Accepted event. The old ring
    -- still belongs to its previous store; do not graft it onto this capture.
    if history:sub(73,104)~=capture.raw:sub(2740*2+1,2756*2) then
        local result=capture.raw.."|-|-";capture=nil;return result
    end
    local extras=capture.raw:sub(2976*2+1)
    local supplement=trainerSupplementContext and trainerSupplementContext(word(capture.raw,36),history,extras) or nil
    local result=capture.raw.."|"..history.."|"..(supplement or "-")
    capture=nil;return result
end
function npcContextStop() running=false;capture=nil end
