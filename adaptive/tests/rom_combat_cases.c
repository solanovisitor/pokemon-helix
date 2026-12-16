static void resetCombat(void) {
    memset(&save,0,sizeof(save)); memset(&save1,0,sizeof(save1));
    memset(gParties,0,sizeof(gParties)); memset(storage,0,sizeof(storage));
    struct AuroraIndividualRecord original = {0};
    original.magic = AURORA_INDIVIDUAL_MAGIC;
    original.version = AURORA_INDIVIDUAL_VERSION;
    original.flags = AURORA_INDIVIDUAL_ISSUED;
    memcpy(original.individualId, sIndividualId, 12);
    memcpy(original.genome, sIndividualGenome, 16);
    memcpy(original.artHash, sIndividualArtHash, 32);
    original.payloadCrc = INDIVIDUAL_ART_CRC;
    original.recordCrc = AuroraIndividualCrc32((u8 *)&original, 72);
    memcpy(save.pokedex.filler,&original,sizeof(original));
}
static void setPredecessor(void) {
    struct AuroraAdventureRecord binding;
    memset(&binding,0,sizeof(binding));
    binding.magic=AURORA_ADVENTURE_MAGIC;
    binding.versionFlags=0x103;
    memcpy(binding.packageHash,sPredecessorPackage,32);
    binding.crc=AuroraIndividualCrc32((u8 *)&binding,36);
    for(u32 i=0;i<20;i++) VarSet(sAdventureVars[i], ((u8 *)&binding)[2*i]|(((u8 *)&binding)[2*i+1]<<8));
}
int main(void) {
    struct AuroraCombatRecord record;
    struct Pokemon wild, father, child;
    u8 legacy[104];
    resetCombat(); memcpy(legacy,save.pokedex.filler,104);
    AdoptAuroraCombatParent(); assert(gSpecialVar_Result==1);
    assert(gParties[0][0].base[0]==60 && gParties[0][0].box.xp==125);
    assert(gParties[0][1].box.species==0);
    UpdateMiscOverworldStates(); assert(ReadCombat(&record)==1 && record.flags==1);
    father=gParties[0][0];
    AdoptAuroraCombatParent(); assert(memcmp(&father,&gParties[0][0],sizeof(father))==0);
    CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==3 && gParties[0][0].box.xp==125);
    PrepareAuroraCombatEncounter(); assert(gSpecialVar_Result==1);
    wild=gParties[1][0]; assert(wild.base[0]==80);
    AuroraCombatApplyBattleTypes(&father,&gBattleMons[0]);
    AuroraCombatApplyBattleTypes(&wild,&gBattleMons[1]);
    assert(gBattleMons[0].types[1]==11 && gBattleMons[1].types[1]==15);
    assert(gAuroraCombatResolvedBattlers[0]==1 && gAuroraCombatResolvedBattlers[1]==3);
    father.box.personality++; assert(AuroraCombatBaseStat(&father,0,50)==50);
    father=gParties[0][0]; father.box.otId++; assert(AuroraCombatBaseStat(&father,0,50)==50);
    father=gParties[0][0]; father.box.checksum_bad=true;
    assert(AuroraCombatBaseStat(&father,0,50)==50 && !father.box.bad && !father.box.egg);
    gBattleOutcome=2; FinishAuroraCombatEncounter(); assert(gSpecialVar_Result==0);
    PrepareAuroraCombatEncounter(); assert(memcmp(&wild,&gParties[1][0],sizeof(wild))==0);
    gParties[0][1]=wild; gBattleOutcome=B_OUTCOME_CAUGHT;
    FinishAuroraCombatEncounter(); assert(gSpecialVar_Result==1);
    PrepareAuroraCombatEncounter(); assert(gSpecialVar_Result==0);
    // A PC transfer retains exact identity; nursery needs both present in party.
    storage[13][29]=gParties[0][1].box; memset(&gParties[0][1],0,sizeof(struct Pokemon));
    CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==3);
    gParties[0][1]=wild; memset(&storage[13][29],0,sizeof(struct BoxPokemon));
    // Full party, failed completion and retry have no XP effect.
    for(u32 i=2;i<6;i++) gParties[0][i].box.species=1;
    CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==7 && gParties[0][0].box.xp==125);
    memset(&gParties[0][2],0,sizeof(struct Pokemon));
    assert(birthCalls==0); CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==1 && birthCalls==1);
    assert(gParties[0][0].box.xp==250 && gParties[0][1].box.xp==250);
    assert(gParties[0][0].level==6 && gParties[0][1].level==6);
    assert(gParties[0][2].box.species==1577 && gParties[0][2].base[0]==70);
    child=gParties[0][2];
    assert(ReadCombat(&record)==1 && record.xpBefore[0]==125 && record.xpAfter[1]==250);
    for(u32 i=0;i<4;i++) { CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==2 && birthCalls==1); }
    // Actual shared Continue callback must not overwrite a receipt field.
    UpdateMiscOverworldStates(); assert(ReadCombat(&record)==1);
    sEncounterArmed=false; sStagingProfile=false; // offline restart clears only transient RAM
    CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==2 && gParties[0][0].box.xp==250);
    assert(memcmp(&child,&gParties[0][2],sizeof(child))==0);
    assert(memcmp(legacy,save.pokedex.filler,104)==0);
    // Every extension byte is protected; rejection never repairs or mutates it.
    for(u32 b=0;b<32;b++) {
      u16 *word=&save1.vars[sCombatVars[b/2]-0x4000], before=*word;
      *word ^= (b%2?0x100:1); assert(!AuroraCombatCanContinue()); *word=before;
    }
    // Explicit predecessor migration preserves native progress and known moves.
    resetCombat(); CreateIndividual(&gParties[0][0],0); CreateIndividual(&gParties[0][1],1);
    gParties[0][0].box.xp=729; gParties[0][0].level=9; gParties[0][0].moves[0]=999;
    setPredecessor(); assert(AuroraAdventureCanContinue());
    assert(AuroraCombatBaseStat(&gParties[0][0],0,50)==50);
    AdoptAuroraCombatParent(); assert(gSpecialVar_Result==1);
    assert(gParties[0][0].box.xp==729 && gParties[0][0].level==9 && gParties[0][0].moves[0]==999);
    assert(ReadCombat(&record)==1 && record.flags==(1|4|8|16));
    CompleteAuroraCombatBirth(); assert(gSpecialVar_Result==2 && gParties[0][0].box.xp==729);
    assert(memcmp(legacy,save.pokedex.filler,104)==0);
    puts("profiles, capture, PC, birth receipts, reload, migration and corruption passed");
}
