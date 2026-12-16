/* Compiled after the actual genesis and signal sources, under UBSan. */
static void ResetSignal(void)
{
    memset(&save1, 0, sizeof(save1));
    memset(gParties, 0, sizeof(gParties));
    memset(storage, 0, sizeof(storage));
    memset(flags, 0, sizeof(flags));
    memset(save1.before, 0xAC, sizeof(save1.before));
    memset(save1.after, 0xBD, sizeof(save1.after));
}

struct SignalSnapshot
{
    u32 birthCalls;
    struct SaveBlock1 save;
    struct Pokemon parties[2][PARTY_SIZE];
    struct BoxPokemon boxes[TOTAL_BOXES_COUNT][IN_BOX_COUNT];
    bool flags[256];
};

static void TakeSignalSnapshot(struct SignalSnapshot *snapshot)
{
    snapshot->birthCalls = birthCalls;
    snapshot->save = save1;
    memcpy(snapshot->parties, gParties, sizeof(gParties));
    memcpy(snapshot->boxes, storage, sizeof(storage));
    memcpy(snapshot->flags, flags, sizeof(flags));
}

static void AssertSignalSnapshot(const struct SignalSnapshot *snapshot)
{
    assert(snapshot->birthCalls == birthCalls);
    assert(memcmp(&snapshot->save, &save1, sizeof(save1)) == 0);
    assert(memcmp(snapshot->parties, gParties, sizeof(gParties)) == 0);
    assert(memcmp(snapshot->boxes, storage, sizeof(storage)) == 0);
    assert(memcmp(snapshot->flags, flags, sizeof(flags)) == 0);
}

static void CheckSignal(u16 expected, const struct BoxPokemon *wanted)
{
    struct SignalSnapshot snapshot;
    struct BoxPokemon out, empty = {0};
    TakeSignalSnapshot(&snapshot);
    for (u32 attempt = 0; attempt < 2; attempt++)
    {
        memset(&out, 0xD7, sizeof(out));
        assert(HelixSignalInspect(&out) == expected);
        assert(memcmp(&out, wanted ? wanted : &empty, sizeof(out)) == 0);
        gSpecialVar_0x8009 = 999;
        GetHelixSignalReady();
        assert(gSpecialVar_Result == expected);
        assert(gSpecialVar_0x8009 == (wanted ? wanted->species : 0));
        AssertSignalSnapshot(&snapshot);
    }
}

static void CheckSignalPages(u16 expected)
{
    struct SignalSnapshot snapshot;
    TakeSignalSnapshot(&snapshot);
    for (u16 language = 0; language < 3; language++)
    {
        gHelixSettingsView.language = language;
        for (u16 page = 0; page < 15; page++)
        {
            gSpecialVar_0x8004 = page == 14 ? 65535 : page;
            gSpecialVar_0x8009 = 999;
            memset(gStringVar1, 'X', sizeof(gStringVar1));
            memset(gStringVar4, 'X', sizeof(gStringVar4));
            BufferHelixSignalPage();
            assert(gSpecialVar_Result == expected);
            assert(strlen((const char *)gStringVar4) > 0);
            assert(strstr((const char *)gStringVar4, "{STR_VAR") == NULL);
            if (expected == HELIX_SIGNAL_READY || expected == HELIX_SIGNAL_BOXED || expected == HELIX_SIGNAL_FAINTED)
            {
                assert(!strcmp((const char *)gStringVar1, "ABCDEFGHIJ"));
                assert(gSpecialVar_0x8009 == SPECIES_HELIX_FOUNDER_ONE || gSpecialVar_0x8009 == SPECIES_HELIX_FOUNDER_TWO);
            }
            else
            {
                assert(gStringVar1[0] == EOS);
                assert(gSpecialVar_0x8009 == 0);
            }
            if (page == 4)
                assert(strstr((const char *)gStringVar4, language == 1 ? "Duas piscadas" : "Two flashes"));
            if (page == 10)
            {
                const char *memory = save1.vars[VAR_SIGNAL_MOTIVATION] == SIGNAL_MOTIVATION_VILLAGE
                    ? (language == 1 ? "ajudar a vila" : "help our town")
                    : (language == 1 ? "curiosidade" : "curiosity");
                assert(strstr((const char *)gStringVar4, memory));
            }
            if (page == 12 && expected == HELIX_SIGNAL_BOXED)
                assert(strstr((const char *)gStringVar4, language == 1 ? "descansa no PC" : "resting in the PC"));
            if (page == 12 && expected == HELIX_SIGNAL_FAINTED)
                assert(strstr((const char *)gStringVar4, language == 1 ? "precisa descansar" : "needs a rest"));
            if (page == 12 && expected == HELIX_SIGNAL_MISSING)
                assert(strstr((const char *)gStringVar4, language == 1 ? "Confira no laboratório HELIX" : "Please check at the HELIX lab"));
            if (page == 12 && expected == HELIX_SIGNAL_PENDING)
                assert(strstr((const char *)gStringVar4, language == 1 ? "a nascer" : "companion hatch"));
            AssertSignalSnapshot(&snapshot);
        }
    }
}

static void CheckSignalRoute(u16 expected)
{
    struct SignalSnapshot snapshot;
    TakeSignalSnapshot(&snapshot);
    GetHelixSignalRoute();
    assert(gSpecialVar_Result == expected);
    AssertSignalSnapshot(&snapshot);
}

#if HELIX_GENESIS_ENABLED
static void PrepareSignalFounder(u16 recipe)
{
    ResetSignal();
    HelixGenesisNewGame();
    gSpecialVar_0x8004 = 2;
    SetHelixGenesisSoul();
    gSpecialVar_0x8004 = recipe;
    SelectHelixGenesisRecipe();
    PrepareHelixGenesis();
    IncubateHelixGenesis();
    AdmitHelixGenesis();
    assert(gSpecialVar_Result == 1);
    // Retained progression and nickname must survive every observation. Tests
    // deliberately differ from package creation-time XP, moves and nickname.
    gParties[0][0].box.xp = recipe == 1 ? 999999 : 217;
    strcpy((char *)gParties[0][0].box.nickname, "ABCDEFGHIJ");
    gParties[0][0].moves[0] = 99;
    gParties[0][0].hp = 1;
    save1.vars[VAR_SIGNAL_QUEST_STATE] = 1;
}

static struct BoxPokemon *SignalSlot(u32 position)
{
    if (position < PARTY_SIZE) return &gParties[0][position].box;
    position -= PARTY_SIZE;
    return &storage[position / IN_BOX_COUNT][position % IN_BOX_COUNT];
}

int main(void)
{
    const u32 capacity = PARTY_SIZE + TOTAL_BOXES_COUNT * IN_BOX_COUNT;
    struct Pokemon founder, other, rival;
    struct HelixGenesisRecord record;
    ResetSignal();
    CheckSignalRoute(0); // Empty legacy records keep the previous authored route.
    CheckSignal(HELIX_SIGNAL_INVALID, NULL);
    CheckSignalPages(HELIX_SIGNAL_INVALID);
    HelixGenesisNewGame();
    for (u32 stage = 1; stage <= 5; stage++)
    {
        CheckSignalRoute(2); // Pending Helix projects cannot use the legacy gate.
        CheckSignal(HELIX_SIGNAL_PENDING, NULL);
        CheckSignalPages(HELIX_SIGNAL_PENDING);
        if (stage == 1) { gSpecialVar_0x8004 = 1; SetHelixGenesisSoul(); }
        if (stage == 2) { gSpecialVar_0x8004 = 1; SelectHelixGenesisRecipe(); }
        if (stage == 3) PrepareHelixGenesis();
        if (stage == 4) IncubateHelixGenesis();
    }

    for (u16 recipe = 1; recipe <= 2; recipe++)
    {
        PrepareSignalFounder(recipe);
        founder = gParties[0][0];
        CreateIndividual(&other, recipe == 1 ? 1 : 0);
        CreateIndividual(&rival, 2);
        CheckSignalRoute(1);
        save1.vars[VAR_SIGNAL_MOTIVATION] = 1;
        CheckSignalPages(HELIX_SIGNAL_READY);
        save1.vars[VAR_SIGNAL_MOTIVATION] = SIGNAL_MOTIVATION_VILLAGE;
        CheckSignalPages(HELIX_SIGNAL_READY);
        memset(gParties, 0, sizeof(gParties));
        CheckSignal(HELIX_SIGNAL_MISSING, NULL);
        CheckSignalPages(HELIX_SIGNAL_MISSING);
        // Any healthy unrelated party member is insufficient. Readiness binds
        // the exact born founder, whether it is first or last in the party.
        for (u32 slot = 0; slot < PARTY_SIZE; slot++)
        {
            for (u32 i = 0; i < PARTY_SIZE; i++)
            {
                gParties[0][i].box.species = 1;
                gParties[0][i].box.personality = 123 + i;
                gParties[0][i].hp = 25;
            }
            gParties[0][slot] = founder;
            CheckSignal(HELIX_SIGNAL_READY, &founder.box);
            gParties[0][slot].hp = 0;
            CheckSignal(HELIX_SIGNAL_FAINTED, &founder.box);
            CheckSignalPages(HELIX_SIGNAL_FAINTED);
            memset(gParties, 0, sizeof(gParties));
        }
        // All 420 PC positions remain boxed, including when a healthy ordinary
        // Pokemon is available. Inspection never withdraws or recreates it.
        gParties[0][0].box.species = 1;
        gParties[0][0].hp = 25;
        for (u32 position = PARTY_SIZE; position < capacity; position++)
        {
            struct BoxPokemon *slot = SignalSlot(position);
            *slot = founder.box;
            CheckSignal(HELIX_SIGNAL_BOXED, &founder.box);
            memset(slot, 0, sizeof(*slot));
        }
        storage[13][29] = founder.box;
        CheckSignalPages(HELIX_SIGNAL_BOXED);
        memset(storage, 0, sizeof(storage));
        memset(gParties, 0, sizeof(gParties));

        // A valid founder never hides a later conflicting reserved identity.
        // Production checksum inspection operates on copies: the fake engine
        // models Emerald's corruption reads that otherwise mutate bad-egg bits.
        for (u32 position = 0; position < capacity; position++)
        {
            struct BoxPokemon *slot = SignalSlot(position);
            struct BoxPokemon *anchor = SignalSlot(position == 0 ? capacity - 1 : 0);
            *anchor = founder.box;
            for (u32 fault = 0; fault < 10; fault++)
            {
                *slot = founder.box;
                switch (fault)
                {
                case 0: slot->otId++; break;
                case 1: slot->personality++; break;
                case 2: slot->species = 1; break;
                case 3: slot->egg = true; break;
                case 4: slot->bad = true; break;
                case 5: slot->corrupt = true; break;
                case 6: *slot = other.box; break;
                case 7: *slot = rival.box; break;
                case 8: break; // Exact duplicate is also invalid.
                case 9: slot->species = SPECIES_NONE; break;
                }
                CheckSignal(HELIX_SIGNAL_INVALID, NULL);
            }
            memset(slot, 0, sizeof(*slot));
            memset(anchor, 0, sizeof(*anchor));
        }
        gParties[0][5] = founder;
        for (u32 offset = 0; offset < sizeof(save1.filler1); offset++)
        {
            save1.filler1[offset] ^= 1;
            CheckSignalRoute(2); // Damaged data cannot fall through to legacy.
            CheckSignal(HELIX_SIGNAL_INVALID, NULL);
            CheckSignalPages(HELIX_SIGNAL_INVALID);
            save1.filler1[offset] ^= 1;
        }
        ReadRecord(&record);
        record.packageHash[31] ^= 1;
        WriteRecord(&record); // Recomputed CRC does not authorize another package.
        CheckSignalRoute(2);
        CheckSignal(HELIX_SIGNAL_INVALID, NULL);
    }
    return 0;
}
#else
int main(void)
{
    ResetSignal();
    CheckSignalRoute(0);
    CheckSignal(HELIX_SIGNAL_INVALID, NULL);
    CheckSignalPages(HELIX_SIGNAL_INVALID);
    memset(&save1, 0xD7, sizeof(save1));
    memset(gParties, 0x27, sizeof(gParties));
    memset(storage, 0x48, sizeof(storage));
    CheckSignalRoute(2);
    CheckSignal(HELIX_SIGNAL_INVALID, NULL);
    CheckSignalPages(HELIX_SIGNAL_INVALID);
    return 0;
}
#endif
