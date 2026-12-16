-- Test-only controller loaded after e2e-config.lua in an isolated mGBA process.
-- Commands inject ordinary buttons. Game/quest/save memory is read-only here.
assert(E2E and E2E.directory and E2E.symbols, "Load e2e-config.lua first")
if e2eStop then e2eStop() end
local callbackIds = {}
function e2eStop()
    emu:setKeys(0)
    for _,id in ipairs(callbackIds) do callbacks:remove(id) end
end
local root, symbols = E2E.directory, E2E.symbols
local lastId, pending, saved = 0, nil, 0
local ticks = 0
local resetRelease = false
local function readSymbol(name, bytes)
    local address = symbols[name]
    if not address then return 0 end
    if bytes == 1 then return emu:read8(address) end
    if bytes == 2 then return emu:read16(address) end
    return emu:read32(address)
end
local function memoryHex(address,count)
    local parts={}
    for i=0,count-1 do parts[#parts+1]=string.format("%02x",emu:read8(address+i)) end
    return table.concat(parts)
end
local function memoryCrc(address,count)
    local crc=0xffffffff
    for i=0,count-1 do
        crc=crc ~ emu:read8(address+i)
        for _=1,8 do crc=(crc >> 1) ~ ((crc & 1) ~= 0 and 0xedb88320 or 0) end
    end
    return (crc ~ 0xffffffff) & 0xffffffff
end
local function rosterExtensionValid(address)
    local empty=true
    for i=0,27 do if emu:read8(address+i)~=0 then empty=false end end
    if empty then return true,true end
    if not symbols.gAuroraRosterSaveLayout then return false,false end
    local layout=symbols.gAuroraRosterSaveLayout
    local valid=emu:read32(address)==emu:read32(layout+16)
        and emu:read8(address+4)==emu:read32(layout+20)
        and emu:read8(address+5)<=1
        and emu:read8(address+6)<=1 and emu:read8(address+7)<=emu:read8(address+6)
        and emu:read32(address+12)==emu:read32(layout+24)
        and memoryCrc(address,24)==emu:read32(address+24)
    for i=16,23 do if emu:read8(address+i)~=0 then valid=false end end
    if emu:read8(address+5)==0 and (emu:read16(address+10)~=0 or emu:read8(address+6)~=0 or emu:read8(address+7)~=0) then valid=false end
    return valid,false
end
local function rosterSnapshot()
    if not symbols.gAuroraRosterSaveLayout or not symbols.gAuroraRosterDescriptor then return 'null' end
    local save=readSymbol('gSaveBlock2Ptr',4)
    if save<0x02000000 or save>=0x02040000 then return 'null' end
    local addr=save+emu:read32(symbols.gAuroraRosterSaveLayout)+76
    local valid,legacy=rosterExtensionValid(addr)
    local descriptor={}
    for i=0,7 do descriptor[#descriptor+1]=tostring(emu:read32(symbols.gAuroraRosterDescriptor+4*i)) end
    local fields={}
    for _,name in ipairs({'8005','8006','8007','8008','8009','800A'}) do
        fields[#fields+1]='"'..name..'":'..readSymbol('gSpecialVar_0x'..name,2)
    end
    local world=readSymbol('gSaveBlock1Ptr',4)
    local clue=0
    if world>=0x02000000 and world<0x02040000 then
        -- VAR_AURORA_LAB_CLUE 0x40FA follows the exported quest var 0x40F7.
        clue=emu:read16(world+emu:read32(symbols.gAiBridgeSaveOffsets)+6)
    end
    return string.format('{"valid":%s,"legacy":%s,"raw":"%s","original_raw":"%s","issued":%s,"phenotype_revision":%u,"genotype_revision":%u,"original_days":%u,"child_days":%u,"manifest_crc":%u,"expected_manifest_crc":%u,"descriptor":[%s],"last_result":%u,"last_state":%u,"preview_ready":%s,"script_result":%u,"lab_clue":%u,"vars":{%s}}',
        valid and 'true' or 'false',legacy and 'true' or 'false',memoryHex(addr,28),memoryHex(addr-76,76),
        (emu:read8(addr+5)&1)~=0 and 'true' or 'false',emu:read8(addr+6),emu:read8(addr+7),
        emu:read16(addr+8),emu:read16(addr+10),emu:read32(addr+12),emu:read32(symbols.gAuroraRosterSaveLayout+24),
        table.concat(descriptor,','),readSymbol('gAuroraRosterLastResult',2),readSymbol('gAuroraRosterLastState',2),
        readSymbol('sEditPreviewReady',1)~=0 and 'true' or 'false',readSymbol('gSpecialVar_Result',2),clue,table.concat(fields,','))
end
local function adventureSnapshot()
    if not symbols.gAuroraAdventureDescriptor then return 'null' end
    local world=readSymbol('gSaveBlock1Ptr',4)
    if world<0x02000000 or world>=0x02040000 then return 'null' end
    local layout=symbols.gAuroraAdventureSaveLayout
    local vars=world+emu:read32(layout)
    local words,raw={},{}
    for i=0,19 do
        local id=emu:read32(layout+16+i*4)
        local word=emu:read16(vars+2*(id-0x4000))
        words[#words+1]=word
        raw[#raw+1]=string.format('%02x%02x',word&255,word>>8)
    end
    local descriptor={}
    for i=0,7 do descriptor[#descriptor+1]=tostring(emu:read32(symbols.gAuroraAdventureDescriptor+i*4)) end
    local ids={}
    for i=0,3 do ids[#ids+1]='"'..memoryHex(symbols.gAuroraAdventureIds+i*32,32)..'"' end
    return string.format('{"raw":"%s","descriptor":[%s],"ids":[%s],"last_result":%u,"chapter":%u,"discoveries":%u,"active_slots":[%u,%u]}',
        table.concat(raw,''),table.concat(descriptor,','),table.concat(ids,','),readSymbol('gAuroraAdventureLastResult',2),
        emu:read16(vars+2*(0x40fb-0x4000)),emu:read16(vars+2*(0x40fc-0x4000)),
        emu:read16(symbols.gBattlerPartyIndexes),emu:read16(symbols.gBattlerPartyIndexes+4))
end
local function individualSnapshot()
    if not symbols.gAuroraIndividualSaveLayout then return 'null' end
    local save = readSymbol("gSaveBlock2Ptr",4)
    if save < 0x02000000 or save >= 0x02040000 then return 'null' end
    local addr = save + emu:read32(symbols.gAuroraIndividualSaveLayout)
    local function hex(offset,count)
        local parts={}
        for i=0,count-1 do parts[#parts+1]=string.format("%02x",emu:read8(addr+offset+i)) end
        return table.concat(parts)
    end
    local crc=0xFFFFFFFF
    for i=0,71 do
        crc=crc ~ emu:read8(addr+i)
        for _=1,8 do crc=(crc >> 1) ~ ((crc & 1) ~= 0 and 0xEDB88320 or 0) end
    end
    crc=(crc ~ 0xFFFFFFFF) & 0xFFFFFFFF
    local valid=emu:read32(addr)==0x31495541 and emu:read16(addr+4)==1
        and (emu:read16(addr+6)==1 or emu:read16(addr+6)==3) and crc==emu:read32(addr+72)
    if not rosterExtensionValid(addr+76) then valid=false end
    local box=symbols.gAuroraIndividualMailbox
    return string.format('{"valid":%s,"individual_id":"%s","genome":"%s","asset_sha256":"%s","capsule_crc":%u,"metadata_crc":%u,"result":%u,"request":%u,"status":%u,"viewer":%s}',
        valid and "true" or "false",hex(8,12),hex(20,16),hex(36,32),emu:read32(addr+68),emu:read32(addr+72),
        readSymbol("gAuroraIndividualLastResult",2),emu:read32(box+12),emu:read16(box+6),
        readSymbol("gAuroraIndividualViewerOpen",2)~=0 and "true" or "false")
end
local function combatSnapshot()
    if not symbols.gAuroraCombatDescriptor or not E2E.combatLayout then return 'null' end
    local world=readSymbol('gSaveBlock1Ptr',4)
    if world<0x02000000 or world>=0x02040000 then return 'null' end
    local layout=symbols.gAuroraCombatSaveLayout
    local vars=world+emu:read32(layout)
    local raw,descriptor,ids,hashes,events,profiles,battlers,resolved={},{},{},{},{},{},{},{}
    for i=0,15 do
        local id=emu:read32(layout+16+i*4)
        local word=emu:read16(vars+2*(id-0x4000))
        raw[#raw+1]=string.format('%02x%02x',word&255,word>>8)
    end
    for i=0,11 do descriptor[#descriptor+1]=tostring(emu:read32(symbols.gAuroraCombatDescriptor+i*4)) end
    for i=0,2 do
        ids[#ids+1]='"'..memoryHex(symbols.gAuroraCombatIds+i*32,32)..'"'
        hashes[#hashes+1]='"'..memoryHex(symbols.gAuroraCombatProfileHashes+i*32,32)..'"'
        profiles[#profiles+1]='"'..memoryHex(symbols.gAuroraCombatProfiles+i*16,16)..'"'
    end
    for i=0,3 do
        events[#events+1]='"'..memoryHex(symbols.gAuroraCombatEventIds+i*32,32)..'"'
        resolved[#resolved+1]=tostring(emu:read16(symbols.gAuroraCombatResolvedBattlers+i*2))
        local b=symbols.gBattleMons+i*E2E.combatLayout.size
        local fields={}
        for _,name in ipairs({'species','attack','defense','speed','spAttack','spDefense','hp','maxHP'}) do
            fields[#fields+1]='"'..name..'":'..emu:read16(b+E2E.combatLayout[name])
        end
        for _,name in ipairs({'personality','otId','experience'}) do
            fields[#fields+1]='"'..name..'":'..emu:read32(b+E2E.combatLayout[name])
        end
        fields[#fields+1]='"level":'..emu:read8(b+E2E.combatLayout.level)
        fields[#fields+1]='"types":['..emu:read8(b+E2E.combatLayout.types)..','..emu:read8(b+E2E.combatLayout.types+1)..']'
        battlers[#battlers+1]='{'..table.concat(fields,',')..'}'
    end
    return '{"raw":"'..table.concat(raw,'')..'","descriptor":['..table.concat(descriptor,',')..'],"ids":['..table.concat(ids,',')..'],"profile_hashes":['..table.concat(hashes,',')..'],"event_ids":['..table.concat(events,',')..'],"profiles":['..table.concat(profiles,',')..'],"battlers":['..table.concat(battlers,',')..'],"resolved":['..table.concat(resolved,',')..'],"last_result":'..readSymbol('gAuroraCombatLastResult',2)..'}'
end
-- Decode native encrypted Pokémon read-only. The matching ELF exports the
-- layout and permutation table: no emulator-only state can create a companion.
local function companionSnapshot()
    if not symbols.gAuroraCompanionLayout then return 'null' end
    local layout={}
    for i=0,19 do layout[i]=emu:read32(symbols.gAuroraCompanionLayout+4*i) end
    local function ram(address)
        return address>=0x02000000 and address<0x02040000
    end
    local function mon(address, party, slot, box)
        local personality=emu:read32(address+layout[4])
        local ot=emu:read32(address+layout[5])
        if personality==0 and ot==0 then return nil end
        local key=personality ~ ot
        local plain={}
        local checksum=0
        for i=0,layout[7]*4-1,4 do
            local word=(emu:read32(address+layout[6]+i) ~ key) & 0xffffffff
            checksum=(checksum+(word & 0xffff)+(word >> 16)) & 0xffff
            for j=0,3 do plain[i+j]=(word >> (j*8)) & 255 end
        end
        local function sub(kind,offset,count)
            local base=emu:read8(symbols.sSubstructOffsets+kind*24+personality%24)*layout[7]+offset
            local value=0
            for i=0,count-1 do value=value | (plain[base+i] << (8*i)) end
            return value
        end
        local species=sub(0,layout[8],2) & 0x7ff
        -- Empty slots are omitted only when their encrypted checksum is valid.
        -- A corrupt mapped personality must not masquerade as a released mon.
        if species==0 and checksum==emu:read16(address+layout[19]) then return nil end
        local moves,pp={},{}
        for i=0,3 do
            moves[#moves+1]=sub(1,layout[10]+2*i,2) & 0x7ff
            pp[#pp+1]=sub(1,layout[11]+i,1) & 0x7f
        end
        local birth=''
        if symbols.gPokemonBirthDateDescriptor then
            local packed=((sub(0,2,2)>>10)&63) | (((sub(0,4,4)>>29)&7)<<6)
                | (((sub(0,10,2)>>14)&3)<<9) | (((sub(1,4,2)>>11)&31)<<11)
                | (((sub(1,6,2)>>11)&7)<<16)
            local day=packed & 0xffff
            local date='null'
            if (packed>>16)==5 and day>=1 and day<=36525 and checksum==emu:read16(address+layout[19]) then
                local year=2000
                while day>(year%4==0 and 366 or 365) do
                    day=day-(year%4==0 and 366 or 365);year=year+1
                end
                local months={31,year%4==0 and 29 or 28,31,30,31,30,31,31,30,31,30,31}
                local month=1
                while day>months[month] do day=day-months[month];month=month+1 end
                date=string.format('"%04d-%02d-%02d"',year,month,day)
            end
            birth=string.format(',"birth_date_raw":%u,"birth_date":%s',packed,date)
        end
        if symbols.gHelixUniversalDescriptor then
            local tag=((emu:read8(address+19)>>7)&1) | (((emu:read16(address+30)>>15)&1)<<1)
                | (((sub(3,8,4)>>28)&1)<<2)
            birth=birth..',"universal_tag":'..tag
        end
        return string.format('{"species":%u,"personality":%u,"ot_id":%u,"slot":%d,"box":%d,"checksum_valid":%s,"experience":%u,"level":%u,"hp":%u,"max_hp":%u,"moves":[%s],"pp":[%s],"is_egg":%s,"is_bad_egg":%s%s}',
            species,personality,ot,slot,box,checksum==emu:read16(address+layout[19]) and 'true' or 'false',
            sub(0,layout[9],4) & 0x1fffff,party and emu:read8(address+layout[12]) or 0,
            party and emu:read16(address+layout[13]) or 0,party and emu:read16(address+layout[14]) or 0,
            table.concat(moves,','),table.concat(pp,','),
            ((sub(3,4,4)>>30)&1)~=0 and 'true' or 'false',
            (emu:read8(address+19)&1)~=0 and 'true' or 'false',birth)
    end
    local party,boxed,enemies={},{},{}
    local player=readSymbol('gPlayerPartyPtr',4)
    local storage=readSymbol('gPokemonStoragePtr',4)
    if ram(player) then
        for i=0,5 do
            local value=mon(player+i*layout[2],true,i,-1)
            if value then party[#party+1]=value end
        end
    end
    if ram(storage) then
        for box=0,layout[16]-1 do
            for slot=0,layout[17]-1 do
                local value=mon(storage+layout[15]+(box*layout[17]+slot)*layout[3],false,slot,box)
                if value then boxed[#boxed+1]=value end
            end
        end
    end
    if symbols.gHelixUniversalDescriptor and ram(readSymbol('gEnemyPartyPtr',4)) then
        for i=0,5 do
            local value=mon(readSymbol('gEnemyPartyPtr',4)+i*layout[2],true,i,-2)
            if value then enemies[#enemies+1]=value end
        end
    end
    local quest=0
    if symbols.gAuroraInvestigationSaveOffset then
        local save=readSymbol('gSaveBlock1Ptr',4)
        if ram(save) then quest=emu:read16(save+readSymbol('gAuroraInvestigationSaveOffset',4)) end
    end
    local save2=readSymbol('gSaveBlock2Ptr',4)
    -- Trainer bytes begin at an unaligned save offset. Native-width emulator
    -- reads may align them; compose the actual four saved bytes explicitly.
    local trainer=0
    if ram(save2) then
        for i=0,3 do trainer=trainer | (emu:read8(save2+layout[18]+i) << (8*i)) end
    end
    local bagPocket = symbols.gBagPosition and emu:read8(symbols.gBagPosition + 5) or 0
    local bagCursor = symbols.gBagPosition and bagPocket < 5 and emu:read16(symbols.gBagPosition + 8 + bagPocket * 2) or 0
    return string.format('{"party":[%s],"boxed":[%s],"enemies":[%s],"battle_outcome":%u,"battle_flags":%u,"battle_main":%u,"active_party_slot":%u,"investigation":%u,"storage_option":%u,"storage_party":%u,"storage_cursor":%u,"storage_area":%u,"battle_input":%u,"trainer_id":%u,"battle_action_cursor":%u,"bag_pocket":%u,"bag_cursor":%u}',
        table.concat(party,','),table.concat(boxed,','),table.concat(enemies,','),readSymbol('gBattleOutcome',1),readSymbol('gBattleTypeFlags',4),
        readSymbol('gBattleMainFunc',4),readSymbol('gBattlerPartyIndexes',2),quest,
        readSymbol('sCurrentBoxOption',1),readSymbol('sInPartyMenu',1),readSymbol('sCursorPosition',1),
        readSymbol('sCursorArea',1),readSymbol('gBattlerControllerFuncs',4),trainer,readSymbol('gActionSelectionCursor',1),bagPocket,bagCursor)
end
local function helixSnapshot()
    if not symbols.gHelixGenesisSaveLayout then return 'null' end
    local save=readSymbol('gSaveBlock1Ptr',4)
    if save<0x02000000 or save>=0x02040000 then return 'null' end
    local layout=symbols.gHelixGenesisSaveLayout
    local addr=save+emu:read32(layout)
    local raw=memoryHex(addr,52)
    local ids,profiles,hashes,personalities,descriptor,resolved={},{},{},{},{},{}
    for i=0,math.min(4,emu:read32(symbols.gHelixGenesisDescriptor+8))-1 do
        ids[#ids+1]='"'..memoryHex(symbols.gHelixGenesisIds+i*32,32)..'"'
        profiles[#profiles+1]='"'..memoryHex(symbols.gHelixGenesisProfiles+i*16,16)..'"'
        hashes[#hashes+1]='"'..memoryHex(symbols.gHelixGenesisProfileHashes+i*32,32)..'"'
        personalities[#personalities+1]=tostring(emu:read32(symbols.gHelixGenesisPersonalities+i*4))
    end
    for i=0,8 do descriptor[#descriptor+1]=tostring(emu:read32(symbols.gHelixGenesisDescriptor+i*4)) end
    for i=0,3 do resolved[#resolved+1]=tostring(emu:read16(symbols.gHelixGenesisResolvedBattlers+i*2)) end
    return string.format('{"raw":"%s","valid_crc":%s,"stage":%u,"soul":%u,"dna_choice":%u,"recipe":%u,"issued":%u,"duel_wins":%u,"outcome":%u,"attempts":%u,"memories":%u,"package_sha256":"%s","ids":[%s],"profiles":[%s],"profile_hashes":[%s],"personalities":[%s],"descriptor":[%s],"resolved":[%s]}',
        raw,memoryCrc(addr,48)==emu:read32(addr+48) and 'true' or 'false',emu:read8(addr+5),emu:read8(addr+6),emu:read8(addr+7),emu:read8(addr+8),emu:read8(addr+9),emu:read8(addr+10),emu:read8(addr+11),emu:read16(addr+12),emu:read16(addr+14),memoryHex(addr+16,32),table.concat(ids,','),table.concat(profiles,','),table.concat(hashes,','),table.concat(personalities,','),table.concat(descriptor,','),table.concat(resolved,','))
end
local function helixCrossSnapshot()
    local layout, descriptor = symbols.gHelixCrossSaveLayout, symbols.gHelixCrossDescriptor
    local save=readSymbol('gSaveBlock1Ptr',4)
    if not layout or not descriptor or save<0x02000000 or save>=0x02040000 then return 'null' end
    local bytes,hex,desc,events={},{},{},{}
    local base=save+emu:read32(layout)
    for i=0,9 do
        local variable=emu:read32(layout+16+i*4)
        if variable<0x4000 or variable>=0x4100 then return 'null' end
        local value=emu:read16(base+(variable-0x4000)*2)
        bytes[#bytes+1]=value&255
        bytes[#bytes+1]=(value>>8)&255
    end
    for _,byte in ipairs(bytes) do hex[#hex+1]=string.format('%02x',byte) end
    local crc=0xffffffff
    for i=1,16 do
        crc=crc ~ bytes[i]
        for _=1,8 do crc=(crc >> 1) ~ ((crc & 1) ~= 0 and 0xedb88320 or 0) end
    end
    crc=(crc ~ 0xffffffff)&0xffffffff
    local function number(offset)
        return bytes[offset+1]|(bytes[offset+2]<<8)|(bytes[offset+3]<<16)|(bytes[offset+4]<<24)
    end
    for i=0,7 do desc[#desc+1]=tostring(emu:read32(descriptor+i*4)) end
    for i=0,2 do events[#events+1]='"'..memoryHex(symbols.gHelixCrossEventIds+i*32,32)..'"' end
    return string.format('{"raw":"%s","valid_crc":%s,"flags":%u,"nautil_xp_before":%u,"reva_xp_before":%u,"reva_xp":%u,"descriptor":[%s],"event_ids":[%s]}',table.concat(hex),crc==number(16) and 'true' or 'false',bytes[4],number(4),number(8),number(12),table.concat(desc,','),table.concat(events,','))
end
local function settingsSnapshot()
    local addr, view = symbols.gHelixSettingsMailbox, symbols.gHelixSettingsView
    if not addr or not view then return 'null' end
    local function signed16(address)
        local value=emu:read16(address)
        return value >= 32768 and value - 65536 or value
    end
    local save2=readSymbol('gSaveBlock2Ptr',4)
    local classic=E2E.classicOptionsOffset and save2 >= 0x02000000 and save2 < 0x02040000 and memoryHex(save2+E2E.classicOptionsOffset,3) or ''
    local abi = symbols.gHelixSettingsAbi
    local extended = abi and emu:read16(abi)==1 and emu:read16(abi+2)==48
    local extra = extended and string.format(',"submenu":%u,"subselection":%u,"voice_enabled":%u,"timezone_index":%u,"openrouter_key":%u,"elevenlabs_key":%u',readSymbol('gHelixSettingsSubmenu',2),readSymbol('gHelixSettingsSubselection',2),emu:read16(view+28),emu:read16(view+30),emu:read16(view+32),emu:read16(view+34)) or ''
    return string.format('{"raw":"%s","classic_raw":"%s","page":%u,"selection":%u,"status":%u,"request":%u,"operation":%u,"argument":%u,"revision":%u,"connectivity":%u,"account":%u,"microphone":%u,"timezone_mode":%u,"utc_offset":%d,"local_minute":%u,"result":%u,"capabilities":%u,"available":%u,"pending":%u,"language":%u,"reserved":%u%s}',
        memoryHex(addr,extended and 48 or 40),classic,readSymbol('gHelixSettingsPage',2),readSymbol('gHelixSettingsSelection',2),emu:read16(addr+6),emu:read32(addr+8),emu:read16(addr+12),emu:read16(addr+14),emu:read32(view),emu:read16(view+4),emu:read16(view+6),emu:read16(view+8),emu:read16(view+10),signed16(view+12),emu:read16(view+14),emu:read16(view+16),emu:read16(view+18),emu:read16(view+20),emu:read16(view+22),emu:read16(view+24),emu:read16(view+26),extra)
end
local function helixPokedexSnapshot()
    local address = symbols.gHelixPokedexView
    if not address then return 'null' end
    local fields = {}
    for index, name in ipairs({'open','page','section','help','inspection','metadataReady','recipe','reserved'}) do
        fields[#fields+1] = '"'..name..'":'..emu:read16(address+(index-1)*2)
    end
    return '{'..table.concat(fields, ',')..'}'
end
local function helixRegionSnapshot()
    local layout, view = symbols.gHelixRegionSaveLayout, symbols.gHelixRegionView
    local save = readSymbol('gSaveBlock1Ptr',4)
    if not layout or not view or save<0x02000000 or save>=0x02040000 then return 'null' end
    local variable = emu:read32(layout+4)
    if variable<0x4000 or variable>=0x4100 or emu:read32(layout+8)~=2 or emu:read32(layout+12)~=1 then return 'null' end
    local raw = emu:read16(save+emu:read32(layout)+(variable-0x4000)*2)
    local extension = ''
    if symbols.gHelixUtilityDescriptor then
        local utility = raw==0x521f and 1 or raw==0x523f and 2 or raw==0x525f and 3 or 0
        local care = nil
        local descriptor = symbols.gHelixCareDescriptor
        if descriptor and emu:read16(descriptor)==1 then
            care = 0
            if raw==0x527f or raw==0x52bf then utility=2 end
            if raw==0x529f or raw==0x52df then utility=3 end
            if raw==0x527f or raw==0x529f then care=1 end
            if raw==0x52bf or raw==0x52df then care=2 end
        end
        extension = string.format(',"utility":%u,"view_utility":%u',utility,emu:read16(view+10))
        if care then
            extension = extension..string.format(',"care":%u,"view_care":%u',care,emu:read16(view+12))
        end
        local grid = symbols.gBackupMapLayout
        if grid and emu:read8(save+4)==75 and emu:read8(save+5)==0 then
            local width,height,data = emu:read32(grid),emu:read32(grid+4),emu:read32(grid+8)
            if width==47 and height==42 and data>=0x02000000 and data<0x02040000 then
                extension = extension..string.format(',"utility_tiles":[%u,%u]',
                    emu:read16(data+2*(15+width*15)),emu:read16(data+2*(13+width*28)))
            end
        end
    end
    return string.format('{"raw":%u,"flags":%u,"view_raw":%u,"state":%u,"phase":%u,"inspection":%u,"recipe":%u%s}',
        raw,raw&15,emu:read16(view),emu:read16(view+2),emu:read16(view+4),emu:read16(view+6),emu:read16(view+8),extension)
end
local function helixQuestSnapshot()
    local layout, view = symbols.gHelixQuestSaveLayout, symbols.gHelixQuestView
    local save = readSymbol('gSaveBlock1Ptr',4)
    if not layout or not view or save<0x02000000 or save>=0x02040000 then return 'null' end
    local firstFlag = emu:read32(layout+4)
    if firstFlag~=0x20 or emu:read32(layout+8)~=2 or emu:read32(layout+12)~=2 then return 'null' end
    local raw = emu:read16(save+emu:read32(layout)+firstFlag/8)
    local fields = {'"raw":'..raw}
    for index, name in ipairs({'view_raw','stage','clues','hypothesis','method','resolution','prepared','phase','menu','inspection','recipe'}) do
        fields[#fields+1] = '"'..name..'":'..emu:read16(view+(index-1)*2)
    end
    return '{'..table.concat(fields, ',')..'}'
end
local function helixExpansionSnapshot()
    local layout, view = symbols.gHelixExpansionSaveLayout, symbols.gHelixExpansionView
    local save = readSymbol('gSaveBlock1Ptr',4)
    if not layout or not view or save<0x02000000 or save>=0x02040000 then return 'null' end
    local firstFlag = emu:read32(layout+4)
    if firstFlag~=0x30 or emu:read32(layout+8)~=2 then return 'null' end
    local fields = {'"raw":'..emu:read16(save+emu:read32(layout)+firstFlag/8)}
    for index, name in ipairs({'view_raw','stage','clues','method','resolution','prepared','phase','menu','inspection','recipe'}) do
        fields[#fields+1] = '"'..name..'":'..emu:read16(view+(index-1)*2)
    end
    return '{'..table.concat(fields, ',')..'}'
end
local function helixUniversalSnapshot()
    local layout = symbols.gHelixUniversalSaveLayout
    local save = readSymbol('gSaveBlock3Ptr',4)
    if not layout or save<0x02000000 or save>=0x02040000 then return 'null' end
    local offset, size = emu:read32(layout), emu:read32(layout+4)
    if size~=1472 or offset+size>1624 then return 'null' end
    local function view(address)
        if not address then return 'null' end
        local fields={}
        for i,name in ipairs({'status','origin','location','slot','species','count'}) do
            fields[#fields+1]='"'..name..'":'..emu:read32(address+(i-1)*4)
        end
        fields[#fields+1]='"individual_id":"'..memoryHex(address+24,16)..'"'
        fields[#fields+1]='"seed":"'..memoryHex(address+40,16)..'"'
        fields[#fields+1]='"genome":"'..memoryHex(address+56,96)..'"'
        fields[#fields+1]='"genome_crc":'..emu:read32(address+152)
        return '{'..table.concat(fields,',')..'}'
    end
    return '{"raw":"'..memoryHex(save+offset,size)..'","migration_status":'..readSymbol('gHelixUniversalMigrationStatus',4)
        ..',"migrated":'..readSymbol('gHelixUniversalMigrated',4)..',"view":'..view(symbols.gHelixUniversalView)
        ..',"encounter":'..view(symbols.gHelixUniversalEncounter)..'}'
end
local function helixLabSnapshot()
    local layout,view,mail=symbols.gHelixLabItemsSaveLayout,symbols.gHelixLabItemsView,symbols.gHelixLabMailbox
    local save=readSymbol('gSaveBlock1Ptr',4)
    if not layout or not view or not mail or save<0x02000000 or save>=0x02040000 then return 'null' end
    if emu:read32(layout+4)~=0x40 or emu:read32(layout+8)~=2 then return 'null' end
    local fields={'"raw":'..emu:read16(save+emu:read32(layout)+8)}
    for i,name in ipairs({'view_raw','stage','condition','prediction','recipe','prepared','phase','menu','inspection','medium','reader','resident'}) do
        fields[#fields+1]='"'..name..'":'..emu:read16(view+(i-1)*2)
    end
    fields[#fields+1]='"mailbox":"'..memoryHex(mail,92)..'"'
    fields[#fields+1]='"bridge_result":'..readSymbol('gHelixLabBridgeLastResult',2)
    fields[#fields+1]='"native_result":'..readSymbol('gHelixLabNativeLastResult',2)
    return '{'..table.concat(fields,',')..'}'
end
local function snapshot()
    local save = readSymbol("gSaveBlock1Ptr", 4)
    local x,y,group,map,quest,motivation = -1,-1,-1,-1,-1,-1
    if save >= 0x02000000 and save < 0x02040000 then
        x,y = emu:read16(save),emu:read16(save+2)
        group,map = emu:read8(save+4),emu:read8(save+5)
        quest = emu:read16(save+emu:read32(symbols.gAiBridgeSaveOffsets))
        motivation = emu:read16(save+emu:read32(symbols.gAiBridgeSaveOffsets+4))
    end
    local text = string.format('{"frame":%d,"command":%d,"busy":%s,"saved":%d,"x":%d,"y":%d,"group":%d,"map":%d,"quest":%d,"motivation":%d,"result":%d,"locked":%d,"request":%d,"status":%d,"script":%d,"callback2":%d}',
        emu:currentFrame(),lastId,pending and "true" or "false",saved,x,y,group,map,quest,motivation,
        readSymbol("gAiBridgeLastResult",2),readSymbol("sLockFieldControls",1),
        emu:read32(symbols.gAiBridgeMailbox+12),emu:read16(symbols.gAiBridgeMailbox+6),
        symbols.sGlobalScriptContext and emu:read32(symbols.sGlobalScriptContext+8) or 0,
        symbols.gMain and emu:read32(symbols.gMain+4) or 0)
    local tasks = {}
    if symbols.gTasks then
        for slot=0,15 do
            local task=symbols.gTasks + 40*slot
            if emu:read8(task+4) ~= 0 then tasks[#tasks+1]=tostring(emu:read32(task)) end
        end
    end
    local actions={}
    if symbols.sCurrentStartMenuActions and symbols.sNumStartMenuActions then
        for i=0,math.min(16,readSymbol("sNumStartMenuActions",1))-1 do
            actions[#actions+1]=tostring(emu:read8(symbols.sCurrentStartMenuActions+i))
        end
    end
    text=text:sub(1,-2)..',"tasks":['..table.concat(tasks,",")..'],"start_menu_cursor":'..readSymbol("sStartMenuCursorPos",1)..',"start_menu_actions":['..table.concat(actions,",")..'],"individual":'..individualSnapshot()..',"companion":'..companionSnapshot()..',"roster":'..rosterSnapshot()..',"adventure":'..adventureSnapshot()..',"combat":'..combatSnapshot()..',"presentation":{"phase":'..readSymbol("gAuroraTitlePhase",2)..',"frame":'..readSymbol("gAuroraTitleFrame",2)..'}}'
    text=text:sub(1,-2)..',"helixCrossAdmissionReleased":'..readSymbol('gHelixCrossAdmissionReleased',4)..',"helixCross":'..helixCrossSnapshot()..',"helix":'..helixSnapshot()..',"settings":'..settingsSnapshot()..',"helixPokedex":'..helixPokedexSnapshot()..',"helixRegion":'..helixRegionSnapshot()..',"helixQuest":'..helixQuestSnapshot()..'}'
    text=text:sub(1,-2)..',"helixExpansion":'..helixExpansionSnapshot()..',"helixUniversal":'..helixUniversalSnapshot()..',"helixLab":'..helixLabSnapshot()..'}'
    local interviewLayout, interviewView = symbols.gHelixInterviewSaveLayout, symbols.gHelixInterviewView
    local interviewSave = readSymbol('gSaveBlock3Ptr',4)
    if interviewLayout and interviewView and interviewSave>=0x02000000 and interviewSave<0x02040000
        and emu:read16(interviewLayout)==1 and emu:read16(interviewLayout+4)==4 then
        local fields={'"raw":"'..memoryHex(interviewSave+emu:read16(interviewLayout+2),4)..'"'}
        for i,name in ipairs({'choice','phase','menu','pending','result'}) do
            fields[#fields+1]='"'..name..'":'..emu:read16(interviewView+(i-1)*2)
        end
        text=text:sub(1,-2)..',"helixInterview":{'..table.concat(fields,',')..'}}'
    end
    local file = assert(io.open(root.."/state.json", "w"))
    file:write(text); file:close()
end
callbackIds[#callbackIds+1] = callbacks:add("savedataUpdated", function() saved=saved+1 end)
-- mGBA 0.10.5 nested reset callbacks clear the caller's Lua binding context.
-- Keep reset handlers Lua-only; release inputs on the next normal frame.
callbackIds[#callbackIds+1] = callbacks:add("reset", function() pending=nil; resetRelease=true end)
callbackIds[#callbackIds+1] = callbacks:add("frame", function()
    if resetRelease then emu:setKeys(0); resetRelease=false end
    ticks=ticks+1
    if pending then
        pending.remaining=pending.remaining-1
        if pending.remaining <= 0 then emu:setKeys(0); pending=nil end
    end
    if ticks % 6 ~= 0 then return end
    if not pending then
        local file=io.open(root.."/command.txt","r")
        if file then
            local line=file:read("*l"); file:close()
            if line then
                local id,op,arg,n=line:match("^(%d+)|([^|]+)|([^|]*)|?(%d*)$")
                id=tonumber(id)
                if id and id>lastId then
                    lastId=id
                    if op=="press" then
                        assert(C.GBA_KEY[arg],"Unknown key")
                        emu:setKeys(1 << C.GBA_KEY[arg])
                        pending={remaining=math.min(120,math.max(1,tonumber(n) or 8))}
                    elseif op=="capture" then
                        assert(arg:match("^[%w_-]+$"),"Invalid capture name")
                        emu:screenshot(root.."/screenshots/"..arg..".png")
                    elseif op=="reset" then
                        emu:setKeys(0)
                        emu:reset()
                        -- Do not call snapshot/any native binding after nested reset.
                        return
                    elseif op=="release" then emu:setKeys(0)
                    elseif op=="disconnect" then if bridgeDisconnect then bridgeDisconnect() end
                    elseif op=="connect" then bridgeConnect()
                    elseif op=="questconnect" then
                        if dynamicHistoryConnect then dynamicHistoryConnect() end
                        if questSuccessorConnect then questSuccessorConnect() end
                        assert(questProgramConnect, "quest bridge unavailable")()
                    elseif op=="questdisconnect" then assert(questProgramDisconnect, "quest bridge unavailable")()
                    elseif op=="settingsdisconnect" then if settingsBridgeDisconnect then settingsBridgeDisconnect() end
                    elseif op=="settingsconnect" then assert(settingsBridgeConnect, "settings bridge unavailable")();
                    else error("Unknown E2E command") end
                end
            end
        end
    end
    snapshot()
end)
console:log("E2E control ready: "..root)
