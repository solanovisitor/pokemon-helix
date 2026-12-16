-- Read-only extension for isolated science tests. Never writes game/save RAM.
assert(E2E and E2E.science, "Science build symbols required")
if helixScienceObserverStop then helixScienceObserverStop() end
helixScienceObserverGeneration = (helixScienceObserverGeneration or 0) + 1
local generation = helixScienceObserverGeneration
local symbols = E2E.science
local function hex(address, count)
    local bytes = {}
    for i = 0, count - 1 do bytes[#bytes + 1] = string.format("%02x", emu:read8(address + i)) end
    return table.concat(bytes)
end
local ticks = 0
local callbackId = callbacks:add("frame", function()
    ticks = ticks + 1
    if ticks % 10 ~= 0 then return end
    local save = emu:read32(symbols.save)
    if save < 0x02000000 or save > 0x0203F000 then return end
    local layout, view = symbols.layout, symbols.view
    if emu:read16(layout) ~= 1 or emu:read16(layout + 4) ~= 64 then return end
    local raw = hex(save + emu:read16(layout + 2), 64)
    local fields = {'"raw":"' .. raw .. '"', '"observer_generation":' .. generation, '"observer_tick":' .. ticks}
    for i, key in ipairs({'state','stage','phase','menu','pending','hypothesis','conclusion','result'}) do
        fields[#fields + 1] = '"' .. key .. '":' .. emu:read16(view + (i - 1) * 2)
    end
    if symbols.exhibition then
        fields[#fields+1] = '"caseIndex":' .. emu:read16(view+16)
        local ex = {}
        for i,key in ipairs({'state','phase','menu','pending','location','card','result','companion'}) do
            ex[#ex+1] = '"' .. key .. '":' .. emu:read16(symbols.exhibition+(i-1)*2)
        end
        local lo = symbols.object_layout
        local size,count = emu:read16(lo),emu:read16(lo+2)
        local objects = {}
        for i=0,count-1 do
            local obj = symbols.objects+i*size
            local id = emu:read8(obj+emu:read16(lo+4))
            if emu:read8(obj)%2==1 and (id==5 or id==6)
                and emu:read8(obj+emu:read16(lo+10))==75 and emu:read8(obj+emu:read16(lo+12))==0 then
                local coords = obj+emu:read16(lo+8)
                objects[#objects+1] = string.format('{"local_id":%d,"x":%d,"y":%d,"graphics_id":%d}',id,
                    emu:read16(coords)-7,emu:read16(coords+2)-7,emu:read16(obj+emu:read16(lo+6)))
            end
        end
        ex[#ex+1] = '"objects":[' .. table.concat(objects,',') .. ']'
        fields[#fields+1] = '"exhibition":{' .. table.concat(ex,',') .. '}'
    end
    local file = assert(io.open(E2E.directory .. "/science-state.json", "w"))
    file:write('{' .. table.concat(fields, ',') .. '}')
    file:close()
end)
function helixScienceObserverStop()
    callbacks:remove(callbackId)
end
