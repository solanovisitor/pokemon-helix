-- Read-only extras and Jev context. No socket, model, forecast or input calls.
if trainerSupplementStop then trainerSupplementStop() end
local cfg=assert(TRAINER_SUPPLEMENT_CONFIG,"Missing supplemental context config")
local function ram(n,size) return type(n)=="number" and n%4==0 and n>=0x02000000 and n+size<=0x02040000 end
local function descriptor(address,values)
    assert(type(address)=="number" and address%4==0 and address>=0x08000000 and address+#values*4<=0x0A000000,"Invalid context descriptor")
    for i,v in ipairs(values) do assert(emu:read32(address+(i-1)*4)==v,"Unsupported context descriptor") end
end
assert((emu:checksum(C.CHECKSUM.CRC32):gsub(".",function(c)return string.format("%02x",c:byte())end))==cfg.rom_crc32,"ROM mismatch")
assert(ram(cfg.history_ring,1088),"Missing history epoch")
if cfg.extras then
    assert(ram(cfg.extras,268),"Invalid trainer extras address")
    descriptor(cfg.extras_descriptor,{0x31585448,1,268,64,50,4,264,16,32,36,48,31})
end
if cfg.jev then
    assert(ram(cfg.jev,196),"Invalid Jev snapshot address")
    descriptor(cfg.jev_descriptor,{0x3156454A,1,196,64,64,128,192,24,28,32,48,50,12,16,20,1})
end
if cfg.replay then
    assert(ram(cfg.replay,1716),"Invalid replay address")
    descriptor(cfg.replay_descriptor,{0x3152564A,1,1716,212,8,16,1712,196})
end
local running=true
local callbacksOwned={}
local capture,replayCache,epoch=nil,nil,nil
local function hexAt(address,bytes)
    local out={}
    for i=0,bytes-1 do out[#out+1]=string.format("%02x",emu:read8(address+i)) end
    return table.concat(out)
end
local function little(n)
    return string.format("%02x%02x%02x%02x",n%256,math.floor(n/256)%256,math.floor(n/65536)%256,math.floor(n/16777216)%256)
end
local function readHexWord(hex,offset)
    local value=0
    for i=0,3 do value=value+tonumber(hex:sub((offset+i)*2+1,(offset+i)*2+2),16)*256^i end
    return value
end
function trainerSupplementContext(sequence,history,selectedExtras)
    if not running or type(history)~="string" or #history~=2176 then return nil end
    local nativeEpoch=readHexWord(history,24)
    if nativeEpoch~=emu:read32(cfg.history_ring+24) then return nil end
    local store=history:sub(73,104)
    local flags=0
    local extras=string.rep("00",268)
    local jev=string.rep("00",196)
    local replay=string.rep("00",1716)
    if type(selectedExtras)=="string" and #selectedExtras==536
        and readHexWord(selectedExtras,16)==sequence and selectedExtras:sub(97,128)==store then
        extras=selectedExtras;flags=flags+1
    elseif selectedExtras==nil and cfg.extras then
        local seq=emu:read32(cfg.extras)
        if seq>0 and seq%2==0 and emu:read32(cfg.extras+264)==seq
            and emu:read32(cfg.extras+16)==sequence then
            local raw=hexAt(cfg.extras,268)
            if emu:read32(cfg.extras)==seq and emu:read32(cfg.extras+264)==seq and raw:sub(97,128)==store then
                extras=raw;flags=flags+1
            end
        end
    end
    if cfg.jev then
        local seq=emu:read32(cfg.jev)
        if seq>0 and seq%2==0 and emu:read32(cfg.jev+192)==seq and emu:read32(cfg.jev+4)==0x3156454A then
            local raw=hexAt(cfg.jev,196)
            if emu:read32(cfg.jev)==seq and emu:read32(cfg.jev+192)==seq then jev=raw;flags=flags+2 end
        end
    end
    if replayCache and replayCache.epoch==nativeEpoch and cfg.replay
        and emu:read32(cfg.replay)==replayCache.sequence and emu:read32(cfg.replay+1712)==replayCache.sequence then
        replay=replayCache.hex;flags=flags+4
    end
    -- Native field context deliberately does not claim current battle advice.
    local header=little(0x31535854)..little(1)..little(2244)..little(sequence)..little(nativeEpoch)
        ..little(emu:currentFrame())..little(flags)..little(0)..store..string.rep("00",16)
    return header..extras..jev..replay
end
local function frame()
    if not running or not cfg.replay then return end
    local nowEpoch=emu:read32(cfg.history_ring+24)
    if epoch~=nowEpoch then capture=nil;replayCache=nil;epoch=nowEpoch end
    local seq=emu:read32(cfg.replay)
    if not capture and epoch>0 and seq>0 and seq%2==0 and emu:read32(cfg.replay+1712)==seq
        and emu:read32(cfg.replay+4)==0x3152564A and (not replayCache or replayCache.sequence~=seq) then
        capture={sequence=seq,epoch=epoch,read=0,parts={}}
    end
    if capture then
        if seq~=capture.sequence or emu:read32(cfg.replay+1712)~=capture.sequence then capture=nil;return end
        local amount=math.min(128,1716-capture.read)
        capture.parts[#capture.parts+1]=hexAt(cfg.replay+capture.read,amount)
        capture.read=capture.read+amount
        if capture.read==1716 then replayCache={sequence=seq,epoch=epoch,hex=table.concat(capture.parts)};capture=nil end
    end
end
function trainerSupplementStop()
    running=false;capture=nil;replayCache=nil
    for _,id in ipairs(callbacksOwned) do callbacks:remove(id) end
    callbacksOwned={}
end
callbacksOwned[#callbacksOwned+1]=callbacks:add("frame",frame)
callbacksOwned[#callbacksOwned+1]=callbacks:add("reset",function()capture=nil;replayCache=nil;epoch=nil end)
callbacksOwned[#callbacksOwned+1]=callbacks:add("stop",trainerSupplementStop)
callbacksOwned[#callbacksOwned+1]=callbacks:add("crashed",trainerSupplementStop)
