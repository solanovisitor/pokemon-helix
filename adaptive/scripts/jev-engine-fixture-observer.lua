-- PROOF ROM ONLY. Memory reads and local evidence; never sets keys or writes RAM.
local cfg=assert(JEV_ENGINE_FIXTURE_OBSERVER,'Missing explicit proof observer configuration')
assert(cfg.test_only==true and E2E and E2E.directory==cfg.directory,'Owned isolated E2E proof session required')
assert(not DECISIONS_CONFIG and not FIELD_DECISIONS_CONFIG and not JEV_ENGINE_CLONE,'No inference or clone mutation bridge in proof session')
assert(not JEV_ENGINE_FIXTURE_OBSERVER_RUNNING,'Proof observer already attached')
local s,l=cfg.symbols,cfg.layout
local function matches()
    return emu:checksum(C.CHECKSUM.CRC32):gsub('.',function(c)return string.format('%02x',c:byte())end)==cfg.rom_crc32
end
assert(matches(),'Proof ROM CRC differs')
assert(l.viewSize==52 and l.partySize>0 and l.partySize<=4096 and l.monSize>0 and l.monSize<=512,'Bounded exact ELF layouts required')
for _,name in ipairs({'gHelixEngineFixtureView','gBattleMons','gBattleResults','gBattleOutcome','gChosenMoveByBattler',
    'gCurrentMove','gBattlerAttacker','gParties','gPartiesCount','gRngValue','gRng2Value'}) do
    assert(type(s[name])=='number' and s[name]>=0x02000000 and s[name]<0x03008000,'Invalid exact ELF RAM symbol')
end
assert(s.gHelixEngineFixtureDescriptor>=0x08000000 and s.gHelixEngineFixtureDescriptor<0x0A000000,'Invalid descriptor address')
local caseCount=cfg.catalog and 12 or 4
assert(not cfg.case_count or cfg.case_count==caseCount,'Proof case-count mismatch')
if cfg.catalog then
    for _,name in ipairs({'gBattlerByTurnOrder','gLastMoves'}) do
        assert(type(s[name])=='number' and s[name]>=0x02000000 and s[name]<0x03008000,'Invalid catalogue RAM symbol')
    end
    for _,name in ipairs({'pp','stages','speed','types'}) do
        assert(type(l[name])=='number' and l[name]>=0 and l[name]<l.monSize,'Invalid catalogue ELF offset')
    end
end
local descriptor={0x3154464A,1,52,857,caseCount,1,2,3}
for i,value in ipairs(descriptor) do assert(emu:read32(s.gHelixEngineFixtureDescriptor+(i-1)*4)==value,'Proof descriptor mismatch') end
local function hex(address,length)
    local out={};for i=0,length-1 do out[#out+1]=string.format('%02x',emu:read8(address+i))end;return table.concat(out)
end
local function write(name,data)
    local file=assert(io.open(cfg.directory..'/'..name,'w'));file:write(data);file:close()
end
local function view()
    local a=s.gHelixEngineFixtureView;local seq=emu:read32(a)
    if not seq or seq==0 or seq%2~=0 then return nil end
    if emu:read32(a+4)~=0x3154464A or emu:read16(a+8)~=1 or emu:read16(a+10)~=52 then error('Invalid fixture view header')end
    local v={sequence=seq,scenario=emu:read16(a+12),phase=emu:read16(a+14),epoch=emu:read32(a+16),
        turn_before=emu:read16(a+20),turn_after=emu:read16(a+22),self_before=emu:read16(a+24),opponent_before=emu:read16(a+26),
        self_after=emu:read16(a+28),opponent_after=emu:read16(a+30),self_max=emu:read16(a+32),opponent_max=emu:read16(a+34),
        self_move=emu:read16(a+36),opponent_move=emu:read16(a+38),completed=emu:read16(a+40),faint_class=emu:read16(a+42),
        outcome=emu:read16(a+44)}
    if seq~=emu:read32(a+48) or seq~=emu:read32(a) then return nil end
    assert(v.scenario>=1 and v.scenario<=caseCount and v.phase>=1 and v.phase<=5 and v.epoch>0
        and v.completed<=1 and v.faint_class<=3 and emu:read16(a+46)==0,'Invalid fixture view fields')
    return v
end
local function object(values)
    local out={};for k,v in pairs(values)do
        out[#out+1]=string.format('"%s":%s',k,type(v)=='string' and ('"'..v..'"') or tostring(v))
    end;return '{'..table.concat(out,',')..'}'
end
local previousFrame,epoch,lastPhase,lastMetrics,lastTurn=0,0,0,nil,-1
local rows,stopped,screenshotAt,screenshotName={},false,nil,nil
JEV_ENGINE_FIXTURE_OBSERVER_RUNNING=true
callbacks:add('frame',function()
    if stopped then return end
    local ok,err=pcall(function()
        local frame=emu:currentFrame()
        assert(matches() and frame>=previousFrame,'ROM change or frame rewind; start a new proof session')
        previousFrame=frame
        local v=view();if not v then return end
        assert(v.epoch>=epoch,'Fixture epoch rewound; retain evidence in a new session')
        if v.epoch~=epoch then epoch=v.epoch;lastPhase=0;lastMetrics=nil;lastTurn=-1;rows={} end
        local native={self_hp=emu:read16(s.gBattleMons+l.hp),opponent_hp=emu:read16(s.gBattleMons+l.monSize+l.hp),
            self_species=emu:read16(s.gBattleMons+l.species),opponent_species=emu:read16(s.gBattleMons+l.monSize+l.species),
            self_choice=emu:read16(s.gChosenMoveByBattler),opponent_choice=emu:read16(s.gChosenMoveByBattler+2),
            outcome=emu:read8(s.gBattleOutcome),turn=emu:read8(s.gBattleResults+l.turn),current_move=emu:read16(s.gCurrentMove),
            attacker=emu:read8(s.gBattlerAttacker),party_count=emu:read8(s.gPartiesCount)}
        if cfg.catalog then
            native.first_battler=emu:read8(s.gBattlerByTurnOrder)
            native.second_battler=emu:read8(s.gBattlerByTurnOrder+1)
            for who=0,1 do
                local a=s.gBattleMons+who*l.monSize
                local prefix=who==0 and 'self_' or 'opponent_'
                native[prefix..'accuracy']=emu:read8(a+l.stages+6)
                native[prefix..'defense']=emu:read8(a+l.stages+2)
                native[prefix..'type0']=emu:read8(a+l.types)
                native[prefix..'type1']=emu:read8(a+l.types+1)
                native[prefix..'speed']=emu:read16(a+l.speed)
                native[prefix..'last_move']=emu:read16(s.gLastMoves+who*2)
                for slot=0,3 do native[prefix..'pp'..slot]=emu:read8(a+l.pp+slot) end
            end
        end
        local metrics=string.format('%u,%u,%u,%u,%u,%u,%u,%u,%u,%u',v.phase,native.self_hp,native.opponent_hp,
            native.outcome,native.turn,native.current_move,native.attacker,native.self_choice,native.opponent_choice,v.completed)
        local header='frame,phase,self_hp,opponent_hp,outcome,turn,current_move,attacker,self_choice,opponent_choice,completed'
        if cfg.catalog then
            for _,key in ipairs({'first_battler','second_battler','self_accuracy','opponent_accuracy','self_speed','opponent_speed',
                'self_last_move','opponent_last_move','self_defense','opponent_defense','self_type0','self_type1','opponent_type0','opponent_type1','self_pp0','self_pp1','self_pp2','self_pp3','opponent_pp0','opponent_pp1','opponent_pp2','opponent_pp3'}) do
                metrics=metrics..','..native[key];header=header..','..key
            end
        end
        if metrics~=lastMetrics then
            assert(#rows<4096,'Bounded proof trace exceeded')
            rows[#rows+1]=frame..','..metrics;lastMetrics=metrics
            write(string.format('fixture-%u-trace.csv',epoch),header..'\n'..table.concat(rows,'\n')..'\n')
        end
        if frame%6==0 or v.phase~=lastPhase or cfg.catalog and native.turn~=lastTurn then
            local data='{"schema":"helix-jev-engine-fixture-observation-v1","frame":'..frame..',"view":'..object(v)
                ..',"native":'..object(native)..',"view_hex":"'..hex(s.gHelixEngineFixtureView,52)
                ..'","party_hex":"'..hex(s.gParties,l.partySize)..'","rng_hex":"'..hex(s.gRngValue,16)..hex(s.gRng2Value,16)..'"}\n'
            write('fixture-state.json',data)
            if cfg.catalog and native.turn~=lastTurn then
                write(string.format('fixture-%u-turn-%u.json',epoch,native.turn),data)
                lastTurn=native.turn
            end
            if v.phase~=lastPhase then
                write(string.format('fixture-%u-phase-%u.json',epoch,v.phase),data)
                if v.phase>=3 then screenshotAt=frame+2;screenshotName=string.format('fixture-%u-phase-%u.png',epoch,v.phase)end
            end
        end
        lastPhase=v.phase
        if screenshotAt and frame>=screenshotAt then emu:screenshot(cfg.directory..'/screenshots/'..screenshotName);screenshotAt=nil end
    end)
    if not ok then stopped=true;write('fixture-observer-failure.txt',tostring(err)..'\n');console:error('Fixture observer stopped: '..tostring(err))end
end)
console:log('Read-only proof observer ready; use the normal NOA-location menu.')
