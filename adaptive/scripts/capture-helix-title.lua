-- Load after the isolated E2E bootstrap, while the title is running.
-- Capture one exact 512-frame native period at 15 fps. No keys/save/RAM writes.
assert(E2E and E2E.directory and E2E.symbols, "Load the isolated E2E bootstrap first")
assert(not HelixTitleCaptureRunning, "Title recording already running")
local phaseAddress = assert(E2E.symbols.gAuroraTitlePhase)
local frameAddress = assert(E2E.symbols.gAuroraTitleFrame)
local directory = E2E.directory
local manifest = directory .. "/title-frames.tsv"
local prior = io.open(manifest, "r")
if prior then prior:close(); error("Preserve the existing title recording; use another run") end
local log = assert(io.open(manifest, "w"))
local started, count, ticks, lastFrame = false, 0, 0, nil
local callback
HelixTitleCaptureRunning = true
callback = callbacks:add("frame", function()
    ticks = ticks + 1
    local phase = emu:read16(phaseAddress)
    local frame = emu:read16(frameAddress)
    if not started then
        if phase ~= 2 or frame < 512 or frame % 512 ~= 0 then return end
        started = true
    end
    if phase ~= 2 then
        log:close()
        callbacks:remove(callback)
        HelixTitleCaptureRunning = false
        error("Title recording interrupted; retain diagnostic frames")
    end
    if frame % 4 == 0 and frame ~= lastFrame then
        lastFrame = frame
        local name = string.format("title-motion-%03d.png", count)
        emu:screenshot(directory .. "/screenshots/" .. name)
        log:write(string.format("%d\t%d\t%s\t%d\n", count, frame, name, ticks))
        log:flush()
        count = count + 1
        if count == 128 then
            log:close()
            callbacks:remove(callback)
            HelixTitleCaptureRunning = false
            console:log("Helix title recording complete: " .. manifest)
        end
    end
end)
console:log("Waiting for the next settled 512-frame title cycle")
