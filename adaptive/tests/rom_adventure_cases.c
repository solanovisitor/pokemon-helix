static void prepareAdventure(void)
{
    struct AuroraIndividualRecord original = {0};
    reset();
    memset(&save1, 0, sizeof(save1));
    sAdventureBattleArmed = FALSE;
    original.magic = AURORA_INDIVIDUAL_MAGIC;
    original.version = AURORA_INDIVIDUAL_VERSION;
    original.flags = AURORA_INDIVIDUAL_ISSUED;
    memcpy(original.individualId, sIndividualId, 12);
    memcpy(original.genome, sIndividualGenome, 16);
    memcpy(original.artHash, sIndividualArtHash, 32);
    original.payloadCrc = INDIVIDUAL_ART_CRC;
    original.recordCrc = AuroraIndividualCrc32((u8 *)&original, 72);
    memcpy(save.pokedex.filler, &original, 76);
    assert(AuroraIndividualReadState(save.pokedex.filler, 104) == AURORA_INDIVIDUAL_PRESENT);
}

static void writeAdventure(const struct AuroraAdventureRecord *record)
{
    const u8 *bytes = (const u8 *)record;
    for (u32 i = 0; i < 20; i++) VarSet(sAdventureVars[i], bytes[i * 2] | (bytes[i * 2 + 1] << 8));
}

int main(void)
{
    struct AuroraAdventureRecord record, changed;
    struct Pokemon pair[2];
    struct SaveBlock1 savedVars;
    u8 legacy[104];
    prepareAdventure();
    memcpy(legacy, save.pokedex.filler, 104);
    GetAuroraAdventureState(); assert(gSpecialVar_Result == AURORA_ADVENTURE_UNBOUND);
    assert(AuroraAdventureCanContinue());
    GetAuroraAdventurePartnerReady(); assert(!gSpecialVar_Result);
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result);
    for (u32 i = 0; i < 5; i++) gParties[0][i].box.species = 1;
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 7 && !created);
    memset(gParties, 0, sizeof(gParties));
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 1 && created == 2);
    assert(memcmp(legacy, save.pokedex.filler, 104) == 0);
    assert(ReadAdventure(&record) == AURORA_ADVENTURE_BOUND);
    assert(record.versionFlags == 0x103 && AuroraAdventureCanContinue());
    assert(gParties[0][0].box.species == SPECIES_AURORA_FAMILY_ONE);
    assert(gParties[0][1].box.species == SPECIES_AURORA_FAMILY_TWO);
    memcpy(pair, gParties[0], sizeof(pair));
    savedVars = save1;
    for (u32 i = 0; i < 8; i++) AdoptAuroraAdventureFamily();
    assert(created == 2 && memcmp(pair, gParties[0], sizeof(pair)) == 0);
    assert(memcmp(&savedVars, &save1, sizeof(save1)) == 0);
    for (u32 i = 0; i < 40; i++) {
        changed = record; ((u8 *)&changed)[i] ^= 1;
        assert(!AuroraAdventureValidateRecord(&changed));
        writeAdventure(&changed);
        assert(!AuroraAdventureCanContinue());
        AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 4 && created == 2);
    }
    changed = record; changed.packageHash[31] ^= 1;
    changed.crc = AuroraIndividualCrc32((u8 *)&changed, 36);
    writeAdventure(&changed); assert(!AuroraAdventureCanContinue()); // Full hash, not just first bytes.
    writeAdventure(&record);
    GetAuroraAdventurePartnerReady(); assert(gSpecialVar_Result);
    GetAuroraAdventureBattleReady(); assert(gSpecialVar_Result);
    gBattleOutcome = B_OUTCOME_WON; gBattleTypeFlags = BATTLE_TYPE_DOUBLE;
    gBattleResults.playerMon1Species = SPECIES_AURORA_FAMILY_ONE;
    gBattleResults.playerMon2Species = SPECIES_AURORA_FAMILY_TWO;
    AuroraAdventureObserveBattleEnd(&gParties[0][0], &gParties[0][1]);
    GetAuroraAdventureBattleWon(); assert(gSpecialVar_Result);
    GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result); // consumed, no repeat reward.
    gParties[0][0].hp = 0;
    GetAuroraAdventurePartnerReady(); assert(gSpecialVar_Result);
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result);
    gParties[0][0] = pair[0];
    GetAuroraAdventureBattleReady(); assert(gSpecialVar_Result);
    gBattleOutcome = 3; AuroraAdventureObserveBattleEnd(&gParties[0][0], &gParties[0][1]); GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result);
    GetAuroraAdventureBattleReady(); gBattleOutcome = B_OUTCOME_WON;
    gBattleResults.playerMon2Species = 1; AuroraAdventureObserveBattleEnd(&gParties[0][0], &gParties[0][1]); GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result);
    GetAuroraAdventureBattleReady(); gBattleResults.playerMon2Species = SPECIES_AURORA_FAMILY_TWO;
    gBattleTypeFlags = 0; AuroraAdventureObserveBattleEnd(&gParties[0][0], &gParties[0][1]); GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result);
    // PC deposit/withdraw preserves both identities; boxed partner blocks battle.
    storage[13][29] = pair[1].box; memset(&gParties[0][1], 0, sizeof(pair[1]));
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result);
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 1 && created == 2);
    gParties[0][1] = pair[1];
    GetAuroraAdventurePartnerReady(); assert(!gSpecialVar_Result); // duplicate rejected globally.
    memset(storage, 0, sizeof(storage));
    GetAuroraAdventureBattleReady(); assert(gSpecialVar_Result);
    // Corrupt matching getter mutates only its temporary inspection copy.
    gParties[0][1].box.checksum_bad = true;
    struct Pokemon damaged = gParties[0][1];
    GetAuroraAdventurePartnerReady(); assert(!gSpecialVar_Result);
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 4 && created == 2);
    assert(memcmp(&damaged, &gParties[0][1], sizeof(damaged)) == 0);
    gParties[0][1] = pair[1]; gParties[0][1].box.otId++;
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result);
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 4 && created == 2);
    // Released/traded identities remain permanently issued.
    memset(&gParties[0][1], 0, sizeof(pair[1]));
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 3 && created == 2);
    assert(memcmp(&savedVars, &save1, sizeof(save1)) == 0);
    // Permanently missing family can use its notes with a normal healthy pair.
    gParties[0][1] = pair[1];
    gParties[0][1].box.personality = 100; gParties[0][1].box.species = 1;
    GetAuroraAdventureBattleReady(); assert(gSpecialVar_Result && gAuroraAdventureRecoveryMode == 1);
    gBattleTypeFlags = BATTLE_TYPE_DOUBLE;
    gBattleResults.playerMon2Species = 1;
    AuroraAdventureObserveBattleEnd(&gParties[0][0], &gParties[0][1]);
    GetAuroraAdventureBattleWon(); assert(gSpecialVar_Result);
    GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result);
    GetAuroraAdventureBattleReady(); assert(gSpecialVar_Result);
    struct Pokemon impostor = gParties[0][1]; impostor.box.personality++;
    AuroraAdventureObserveBattleEnd(&gParties[0][0], &impostor);
    GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result); // same species is insufficient.
    GetAuroraAdventureBattleReady(); assert(gSpecialVar_Result);
    AuroraAdventureObserveBattleEnd(&gParties[0][0], &gParties[0][1]);
    gParties[0][1].box.personality++;
    GetAuroraAdventureBattleWon(); assert(!gSpecialVar_Result); // armed identity changed.
    gParties[0][1].hp = 0;
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result);
    gParties[0][1].hp = 20; gParties[0][1].box.checksum_bad = true;
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result);
    // Owned-but-boxed pair cannot enable recovery even with two substitute mons.
    gParties[0][1] = pair[1]; storage[0][0] = pair[1].box;
    gParties[0][1].box.species = 1; gParties[0][1].box.personality = 100;
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result && !gAuroraAdventureRecoveryMode);
    memset(storage, 0, sizeof(storage));
    gParties[0][1] = pair[1]; gParties[0][1].hp = 0;
    GetAuroraAdventureBattleReady(); assert(!gSpecialVar_Result && !gAuroraAdventureRecoveryMode);
    // Ordinary memory reload changes no content; native fields survive.
    gParties[0][1] = pair[1];
    memset(&save1, 0, sizeof(save1)); save1 = savedVars;
    GetAuroraAdventureState(); assert(gSpecialVar_Result == 1);
    assert(memcmp(pair, gParties[0], sizeof(pair)) == 0);
    assert(memcmp(legacy, save.pokedex.filler, 104) == 0);
    // Unbound counterfeit native appearance refuses admission, never overwrites.
    memset(&save1, 0, sizeof(save1));
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 4 && created == 2);
    // A corrupt unrelated party entry is not mutated by capacity checking.
    prepareAdventure();
    gParties[0][0].box = (struct BoxPokemon){11, 22, 1, false, false, true};
    damaged = gParties[0][0];
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 4 && created == 0);
    assert(memcmp(&damaged, &gParties[0][0], sizeof(damaged)) == 0);
    // The already-issued, edited roster-v1 extension is also byte-stable.
    prepareAdventure();
    struct AuroraRosterExtension extension = {0};
    extension.magic = AURORA_ROSTER_MAGIC;
    extension.version = AURORA_ROSTER_VERSION;
    extension.flags = AURORA_ROSTER_CHILD_ISSUED;
    extension.phenotypeRevision = extension.genotypeRevision = 1;
    extension.originalDays = 14; extension.childDays = 7;
    extension.manifestCrc = AURORA_ROSTER_MANIFEST_CRC;
    extension.crc = AuroraIndividualCrc32((u8 *)&extension, 24);
    memcpy(save.pokedex.filler + 76, &extension, 28);
    memcpy(legacy, save.pokedex.filler, 104);
    AdoptAuroraAdventureFamily(); assert(gSpecialVar_Result == 1 && created == 2);
    assert(memcmp(legacy, save.pokedex.filler, 104) == 0);
    assert(AuroraIndividualReadState(save.pokedex.filler, 104) == AURORA_INDIVIDUAL_PRESENT);
    puts("package binding, legacy bytes, corruption, retry, PC and double gates passed");
    return 0;
}
