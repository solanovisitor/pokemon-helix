-- Separate test observer: no game memory writes. Commands retain clone fixtures.
if jevObserverStop then jevObserverStop() end
local cfg=assert(JEV_OBSERVER)
local ids={};local tick,last=0,0
function jevObserverStop() for _,id in ipairs(ids) do callbacks:remove(id) end; ids={};emu:setKeys(0) end
ids[#ids+1]=callbacks:add('frame',function()
 tick=tick+1;if tick%6~=0 then return end
 local raw=emu:readRange(cfg.address,196)
 local hex=(raw:gsub('.',function(c)return string.format('%02x',string.byte(c))end))
 local save=emu:read32(cfg.save3)
 local exp=string.rep(string.char(0),64)
 if save>=0x02000000 and save+1624<=0x02040000 then exp=emu:readRange(save+emu:read32(cfg.expeditionLayout+4),64) end
 local exphex=(exp:gsub('.',function(c)return string.format('%02x',string.byte(c))end))
 local view={}
 for i=0,13 do view[#view+1]=emu:read16(cfg.expeditionView+i*2) end
 local extra={}
 for _,spec in ipairs(cfg.extra or {}) do
  local bytes=string.rep(string.char(0),spec.size)
  local addr=spec.address
  if spec.layout then
   addr=nil
   if save>=0x02000000 and save+1624<=0x02040000 then addr=save+emu:read32(spec.layout+4)+(spec.offset or 0) end
  end
  if addr then bytes=emu:readRange(addr,spec.size) end
  if spec.words then
   local values={};for i=1,#bytes,2 do values[#values+1]=bytes:byte(i)+256*bytes:byte(i+1) end
   extra[#extra+1]='"'..spec.name..'":['..table.concat(values,',')..']'
  else
   extra[#extra+1]='"'..spec.name..'":"'..bytes:gsub('.',function(c)return string.format('%02x',c:byte())end)..'"'
  end
 end
 local suffix=#extra>0 and (','..table.concat(extra,',')) or ''
 local f=io.open(cfg.directory..'/jev-state.tmp','w');f:write('{"frame":'..emu:currentFrame()..',"hex":"'..hex..'","expedition":"'..exphex..'","view":['..table.concat(view,',')..']'..suffix..'}');f:close();os.rename(cfg.directory..'/jev-state.tmp',cfg.directory..'/jev-state.json')
 local c=io.open(cfg.directory..'/jev-command.txt','r')
 if c then local line=c:read('*l');c:close();if line then
  local n,op,name=line:match('^(%d+)|([a-z]+)|([a-zA-Z0-9_-]+)$');n=tonumber(n)
  if n and n>last then last=n
   if op=='capture' then assert(emu:saveStateFile(cfg.directory..'/'..name..'.ss0',31));emu:screenshot(cfg.directory..'/screenshots/'..name..'.png')
   elseif op=='audit' then
    local values={'"_frame":'..emu:currentFrame()}
    for _,entry in ipairs(assert(cfg.audit,'Audit layout missing')) do
     local bytes=emu:readRange(entry.address,entry.size)
     local h=bytes:gsub('.',function(c)return string.format('%02x',string.byte(c))end)
     values[#values+1]='"'..entry.name..'":"'..h..'"'
    end
    local a=assert(io.open(cfg.directory..'/'..name..'-audit.json','w'));a:write('{'..table.concat(values,',')..'}');a:close()
   else error('Unsupported Jev observer command') end
   local a=io.open(cfg.directory..'/jev-ack.txt','w');a:write(tostring(n));a:close()
  end
 end end
end)
ids[#ids+1]=callbacks:add('stop',jevObserverStop)
ids[#ids+1]=callbacks:add('crashed',jevObserverStop)
