/* Independent expectations: production C in a host stub, no emulator/save edits. */
static void ExpSet(u16 word) { save1.flags[6] = word; save1.flags[7] = word >> 8; }
static u16 ExpRaw(void) { return save1.flags[6] | (save1.flags[7] << 8); }
static void ExpPlace(u16 role)
{
    static const u16 coords[][2] = {{0,0}, {7,14}, {5,11}, {15,5}, {10,10}, {15,8}};
    save1.location.mapGroup = role ? 75 : 0;
    save1.location.mapNum = 3;
    targetX = coords[role][0] + 7; targetY = coords[role][1] + 7;
}
static void ExpBegin(u16 recipe)
{
    PrepareSignalFounder(recipe); ClearHelixExpansionPreview(); ExpSet(0); ExpPlace(1);
    save1.flags[4] = 0xB7; save1.flags[5] = 0x50; // prior quest retained
    save1.flags[8] = 0xA5; save1.vars[255] = 0x52DF; // care retained
}
static void ExpAction(u16 action, u16 expected)
{
    struct SignalSnapshot before, allowed;
    TakeSignalSnapshot(&before);
    gSpecialVar_0x8006 = action; CommitHelixExpansionAction();
    assert(gSpecialVar_Result == expected);
    allowed = before; allowed.save.flags[6] = save1.flags[6]; allowed.save.flags[7] = save1.flags[7];
    AssertSignalSnapshot(&allowed);
    if (expected != 1) assert(before.save.flags[6] == save1.flags[6] && before.save.flags[7] == save1.flags[7]);
}
static void ExpWords(void)
{
    // Explicit finite set, not a decoder copied from implementation.
    static const u16 accepted[] = {0, 0x6000, 0x6001, 0x6002, 0x6003};
    for (u16 recipe = 1; recipe <= 2; recipe++)
    {
        ExpBegin(recipe);
        for (u32 word = 0; word < 65536; word++)
        {
            u16 expected = 0xFFFF;
            for (u16 n = 0; n < ARRAY_COUNT(accepted); n++)
                if (word == accepted[n]) expected = word ? 1 : 0;
            if (word == (recipe == 1 ? 0x6007 : 0x600B)) expected = 2;
            if (word == (recipe == 1 ? 0x6017 : 0x601B) || word == (recipe == 1 ? 0x6027 : 0x602B)) expected = 3;
            ExpSet(word); GetHelixExpansionState();
            assert(gSpecialVar_Result == expected && gHelixExpansionView.raw == word);
            if (expected == 0xFFFF) { ExpPlace(1); ExpAction(1,0); ExpPlace(4); ExpAction(6,0); }
        }
    }
}
static void ExpRoutes(void)
{
    for (u16 recipe = 1; recipe <= 2; recipe++)
    for (u16 ending = 1; ending <= 2; ending++)
    for (u16 reverse = 0; reverse <= 1; reverse++)
    {
        ExpBegin(recipe);
        ExpPlace(2); ExpAction(2,2); assert(!ExpRaw()); // explore before accept
        ExpPlace(1); ExpAction(1,1); ExpAction(1,2); assert(ExpRaw()==0x6000);
        ExpPlace(4); ExpAction(4,0); ExpAction(6,0); // missing clues/test
        ExpPlace(reverse ? 3 : 2); ExpAction(reverse ? 3 : 2,1);
        ExpPlace(reverse ? 2 : 3); ExpAction(reverse ? 2 : 3,1); assert(ExpRaw()==0x6003);
        ExpPlace(4); ExpAction(5,0); // observe without preparation
        ExpAction(4,1); assert(gHelixExpansionView.prepared==recipe && ExpRaw()==0x6003);
        ClearHelixExpansionPreview(); ExpAction(5,0); assert(ExpRaw()==0x6003);
        ExpAction(4,1); ExpPlace(0); GetHelixExpansionState(); ExpPlace(4); ExpAction(5,0);
        ExpAction(4,1); ExpAction(5,1); assert(ExpRaw()==(recipe==1?0x6007:0x600B));
        ClearHelixExpansionPreview(); assert(gHelixExpansionView.prepared==0);
        ExpAction(ending+5,1); u16 word=ExpRaw();
        assert(word==(recipe==1?(ending==1?0x6017:0x6027):(ending==1?0x601B:0x602B)));
        ExpAction(ending+5,2); ExpAction((ending==1?2:1)+5,0); assert(ExpRaw()==word);
        for (u16 lang=0;lang<2;lang++)
        for (u16 page=0;page<26;page++)
        {
            struct SignalSnapshot before; TakeSignalSnapshot(&before);
            gHelixSettingsView.language=lang; gSpecialVar_0x8005=page; BufferHelixExpansionText();
            assert(strnlen((const char *)gStringVar4,1000)<1000);
            AssertSignalSnapshot(&before);
        }
        GetHelixExpansionLayout(); assert(gSpecialVar_Result==ending);
        assert(save1.flags[4]==0xB7 && save1.flags[5]==0x50 && save1.flags[8]==0xA5 && save1.vars[255]==0x52DF);
    }
}
static void ExpGuards(void)
{
    ExpBegin(1); ExpPlace(0); ExpAction(1,0);
    ExpPlace(1); ExpAction(1,1); ExpAction(2,0); ExpAction(3,0);
    ExpPlace(2); ExpAction(2,1); ExpPlace(3); ExpAction(3,1); ExpPlace(4);
    gParties[0][0].hp=0; ExpAction(4,0); gParties[0][0].hp=20;
    ExpAction(4,1); ExpSet(0x6001); ExpAction(5,0); assert(ExpRaw()==0x6001);
    ExpSet(0x6017); ExpPlace(1); ExpAction(7,0);
    assert(sizeof(struct HelixExpansionView)==20);
    assert(gHelixExpansionSaveLayout[1]==48 && gHelixExpansionSaveLayout[2]==2);
}
static void ExpEvents(void)
{
    const u16 no[]={127},yes[]={1},cancelTest[]={0,127},test[]={0,0},cancelChoice[]={1,127},notes[]={2};
    for(u16 recipe=1;recipe<=2;recipe++) for(u16 ending=1;ending<=2;ending++)
    {
        u16 choice[]={1,ending-1};
        ExpBegin(recipe);
        ExpEvent(EXP_ENTRY_LIA,1,no);assert(ExpRaw()==0 && !gHelixExpansionView.prepared);
        ExpEvent(EXP_ENTRY_LIA,1,yes);assert(ExpRaw()==0x6000);
        ExpPlace(2);ExpEvent(EXP_ENTRY_BED,0,NULL);ExpPlace(3);ExpEvent(EXP_ENTRY_MOUTH,0,NULL);assert(ExpRaw()==0x6003);
        ExpPlace(4);ExpEvent(EXP_ENTRY_BOARD,2,cancelTest);assert(ExpRaw()==0x6003 && !gHelixExpansionView.prepared);
        ExpEvent(EXP_ENTRY_BOARD,2,test);assert(ExpRaw()==(recipe==1?0x6007:0x600B));
        ExpEvent(EXP_ENTRY_BOARD,2,cancelChoice);assert(gHelixExpansionView.resolution==0);
        ExpEvent(EXP_ENTRY_BOARD,2,choice);u16 word=ExpRaw();assert(gHelixExpansionView.resolution==ending);
        assert(expTiles[ending-1]==3 && expTiles[2-ending]==1);
        ExpEvent(EXP_ENTRY_BOARD,1,notes);assert(ExpRaw()==word);
        ExpPlace(1);ExpEvent(EXP_ENTRY_LIA,0,NULL);assert(ExpRaw()==word);
        ExpPlace(5);ExpEvent(EXP_ENTRY_TOM,0,NULL);assert(ExpRaw()==word);
        ExpEvent(EXP_ENTRY_RETURN,1,no);assert(ExpRaw()==word);
        ExpEvent(EXP_ENTRY_RETURN,1,yes);assert(ExpRaw()==word && !gHelixExpansionView.prepared);
    }
}
int main(int argc, char **argv)
{
    assert(argc==2);
    if (!strcmp(argv[1],"words")) ExpWords();
    else if (!strcmp(argv[1],"routes")) ExpRoutes();
    else if (!strcmp(argv[1],"guards")) ExpGuards();
    else if (!strcmp(argv[1],"events")) ExpEvents();
    else assert(0);
    return 0;
}
