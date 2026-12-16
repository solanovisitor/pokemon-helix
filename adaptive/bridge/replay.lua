-- Local-only bounded replay. No network, input injection, or game memory writes.
-- Capture must be explicitly enabled with a private, pre-created directory.
-- Frame callback only observes/queues, except at most eight explicit savestate
-- captures. Call replayFlush() from the scripting console OUTSIDE frame callbacks
-- to write the small event/index manifest for the host worker.
if replayStop then replayStop() end
local cfg=assert(REPLAY_CONFIG,'Explicit ROM-bound local replay configuration required')
assert(type(cfg.directory)=='string' and cfg.directory:sub(1,1)=='/' and not cfg.directory:find('[\r\n]'))
assert(type(cfg.token)=='string' and #cfg.token==32 and cfg.token:match('^[a-f0-9]+$'))
assert(type(cfg.session)=='string' and #cfg.session==32 and cfg.session:match('^[a-f0-9]+$'))
assert(type(cfg.build_id)=='string' and #cfg.build_id==64 and cfg.build_id:match('^[a-f0-9]+$'))
assert(type(cfg.rom_crc32)=='string' and #cfg.rom_crc32==8 and cfg.rom_crc32:match('^[a-f0-9]+$'))
local function ram(address,size) return type(address)=='number' and address%4==0 and address>=0x02000000 and address+size<=0x02040000 end
local function rom(address,size) return type(address)=='number' and address%4==0 and address>=0x08000000 and address+size<=0x0A000000 end
assert(ram(cfg.ring,1716) and ram(cfg.snapshot,196) and rom(cfg.descriptor,32))
local marker=assert(io.open(cfg.directory..'/REPLAY_LOCAL_ONLY','r'));local token=marker:read('*a');marker:close();assert(token==cfg.token..'\n','Replay directory marker mismatch')
local descriptor={0x3152564A,1,1716,212,8,16,1712,196}
for i,v in ipairs(descriptor) do assert(emu:read32(cfg.descriptor+(i-1)*4)==v,'Wrong replay ABI') end
local function sameRom() return (emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c)return string.format('%02x',string.byte(c))end))==cfg.rom_crc32 end
assert(sameRom(),'Wrong replay ROM')
local active,insideFrame,lastFrame,ticks=true,false,nil,0
local owned,captures,seen={}, {}, {}
local queued,lastRingSequence=nil,nil
local function hex(bytes)return (bytes:gsub('.',function(c)return string.format('%02x',string.byte(c))end))end
local function coherent(address,size,last)
 local sequence=emu:read32(address)
 if sequence==0 or sequence%2==1 then return nil end
 local bytes=emu:readRange(address,size)
 if #bytes~=size or emu:read32(address)~=sequence or emu:read32(address+last)~=sequence then return nil end
 return bytes
end
function replayStop()
 active=false
 for _,id in ipairs(owned) do callbacks:remove(id) end
 owned={}
end
function replayFlush()
 assert(not insideFrame,'Replay manifests must be flushed outside the frame loop')
 assert(queued,'No complete replay ring observed')
 assert(sameRom(),'Replay ROM changed')
 local out={'{"schema_version":"helix-jev-replay-v1","build_id":"'..cfg.build_id..'","session":"'..cfg.session..'","ring_hex":"'..queued..'","captures":['}
 for i,c in ipairs(captures) do
  if i>1 then out[#out+1]=',' end
  out[#out+1]=string.format('{"file":"capture-%02u.ss0","battle_epoch":%u,"revision":%u,"state_hash":%u,"wire_hex":"%s"}',i,c.epoch,c.revision,c.hash,c.wire)
 end
 out[#out+1]=']}\n'
 local f=assert(io.open(cfg.directory..'/replay.json','w'));f:write(table.concat(out));f:close()
 console:log('Replay flushed locally: '..#captures..' capture(s).')
end
local function observe()
 if not active then return end
 local frame=emu:currentFrame()
 if lastFrame and frame<=lastFrame then replayStop();return end
 lastFrame=frame;ticks=ticks+1
 if ticks%60==0 and not sameRom() then replayStop();return end
 local ringSequence=emu:read32(cfg.ring)
 if ringSequence~=lastRingSequence then
  local ring=coherent(cfg.ring,1716,1712)
  if ring and emu:read32(cfg.ring+4)==0x3152564A and emu:read16(cfg.ring+14)==1716 then queued=hex(ring);lastRingSequence=ringSequence end
 end
 if cfg.capture_snapshots~=true or #captures>=8 or emu:read8(cfg.snapshot+48)~=1 then return end
 local snapshot=coherent(cfg.snapshot,196,192)
 if not snapshot or emu:read32(cfg.snapshot+4)~=0x3156454A then return end
 local epoch,revision,hash=emu:read32(cfg.snapshot+12),emu:read32(cfg.snapshot+16),emu:read32(cfg.snapshot+24)
 local key=tostring(epoch)..':'..tostring(revision)
 if seen[key] then return end
 -- A menu revision is retained once. No state is loaded or changed.
 local name=cfg.directory..string.format('/capture-%02u.ss0',#captures+1)
 local exists=io.open(name,'rb');if exists then exists:close();error('Replay capture path already exists; use a fresh directory') end
 assert(emu:saveStateFile(name,31),'Replay snapshot capture failed')
 seen[key]=true;captures[#captures+1]={epoch=epoch,revision=revision,hash=hash,wire=hex(snapshot)}
end
local function frame()
 if not active then replayStop();return end
 insideFrame=true
 local ok,message=pcall(observe)
 insideFrame=false
 if not ok then replayStop();console:error('Replay stopped: '..tostring(message)) end
end
owned[#owned+1]=callbacks:add('frame',frame)
-- Preserve queued evidence and stop observing immediately. Callback removal is
-- deferred to a normal frame; reset itself may be a nested mGBA Lua context.
owned[#owned+1]=callbacks:add('reset',function() active=false end)
owned[#owned+1]=callbacks:add('stop',replayStop)
owned[#owned+1]=callbacks:add('crashed',replayStop)
console:log('Local replay observes up to eight events. replayFlush() exports queued records; it does not start practice.')
