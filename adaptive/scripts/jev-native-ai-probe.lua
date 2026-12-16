-- TEST ONLY: native AI execution is destructive until the entire state is restored.
local cfg=assert(JEV_NATIVE_AI_PROBE,'Explicit native AI probe config required')
assert(cfg.clone==true and not E2E and not BRIDGE_CONFIG and not DECISIONS_CONFIG and not FIELD_DECISIONS_CONFIG and not FORECAST_CONFIG and not REPLAY_CONFIG and not EXERCISE_CONFIG,'Never attach to a player bridge')
local marker=assert(io.open(cfg.directory..'/CLONE_ONLY','r'));assert(marker:read('*l')==cfg.token,'Wrong clone token');marker:close()
local function romMatches() return (emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c)return string.format('%02x',c:byte())end))==cfg.rom_crc32 end
assert(romMatches(),'Proof ROM mismatch')
local function hex(a,n)local t={};for i=0,n-1 do t[#t+1]=string.format('%02x',emu:read8(a+i))end;return table.concat(t)end
for i,v in ipairs(cfg.descriptor)do assert(emu:read32(cfg.descriptor_address+(i-1)*4)==v,'Proof descriptor mismatch')end
local total=0;for _,r in ipairs(cfg.audit)do total=total+r.size end
assert(total+124<=16384,'Proof audit exceeds per-frame 16KiB bound')
local function capture()
 local t={};for _,r in ipairs(cfg.audit)do
  local a=r.pointer and emu:read32(r.address) or r.address
  assert(a>=0x02000000 and a+r.size<=0x02040000,'AI audit pointer outside EWRAM')
  t[#t+1]=hex(a,r.size)
 end;return table.concat(t)
end
local function write(name,text)local f=assert(io.open(cfg.directory..'/'..name,'w'));f:write(text);f:close()end
local phase,index,ticks,baseline,view='load',0,0,nil,nil
local callback
local function boundary()
 local s=cfg.symbols
 return emu:read8(s.gBattleCommunication)==3 and emu:read8(s.gBattleCommunication+1)==5
  and (emu:read32(s.gBattleControllerExecFlags)&2)==0
  and emu:read8(s.gHelixDecisionSnapshot+48)==1
  and emu:read32(s.gHelixDecisionSnapshot+24)==cfg.native_state_hash
end
local function restore(nextPhase)
 assert(romMatches(),'Proof ROM changed');assert(emu:loadStateFile(cfg.snapshot,31),'Pristine clone restore failed')
 emu:setKeys(0);phase=nextPhase;ticks=0
end
callback=callbacks:add('frame',function()
 if phase=='failed' or phase=='done' then return end
 local ok,message=pcall(function()
  ticks=ticks+1;if ticks>120 then error('Native AI probe/restore deadline')end
  if phase=='load' then
   index=index+1
   if not cfg.seeds[index] then
    restore('done');callbacks:remove(callback)
    write('native-ai-complete.txt',tostring(index-1)..'\n')
    -- Existing complete-turn corpus independently restores the same pristine
    -- snapshot before every action pair. No probe state enters a real turn.
    dofile(cfg.corpus_script);return
   end
   restore('settle')
  elseif phase=='settle' and boundary() then
   baseline=capture();write(string.format('native-ai-%04u-before.hex',index),baseline..'\n')
   local a=cfg.request
   emu:write32(a+4,index);emu:write32(a+8,cfg.native_state_hash);emu:write32(a+12,cfg.seeds[index])
   emu:write32(a,0x3141504A);phase='probe';ticks=0
  elseif phase=='probe' then
   local a=cfg.view;local seq=emu:read32(a)
   if seq~=0 and seq%2==0 and emu:read32(a+120)==seq and emu:read32(a+12)==index then
    assert(emu:read32(a+4)==0x3141504A and emu:read16(a+8)==1 and emu:read16(a+10)==124,'Bad AI audit ABI')
    assert(emu:read16(a+22)==1,'Native player AI refused or chose an illegal action')
    view=hex(a,124);write(string.format('native-ai-%04u-after.hex',index),capture()..'\n')
    emu:screenshot(cfg.directory..string.format('/screenshots/native-ai-%04u.png',index));phase='restore';ticks=0
   end
  elseif phase=='restore' then restore('verify')
  elseif phase=='verify' and boundary() then
   assert(capture()==baseline,'Restored native AI buffers/mon/action state differ')
   assert(emu:read32(cfg.request)==0,'Pristine snapshot contains an armed probe')
   write(string.format('native-ai-%04u.json',index),string.format('{"request":%u,"seed":%u,"view_hex":"%s","pristine_restored":true,"restoration":"loadStateFile(full-state-before-probe)"}\n',index,cfg.seeds[index],view))
   phase='load';ticks=0
  end
 end)
 if not ok then
  emu:setKeys(0);phase='failed';write('failure.txt','Native AI probe: '..tostring(message)..'\n');console:error(tostring(message))
 end
end)
console:log('Native AI proof clone armed; restores before every conditional turn')
