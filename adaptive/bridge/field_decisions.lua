-- JEV1 field recommendations. Fixed numeric replies never grant game effects.
if fieldDecisionsStop then fieldDecisionsStop() end
local cfg=assert(FIELD_DECISIONS_CONFIG,'Load the exact-ROM field bootstrap')
local expected={0x3146564A,1,80,48,16,76,44,24,28,36,38,60,64,90,18,64}
local function address(value,size)
    return type(value)=='number' and value%4==0 and value>=0x02000000 and value+size<=0x02040000
end
assert(address(cfg.snapshot,80) and address(cfg.reply,48) and address(cfg.lease,16) and address(cfg.battle_tail,64))
assert(cfg.snapshot+80<=cfg.reply or cfg.reply+48<=cfg.snapshot)
assert(cfg.snapshot+80<=cfg.lease or cfg.lease+16<=cfg.snapshot)
assert(cfg.reply+48<=cfg.lease or cfg.lease+16<=cfg.reply)
for _,range in ipairs({{cfg.snapshot,80},{cfg.reply,48},{cfg.lease,16}})do
    assert(cfg.battle_tail+64<=range[1] or range[1]+range[2]<=cfg.battle_tail)
end
assert(type(cfg.descriptor)=='number' and cfg.descriptor%4==0 and cfg.descriptor>=0x08000000 and cfg.descriptor+64<=0x0A000000)
assert(type(cfg.build_id)=='string' and #cfg.build_id==64 and not cfg.build_id:find('[^a-f0-9]'))
assert(type(cfg.session)=='string' and #cfg.session==32 and not cfg.session:find('[^a-f0-9]'))
assert(type(cfg.rom_crc32)=='string' and #cfg.rom_crc32==8 and not cfg.rom_crc32:find('[^a-f0-9]'))
assert(type(cfg.port)=='number' and cfg.port%1==0 and cfg.port>=1024 and cfg.port<=65535)
local function sameRom()
    return (emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c)return string.format('%02x',c:byte())end))==cfg.rom_crc32
end
local function descriptor()
    for i,v in ipairs(expected)do if emu:read32(cfg.descriptor+(i-1)*4)~=v then return false end end
    return true
end
assert(sameRom() and descriptor(),'Wrong field ROM or ABI')
local sessionTag=2166136261
for i=1,#cfg.session do sessionTag=((sessionTag~cfg.session:byte(i))*16777619)&0xffffffff end
assert(sessionTag~=0,'Unsupported zero session tag')
local connection,incoming,outgoing,epoch,counter,lastFrame,ticks=nil,'','',0,0,nil,0
local running=true
local resetPending=false
local owned={}
local function clearNative()
    -- A swapped ROM is never written, including cleanup paths.
    if sameRom() and descriptor() then
        emu:write32(cfg.lease+12,0);emu:write32(cfg.reply,0)
    end
end
local function close()
    clearNative()
    if connection then connection:close() end
    connection=nil;incoming='';outgoing='';collectgarbage('collect')
end
function fieldDecisionsConnect()
    resetPending=false
    close();assert(running and sameRom() and descriptor(),'Stopped or incompatible field adapter')
    epoch=epoch+1;assert(epoch<=0xffffffff,'Field epoch exhausted')
    counter=0;lastFrame=nil
    connection=socket.connect('127.0.0.1',cfg.port)
    return connection~=nil
end
function fieldDecisionsStop()
    running=false;close()
    for _,id in ipairs(owned)do callbacks:remove(id)end
    owned={}
end
local function invalidate() close();lastFrame=nil end
local function u32(hex,offset)
    local out=0
    for i=3,0,-1 do out=out*256+tonumber(hex:sub((offset+i)*2+1,(offset+i)*2+2),16)end
    return out
end
local function receive(line)
    if #line>511 then close();return end
    local p={};for v in (line..'|'):gmatch('(.-)|')do p[#p+1]=v end
    if #p~=6 or p[1]~='JEV1' or p[2]~='FIELD_RESULT' or p[3]~=cfg.build_id or p[4]~=cfg.session
        or p[5]~=tostring(epoch) or #p[6]~=96 or p[6]:find('[^a-f0-9]') then close();return end
    local h=p[6]
    if not sameRom() or not descriptor() then close();return end
    local seq=emu:read32(cfg.snapshot)
    if seq==0 or seq%2~=0 or seq~=emu:read32(cfg.snapshot+76) or emu:read16(cfg.snapshot+50)~=1 then return end
    if u32(h,0)~=2 or u32(h,44)~=2 or u32(h,4)~=0x3146564A or u32(h,8)~=0x00300001
        or u32(h,12)~=emu:read32(cfg.snapshot+12) or u32(h,16)~=emu:read32(cfg.snapshot+24)
        or u32(h,20)~=emu:read32(cfg.snapshot+28) or u32(h,24)~=emu:read32(cfg.snapshot+20)
        or u32(h,28)~=seq or u32(h,36)~=sessionTag or u32(h,40)~=epoch then return end
    -- Odd while copying, even committed last. Native independently checks legal
    -- IDs, context, local elapsed frames and lease immediately before display.
    emu:write32(cfg.reply,1)
    for i=4,47 do emu:write8(cfg.reply+i,tonumber(h:sub(i*2+1,i*2+2),16))end
    emu:write32(cfg.reply,2)
end
local function frame()
    if resetPending then resetPending=false;invalidate();return end
    if not running or not connection then return end
    local frame=emu:currentFrame()
    if lastFrame and frame<=lastFrame then invalidate();return end
    lastFrame=frame;ticks=ticks+1
    if ticks%6~=0 then return end
    if not sameRom() or not descriptor() then invalidate();return end
    local ready,err=connection:hasdata()
    if err then invalidate();return end
    if ready then
        local data,e=connection:receive(512)
        if not data then if e~=socket.ERRORS.AGAIN then invalidate()end;return end
        if #data==0 then invalidate();return end
        incoming=incoming..data
        if #incoming>1024 then invalidate();return end
    end
    local pos=incoming:find('\n',1,true)
    if pos then
        local line=incoming:sub(1,pos-1);incoming=incoming:sub(pos+1);receive(line)
    elseif #incoming>511 then invalidate() end
    if not connection then return end
    counter=counter+1;if counter>0xffffffff then invalidate();return end
    emu:write32(cfg.lease+12,0)
    emu:write32(cfg.lease,sessionTag);emu:write32(cfg.lease+4,epoch);emu:write32(cfg.lease+8,counter)
    emu:write32(cfg.lease+12,0x314C464A)
    local seq=emu:read32(cfg.snapshot)
    local line
    if seq~=0 and seq%2==0 and emu:read32(cfg.snapshot+4)==0x3146564A
        and emu:read16(cfg.snapshot+8)==1 and emu:read16(cfg.snapshot+10)==80 and emu:read16(cfg.snapshot+50)==1 then
        local raw=emu:readRange(cfg.snapshot,80)
        local battle=(emu:read16(cfg.snapshot+36)==6 or emu:read16(cfg.snapshot+36)==7) and emu:readRange(cfg.battle_tail,64) or nil
        if battle and #battle~=64 then return end
        if #raw~=80 or seq~=emu:read32(cfg.snapshot) or seq~=emu:read32(cfg.snapshot+76) then return end
        local hex=raw:gsub('.',function(c)return string.format('%02x',c:byte())end)
        line='JEV1|FIELD|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..frame..'|'..hex
        if battle then line=line..'|'..battle:gsub('.',function(c)return string.format('%02x',c:byte())end) end
        line=line..'\n'
    else
        line='JEV1|FIELD_IDLE|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..frame..'\n'
    end
    if #outgoing+#line>1024 then invalidate();return end
    outgoing=outgoing..line
    local sent,err=connection:send(outgoing)
    if sent then
        if type(sent)~='number' or sent%1~=0 or sent<0 or sent>#outgoing then invalidate();return end
        outgoing=outgoing:sub(sent+1)
    elseif err~=socket.ERRORS.AGAIN then invalidate();return end

end
owned[#owned+1]=callbacks:add('frame',frame)
-- Never call emulator/socket bindings from nested reset callbacks. Do not
-- receive/publish again; cleanup runs first on the next safe frame or Connect.
owned[#owned+1]=callbacks:add('reset',function() resetPending=true;incoming='';outgoing='' end)
owned[#owned+1]=callbacks:add('stop',fieldDecisionsStop)
owned[#owned+1]=callbacks:add('crashed',fieldDecisionsStop)
fieldDecisionsConnect()
console:log('Field advice ready. After reset reconnect explicitly with fieldDecisionsConnect().')
