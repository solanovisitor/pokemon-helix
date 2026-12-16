-- TEST ONLY: exact-ROM copied states, isolated save path, bounded explicit turns.
local cfg=assert(JEV_ENGINE_CLONE_R5,'Missing r5 clone configuration')
assert(cfg.clone==true and cfg.directory and cfg.snapshot and cfg.token,'Clone opt-in required')
assert(not DECISIONS_CONFIG and not BRIDGE_CONFIG and not FIELD_DECISIONS_CONFIG and not FORECAST_CONFIG
    and not REPLAY_CONFIG and not EXERCISE_CONFIG and not E2E,'Never attach clone writes to a player session')
local marker=assert(io.open(cfg.directory..'/CLONE_ONLY','r'))
assert(marker:read('*l')==cfg.token,'Clone token mismatch');marker:close()
local s,l=cfg.symbols,cfg.layout
local function matches()return (emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c)return string.format('%02x',c:byte())end))==cfg.rom_crc32 end
assert(matches(),'Wrong exact ROM')
local index,step,job,phase,elapsed,total,observations,trace=0,0,nil,'load',0,0,{},{}
local before,selected,released,firstBattler,initialSnapshot=nil,false,true,nil,nil
local callbackId
local function json(v)
    if type(v)=='number' or type(v)=='boolean' then return tostring(v) end
    if type(v)=='string' then return '"'..v:gsub('\\','\\\\'):gsub('"','\\"'):gsub('\n','\\n')..'"' end
    assert(type(v)=='table','Unsupported JSON value')
    local out={}
    if #v>0 then for _,value in ipairs(v)do out[#out+1]=json(value)end;return '['..table.concat(out,',')..']' end
    for key,value in pairs(v)do out[#out+1]=json(tostring(key))..':'..json(value)end
    table.sort(out);return '{'..table.concat(out,',')..'}'
end
local function persist(name,text)local f=assert(io.open(cfg.directory..'/'..name,'w'));f:write(text);f:close()end
local function hex(a,n)local out={};for i=0,n-1 do out[#out+1]=string.format('%02x',emu:read8(a+i))end;return table.concat(out)end
local function pointer()
    local a=emu:read32(s.gBattleStruct);assert(a>=0x02000000 and a<0x02040000,'Invalid BattleStruct');return a
end
local function mon(who)
    local a=s.gBattleMons+who*l.monSize
    local result={hp=emu:read16(a+l.hp),max_hp=emu:read16(a+l.maxHP),moves={},pp={},stages={},types={},
        ability=emu:read16(a+l.ability),protect_counter_raw=emu:read8(a+l.protectUses),
        protection=emu:read8(s.gProtectStructs+who*l.protectSize+l.protected)&127,
        last_move=emu:read16(s.gLastMoves+2*who),last_resulting_move=emu:read16(s.gLastResultingMoves+2*who)}
    for i=0,3 do result.moves[i+1]=emu:read16(a+l.moves+2*i);result.pp[i+1]=emu:read8(a+l.pp+i)end
    for i=0,7 do result.stages[i+1]=emu:read8(a+l.stages+i)end
    for i=0,2 do result.types[i+1]=emu:read8(a+l.types+i)end
    return result
end
local function turn()return emu:read8(s.gBattleResults+l.turn)end
local function state()return {turn=turn(),native_outcome=emu:read8(s.gBattleOutcome),self=mon(0),opponent=mon(1)}end
local function fail(message)
    emu:setKeys(0);phase='failed';persist('failure.txt',tostring(index)..'|'..tostring(step)..'|'..message..'\n')
    console:error('Helix r5 clone stopped: '..message)
end
local function appendTrace()
    local own,foe=mon(0),mon(1)
    local values={total,step,emu:read32(s.gBattleMainFunc),turn(),own.hp,foe.hp,emu:read8(s.gBattleOutcome),emu:read16(s.gCurrentMove),emu:read8(s.gBattlerAttacker),
        emu:read8(s.gBattlerByTurnOrder),emu:read8(s.gBattlerByTurnOrder+1),own.protect_counter_raw,foe.protect_counter_raw,
        own.protection,foe.protection,own.stages[3],foe.stages[3],own.stages[7],foe.stages[7]}
    for _,who in ipairs({own,foe})do for _,value in ipairs(who.pp)do values[#values+1]=value end end
    trace[#trace+1]=table.concat(values,',');assert(#trace<=12000,'Trace budget exceeded')
end
local function sfcNext(st,stream)
    local result=(st[1]+st[2]+st[4])&0xFFFFFFFF
    st[1]=(st[2]~(st[2]>>9))&0xFFFFFFFF;st[2]=(st[3]*9)&0xFFFFFFFF
    st[3]=(result+((st[3]<<21)|(st[3]>>11)))&0xFFFFFFFF;st[4]=(st[4]+stream)&0xFFFFFFFF;return result
end
local function seedState(seed,stream)local st={0,0,seed,stream};for _=1,16 do sfcNext(st,stream)end;return st end
local function writeSeed(a,st)for i=1,4 do emu:write32(a+4*(i-1),st[i])end end
local function menuReady()
    local snap=s.gHelixDecisionSnapshot
    return emu:read8(snap+48)==1 and emu:read8(snap+55)==3 and emu:read16(snap+32)==turn()
        and emu:read8(s.gBattleCommunication)==3 and emu:read8(s.gBattleCommunication+1)==5
        and (emu:read32(s.gBattleControllerExecFlags)&2)==0
end
local function finishJob()
    emu:setKeys(0)
    persist(string.format('sample-%04u.json',index),json({job=index,case_id=job.case_id,seed=job.seed,
        observations=observations,initial_snapshot_hex=initialSnapshot,source_restore=true,persistence_evidence=false})..'\n')
    persist(string.format('sample-%04u-trace.csv',index),'frame,step,main_func,turn,self_hp,opponent_hp,outcome,current_move,attacker,first_battler,second_battler,self_protect_counter,opponent_protect_counter,self_protection,opponent_protection,self_defense,opponent_defense,self_accuracy,opponent_accuracy,self_pp0,self_pp1,self_pp2,self_pp3,opponent_pp0,opponent_pp1,opponent_pp2,opponent_pp3\n'..table.concat(trace,'\n')..'\n')
    phase='load'
end
local function beginStep()
    local action=job.actions[step]
    before=state()
    local snap=s.gHelixDecisionSnapshot
    assert((emu:read8(snap+50)&(1<<action.self_slot))~=0 and (emu:read8(snap+51)&(1<<action.opponent_slot))~=0,'Conditional action not legal')
    assert(emu:read8(s.gChosenActionByBattler+1)==0,'Opponent not committed to a move')
    local battle=pointer();local move=before.opponent.moves[action.opponent_slot+1]
    before.native_opponent_move=emu:read16(s.gChosenMoveByBattler+2)
    before.native_opponent_slot=emu:read8(battle+l.chosenMovePositions+1)
    before.native_opponent_target=emu:read16(battle+l.moveTarget+2)
    emu:write16(s.gChosenMoveByBattler+2,move)
    emu:write8(battle+l.chosenMovePositions+1,action.opponent_slot)
    emu:write16(battle+l.moveTarget+2,(move==106 or move==182) and 1 or 0)
    emu:write8(s.gMoveSelectionCursor,action.self_slot)
    if step==1 then
        local rng=seedState(job.seed,1)
        emu:write8(battle+l.speedTieBreaks,((sfcNext(rng,1)>>16)*24)>>16)
        writeSeed(s.gRngValue,rng);writeSeed(s.gRng2Value,seedState(job.seed,29))
    end
    emu:setKeys(1<<C.GBA_KEY.A);elapsed=0;selected=false;released=false;firstBattler=nil;phase='run'
end
local function finishStep(reason)
    emu:setKeys(0)
    local after=state()
    if reason=='next_menu' then assert(after.turn==before.turn+1,'Native turn did not advance exactly once')
    else assert(step==#job.actions and (after.self.hp==0 or after.opponent.hp==0),'Sequence ended before requested horizon')end
    observations[#observations+1]={action=job.actions[step],before=before,after=after,
        termination=reason,frames=elapsed,first_battler=assert(firstBattler,'No resolved turn order'),
        native_snapshot_hex=hex(s.gHelixDecisionSnapshot,196)}
    emu:screenshot(cfg.directory..string.format('/screenshots/sample-%04u-step-%02u.png',index,step))
    if step==#job.actions then finishJob() else step=step+1;phase='next_step';elapsed=0 end
end
callbackId=callbacks:add('frame',function()
    if phase=='done' or phase=='failed' then return end
    local ok,err=pcall(function()
        if phase=='load' then
            assert(matches(),'ROM changed')
            index=index+1;job=cfg.jobs[index]
            if not job then emu:setKeys(0);persist('complete.txt',tostring(index-1)..'\n');phase='done';callbacks:remove(callbackId);return end
            assert(emu:loadStateFile(cfg.snapshot,31),'Cannot restore copied state')
            emu:setKeys(0);phase='settle';elapsed=0;total=0;step=1;observations={};trace={};return
        end
        elapsed=elapsed+1;total=total+1
        if phase=='settle' then
            if menuReady() then
                assert(emu:read32(s.gHelixDecisionSnapshot+24)==cfg.native_state_hash,'Source menu commitment mismatch')
                initialSnapshot=hex(s.gHelixDecisionSnapshot,196)
                if job.unsupported_move then
                    emu:write16(s.gBattleMons+l.moves,job.unsupported_move);phase='unsupported';elapsed=0;return
                elseif job.self_protect_pp then
                    assert(emu:read16(s.gBattleMons+l.moves+6)==182,'Protect slot changed')
                    emu:write8(s.gBattleMons+l.pp+3,job.self_protect_pp);phase='patch_settle';elapsed=0;return
                else beginStep();return end
            elseif elapsed>cfg.step_deadline then error('Source boundary timeout')end
            return
        elseif phase=='patch_settle' then
            if elapsed>=3 and menuReady() then beginStep() elseif elapsed>cfg.step_deadline then error('Patched PP menu timeout')end
            return
        elseif phase=='unsupported' then
            appendTrace()
            if elapsed==5 then emu:setKeys(1<<C.GBA_KEY.SELECT)
            elseif elapsed==7 then emu:setKeys(0)
            elseif elapsed>=12 then
                local a=s.gHelixDecisionSnapshot;local view=s.gHelixTacticsView
                observations[1]={status=emu:read8(a+48),unsupported=emu:read32(a+28),legal_mask=emu:read8(a+50),
                    opponent_legal_mask=emu:read8(a+51),coach_available=emu:read16(view+l.tacticsAvailable),state=state(),native_snapshot_hex=hex(a,196)}
                assert(observations[1].status==2,'Unsupported guard did not refuse')
                emu:screenshot(cfg.directory..string.format('/screenshots/sample-%04u-step-01.png',index));finishJob()
            end
            return
        elseif phase=='next_step' then
            if elapsed>=3 and menuReady() then beginStep() elseif elapsed>cfg.step_deadline then error('Sequence next-step timeout')end
            return
        end
        appendTrace()
        if not released and elapsed>=2 then emu:setKeys(0);released=true end
        local action=job.actions[step]
        if emu:read16(s.gChosenMoveByBattler)==before.self.moves[action.self_slot+1]
            and emu:read16(s.gChosenMoveByBattler+2)==before.opponent.moves[action.opponent_slot+1]
            and emu:read8(s.gBattleCommunication)>=4 then selected=true end
        -- STATE_WAIT_ACTION_CONFIRMED_STANDBY (4) precedes order resolution.
        -- Capture only after SetActionsAndBattlersTurnOrder entered the actual
        -- RunTurnActionsFunctions phase. Never reuse the previous turn order.
        if selected and firstBattler==nil
            and (emu:read32(s.gBattleMainFunc)&~1)==(s.RunTurnActionsFunctions&~1)
            then firstBattler=emu:read8(s.gBattlerByTurnOrder)end
        if selected and menuReady() and turn()==before.turn+1 then finishStep('next_menu');return end
        if selected and emu:read8(s.gBattleOutcome)~=0 then finishStep('outcome');return end
        if selected then
            if elapsed%20==0 then emu:setKeys(1<<C.GBA_KEY.A) elseif elapsed%20==2 then emu:setKeys(0)end
        end
        if elapsed>cfg.frame_deadline then error('Native turn/menu timeout')end
    end)
    if not ok then fail(tostring(err))end
end)
console:log('Helix r5 clone ready: '..cfg.directory)
