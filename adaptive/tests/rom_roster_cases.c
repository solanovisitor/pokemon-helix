static void prepare(void)
{
    reset();
    CreateAuthoredCompanion(0, TRUE);
    gParties[0][0].experience = 343;
    gParties[0][0].level = 7;
    gSpecialVar_0x8005 = AURORA_ROSTER_CHILD;
    CancelAuroraRosterEdit();
}

static void readExtension(struct AuroraRosterExtension *record)
{
    memcpy(record, save.pokedex.filler + 76, sizeof(*record));
    assert(AuroraRosterValidateExtension(record));
}

int main(void)
{
    struct AuroraRosterExtension record;
    struct Pokemon original, child, full[PARTY_SIZE];
    u8 saved[104], originalRecord[76], corrupted[104];
    assert(sizeof(record) == 28);
    prepare();
    original = gParties[0][0];
    memcpy(originalRecord, save.pokedex.filler, 76);
    memcpy(saved, save.pokedex.filler, 104);
    GetAuroraRosterState();
    assert(gSpecialVar_Result == 0 && memcmp(saved, save.pokedex.filler, 104) == 0);
    GetAuroraRosterAge(); assert(gSpecialVar_Result == 5);
    // Native adoption also enforces maturation; refusal cannot migrate a v1 save.
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 12 && created == 1);
    assert(memcmp(saved, save.pokedex.filler, 104) == 0);
    for (u32 day = 0; day < 7; day++) RestAuroraRoster();
    memcpy(saved, save.pokedex.filler, 104);
    // A full party cannot change the migrated record or either Pokemon.
    for (u32 i = 1; i < PARTY_SIZE; i++) gParties[0][i].box.species = 1;
    memcpy(full, gParties[0], sizeof(full));
    AdoptAuroraRosterChild();
    assert(gSpecialVar_Result == 7 && created == 1);
    assert(memcmp(saved, save.pokedex.filler, 104) == 0);
    assert(memcmp(full, gParties[0], sizeof(full)) == 0);
    for (u32 i = 1; i < PARTY_SIZE; i++) memset(&gParties[0][i], 0, sizeof(struct Pokemon));
    assert(birthCalls == 1); AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 1 && created == 2 && gSpecialVar_0x8004 == 1 && birthCalls == 2);
    assert(memcmp(originalRecord, save.pokedex.filler, 76) == 0);
    assert(memcmp(&original, &gParties[0][0], sizeof(original)) == 0);
    assert(gParties[0][1].box.species == AURORA_CHILD_SPECIES);
    assert(gParties[0][1].box.personality == AURORA_CHILD_PERSONALITY);
    assert(strcmp((const char *)gParties[0][1].nickname, "RIPPLE") == 0);
    assert(AuroraIndividualReadState(save.pokedex.filler, 104) == AURORA_INDIVIDUAL_PRESENT);
    readExtension(&record); assert(record.flags == 1 && !record.childDays && record.originalDays == 7);
    GetAuroraRosterSignal(); assert(!gSpecialVar_Result && !gSpecialVar_0x8007); // Immature child cannot resolve clues.
    gSpecialVar_0x8005 = 0xffff; GetAuroraRosterState(); assert(gSpecialVar_Result == 4);
    GetAuroraRosterAge(); assert(gSpecialVar_Result == 5);
    gSpecialVar_0x8005 = AURORA_ROSTER_CHILD;
    gSpecialVar_0x8006 = 0xffff; PreviewAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    // Every persisted byte is protected by a CRC and identity/schema checks.
    memcpy(saved, save.pokedex.filler, 104);
    for (u32 i = 0; i < 104; i++) {
        memcpy(corrupted, saved, 104); corrupted[i] ^= 1;
        assert(AuroraIndividualReadState(corrupted, 104) == AURORA_INDIVIDUAL_UNSUPPORTED);
    }
    for (u32 i = 0; i < 28; i++) {
        if (i >= 8 && i < 12) continue; // Legal observed-day values.
        if (i >= 24) continue; // CRC will be recomputed below.
        memcpy(&record, saved + 76, 28); ((u8 *)&record)[i] = 0xff;
        record.crc = AuroraIndividualCrc32((const u8 *)&record, 24);
        assert(!AuroraRosterValidateExtension(&record));
    }
    for (u32 i = 0; i < 8; i++) AdoptAuroraRosterChild();
    assert(birthCalls == 2);
    assert(created == 2);
    // Age is explicitly observed days; rest touches no Pokemon data/XP.
    child = gParties[0][1];
    for (u32 day = 1; day <= 7; day++) {
        RestAuroraRoster(); assert(gSpecialVar_Result == 8);
        GetAuroraRosterAge();
        assert(gSpecialVar_0x8007 == day && gSpecialVar_0x8008 == (day >= 7));
        assert(gSpecialVar_Result == (day < 3 ? 0 : day < 7 ? 1 : 2));
        assert(memcmp(&original, &gParties[0][0], sizeof(original)) == 0);
        assert(memcmp(&child, &gParties[0][1], sizeof(child)) == 0);
    }
    readExtension(&record); assert(record.originalDays == 14 && record.childDays == 7);
    record.childDays = record.originalDays = 0xffff; CommitRoster(&record);
    RestAuroraRoster(); readExtension(&record); assert(record.childDays == 0xffff && record.originalDays == 0xffff);
    // No edits without a matching, unconsumed preview; cancellation is inert.
    memcpy(saved, save.pokedex.filler, 104);
    gSpecialVar_0x8006 = AURORA_ROSTER_EDIT_SOMATIC;
    CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 5 && memcmp(saved, save.pokedex.filler, 104) == 0);
    PreviewAuroraRosterEdit(); assert(gSpecialVar_Result == 9);
    assert(memcmp(saved, save.pokedex.filler, 104) == 0 && memcmp(&child, &gParties[0][1], sizeof(child)) == 0);
    CancelAuroraRosterEdit(); CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    PreviewAuroraRosterEdit(); gSpecialVar_0x8006 = AURORA_ROSTER_EDIT_GERMLINE;
    CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    gSpecialVar_0x8006 = AURORA_ROSTER_EDIT_SOMATIC;
    PreviewAuroraRosterEdit(); RestAuroraRoster(); CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    PreviewAuroraRosterEdit(); CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 10);
    readExtension(&record); assert(record.phenotypeRevision == 1 && record.genotypeRevision == 0);
    child.box.species = AURORA_CHILD_EDITED_SPECIES;
    assert(memcmp(&child, &gParties[0][1], sizeof(child)) == 0);
    assert(memcmp(originalRecord, save.pokedex.filler, 76) == 0);
    GetAuroraRosterSignal(); assert(gSpecialVar_0x8007 == AURORA_CHILD_SIGNAL_EDITED);
    assert(gSpecialVar_Result == (AURORA_CHILD_SIGNAL_EDITED >= AURORA_ROSTER_SIGNAL_THRESHOLD));
    gParties[0][1].hp = 0; GetAuroraRosterSignal(); assert(!gSpecialVar_Result && !gSpecialVar_0x8007);
    gParties[0][1] = child;
    PreviewAuroraRosterEdit(); assert(gSpecialVar_Result == 11);
    gSpecialVar_0x8006 = AURORA_ROSTER_EDIT_GERMLINE;
    PreviewAuroraRosterEdit(); CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 10);
    readExtension(&record); assert(record.phenotypeRevision == 1 && record.genotypeRevision == 1);
    assert(memcmp(&child, &gParties[0][1], sizeof(child)) == 0);
    CommitAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    PreviewAuroraRosterEdit(); assert(gSpecialVar_Result == 11);
    // Ordinary byte reload retains identity/revisions/age and native stats.
    memcpy(saved, save.pokedex.filler, 104); memset(save.pokedex.filler, 0, 104);
    memcpy(save.pokedex.filler, saved, 104); CancelAuroraRosterEdit();
    GetAuroraRosterState(); assert(gSpecialVar_Result == 1);
    GetAuroraRosterAge(); assert(gSpecialVar_Result == 2 && gSpecialVar_0x8009 == 1 && gSpecialVar_0x800A == 1);
    // A duplicate recognized native identity is rejected; PC still counts.
    storage[13][29] = child.box;
    GetAuroraRosterState(); assert(gSpecialVar_Result == 4);
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 4 && created == 2);
    memset(&gParties[0][1], 0, sizeof(child));
    GetAuroraRosterState(); assert(gSpecialVar_Result == 2 && gSpecialVar_0x8004 == 0xffff);
    GetAuroraRosterSignal(); assert(!gSpecialVar_Result && !gSpecialVar_0x8007);
    PreviewAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 2 && created == 2);
    memset(storage, 0, sizeof(storage));
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 3 && created == 2);
    assert(memcmp(saved, save.pokedex.filler, 104) == 0);
    // Recognized unissued native PC mon migrates once without minting a copy.
    prepare(); storage[0][0] = child.box; storage[0][0].species = AURORA_CHILD_SPECIES;
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 2 && created == 1);
    readExtension(&record); assert(record.flags == 1);
    // Unknown/corrupt extensions and mismatched variants cannot be overwritten.
    save.pokedex.filler[80] = 0xff; memcpy(saved, save.pokedex.filler, 104);
    RestAuroraRoster(); assert(gSpecialVar_Result == 5 && memcmp(saved, save.pokedex.filler, 104) == 0);
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 5 && created == 1);
    prepare(); storage[0][0] = child.box;
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 4 && created == 1);
    prepare(); storage[0][0] = child.box; storage[0][0].species = AURORA_CHILD_SPECIES; storage[0][0].egg = true;
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 4 && created == 1);
    // Production native getters mutate a bad checksum into an egg. Registry
    // reads and capacity checks must only call them on copies, never unrelated
    // saved Pokemon or even the invalid matching candidate being rejected.
    prepare();
    for (u32 day = 0; day < 7; day++) RestAuroraRoster();
    storage[7][11] = (struct BoxPokemon){11, 22, 1, false, false, true};
    struct BoxPokemon corruptOther = storage[7][11];
    gParties[0][1].box = corruptOther;
    GetAuroraRosterState(); assert(gSpecialVar_Result == 0);
    assert(memcmp(&corruptOther, &storage[7][11], sizeof(corruptOther)) == 0);
    memcpy(saved, save.pokedex.filler, 104);
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 5 && created == 1);
    assert(memcmp(saved, save.pokedex.filler, 104) == 0);
    assert(memcmp(&corruptOther, &gParties[0][1].box, sizeof(corruptOther)) == 0);
    assert(memcmp(&corruptOther, &storage[7][11], sizeof(corruptOther)) == 0);
    gParties[0][1].box.checksum_bad = false;
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 1 && gSpecialVar_0x8004 == 2);
    assert(memcmp(&corruptOther, &storage[7][11], sizeof(corruptOther)) == 0);
    gParties[0][2].box.checksum_bad = true;
    struct BoxPokemon corruptChild = gParties[0][2].box;
    memcpy(saved, save.pokedex.filler, 104);
    GetAuroraRosterState(); assert(gSpecialVar_Result == 4);
    gSpecialVar_0x8006 = AURORA_ROSTER_EDIT_SOMATIC;
    PreviewAuroraRosterEdit(); assert(gSpecialVar_Result == 5);
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 4 && created == 2);
    assert(memcmp(&corruptChild, &gParties[0][2].box, sizeof(corruptChild)) == 0);
    assert(memcmp(saved, save.pokedex.filler, 104) == 0);
    gParties[0][0].box.checksum_bad = true;
    struct BoxPokemon corruptOriginal = gParties[0][0].box;
    GetAuroraIndividualPartyState(); assert(gSpecialVar_Result == AURORA_INDIVIDUAL_MISSING);
    assert(memcmp(&corruptOriginal, &gParties[0][0].box, sizeof(corruptOriginal)) == 0);
    prepare();
    for (u32 day = 0; day < 7; day++) RestAuroraRoster();
    storage[7][11] = corruptChild;
    AdoptAuroraRosterChild(); assert(gSpecialVar_Result == 4 && created == 1);
    assert(memcmp(&corruptChild, &storage[7][11], sizeof(corruptChild)) == 0);
    puts("roster migration, identity, age, edits, corruption and reload passed");
    return 0;
}
