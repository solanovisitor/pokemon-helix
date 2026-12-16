-- Load through mGBA Tools > Scripting > File > Load script.
-- Helpers inspect the unmodified game and press buttons; they do not patch RAM.
local pending = nil

function baselinePress(keyName, frames)
    assert(emu, "Load the baseline ROM first")
    assert(pending == nil, "Wait for the previous key to release")
    local key = C.GBA_KEY[keyName]
    assert(key ~= nil, "Use A, B, START, SELECT, UP, DOWN, LEFT, RIGHT, L, or R")
    local started = emu:currentFrame()
    local duration = frames or 12
    assert(duration >= 1 and duration <= 120, "Hold must be 1-120 frames")
    emu:addKey(key)
    pending = callbacks:add("frame", function()
        if emu:currentFrame() - started >= duration then
            emu:clearKey(key)
            callbacks:remove(pending)
            pending = nil
            console:log("Released " .. keyName)
        end
    end)
end

function baselineRelease()
    if pending ~= nil then
        callbacks:remove(pending)
        pending = nil
    end
    emu:setKeys(0)
end

function baselineCapture(filename)
    assert(emu, "Load the baseline ROM first")
    emu:screenshot(filename)
    console:log("Captured frame " .. emu:currentFrame() .. " to " .. filename)
end

callbacks:add("reset", baselineRelease)
console:log("Baseline helpers ready: baselinePress, baselineRelease, baselineCapture")
