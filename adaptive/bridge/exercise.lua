-- Explicit verified-replay offer only. Native NOA owns confirmation and effects.
if exerciseStop then exerciseStop() end
local cfg=assert(EXERCISE_CONFIG,'Load the exact-ROM exercise bootstrap')
local expected={0x3158454A,1,64,96,16,60,92,56,44,60,68,0,0,0,0,0}
local function address(a,n)return type(a)=='number' and a%4==0 and a>=0x02000000 and a+n<=0x02040000 end
local ranges={{cfg.context,64},{cfg.offer,96},{cfg.lease,16}}
for i,a in ipairs(ranges)do
 assert(address(a[1],a[2]))
 for j=1,i-1 do local b=ranges[j];assert(a[1]+a[2]<=b[1] or b[1]+b[2]<=a[1])end
end
assert(type(cfg.descriptor)=='number' and cfg.descriptor%4==0 and cfg.descriptor>=0x08000000 and cfg.descriptor+64<=0x0A000000)
assert(type(cfg.build_id)=='string' and #cfg.build_id==64 and not cfg.build_id:find('[^a-f0-9]'))
assert(type(cfg.session)=='string' and #cfg.session==32 and not cfg.session:find('[^a-f0-9]'))
assert(type(cfg.rom_crc32)=='string' and #cfg.rom_crc32==8 and not cfg.rom_crc32:find('[^a-f0-9]'))
assert(type(cfg.port)=='number' and cfg.port%1==0 and cfg.port>=1024 and cfg.port<=65535)
local function sameRom()return (emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c)return string.format('%02x',c:byte())end))==cfg.rom_crc32 end
local function descriptor()for i,v in ipairs(expected)do if emu:read32(cfg.descriptor+(i-1)*4)~=v then return false end end;return true end
assert(sameRom() and descriptor(),'Wrong exercise ROM or ABI')
local tag=2166136261
for i=1,#cfg.session do tag=((tag~cfg.session:byte(i))*16777619)&0xffffffff end
assert(tag~=0)
local connection,incoming,outgoing,epoch,counter,lastFrame,ticks=nil,'','',0,0,nil,0
local running,resetPending=true,false
local owned={}
local lastClose=nil
function exerciseStatus()
 local copy=nil
 if lastClose then copy={reason=lastClose.reason,epoch=lastClose.epoch,counter=lastClose.counter,frame=lastClose.frame}end
 return {running=running,connected=connection~=nil,epoch=epoch,counter=counter,frame=lastFrame,lastClose=copy}
end
local function close(reason)
 if connection then
  lastClose={reason=reason or 'unspecified',epoch=epoch,counter=counter,frame=lastFrame}
  console:log(string.format('JEX1_close reason=%s epoch=%u counter=%u frame=%s',lastClose.reason,epoch,counter,tostring(lastFrame)))
 end
 if sameRom() and descriptor()then emu:write32(cfg.lease+12,0);emu:write32(cfg.offer,0)end
 if connection then connection:close()end
 connection=nil;incoming='';outgoing='';collectgarbage('collect')
end
function exerciseConnect()
 resetPending=false;close('explicit_reconnect');assert(running and sameRom() and descriptor(),'Stopped exercise adapter')
 epoch=epoch+1;assert(epoch<=0xffffffff);counter=0;lastFrame=nil
 connection=socket.connect('127.0.0.1',cfg.port);return connection~=nil
end
function exerciseStop()
 running=false;close('explicit_stop')
 for _,id in ipairs(owned)do callbacks:remove(id)end
 owned={}
end
local function invalidate(reason)close(reason);lastFrame=nil end
local function uint(hex,offset,n)
 local value=0
 for i=n-1,0,-1 do value=value*256+tonumber(hex:sub((offset+i)*2+1,(offset+i)*2+2),16)end
 return value
end
local function u32(h,o)return uint(h,o,4)end
local function u16(h,o)return uint(h,o,2)end
local function context()
 local a=cfg.context;local seq=emu:read32(a)
 if seq==0 or seq%2~=0 or emu:read32(a+4)~=0x3158454A or emu:read32(a+8)~=0x00400001
  or emu:read32(a+12)~=tag or emu:read32(a+16)~=epoch then return nil end
 local raw=emu:readRange(a,64)
 if #raw~=64 or seq~=emu:read32(a) or seq~=emu:read32(a+60)then return nil end
 return raw:gsub('.',function(c)return string.format('%02x',c:byte())end)
end
local function receive(line)
 if #line>511 then invalidate('wire_line_limit');return end
 local p={};for value in (line..'|'):gmatch('(.-)|')do p[#p+1]=value end
 if (#p~=6 and #p~=7) or p[1]~='JEX1' or p[3]~=cfg.build_id or p[4]~=cfg.session
  or p[5]~=tostring(epoch) or not p[6]:match('^%d+$') or #p[6]>10 then invalidate('wire_identity');return end
 if not sameRom() or not descriptor()then invalidate('rom_or_descriptor');return end
 local c=context();if not c then return end
 if p[2]=='CLEAR' and #p==6 then
  if tonumber(p[6])==u32(c,20)then emu:write32(cfg.offer,0)end
  return
 end
 if p[2]~='OFFER' or #p~=7 or #p[7]~=192 or p[7]:find('[^a-f0-9]')then invalidate('offer_wire');return end
 local h=p[7];local published=tonumber(p[6]);local now=u32(c,52)
 if u16(c,42)~=1 or published>now or now-published>120
  or u32(h,0)~=2 or u32(h,92)~=2 or u32(h,4)~=0x3158454A or u32(h,8)~=0x00600001
  or h:sub(25,84)~=c:sub(25,84) or u16(h,42)>3 or u16(h,60)>3
  or u16(h,62)>3 or u16(h,64)>3 or u16(h,60)==u16(h,62) or u16(h,66)>2
  or u32(h,44)==0 or u32(h,44)>u32(c,24) or u32(c,24)-u32(h,44)>=8 then return end
 local evidence=false
 for i=68,83 do if uint(h,i,1)~=0 then evidence=true end end
 if not evidence then return end
 for i=84,91 do if uint(h,i,1)~=0 then return end end
 -- Only this typed offer and the lease may be written by the adapter.
 emu:write32(cfg.offer,1)
 for i=4,95 do emu:write8(cfg.offer+i,tonumber(h:sub(i*2+1,i*2+2),16))end
 emu:write32(cfg.offer,2)
end
local function frame()
 if resetPending then resetPending=false;invalidate('reset');return end
 if not running or not connection then return end
 local current=emu:currentFrame()
 if lastFrame and current<=lastFrame then invalidate('frame_rollback');return end
 lastFrame=current;ticks=ticks+1;if ticks%6~=0 then return end
 if not sameRom() or not descriptor()then invalidate('rom_or_descriptor');return end
 -- Read EOF before sending: a stopped host cannot trigger another write.
 local ready,err=connection:hasdata();if err then invalidate('socket_poll');return end
 if ready then
  local data,e=connection:receive(512)
  if not data then if e~=socket.ERRORS.AGAIN then invalidate('socket_receive')end;return end
  if #data==0 then invalidate('peer_eof');return end
  incoming=incoming..data;if #incoming>1024 then invalidate('incoming_backpressure');return end
 end
 local pos=incoming:find('\n',1,true)
 if pos then local line=incoming:sub(1,pos-1);incoming=incoming:sub(pos+1);receive(line)
 elseif #incoming>511 then invalidate('wire_line_limit')end
 if not connection then return end
 counter=counter+1;if counter>0xffffffff then invalidate('counter_overflow');return end
 emu:write32(cfg.lease+12,0);emu:write32(cfg.lease,tag);emu:write32(cfg.lease+4,epoch)
 emu:write32(cfg.lease+8,counter);emu:write32(cfg.lease+12,0x314C5845)
 local raw=context();local line
 if raw then line='JEX1|CONTEXT|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..current..'|'..raw..'\n'
 else line='JEX1|IDLE|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..current..'\n' end
 if #outgoing+#line>1536 then invalidate('outgoing_backpressure');return end
 outgoing=outgoing..line
 local sent,error=connection:send(outgoing)
 if sent then
  if type(sent)~='number' or sent%1~=0 or sent<0 or sent>#outgoing then invalidate('socket_send_count');return end
  outgoing=outgoing:sub(sent+1)
 elseif error~=socket.ERRORS.AGAIN then invalidate('socket_send')end
end
owned[#owned+1]=callbacks:add('frame',frame)
-- mGBA reset callback is nested: defer all emulator/socket/GC calls.
owned[#owned+1]=callbacks:add('reset',function()resetPending=true;incoming='';outgoing='' end)
owned[#owned+1]=callbacks:add('stop',exerciseStop)
owned[#owned+1]=callbacks:add('crashed',exerciseStop)
exerciseConnect()
console:log('JEX1 exercise offer transport ready. Reconnect after reset with exerciseConnect().')
