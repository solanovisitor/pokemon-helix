-- Fixed JFC1 sampled-engine display mailbox. No action/input/stat/RNG writes.
-- Only bounded nonblocking loopback transport runs here; corpus work is on host.
if forecastStop then forecastStop() end
local cfg=assert(FORECAST_CONFIG,'Load the exact-ROM forecast bootstrap')
local expected={0x3143464A,1,256,96,16,56,252,92,48,50,52,0,0,0,0,0}
local function address(a,n)return type(a)=='number' and a%4==0 and a>=0x02000000 and a+n<=0x02040000 end
local ranges={{cfg.request,256},{cfg.reply,96},{cfg.lease,16}}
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
assert(sameRom() and descriptor(),'Wrong forecast ROM or ABI')
local tag=2166136261
for i=1,#cfg.session do tag=((tag~cfg.session:byte(i))*16777619)&0xffffffff end
assert(tag~=0)
local connection,incoming,outgoing,epoch,counter,lastFrame,ticks=nil,'','',0,0,nil,0
local running=true
local resetPending=false
local owned={}
local function close()
 if sameRom() and descriptor()then emu:write32(cfg.lease+12,0);emu:write32(cfg.reply,0)end
 if connection then connection:close()end
 connection=nil;incoming='';outgoing='';collectgarbage('collect')
end
function forecastConnect()
 resetPending=false
 close();assert(running and sameRom() and descriptor(),'Stopped forecast adapter')
 epoch=epoch+1;assert(epoch<=0xffffffff);counter=0;lastFrame=nil
 connection=socket.connect('127.0.0.1',cfg.port);return connection~=nil
end
function forecastStop()
 running=false;close()
 for _,id in ipairs(owned)do callbacks:remove(id)end
 owned={}
end
local function invalidate()close();lastFrame=nil end
local function uint(hex,offset,n)
 local value=0
 for i=n-1,0,-1 do value=value*256+tonumber(hex:sub((offset+i)*2+1,(offset+i)*2+2),16)end
 return value
end
local function u32(h,o)return uint(h,o,4)end
local function u16(h,o)return uint(h,o,2)end
local function dataValid(h)
 local status,n=u16(h,48),u16(h,50)
 for i=84,91 do if uint(h,i,1)~=0 then return false end end
 if status==2 then for i=50,91 do if uint(h,i,1)~=0 then return false end end;return true end
 if status~=1 or n<1 or n>256 then return false end
 local counts={u16(h,52),u16(h,54),u16(h,56),u16(h,58)}
 if counts[1]+counts[2]+counts[3]+counts[4]~=n then return false end
 local hasEvidence=false;for i=68,83 do if uint(h,i,1)~=0 then hasEvidence=true end end
 if not hasEvidence then return false end
 for who=0,1 do
  local hp=emu:read16(cfg.request+56+64+who*64+2)
  local lo,hi=u16(h,60+who*4),u16(h,62+who*4)
  local fainted=counts[who==0 and 2 or 3]+counts[4]
  if lo>hi or hi>hp or (fainted>0)~=(hi==hp) or (fainted==n)~=(lo==hp) then return false end
 end
 return true
end
local function receive(line)
 if #line>511 then close();return end
 local p={};for value in (line..'|'):gmatch('(.-)|')do p[#p+1]=value end
 if #p~=6 or p[1]~='JFC1' or p[2]~='RESULT' or p[3]~=cfg.build_id or p[4]~=cfg.session
  or p[5]~=tostring(epoch) or #p[6]~=192 or p[6]:find('[^a-f0-9]')then close();return end
 if not sameRom() or not descriptor()then close();return end
 local h=p[6];local a=cfg.request;local seq=emu:read32(a)
 if seq==0 or seq%2~=0 or seq~=emu:read32(a+252) or emu:read16(a+52)~=1 then return end
 if u32(h,0)~=2 or u32(h,92)~=2 or u32(h,4)~=0x3143464A or u32(h,8)~=0x00600001
  or u32(h,12)~=emu:read32(a+12) or u32(h,16)~=emu:read32(a+24)
  or u32(h,20)~=emu:read32(a+28) or u32(h,24)~=emu:read32(a+32)
  or u32(h,28)~=emu:read32(a+36) or u32(h,32)~=emu:read32(a+20)
  or u32(h,36)~=tag or u32(h,40)~=epoch or u16(h,44)~=emu:read16(a+48)
  or u16(h,46)~=emu:read16(a+50) or not dataValid(h)then return end
 emu:write32(cfg.reply,1)
 for i=4,95 do emu:write8(cfg.reply+i,tonumber(h:sub(i*2+1,i*2+2),16))end
 emu:write32(cfg.reply,2)
end
local function frame()
 if resetPending then resetPending=false;invalidate();return end
 if not running or not connection then return end
 local current=emu:currentFrame()
 if lastFrame and current<=lastFrame then invalidate();return end
 lastFrame=current;ticks=ticks+1;if ticks%6~=0 then return end
 if not sameRom() or not descriptor()then invalidate();return end
 local ready,err=connection:hasdata();if err then invalidate();return end
 if ready then
  local data,e=connection:receive(512)
  if not data then if e~=socket.ERRORS.AGAIN then invalidate()end;return end
  if #data==0 then invalidate();return end
  incoming=incoming..data;if #incoming>1024 then invalidate();return end
 end
 local pos=incoming:find('\n',1,true)
 if pos then local line=incoming:sub(1,pos-1);incoming=incoming:sub(pos+1);receive(line)
 elseif #incoming>511 then invalidate()end
 if not connection then return end
 counter=counter+1;if counter>0xffffffff then invalidate();return end
 emu:write32(cfg.lease+12,0);emu:write32(cfg.lease,tag);emu:write32(cfg.lease+4,epoch)
 emu:write32(cfg.lease+8,counter);emu:write32(cfg.lease+12,0x314C4346)
 local a=cfg.request;local seq=emu:read32(a);local line
 if seq~=0 and seq%2==0 and emu:read32(a+4)==0x3143464A and emu:read16(a+8)==1
  and emu:read16(a+10)==256 and emu:read16(a+52)==1 then
  local raw=emu:readRange(a,256)
  if #raw~=256 or seq~=emu:read32(a) or seq~=emu:read32(a+252)then return end
  local hex=raw:gsub('.',function(c)return string.format('%02x',c:byte())end)
  line='JFC1|REQUEST|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..current..'|'..hex..'\n'
 else line='JFC1|IDLE|'..cfg.build_id..'|'..cfg.session..'|'..epoch..'|'..current..'\n' end
 if #outgoing+#line>1536 then invalidate();return end
 outgoing=outgoing..line
 local sent,error=connection:send(outgoing)
 if sent then
  if type(sent)~='number' or sent%1~=0 or sent<0 or sent>#outgoing then invalidate();return end
  outgoing=outgoing:sub(sent+1)
 elseif error~=socket.ERRORS.AGAIN then invalidate()end
end
owned[#owned+1]=callbacks:add('frame',frame)
owned[#owned+1]=callbacks:add('reset',function() resetPending=true;incoming='';outgoing='' end)
owned[#owned+1]=callbacks:add('stop',forecastStop)
owned[#owned+1]=callbacks:add('crashed',forecastStop)
forecastConnect()
console:log('JFC1 sampled-engine forecast ready; no inference. Reconnect after reset with forecastConnect().')
