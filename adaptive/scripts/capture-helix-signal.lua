-- Test-only read-only capture of the next observed beacon rhythm.
-- Load after the isolated E2E bootstrap, before choosing Watch again.
assert(E2E and E2E.directory and E2E.symbols, "Load the isolated E2E bootstrap first")
assert(not HelixSignalCaptureRunning, "Signal recording already running")
local address = assert(E2E.symbols.gSpecialVar_0x800A)
local manifest = E2E.directory .. "/signal-frames.tsv"
local prior = io.open(manifest, "r")
if prior then prior:close(); error("Preserve the existing recording; use another run") end
local log = assert(io.open(manifest, "w"))
local started, ticks, count = false, 0, 0
local callback
HelixSignalCaptureRunning = true
callback = callbacks:add("frame", function()
    local phase = emu:read16(address)
    if not started then
        if phase ~= 6 then return end
        started = true
    end
    if ticks % 6 == 0 then
        local name = string.format("signal-pulse-%03d.png", count)
        emu:screenshot(E2E.directory .. "/screenshots/" .. name)
        log:write(string.format("%d\t%d\t%d\t%s\n", count, ticks, phase, name))
        log:flush()
        count = count + 1
    end
    ticks = ticks + 1
    if ticks == 120 then
        log:close()
        callbacks:remove(callback)
        HelixSignalCaptureRunning = false
        console:log("Signal rhythm recording complete: " .. manifest)
    end
end)
console:log("Waiting for the next beacon observation")
