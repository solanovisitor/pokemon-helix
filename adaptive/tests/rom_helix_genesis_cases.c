#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t s32;
typedef bool bool32;
typedef bool bool8;
#define TRUE true
#define FALSE false
#define EWRAM_DATA
#define STATIC_ASSERT(x,n) _Static_assert(x,#n)
#define _(s) s
#define POKEMON_NAME_LENGTH 10
#define PLAYER_NAME_LENGTH 7
#define PARTY_SIZE 6
#define TOTAL_BOXES_COUNT 14
#define IN_BOX_COUNT 30
#define B_TRAINER_PLAYER 0
#define B_TRAINER_OPPONENT_A 1
#define SPECIES_NONE 0
#define SPECIES_HELIX_FOUNDER_ONE 1579
#define SPECIES_HELIX_FOUNDER_TWO 1580
#define SPECIES_HELIX_RIVAL 1581
#define SPECIES_HELIX_CHILD 1582
#define TRAINER_HELIX_NOA 855
#define READ_OTID_FROM_SAVE 0x12345678
#define HEAL_LOCATION_OLDALE_TOWN 2
#define OTID_STRUCT_PRESET(v) v
#define B_POSITION_PLAYER_RIGHT 2
#define BLOCK_AI_DYNAMAX 15
#define TYPE_MYSTERY 10
#define SPECIES_ZIGZAGOON 288
#define IS_FRLG FALSE
#define MAX_BATTLERS_COUNT 4
#define GEN_6 6
#define B_EVOLUTION_AFTER_WHITEOUT 6
#define MON_DATA_SPECIES 0
#define MON_DATA_IS_EGG 1
#define MON_DATA_SANITY_IS_BAD_EGG 2
#define MON_DATA_NICKNAME 3
#define MON_DATA_OT_NAME 4
#define MON_DATA_HP 5
#define MON_DATA_DYNAMAX_LEVEL 6
#define MON_DATA_TERA_TYPE 7
#define MON_DATA_EXP 8
#define GUARD_CONSTANTS_HELIX_GENESIS_CONTENT_H
#define GUARD_CONSTANTS_AURORA_ADVENTURE_CONTENT_H
#define HELIX_GENESIS_ENABLED 1
#define HELIX_CROSS_HOST_TEST
#define HELIX_CROSS_TEST_ENABLE_UNRELEASED
#define HELIX_GENESIS_RESIDENT_COUNT 4
#define HELIX_GENESIS_HAS_PREDECESSOR 1
#define HELIX_GENESIS_PREDECESSOR_BYTES {9,8,7,6}
#define HELIX_CROSS_EVENT_IDS {{11},{12},{13}}
#define HELIX_CROSS_BREEDING_XP 125
#define HELIX_CROSS_RIVAL_INITIAL_XP 125
#define HELIX_GENESIS_PACKAGE_BYTES {1,2,3,4}
#define HELIX_GENESIS_IDS {{5},{6},{7},{15}}
#define HELIX_GENESIS_PROFILE_HASHES {{8},{9},{10},{18}}
#define HELIX_GENESIS_PERSONALITIES {0x56789012,0x66789012,0x76789012,0x86789012}
#define HELIX_GENESIS_NAMES {_("NAUTIL"),_("FERRO"),_("REVA"),_("CORAL")}
#define HELIX_GENESIS_PROFILES {{{61,62,63,64,65,66},{11,11},{1,2,3,4}},{{71,72,73,74,75,76},{11,12},{4,3,2,1}},{{81,82,83,84,85,86},{11,14},{1,4,2,3}},{{91,92,93,94,95,96},{11,14},{1,4,2,3}}}
#include "helix_genesis.h"
/* DEFINES */
struct SaveBlock1 { u8 before[104]; u8 filler1[52]; u16 vars[256]; u8 after[104]; };
static struct SaveBlock1 save1;
static struct SaveBlock1 *gSaveBlock1Ptr = &save1;
struct BoxPokemon { u32 personality,otId,xp; u16 species; bool egg,bad,corrupt; u8 dynamaxLevel,teraType; };
struct Pokemon { struct BoxPokemon box; u16 moves[4],hp; u8 base[6], level; u8 nickname[11],otName[8]; };
struct BattlePokemon { u8 types[2]; };
static struct Pokemon gParties[2][6];
static struct BoxPokemon storage[14][30];
static struct BattlePokemon gBattleMons[4];
static u16 gSpecialVar_Result,gSpecialVar_0x8004,gSpecialVar_0x8005,gSpecialVar_0x8006,gSpecialVar_0x8007,gSpecialVar_0x8008,gSpecialVar_0x8009;
static u8 gStringVar1[32];
static bool flags[256];
static u32 gBattleOutcome;
static u32 gBattleTypeFlags = BATTLE_TYPE_TRAINER;
static u32 gCurrentActionFuncId;
static struct { bool active; } gPaletteFade;
static bool gIsFishingEncounter,gIsSurfingEncounter;
static u32 gDexNavSpecies;
static struct { u32 dexNavChain; } save3;
static typeof(save3) *gSaveBlock3Ptr=&save3;
static void (*gBattleMainFunc)(void);
static void IncrementDexNavChain(void) {}
static void TryIncrementSpeciesSearchLevel(void) {}
static void ClearCurrentTrainerWantRematchVsSeeker(void) {}
static void ResetSpriteData(void) {}
static void TryEvolvePokemon(void) {}
static void ReturnFromBattleToOverworld(void) {}
static void FreeAllWindowBuffers(void) {}
static void ResetDynamicAiFunctions(void) {}
static void FreeMonSpritesGfx(void) {}
static void FreeBattleResources(void) {}
static void FreeBattleSpritesData(void) {}
static void BeginFastPaletteFade(u32 mode) { assert(mode==3);gPaletteFade.active=true; }
enum BattlerId { TEST_PLAYER, TEST_OPPONENT };
enum Gimmick { GIMMICK_NONE, GIMMICK_MEGA, GIMMICK_ULTRA_BURST, GIMMICK_Z_MOVE, GIMMICK_DYNAMAX, GIMMICK_TERA };
static bool32 IsOnPlayerSide(enum BattlerId battler) { return battler == TEST_PLAYER; }
static u32 GetBattlerPosition(enum BattlerId battler) { return battler; }
static struct Pokemon *GetBattlerMon(enum BattlerId battler) { return &gParties[battler][0]; }
static struct { bool earlyRival; u16 opponentA; } trainerParams;
#define TRAINER_BATTLE_PARAM trainerParams
static u32 rivalBattleFlags;
static u32 GetRivalBattleFlags(void) { return rivalBattleFlags; }
enum { CB2_WhiteOut, CB2_ReturnToFieldContinueScriptPlayMapMusic };
static u32 endCallback;
static void HealPlayerParty(void) { for(u32 i=0;i<6;i++) if(gParties[0][i].box.species)gParties[0][i].hp=25; }
static void SetMainCallback2(u32 callback) { endCallback=callback; }
static void DowngradeBadPoison(void) {}
static void SetBattledTrainerFlag(void) {}
struct ScriptStack { u32 top; };
struct TrainerBattleParameter { struct { bool continueScript; } params; };
enum { EventSnippet_GotoPostBattleScript=1, EventSnippet_EndTrainerBattle=2 };
static void ScriptStackPush(struct ScriptStack *stack,u32 script) { stack->top=script; }
struct ScriptContext { const u8 *scriptPtr; };
static u8 *sTrainerBattleEndScript;
static const u8 EventScript_TestSignpostMsg[]={0};
#define SCREFF_V1 1
static void Script_RequestEffects(u32 effects) { assert(effects==SCREFF_V1); }
static void ZeroEnemyPartyMons(void) { memset(gParties[1],0,sizeof(gParties[1])); }
static void CreateWildMon(u16 species, u8 level) { gParties[1][0].box.species = species; gParties[1][0].level = level; }
static void VarSet(u16 id,u16 v) { save1.vars[id & 0xFF]=v; }
static u16 VarGet(u16 id) { return save1.vars[id & 0xFF]; }
static void FlagSet(u16 id) { flags[id]=true; }
static void FlagClear(u16 id) { flags[id]=false; }
static void SetLastHealLocationWarp(u8 id) { assert(id==2); }
static void StringCopy(u8 *dst,const u8 *src) { strcpy((char *)dst,(const char *)src); }
static struct BoxPokemon *GetBoxedMonPtr(u32 box,u32 slot) { return &storage[box][slot]; }
static u32 GetBoxMonData(struct BoxPokemon *mon,u32 field) {
    if(mon->corrupt){ mon->bad=true; mon->egg=true; }
    switch(field){case MON_DATA_EXP:return mon->xp;case MON_DATA_SPECIES:return mon->species;case MON_DATA_IS_EGG:return mon->egg;case MON_DATA_SANITY_IS_BAD_EGG:return mon->bad;case MON_DATA_DYNAMAX_LEVEL:return mon->dynamaxLevel;case MON_DATA_TERA_TYPE:return mon->teraType;default:assert(false);return 0;}
}
static u32 GetMonData(struct Pokemon *mon,u32 field){ if(field==MON_DATA_HP)return mon->hp;return GetBoxMonData(&mon->box,field); }
static void CreateMonWithIVs(struct Pokemon *mon,u16 species,u8 level,u32 personality,u32 ot,u8 iv){
    assert(iv==15);memset(mon,0,sizeof(*mon));mon->box.species=species;mon->box.personality=personality;mon->box.otId=ot;mon->box.xp=125;mon->level=level;mon->hp=25;
}
static void SetMonData(struct Pokemon *mon,u32 field,const void *value){
    if(field==MON_DATA_EXP)mon->box.xp=*(const u32 *)value;else if(field==MON_DATA_NICKNAME)memcpy(mon->nickname,value,11);else if(field==MON_DATA_OT_NAME)memcpy(mon->otName,value,7);else if(field==MON_DATA_DYNAMAX_LEVEL)mon->box.dynamaxLevel=*(const u8 *)value;else if(field==MON_DATA_TERA_TYPE)mon->box.teraType=*(const u8 *)value;else assert(false);
}
static void SetMonMoveSlot(struct Pokemon *mon,u16 move,u32 slot){mon->moves[slot]=move;}
static void CalculateMonStats(struct Pokemon *mon){mon->level=1;while(mon->level<100 && (u32)(mon->level+1)*(mon->level+1)*(mon->level+1)<=mon->box.xp)mon->level++;for(u32 i=0;i<6;i++)mon->base[i]=HelixGenesisBaseStat(mon,i,50);}
static void CalculatePlayerPartyCount(void){}
// Boundaries supplied by later compiled gameplay packs. This founder harness
// keeps those packs inactive, but executes the delivered genesis calls intact.
// Their actual behavior is covered by the separate expansion/training suites.
static u16 beginCount;
static __attribute__((unused)) void HelixDecisionsBeginBattle(void) { beginCount++; }
static __attribute__((unused)) u8 HelixExpansionBaseStat(const struct Pokemon *mon,u32 stat,u8 fallback) { (void)mon;(void)stat;return fallback; }
static __attribute__((unused)) u8 HelixTrainingBaseStat(const struct Pokemon *mon,u32 stat,u8 fallback) { (void)mon;(void)stat;return fallback; }
static __attribute__((unused)) void HelixExpansionApplyTypes(const struct Pokemon *mon,struct BattlePokemon *battle) { (void)mon;(void)battle; }
static __attribute__((unused)) void HelixTrainingApplyTypes(const struct Pokemon *mon,struct BattlePokemon *battle) { (void)mon;(void)battle; }
/* CRC */
// Full founder-only battle teardown also calls later packs. Practice remains
// inactive in this harness; derived practice suites compile its actual handler.
#define TRAINER_HELIX_PRACTICE 856
static __attribute__((unused)) void HelixReplayEndBattle(void) {}
static __attribute__((unused)) void HelixTacticsReset(void) {}
static __attribute__((unused)) void HelixDecisionsInvalidate(void) {}
static __attribute__((unused)) void HelixPractice_CaptureOutcome(void) {}
static u32 birthCalls;
static void RecordMonBirthDate(struct Pokemon *mon) { assert(mon != NULL); birthCalls++; }
/* PRODUCTION */
/* BATTLE_SETUP */
static void CompleteBattleWithFade(void) {
    gCurrentActionFuncId=B_ACTION_TRY_FINISH;
    ApplyEndTurnCompletion();assert(gPaletteFade.active);
    // This is the first frame of the real engine cleanup, before fade completion.
    ApplyBattleTeardown();assert(gParties[1][0].box.species==0);
    gPaletteFade.active=false;ApplyBattleTeardown();
    ApplyTrainerEndCallback();
}
static void Reset(void){birthCalls=0;memset(&save1,0,sizeof(save1));memset(gParties,0,sizeof(gParties));memset(storage,0,sizeof(storage));memset(flags,0,sizeof(flags));memset(save1.before,0xAC,104);memset(save1.after,0xBD,104);}
static void Prepare(u16 recipe){HelixGenesisNewGame();gSpecialVar_0x8004=2;SetHelixGenesisSoul();assert(HelixGenesisStage()==2);gSpecialVar_0x8004=recipe;SelectHelixGenesisRecipe();assert(HelixGenesisStage()==3);PrepareHelixGenesis();IncubateHelixGenesis();assert(HelixGenesisStage()==5);}

static void CheckInspection(u16 expected, const struct BoxPokemon *wanted)
{
    struct SaveBlock1 saved = save1;
    struct Pokemon parties[2][PARTY_SIZE];
    struct BoxPokemon boxes[TOTAL_BOXES_COUNT][IN_BOX_COUNT];
    bool savedFlags[256];
    struct BoxPokemon out, empty = {0};
    memcpy(parties, gParties, sizeof(parties));
    memcpy(boxes, storage, sizeof(boxes));
    memcpy(savedFlags, flags, sizeof(savedFlags));
    // Reopening is read-only too. An invalid second lookup must not retain an
    // earlier valid output, and checksum access must never mark source eggs.
    for (u32 attempt = 0; attempt < 2; attempt++)
    {
        memset(&out, 0xD7, sizeof(out));
        assert(HelixGenesisInspect(&out) == expected);
        assert(memcmp(&out, wanted ? wanted : &empty, sizeof(out)) == 0);
        assert(memcmp(&saved, &save1, sizeof(saved)) == 0);
        assert(memcmp(parties, gParties, sizeof(parties)) == 0);
        assert(memcmp(boxes, storage, sizeof(boxes)) == 0);
        assert(memcmp(savedFlags, flags, sizeof(savedFlags)) == 0);
    }
}

static struct BoxPokemon *InspectionSlot(u32 position)
{
    if (position < PARTY_SIZE) return &gParties[0][position].box;
    position -= PARTY_SIZE;
    return &storage[position / IN_BOX_COUNT][position % IN_BOX_COUNT];
}

static void CheckFounderInspection(void)
{
    const u32 capacity = PARTY_SIZE + TOTAL_BOXES_COUNT * IN_BOX_COUNT;
    struct Pokemon founder, other, rival;
    struct HelixGenesisRecord record;
    Reset();
    CheckInspection(HELIX_INSPECT_INVALID, NULL); // An empty legacy save is not a Helix project.
    HelixGenesisNewGame();
    for (u32 stage = 1; stage <= 5; stage++)
    {
        CheckInspection(HELIX_INSPECT_PENDING, NULL);
        // Even before admission a conflicting reserved identity must be refused.
        gParties[0][5].box.species = SPECIES_HELIX_FOUNDER_ONE;
        CheckInspection(HELIX_INSPECT_INVALID, NULL);
        memset(&gParties[0][5], 0, sizeof(gParties[0][5]));
        CreateIndividual(&rival, 2);
        storage[13][29] = rival.box;
        CheckInspection(HELIX_INSPECT_INVALID, NULL);
        memset(storage, 0, sizeof(storage));
        if (stage == 1) { gSpecialVar_0x8004 = 1; SetHelixGenesisSoul(); }
        if (stage == 2) { gSpecialVar_0x8004 = 1; SelectHelixGenesisRecipe(); }
        if (stage == 3) PrepareHelixGenesis();
        if (stage == 4) IncubateHelixGenesis();
    }
    CreateIndividual(&founder, 0);
    storage[13][29] = founder.box;
    CheckInspection(HELIX_INSPECT_INVALID, NULL); // Exact but unissued is also a conflict.

    for (u32 recipe = 1; recipe <= 2; recipe++)
    {
        Reset(); Prepare(recipe); AdmitHelixGenesis();
        founder = gParties[0][0];
        // Distinct saved progress is carried through byte-for-byte, never reset
        // to the compiled founder's creation-time XP.
        founder.box.xp = recipe == 1 ? 999999 : 217;
        founder.hp = 1;
        founder.moves[0] = 99;
        CreateIndividual(&other, recipe == 1 ? 1 : 0);
        CreateIndividual(&rival, 2);
        memset(gParties, 0, sizeof(gParties));
        CheckInspection(HELIX_INSPECT_MISSING, NULL);
        for (u32 position = 0; position < capacity; position++)
        {
            struct BoxPokemon *slot = InspectionSlot(position);
            *slot = founder.box;
            CheckInspection(position < PARTY_SIZE ? HELIX_INSPECT_PARTY : HELIX_INSPECT_BOXED, &founder.box);
            memset(slot, 0, sizeof(*slot));
            // In every one of the six party and 420 PC positions, reject wrong
            // OT/personality/species, eggs, bad checksums, the other recipe,
            // REVA and duplicates. The accepted founder elsewhere cannot hide a
            // late conflicting slot or leak a partially populated output.
            struct BoxPokemon *anchor = InspectionSlot(position == 0 ? capacity - 1 : 0);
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
                case 8: break; // An exact duplicate is still invalid.
                case 9: slot->species = SPECIES_NONE; break; // Reserved personality collision.
                }
                CheckInspection(HELIX_INSPECT_INVALID, NULL);
            }
            memset(slot, 0, sizeof(*slot));
            memset(anchor, 0, sizeof(*anchor));
        }
        gParties[0][5] = founder;
        // Ordinary party/PC occupants, including an unrelated damaged box,
        // neither become this founder nor get changed by checksum inspection.
        storage[13][29].species = 1;
        storage[13][29].personality = 123;
        storage[13][29].corrupt = true;
        CheckInspection(HELIX_INSPECT_PARTY, &founder.box);
        for (u32 offset = 0; offset < sizeof(save1.filler1); offset++)
        {
            save1.filler1[offset] ^= 1;
            CheckInspection(HELIX_INSPECT_INVALID, NULL);
            save1.filler1[offset] ^= 1;
        }
        ReadRecord(&record);
        record.packageHash[31] ^= 1;
        WriteRecord(&record); // A valid CRC cannot authorize a different package.
        CheckInspection(HELIX_INSPECT_INVALID, NULL);
    }
}
static void CrossExpected(u16 result)
{
    struct SaveBlock1 saved = save1;
    struct Pokemon party[6];
    struct BoxPokemon boxes[14][30];
    u32 calls = birthCalls;
    memcpy(party, gParties[0], sizeof(party));
    memcpy(boxes, storage, sizeof(boxes));
    GetHelixCrossState(); assert(gSpecialVar_Result == result);
    assert(memcmp(&saved, &save1, sizeof(saved)) == 0);
    assert(memcmp(party, gParties[0], sizeof(party)) == 0);
    if (result != 1)
    {
        AdmitHelixCross(); assert(gSpecialVar_Result == result);
        assert(memcmp(&saved, &save1, sizeof(saved)) == 0);
        assert(memcmp(party, gParties[0], sizeof(party)) == 0);
        assert(memcmp(boxes, storage, sizeof(boxes)) == 0);
        assert(calls == birthCalls);
    }
}
static void CheckCross(void)
{
#if HELIX_CROSS_ADMISSION_RELEASED
    struct HelixGenesisRecord r, prior;
    struct HelixCrossRecord c;
    struct BoxPokemon out;
    struct SaveBlock1 saved;
    struct Pokemon original, child, rival;
    u32 i;
    Reset(); HelixGenesisNewGame(); CrossExpected(4);
    assert(HelixGenesisRivalExperience() == 125 && birthCalls == 0);
    Reset(); Prepare(2); AdmitHelixGenesis(); CrossExpected(3);
    assert(HelixGenesisRivalExperience() == 125 && birthCalls == 1);
    Reset(); Prepare(1); AdmitHelixGenesis();
    original = gParties[0][0]; saved = save1;
    CrossExpected(1); CrossExpected(1); // preview, cancel and resume are read-only
    assert(memcmp(&saved, &save1, sizeof(saved)) == 0 && birthCalls == 1);
    storage[13][29] = original.box; memset(&gParties[0][0],0,sizeof(original)); CrossExpected(5);
    memset(&storage[13][29],0,sizeof(original.box)); CrossExpected(8);
    gParties[0][0]=original; gParties[0][0].hp=0; CrossExpected(6); gParties[0][0]=original;
    for(i=1;i<6;i++)gParties[0][i].box.species=2; CrossExpected(7);
    memset(&gParties[0][1],0,5*sizeof(original));
    storage[13][29]=original.box; CrossExpected(0); memset(storage,0,sizeof(storage));
    storage[13][29].species=SPECIES_HELIX_CHILD; CrossExpected(0); memset(storage,0,sizeof(storage));
    gParties[0][0].box.corrupt=true; CrossExpected(0); gParties[0][0]=original;
    // Accepted predecessor retains its full identity/progress record on preview.
    ReadRecord(&r); memcpy(r.packageHash,gHelixGenesisPredecessorHash,32); WriteRecord(&r);
    for(i=0;i<10;i++)VarSet(sCrossVars[i],0);
    prior=r; saved=save1; assert(HelixGenesisCanContinue()); CrossExpected(1);
    assert(memcmp(&saved,&save1,sizeof(saved))==0);
    // A nonempty predecessor extension cannot silently masquerade as migration.
    InitializeCross(&c); WriteCross(&c); assert(!HelixGenesisCanContinue());
    for(i=0;i<10;i++)VarSet(sCrossVars[i],0);
    assert(HelixGenesisCanContinue()); AdmitHelixCross(); assert(gSpecialVar_Result==1);
    ReadRecord(&r); assert(ReadCross(&c)==1 && c.flags==15);
    assert(memcmp(&prior,&r,16)==0 && memcmp(r.packageHash,gHelixGenesisPackageHash,32)==0);
    assert(c.nautilXpBefore==125 && c.revaXpBefore==125 && c.revaXp==250);
    assert(gParties[0][0].box.xp==250 && gParties[0][0].level==6 && birthCalls==2);
    original.box.xp=250; original.level=6; assert(memcmp(&original,&gParties[0][0],sizeof(original))==0);
    child=gParties[0][1]; assert(child.box.species==1582 && child.box.personality==gHelixGenesisPersonalities[3] && child.base[0]==91);
    assert(HelixGenesisInspect(&out)==HELIX_INSPECT_PARTY && out.personality==original.box.personality);
    assert(HelixGenesisInspectResident(3,&out)==HELIX_INSPECT_PARTY && memcmp(&out,&child.box,sizeof(out))==0);
    CrossExpected(2); assert(HelixGenesisCanContinue());
    // Persisted REVA XP is used by its next ordinary duel, without a birthday.
    PrepareHelixRival(); assert(HelixCreateTrainerParty(gParties[1],855)); rival=gParties[1][0];
    assert(rival.box.xp==250 && rival.level==6 && birthCalls==2);
    gBattleOutcome=B_OUTCOME_LOST; CompleteBattleWithFade(); FinishHelixRival();
    assert(HelixGenesisRivalExperience()==250);
    storage[13][29]=child.box; memset(&gParties[0][1],0,sizeof(child));
    assert(HelixGenesisInspectResident(3,&out)==HELIX_INSPECT_BOXED && memcmp(&out,&child.box,sizeof(out))==0);
    saved=save1; memset(&save1,0,sizeof(save1)); save1=saved; CrossExpected(2);
    assert(HelixGenesisCanContinue() && HelixGenesisRivalExperience()==250);
    // Every extension byte rejects corruption without repairing its storage.
    for(i=0;i<20;i++) { u16 id=sCrossVars[i/2]; u16 old=VarGet(id); VarSet(id,old^(1<<((i%2)*8))); assert(!HelixGenesisCanContinue()); CrossExpected(0); VarSet(id,old); }
    assert(memcmp(saved.before,save1.before,104)==0 && memcmp(saved.after,save1.after,104)==0);
    memset(storage,0,sizeof(storage)); CrossExpected(2); // absence never reissues
    Reset(); Prepare(1); AdmitHelixGenesis(); gParties[0][0].box.xp=999990;
    AdmitHelixCross(); assert(gSpecialVar_Result==1 && gParties[0][0].box.xp==1000000 && gParties[0][0].level==100);
    assert(ReadCross(&c)==1 && c.flags==7 && c.nautilXpBefore==999990 && c.revaXp==250);
    puts("CORAL migration, cancel/retry, both rewards, PC, reload and replay passed");
#else
    struct HelixGenesisRecord r;
    struct HelixCrossRecord c;
    struct BoxPokemon out;
    struct Pokemon child;
    struct SaveBlock1 before;
    u32 i;
    assert(gHelixCrossAdmissionReleased == 0);
    Reset(); HelixGenesisNewGame(); CrossExpected(9);
    for (i=1; i<=2; i++)
    {
        Reset(); Prepare(i); CrossExpected(9); AdmitHelixGenesis(); CrossExpected(9);
        assert(birthCalls==1 && HelixGenesisRivalExperience()==125);
        gParties[0][0].hp=0; CrossExpected(9);
        storage[13][29]=gParties[0][0].box; memset(gParties[0],0,sizeof(gParties[0])); CrossExpected(9);
    }
    // Actual predecessor fixture: cancellation/readiness preserves all binding,
    // quest, XP and identity bytes. There is no migration while birth is locked.
    Reset(); Prepare(1); AdmitHelixGenesis(); ReadRecord(&r);
    memcpy(r.packageHash,gHelixGenesisPredecessorHash,32); WriteRecord(&r);
    for(i=0;i<10;i++)VarSet(sCrossVars[i],0);
    before=save1; assert(HelixGenesisCanContinue()); CrossExpected(9); CrossExpected(9);
    assert(!memcmp(&before,&save1,sizeof(save1)) && birthCalls==1);
    // Fixture representing an already completed birth from an earlier build.
    // Tests may construct fixtures; gameplay never fabricates this receipt.
    memcpy(r.packageHash,gHelixGenesisPackageHash,32); WriteRecord(&r);
    InitializeCross(&c); c.flags=15; c.nautilXpBefore=125; c.revaXpBefore=125; c.revaXp=250; WriteCross(&c);
    gParties[0][0].box.xp=250; CalculateMonStats(&gParties[0][0]);
    CreateIndividual(&child,3); gParties[0][1]=child;
    assert(HelixGenesisCanContinue() && HelixGenesisRivalExperience()==250);
    assert(HelixGenesisInspectResident(3,&out)==HELIX_INSPECT_PARTY);
    CrossExpected(2); assert(birthCalls==1);
    storage[13][29]=child.box; memset(&gParties[0][1],0,sizeof(child));
    assert(HelixGenesisInspectResident(3,&out)==HELIX_INSPECT_BOXED);
    before=save1; memset(&save1,0,sizeof(save1)); save1=before; CrossExpected(2);
    memset(storage,0,sizeof(storage)); CrossExpected(2); // consumed stays consumed
    puts("CORAL locked default preserves saves, rewards and existing births");
#endif
}
int main(void){
    struct HelixGenesisRecord r;
    struct Pokemon founder,rival;
    u8 bytes[52],before[104],after[104];
    assert(ChoosePostBattleSnippet()==EventSnippet_GotoPostBattleScript);
    struct ScriptContext ctx={0};u8 postBattleSpecial[]={0x25,0,0};
    sTrainerBattleEndScript=postBattleSpecial;ScrCmd_gotopostbattlescript(&ctx);assert(ctx.scriptPtr==postBattleSpecial);
    Reset();memcpy(before,save1.before,104);memcpy(after,save1.after,104);
    assert(HelixGenesisCanContinue());
    // Out-of-sequence calls, invalid menu values and cancellations do not issue.
    AdmitHelixGenesis();assert(gSpecialVar_Result==4);
    HelixGenesisNewGame();assert(HelixGenesisStage()==1);
    gSpecialVar_0x8004=255;SetHelixGenesisSoul();assert(HelixGenesisStage()==1);
    PrepareHelixGenesis();IncubateHelixGenesis();assert(HelixGenesisStage()==1);
    gSpecialVar_0x8004=3;SetHelixGenesisSoul();assert(HelixGenesisSoul()==3);
    gSpecialVar_0x8004=1;SelectHelixGenesisRecipe();assert(HelixGenesisStage()==3);
    memcpy(bytes,save1.filler1,52);assert(HelixGenesisCanContinue());assert(memcmp(bytes,save1.filler1,52)==0);
    gSpecialVar_0x8004=2;SelectHelixGenesisRecipe();PrepareHelixGenesis();
    gSpecialVar_0x8004=1;SelectHelixGenesisRecipe();ReadRecord(&r);assert(r.recipe==2 && r.dnaTutorial==1);
    IncubateHelixGenesis();
    for(u32 i=0;i<6;i++){gParties[0][i].box.species=1;gParties[0][i].box.xp=1000+i;}
    memcpy(bytes,save1.filler1,52);AdmitHelixGenesis();assert(gSpecialVar_Result==7);assert(memcmp(bytes,save1.filler1,52)==0);
    assert(birthCalls==0);memset(&gParties[0][5],0,sizeof(struct Pokemon));AdmitHelixGenesis();assert(gSpecialVar_Result==1 && birthCalls==1);
    founder=gParties[0][5];assert(founder.box.species==1580 && founder.box.xp==125 && founder.base[0]==71);
    assert(gParties[0][0].box.xp==1000); // Ancient samples are never awarded breeding XP.
    for(u32 i=0;i<5;i++){AdmitHelixGenesis();assert(gSpecialVar_Result==2 && birthCalls==1);}
    assert(memcmp(&founder,&gParties[0][5],sizeof(founder))==0);
    // Permanent issuance survives ordinary PC storage, absence and reload.
    storage[13][29]=founder.box;memset(&gParties[0][5],0,sizeof(founder));AdmitHelixGenesis();assert(gSpecialVar_Result==2);
    memset(storage,0,sizeof(storage));sStaging=false;sRivalArmed=false;AdmitHelixGenesis();assert(gSpecialVar_Result==2);
    gParties[0][5]=founder;HelixGenesisApplyBattleTypes(&founder,&gBattleMons[0]);assert(gBattleMons[0].types[1]==12);
    founder.box.otId++;assert(HelixGenesisBaseStat(&founder,0,50)==50);
    founder=gParties[0][5];founder.box.corrupt=true;assert(HelixGenesisBaseStat(&founder,0,50)==50 && !founder.box.bad && !founder.box.egg);
    // Every persisted byte, including magic and the whole package hash, rejects corruption.
    for(u32 i=0;i<52;i++){save1.filler1[i]^=1;assert(!HelixGenesisCanContinue());save1.filler1[i]^=1;}
    gSpecialVar_0x8004=1;SetHelixGenesisSoul();assert(HelixGenesisSoul()==1 && HelixGenesisStage()==6);
    assert(memcmp(before,save1.before,104)==0 && memcmp(after,save1.after,104)==0);
    // Distinct trainer OT/profile; retries recreate the committed rival exactly.
    PrepareHelixRival();gBattleOutcome=B_OUTCOME_WON;FinishHelixRival();assert(gSpecialVar_Result==0);
    PrepareHelixRival();assert(gSpecialVar_Result==1);assert(HelixCreateTrainerParty(gParties[1],855));rival=gParties[1][0];
    trainerParams.earlyRival=true;trainerParams.opponentA=855;rivalBattleFlags=RIVAL_BATTLE_HEAL_AFTER;
    ApplyTrainerTutorialFlags();ApplyControllerFirstBattleReplacement();
    assert(memcmp(&rival,&gParties[1][0],sizeof(rival))==0);
    assert(!(gBattleTypeFlags & BATTLE_TYPE_FIRST_BATTLE));
    assert(rival.box.otId==0x484C5831 && rival.box.species==1581 && rival.base[0]==81);
    // Run the production AI gate: REVA must never auto-enable either gimmick.
    assert(!ShouldTrainerBattlerUseGimmick(TEST_OPPONENT,GIMMICK_DYNAMAX));
    assert(!ShouldTrainerBattlerUseGimmick(TEST_OPPONENT,GIMMICK_TERA));
    // Player eligibility is unchanged; their controller still decides activation.
    assert(ShouldTrainerBattlerUseGimmick(TEST_PLAYER,GIMMICK_DYNAMAX));
    HelixGenesisApplyBattleTypes(&rival,&gBattleMons[1]);assert(gHelixGenesisResolvedBattlers[1]==3);
    // The native Run option concedes with outcome9; store retryable defeat2.
    gBattleOutcome=B_OUTCOME_FORFEITED;gParties[0][0].hp=0;
    CompleteBattleWithFade();FinishHelixRival();ReadRecord(&r);
    assert(r.lastOutcome==B_OUTCOME_LOST && r.duelWins==0 && gParties[0][0].hp==25);
    PrepareHelixRival();assert(HelixCreateTrainerParty(gParties[1],855));assert(memcmp(&rival,&gParties[1][0],sizeof(rival))==0);
    // Real battle teardown clears REVA before the real early-rival callback.
    gBattleOutcome=B_OUTCOME_LOST;gParties[0][0].hp=0;
    CompleteBattleWithFade();
    assert(endCallback==CB2_ReturnToFieldContinueScriptPlayMapMusic && gParties[0][0].hp==25);
    FinishHelixRival();ReadRecord(&r);assert(gSpecialVar_Result==0 && r.lastOutcome==B_OUTCOME_LOST && r.duelWins==0);
    memcpy(bytes,save1.filler1,52);gBattleOutcome=B_OUTCOME_WON;FinishHelixRival();assert(memcmp(bytes,save1.filler1,52)==0);
    // A different opponent cannot authenticate a result, even with an armed attempt.
    PrepareHelixRival();assert(HelixCreateTrainerParty(gParties[1],855));
    gParties[1][0].box.otId++;memcpy(bytes,save1.filler1,52);
    CompleteBattleWithFade();FinishHelixRival();assert(memcmp(bytes,save1.filler1,52)==0);
    PrepareHelixRival();assert(HelixCreateTrainerParty(gParties[1],855));assert(memcmp(&rival,&gParties[1][0],sizeof(rival))==0);
    gBattleOutcome=B_OUTCOME_WON;CompleteBattleWithFade();FinishHelixRival();assert(gSpecialVar_Result==1);PrepareHelixRival();assert(gSpecialVar_Result==0);
    Reset();Prepare(1);AdmitHelixGenesis();ReadRecord(&r);assert(r.recipe==1 && r.dnaTutorial==0 && gParties[0][0].box.species==1579);
    gSpecialVar_0x8004=1;SetHelixGenesisDnaTutorial();ReadRecord(&r);assert(r.dnaTutorial==0 && r.recipe==1 && r.stage==6);
    // An unrelated reserved appearance in the last PC box blocks admission, untouched.
    Reset();Prepare(1);storage[13][29].species=1580;memcpy(bytes,save1.filler1,52);AdmitHelixGenesis();assert(gSpecialVar_Result==4 && memcmp(bytes,save1.filler1,52)==0);
    CheckFounderInspection();
    CheckCross();
    puts("founder admission, full party, identity, PC, reload, profile and rival passed");
}
