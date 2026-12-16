/* Independent host fixtures for production C. These do not edit real saves. */
static u16 TestRaw(void)
{
    return save1.flags[4] | ((u16)save1.flags[5] << 8);
}

static void TestSetRaw(u16 raw)
{
    save1.flags[4] = raw;
    save1.flags[5] = raw >> 8;
}

static void TestPlace(u16 role)
{
    save1.location.mapGroup = 75;
    save1.location.mapNum = role == 2 ? 2 : 0;
    targetX = 7 + (role == 1 ? 14 : role == 2 ? 6 : 18);
    targetY = 7 + (role == 1 ? 24 : 3);
    if (!role) save1.location.mapGroup = 0;
}

static void TestBegin(u16 recipe)
{
    PrepareSignalFounder(recipe);
    ClearHelixQuestPreview();
    TestSetRaw(0);
    TestPlace(1);
    // Existing care and other old variables are sentinels, never prerequisites.
    save1.vars[255] = 0x52DF;
    save1.vars[VAR_SIGNAL_QUEST_STATE] = SIGNAL_QUEST_REPORTED;
    save1.vars[245] = 0xAB19;
    save1.flags[3] = 0xA5;
    save1.flags[6] = 0x3C;
}

static u16 TestExpectedStage(u16 raw, u16 recipe)
{
    u16 clues, hypothesis, method, result;
    if (raw == 0) return 0;
    if ((raw & 0xFE00) != 0x5000) return 0xFFFF;
    clues = raw & 7;
    hypothesis = (raw >> 3) & 3;
    method = (raw >> 5) & 3;
    result = (raw >> 7) & 3;
    if (hypothesis == 3 || method == 3 || result == 3) return 0xFFFF;
    if (method && ((clues & 3) != 3 || method != recipe)) return 0xFFFF;
    if (result && !method) return 0xFFFF;
    return result ? 3 : method ? 2 : 1;
}

static void TestSnapshotAfter(const struct SignalSnapshot *before, bool wordCanChange)
{
    struct SignalSnapshot allowed = *before;
    if (wordCanChange)
    {
        allowed.save.flags[4] = save1.flags[4];
        allowed.save.flags[5] = save1.flags[5];
        for (u16 id = 0x20; id <= 0x2F; id++) allowed.flags[id] = flags[id];
    }
    AssertSignalSnapshot(&allowed);
}

static void TestAction(u16 action, u16 expected, bool wordCanChange)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    gSpecialVar_0x8006 = action;
    CommitHelixQuestAction();
    if (gSpecialVar_Result != expected)
        fprintf(stderr, "action %u expected %u got %u raw=%04x recipe=%u location=%u\n",
                action, expected, gSpecialVar_Result, TestRaw(), gHelixQuestView.recipe, QuestLocation());
    assert(gSpecialVar_Result == expected);
    TestSnapshotAfter(&before, wordCanChange);
}

static void TestRead(u16 expected)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    GetHelixQuestState();
    assert(gSpecialVar_Result == expected);
    assert(gHelixQuestView.stage == expected);
    assert(gHelixQuestView.raw == TestRaw());
    AssertSignalSnapshot(&before);
}

static void TestWords(void)
{
    for (u16 recipe = 1; recipe <= 2; recipe++)
    {
        u32 valid = 0;
        TestBegin(recipe);
        for (u32 word = 0; word < 65536; word++)
        {
            u16 expected = TestExpectedStage(word, recipe);
            TestSetRaw(word);
            TestRead(expected);
            if (expected != 0xFFFF)
            {
                valid++;
                if (word)
                {
                    assert(gHelixQuestView.clues == (word & 7));
                    assert(gHelixQuestView.hypothesis == ((word >> 3) & 3));
                    assert(gHelixQuestView.method == ((word >> 5) & 3));
                    assert(gHelixQuestView.resolution == ((word >> 7) & 3));
                }
            }
            else
            {
                TestAction(HELIX_QUEST_ACCEPT, 0, false);
                TestPlace(3);
                TestAction(HELIX_QUEST_LOCK, 0, false);
                TestPlace(1);
            }
        }
        assert(valid == 43);
    }
    assert(gHelixQuestSaveLayout[0] == offsetof(struct SaveBlock1, flags));
    assert(gHelixQuestSaveLayout[1] == 0x20 && gHelixQuestSaveLayout[2] == 2);
    assert(gHelixQuestSaveLayout[3] == 2);
    const u16 descriptor[] = {1, 0x5000, 0xFE00, 0x20, 16, 2};
    assert(!memcmp(gHelixQuestDescriptor, descriptor, sizeof(descriptor)));
    assert(sizeof(struct HelixQuestView) == 22);
}

static void TestAcceptAndClues(u16 reverse, u16 hypothesis, bool testimony)
{
    TestPlace(1);
    TestAction(HELIX_QUEST_ACCEPT, 1, true);
    assert(TestRaw() == 0x5000);
    TestAction(HELIX_QUEST_ACCEPT, 2, false);
    if (testimony) TestAction(HELIX_QUEST_GUIDE_REPORT, 1, true);
    if (hypothesis)
    {
        TestAction(hypothesis == 1 ? HELIX_QUEST_HYPOTHESIS_JOINT : HELIX_QUEST_HYPOTHESIS_MOVED, 1, true);
        assert(gHelixQuestView.method == 0 && gHelixQuestView.resolution == 0);
    }
    for (u16 visit = 0; visit < 2; visit++)
    {
        bool reference = visit == reverse;
        TestPlace(reference ? 2 : 3);
        TestAction(reference ? HELIX_QUEST_REFERENCE : HELIX_QUEST_SCRATCHES, 1, true);
        TestAction(reference ? HELIX_QUEST_REFERENCE : HELIX_QUEST_SCRATCHES, 2, false);
        if (!visit)
        {
            TestPlace(3);
            TestAction(HELIX_QUEST_PREPARE, 0, false);
        }
    }
    TestPlace(3);
}

static void TestRoutes(void)
{
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 reverse = 0; reverse <= 1; reverse++)
    for (u16 hypothesis = 0; hypothesis <= 2; hypothesis++)
    for (u16 result = 1; result <= 2; result++)
    {
        struct SignalSnapshot before;
        TestBegin(recipe);
        // Prior research/utility/care completion is deliberately absent here.
        save1.vars[255] = 0;
        save1.vars[VAR_SIGNAL_QUEST_STATE] = 0;
        TestAcceptAndClues(reverse, hypothesis, hypothesis == 2);
        TestAction(HELIX_QUEST_OBSERVE, 0, false);
        TestAction(HELIX_QUEST_LOCK, 0, false);
        TestAction(HELIX_QUEST_SPLIT, 0, false);
        TestAction(HELIX_QUEST_PREPARE, 1, false);
        assert(gHelixQuestView.prepared == recipe);
        assert(gHelixQuestView.method == 0);
        TakeSignalSnapshot(&before);
        ClearHelixQuestPreview(); // cancel / leave / runtime restart
        AssertSignalSnapshot(&before);
        TestAction(HELIX_QUEST_OBSERVE, 0, false);
        TestAction(HELIX_QUEST_PREPARE, 1, false);
        TestAction(HELIX_QUEST_OBSERVE, 1, true);
        assert(gHelixQuestView.method == recipe && gHelixQuestView.stage == 2);
        assert(gHelixQuestView.hypothesis == hypothesis);
        assert(gHelixQuestView.prepared == 0 && !gHelixQuestView.resolution);
        TakeSignalSnapshot(&before);
        ClearHelixQuestPreview();
        AssertSignalSnapshot(&before);
        TestRead(2);
        TestPlace(1);
        TestAction(HELIX_QUEST_HYPOTHESIS_JOINT, 0, false);
        TestPlace(3);
        TestAction(result == 1 ? HELIX_QUEST_LOCK : HELIX_QUEST_SPLIT, 1, true);
        assert(gHelixQuestView.stage == 3 && gHelixQuestView.resolution == result);
        TestAction(result == 1 ? HELIX_QUEST_LOCK : HELIX_QUEST_SPLIT, 2, false);
        TestAction(result == 1 ? HELIX_QUEST_SPLIT : HELIX_QUEST_LOCK, 0, false);
        TestAction(HELIX_QUEST_SCRATCHES, 2, false);
        TestPlace(1);
        TestAction(HELIX_QUEST_GUIDE_REPORT, 2, false);
        TestAction(HELIX_QUEST_ACCEPT, 2, false);
        TakeSignalSnapshot(&before);
        GetHelixCrossState(); assert(gSpecialVar_Result == 9);
        AdmitHelixCross(); assert(gSpecialVar_Result == 9);
        AssertSignalSnapshot(&before);
        assert(save1.vars[255] == 0 && save1.vars[VAR_SIGNAL_QUEST_STATE] == 0);
    }
}

static void TestUnavailable(u16 fault)
{
    switch (fault)
    {
    case 0: gParties[0][0].hp = 0; break;
    case 1: storage[13][29] = gParties[0][0].box; memset(gParties, 0, sizeof(gParties)); break;
    case 2: memset(gParties, 0, sizeof(gParties)); break;
    case 3: gParties[0][0].box.corrupt = true; break;
    case 4: gParties[0][1] = gParties[0][0]; break;
    case 5: gParties[0][0].box.otId++; break;
    case 6: gParties[0][0].box.personality++; break;
    case 7: gParties[0][0].box.egg = true; break;
    case 8: gParties[0][0].box.species = 1; break;
    default: assert(false);
    }
}

static void TestGuards(void)
{
    for (u16 recipe = 1; recipe <= 2; recipe++)
    {
        TestBegin(recipe);
        // Pre-acceptance exploration is read-only, and never creates notes.
        for (u16 action = 2; action <= 4; action++)
        {
            TestPlace(action == 2 ? 3 : action == 3 ? 2 : 1);
            TestAction(action, 2, false);
            assert(TestRaw() == 0);
        }
        for (u16 action = 1; action <= 10; action++)
        {
            TestPlace(0);
            TestAction(action, 0, false);
        }
        TestPlace(3);
        TestAction(HELIX_QUEST_PREPARE, 0, false);
        TestAction(HELIX_QUEST_LOCK, 0, false);
        for (u16 fault = 0; fault < 9; fault++)
        {
            struct Pokemon original;
            TestBegin(recipe);
            original = gParties[0][0];
            TestUnavailable(fault);
            TestPlace(1);
            TestAction(HELIX_QUEST_ACCEPT, 1, true);
            TestAction(HELIX_QUEST_GUIDE_REPORT, 1, true);
            TestPlace(2); TestAction(HELIX_QUEST_REFERENCE, 1, true);
            TestPlace(3); TestAction(HELIX_QUEST_SCRATCHES, 1, true);
            TestAction(HELIX_QUEST_PREPARE, 0, false);
            TestAction(HELIX_QUEST_OBSERVE, 0, false);
            memset(gParties, 0, sizeof(gParties)); memset(storage, 0, sizeof(storage));
            gParties[0][0] = original;
            TestAction(HELIX_QUEST_PREPARE, 1, false);
            TestUnavailable(fault);
            TestAction(HELIX_QUEST_OBSERVE, 0, false);
            memset(gParties, 0, sizeof(gParties)); memset(storage, 0, sizeof(storage));
            gParties[0][0] = original;
            TestAction(HELIX_QUEST_OBSERVE, 0, false); // failed request discards hold
            TestAction(HELIX_QUEST_PREPARE, 1, false);
            TestAction(HELIX_QUEST_OBSERVE, 1, true);
            TestUnavailable(fault);
            TestAction(HELIX_QUEST_LOCK, 0, false);
            TestAction(HELIX_QUEST_SPLIT, 0, false);
            TestRead(2); // notes are readable when the founder is unavailable
        }
        TestBegin(recipe);
        TestAcceptAndClues(0, 0, false);
        for (u16 role = 0; role <= 2; role++)
        {
            TestPlace(3);
            TestAction(HELIX_QUEST_PREPARE, 1, false);
            TestPlace(role);
            GetHelixQuestState();
            assert(gHelixQuestView.prepared == 0);
            TestAction(HELIX_QUEST_OBSERVE, 0, false);
            TestPlace(3);
            TestAction(HELIX_QUEST_OBSERVE, 0, false);
        }
        TestPlace(3);
        TestAction(HELIX_QUEST_PREPARE, 1, false);
        TestAction(65535, 0, false);
        TestAction(HELIX_QUEST_OBSERVE, 0, false);
        TestAction(0, 0, false);
        // The other village sign, wrong map group/number and adjacent targets
        // cannot reuse the northern device's command authority.
        for (u16 fault = 0; fault < 5; fault++)
        {
            TestPlace(3);
            if (fault == 0) targetY = 23 + 7;
            if (fault == 1) save1.location.mapGroup = 0;
            if (fault == 2) save1.location.mapNum = 1;
            if (fault == 3) targetX++;
            if (fault == 4) targetY--;
            GetHelixQuestLocation(); assert(gSpecialVar_Result == 0);
            TestAction(HELIX_QUEST_PREPARE, 0, false);
            TestAction(HELIX_QUEST_SCRATCHES, 0, false);
        }
    }
}

static void TestDisplay(void)
{
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 language = 0; language <= 2; language++)
    {
        struct SignalSnapshot before;
        const u16 menuCounts[] = {1, 4, 4, 6, 2, 3, 3, 1};
        TestBegin(recipe);
        gHelixSettingsView.language = language;
        for (u16 phase = 0; phase < 4; phase++)
        {
            if (phase == 1) TestAcceptAndClues(0, 2, true);
            if (phase == 2)
            {
                TestAction(HELIX_QUEST_PREPARE, 1, false);
                TestAction(HELIX_QUEST_OBSERVE, 1, true);
            }
            if (phase == 3) TestAction(HELIX_QUEST_SPLIT, 1, true);
            TakeSignalSnapshot(&before);
            for (u16 page = 0; page <= 30; page++)
            {
                gSpecialVar_0x8005 = page;
                memset(gStringVar4, 0xD7, sizeof(gStringVar4));
                BufferHelixQuestText();
                assert(strlen((const char *)gStringVar4) > 0);
                assert(strlen((const char *)gStringVar4) < sizeof(gStringVar4));
                AssertSignalSnapshot(&before);
                if (page == HELIX_QUEST_PAGE_NOTES)
                {
                    const char *text = (const char *)gStringVar4;
                    if (!phase) assert(strstr(text, language == 1 ? "Fato:" : "Fact:") == NULL);
                    if (phase >= 2)
                    {
                        assert(strstr(text, language == 1 ? "Fato:" : "Fact:") != NULL);
                        assert(strstr(text, language == 1 ? "Ideia:" : "Guess:") != NULL);
                    }
                }
            }
            for (u16 menu = 0; menu <= 7; menu++)
            {
                gSpecialVar_0x8007 = menu;
                u16 draws = testMenuDraws;
                ShowHelixQuestMenu();
                assert(testMenuDraws == draws + 1);
                assert(testMenuSize == menuCounts[menu] && testMenuDefault == 0);
                assert(gSpecialVar_Result == 255); // waits for native player input
                for (u16 option = 0; option < testMenuSize; option++)
                    assert(testMenuActions[option].text && strlen((const char *)testMenuActions[option].text));
                AssertSignalSnapshot(&before);
            }
        }
    }
}

static void TestScript(u16 entry, const u16 *answers, u16 count, u16 raw,
                       u16 effects, u16 menus, u16 warp)
{
    struct SignalSnapshot before;
    TakeSignalSnapshot(&before);
    ExecuteFieldScript(entry, answers, count);
    assert(fieldAnswerRead == count);
    assert(TestRaw() == raw);
    assert(fieldQuestEffects == effects && fieldQuestMenus == menus);
    assert(fieldWarp == warp && !fieldHeals && !fieldCommits);
    assert(!fieldLocked && !fieldPortrait && !gHelixQuestView.prepared);
    TestSnapshotAfter(&before, effects != 0);
}

static void TestEvents(void)
{
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 language = 0; language <= 1; language++)
    for (u16 result = 1; result <= 2; result++)
    {
        const u16 leave[] = {127}, decline[] = {1, 0}, accept[] = {1, 1};
        const u16 inspect[] = {1}, notes[] = {4};
        const u16 stop[] = {2, 1}, cancel[] = {2, 127}, observe[] = {2, 0};
        const u16 defer[] = {3, 2}, cancelChoice[] = {3, 127}, choose[] = {3, result - 1};
        const u16 replay[] = {3}, travelNo[] = {0, 0}, travelYes[] = {0, 1}, original[] = {0};
        u16 raw, finished;
        TestBegin(recipe);
        gHelixSettingsView.language = language;
        TestScript(FIELD_ENTRY_RETURN, leave, 1, 0, 0, 1, 0);
        TestScript(FIELD_ENTRY_RETURN, decline, 2, 0, 0, 1, 0);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_DECLINED] == 1);
        TestPlace(3);
        TestScript(FIELD_ENTRY_SIGN, inspect, 1, 0, 0, 1, 0);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_SCRATCHES] == 1);
        TestPlace(2);
        TestScript(FIELD_ENTRY_RESEARCHER, inspect, 1, 0, 0, 1, 0);
        TestPlace(1);
        TestScript(FIELD_ENTRY_RETURN, accept, 2, 0x5000, 1, 1, 0);
        raw = 0x5000;
        if (result == 2)
        {
            // Optional report plus optional hypothesis; B retains the report
            // just read but does not silently choose an interpretation.
            const u16 report[] = {1, 127}, moved[] = {1, 1};
            TestScript(FIELD_ENTRY_RETURN, report, 2, 0x5004, 1, 2, 0);
            TestScript(FIELD_ENTRY_RETURN, moved, 2, 0x5014, 1, 2, 0);
            raw = 0x5014;
        }
        for (u16 visit = 0; visit < 2; visit++)
        {
            bool reference = visit == (recipe - 1);
            TestPlace(reference ? 2 : 3);
            raw |= reference ? 2 : 1;
            TestScript(reference ? FIELD_ENTRY_RESEARCHER : FIELD_ENTRY_SIGN,
                       inspect, 1, raw, 1, 1, 0);
        }
        TestPlace(3);
        TestScript(FIELD_ENTRY_SIGN, stop, 2, raw, 0, 2, 0);
        assert(fieldPortraitCount == 1 && fieldQuestPages[HELIX_QUEST_PAGE_CANCELLED] == 1);
        TestScript(FIELD_ENTRY_SIGN, cancel, 2, raw, 0, 2, 0);
        assert(fieldPortraitCount == 1 && !gHelixQuestView.method);
        TestScript(FIELD_ENTRY_SIGN, notes, 1, raw, 0, 1, 0);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_NOTES] == 1);
        raw |= recipe << 5;
        TestScript(FIELD_ENTRY_SIGN, observe, 2, raw, 1, 2, 0);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_TEST] == 1);
        TestScript(FIELD_ENTRY_SIGN, defer, 2, raw, 0, 2, 0);
        TestScript(FIELD_ENTRY_SIGN, cancelChoice, 2, raw, 0, 2, 0);
        finished = raw | (result << 7);
        TestScript(FIELD_ENTRY_SIGN, choose, 2, finished, 1, 2, 0);
        assert(fieldQuestCommits == 1); // one direct choice, one durable effect
        assert(fieldQuestPages[HELIX_QUEST_PAGE_CHOOSE] == 1);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_LOCK_PLAN] == 1);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_SPLIT_PLAN] == 1);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_RESULT] == 1);
        TestScript(FIELD_ENTRY_SIGN, replay, 1, finished, 0, 1, 0);
        assert(fieldQuestCommits == 0 && fieldQuestPages[HELIX_QUEST_PAGE_RESULT] == 1);
        TestPlace(1);
        TestScript(FIELD_ENTRY_RETURN, inspect, 1, finished, 0, 1, 0);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_RESULT] == 1);
        TestScript(FIELD_ENTRY_RETURN, travelNo, 2, finished, 0, 1, 0);
        TestScript(FIELD_ENTRY_RETURN, travelYes, 2, finished, 0, 1, 2);
        TestPlace(2);
        TestScript(FIELD_ENTRY_RESEARCHER, original, 1, finished, 0, 1, 0);
        assert(fieldPages[13] == 1); // previous research guide still available
        TestPlace(3); targetY = 23 + 7;
        TestScript(FIELD_ENTRY_SIGN, NULL, 0, finished, 0, 0, 0);
        assert(fieldPages[17] == 1); // the other sign keeps original directions
        TestPlace(1); TestSetRaw(0xDEAD);
        TestScript(FIELD_ENTRY_RETURN, inspect, 1, 0xDEAD, 0, 1, 0);
        assert(fieldQuestPages[HELIX_QUEST_PAGE_INVALID] == 1);
    }
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    if (!strcmp(argv[1], "words")) TestWords();
    else if (!strcmp(argv[1], "routes")) TestRoutes();
    else if (!strcmp(argv[1], "guards")) TestGuards();
    else if (!strcmp(argv[1], "display")) TestDisplay();
    else if (!strcmp(argv[1], "events")) TestEvents();
    else assert(false);
    return 0;
}
