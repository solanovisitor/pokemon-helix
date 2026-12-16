-- TEST ONLY. Load solely in a separate mGBA instance with an isolated save path.
-- This is not loaded by play-helix, production bridges, or the external coach.
local cfg = assert(JEV_ENGINE_CLONE, 'Missing explicitly prepared clone configuration')
assert(cfg.clone == true and cfg.directory and cfg.snapshot and cfg.token, 'Clone opt-in required')
assert(not DECISIONS_CONFIG and not BRIDGE_CONFIG and not FIELD_DECISIONS_CONFIG
    and not FORECAST_CONFIG and not REPLAY_CONFIG and not EXERCISE_CONFIG and not E2E,
    'Do not attach clone writes to a player/observation session')
local marker = assert(io.open(cfg.directory .. '/CLONE_ONLY', 'r'))
assert(marker:read('*l') == cfg.token, 'Clone directory token mismatch'); marker:close()
local function romMatches()
    return (emu:checksum(C.CHECKSUM.CRC32):gsub('.', function(c) return string.format('%02x', c:byte()) end)) == cfg.rom_crc32
end
assert(romMatches(), 'Clone ROM mismatch')
local s, l = cfg.symbols, cfg.layout
local index, phase, elapsed, job = 0, 'load', 0, nil
local before, selected, trace, released = nil, false, {}, true
local callbackId
local function hex(addr, length)
    local out = {}
    for i=0,length-1 do out[#out+1]=string.format('%02x',emu:read8(addr+i)) end
    return table.concat(out)
end
local function ptr(symbol)
    local address = emu:read32(s[symbol]); assert(address >= 0x02000000 and address < 0x02040000, 'Invalid clone pointer')
    return address
end
local function hp(battler) return emu:read16(s.gBattleMons + battler*l.monSize + l.hp) end
local function stats(battler)
    local address=s.gBattleMons+battler*l.monSize
    local result={emu:read8(address+l.level)}
    for _,name in ipairs({'maxHP','attack','defense','speed','spAttack','spDefense'}) do result[#result+1]=emu:read16(address+l[name]) end
    return table.concat(result,',')
end
local function turn() return emu:read8(s.gBattleResults + l.turn) end
local function appendEvent()
    local event = string.format('%u,%u,%u,%u,%u,%u,%u,%u',elapsed,hp(0),hp(1),emu:read8(s.gBattleOutcome),
        turn(),emu:read16(s.gCurrentMove),emu:read8(s.gBattlerAttacker),emu:read8(s.gBattleCommunication))
    if event ~= trace[#trace] then trace[#trace+1]=event end
end
local function persist(name,text)
    local file=assert(io.open(cfg.directory..'/'..name,'w'));file:write(text);file:close()
end
local function fail(message)
    emu:setKeys(0);phase='failed'
    persist('failure.txt', tostring(index)..'|'..message..'\n')
    console:error('Jev clone stopped: '..message)
end
local function sfcNext(state,stream)
    local result=(state[1]+state[2]+state[4])&0xFFFFFFFF
    state[1]=(state[2]~(state[2]>>9))&0xFFFFFFFF
    state[2]=(state[3]*9)&0xFFFFFFFF
    state[3]=(result+((state[3]<<21)|(state[3]>>11)))&0xFFFFFFFF
    state[4]=(state[4]+stream)&0xFFFFFFFF
    return result
end
local function seedState(seed,stream)
    local state={0,0,seed,stream}
    for _=1,16 do sfcNext(state,stream) end
    return state
end
local function writeSeed(addr,state)
    for i=1,4 do emu:write32(addr+(i-1)*4,state[i]) end
end
local function begin()
    local snap=s.gHelixDecisionSnapshot
    assert(emu:read8(snap+48)==1 and emu:read32(snap+24)==cfg.native_state_hash,'Copied move menu differs')
    local own=emu:read8(snap+50);local enemy=emu:read8(snap+51)
    assert((own & (1<<job.self_slot))~=0 and (enemy & (1<<job.opponent_slot))~=0,'Clone action outside native legal set')
    assert(emu:read8(s.gBattleCommunication)==3 and emu:read8(s.gBattleCommunication+1)==5,'Not at confirmed conditional-action boundary')
    assert((emu:read32(s.gBattleControllerExecFlags)&2)==0 and emu:read8(s.gChosenActionByBattler+1)==0,'Opponent is not committed to a move')
    local battle=ptr('gBattleStruct')
    local move=emu:read16(s.gBattleMons+l.monSize+l.moves+job.opponent_slot*2)
    local ownMove=emu:read16(s.gBattleMons+l.moves+job.self_slot*2)
    before={self_stats=stats(0),opponent_stats=stats(1),native_opponent_move=emu:read16(s.gChosenMoveByBattler+2),native_opponent_slot=emu:read8(battle+l.chosenMovePositions+1),native_opponent_target=emu:read16(battle+l.moveTarget+2),self_hp=hp(0),opponent_hp=hp(1),self_max=emu:read16(s.gBattleMons+l.maxHP),opponent_max=emu:read16(s.gBattleMons+l.monSize+l.maxHP),turn=turn(),self_move=ownMove,opponent_move=move}
    -- Override only this copied pending conditional action, before resolution.
    emu:write16(s.gChosenMoveByBattler+2,move)
    emu:write8(battle+l.chosenMovePositions+1,job.opponent_slot)
    emu:write16(battle+l.moveTarget+2,move==106 and 1 or 0)
    emu:write8(s.gMoveSelectionCursor,job.self_slot)
    -- Same SFC32 warmup/stream and uniform mapping as this exact engine. Speed
    -- ties were drawn before the captured menu and must not reveal that draw.
    local rng=seedState(job.seed,1)
    local speedTie=((sfcNext(rng,1)>>16)*24)>>16
    emu:write8(battle+l.speedTieBreaks,speedTie)
    writeSeed(s.gRngValue,rng);writeSeed(s.gRng2Value,seedState(job.seed,29))
    emu:setKeys(1<<C.GBA_KEY.A);released=false
    elapsed=0;selected=false;trace={};phase='run'
end
local function finish(reason)
    assert(selected,'Native action selection was not observed')
    emu:setKeys(0)
    local endSelf,endOpp=hp(0),hp(1)
    local outcome=emu:read8(s.gBattleOutcome)
    assert(stats(0)==before.self_stats and stats(1)==before.opponent_stats,'Resolved stats changed, such as post-KO levelup; combat sample unavailable')
    if reason=='outcome' then assert((outcome==1 or outcome==2 or outcome==3) and (endSelf==0 or endOpp==0),'Not a finished knockout outcome') end
    local text=string.format('{"job":%u,"seed":%u,"self_slot":%u,"opponent_slot":%u,"self_hp_before":%u,"self_hp_after":%u,"self_max_hp":%u,"opponent_hp_before":%u,"opponent_hp_after":%u,"opponent_max_hp":%u,"turn_before":%u,"turn_after":%u,"native_outcome":%u,"complete_turn":true,"end_stats_unchanged":true,"termination":"%s","frames":%u,"self_move":%u,"opponent_move":%u,"native_opponent_move":%u,"native_opponent_slot":%u,"native_opponent_target":%u,"native_snapshot_hex":"%s"}\n',
        index,job.seed,job.self_slot,job.opponent_slot,before.self_hp,endSelf,before.self_max,before.opponent_hp,endOpp,before.opponent_max,before.turn,turn(),outcome,reason,elapsed,before.self_move,before.opponent_move,before.native_opponent_move,before.native_opponent_slot,before.native_opponent_target,hex(s.gHelixDecisionSnapshot,196))
    persist(string.format('sample-%04u.json',index),text)
    persist(string.format('sample-%04u-trace.csv',index),'frame,self_hp,opponent_hp,outcome,turn,current_move,attacker,selection_state\n'..table.concat(trace,'\n')..'\n')
    emu:screenshot(cfg.directory..string.format('/screenshots/sample-%04u.png',index))
    phase='load'
end
callbackId=callbacks:add('frame',function()
    if phase=='done' or phase=='failed' then return end
    local ok,message=pcall(function()
        if phase=='load' then
            assert(romMatches(),'ROM changed during clone run')
            index=index+1;job=cfg.jobs[index]
            if not job then emu:setKeys(0);persist('complete.txt',tostring(index-1)..'\n');phase='done';return end
            assert(emu:loadStateFile(cfg.snapshot,31),'Cannot restore isolated state')
            emu:setKeys(0);phase='settle';elapsed=0;return
        elseif phase=='settle' then
            elapsed=elapsed+1
            if emu:read8(s.gBattleCommunication+1)==5 and (emu:read32(s.gBattleControllerExecFlags)&2)==0 then begin()
            elseif elapsed>120 then error('Opponent did not reach confirmed boundary') end
            return
        end
        elapsed=elapsed+1;appendEvent()
        if not released and elapsed>=2 then emu:setKeys(0);released=true end
        if emu:read16(s.gChosenMoveByBattler)==before.self_move and emu:read16(s.gChosenMoveByBattler+2)==before.opponent_move
            and emu:read8(s.gBattleCommunication)>=4 then selected=true end
        if selected and turn()>before.turn then finish('next_turn');return end
        if selected and emu:read8(s.gBattleOutcome)~=0 then finish('outcome');return end
        -- Advance battle text with short A pulses, after initial menu commitment.
        if selected then
            if elapsed%20==0 then emu:setKeys(1<<C.GBA_KEY.A)
            elseif elapsed%20==2 then emu:setKeys(0) end
        end
        if elapsed>cfg.frame_deadline then error('Full turn exceeded bounded frame deadline') end
    end)
    if not ok then fail(tostring(message)) end
end)
console:log('Jev engine clone ready: '..cfg.directory)
