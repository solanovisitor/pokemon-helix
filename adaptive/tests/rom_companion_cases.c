#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef bool bool32;
#define TRUE true
#define FALSE false
#define ALIGNED(n) __attribute__((aligned(n)))
#define PARTY_SIZE 6
#define TOTAL_BOXES_COUNT 14
#define IN_BOX_COUNT 30
#define B_TRAINER_PLAYER 0
#define READ_OTID_FROM_SAVE 0x12345678u
#define OTID_STRUCT_PLAYER_ID 0
#define FLAG_SYS_POKEMON_GET 1
#define VAR_SIGNAL_QUEST_STATE 1
#define SIGNAL_QUEST_REPORTED 3
#define AI_BRIDGE_RESULT_INVALID 5
#define B_OUTCOME_WON 1
#define MOVE_WATER_GUN 55
#define MOVE_TACKLE 33
#define MOVE_TAIL_WHIP 39
#define MOVE_SUPERSONIC 48
#define SPECIES_NONE 0
#define SPECIES_LUMIFIN 1573
#define MON_DATA_SPECIES 0
#define MON_DATA_IS_EGG 1
#define MON_DATA_SANITY_IS_BAD_EGG 2
#define MON_DATA_HP 3
#include "aurora_individual.h"
#include "data/aurora_individual_art.h"

/* Production pure record/asset validation is injected here. */
/* PRODUCTION_VALIDATION */

struct BoxPokemon { u32 personality, otId; u16 species; bool egg, bad; };
struct Pokemon { struct BoxPokemon box; u16 hp, moves[4]; u8 level, iv; };
static struct Pokemon gParties[1][PARTY_SIZE];
static struct BoxPokemon storage[TOTAL_BOXES_COUNT][IN_BOX_COUNT];
static struct { struct { u8 filler[104]; } pokedex; } save;
static typeof(save) *gSaveBlock2Ptr = &save;
static u16 gSpecialVar_0x8004, gSpecialVar_Result;
u16 gAuroraIndividualPartyState;
static u16 quest = SIGNAL_QUEST_REPORTED;
static u32 created, pokemonFlag;
static u8 gBattleOutcome;
static struct { u16 playerMon1Species; } gBattleResults;
static u16 helixStage;
static bool32 helixValid = TRUE;
// Public native API doubles also support harnesses that reuse only this setup.
bool32 HelixGenesisCanContinue(void) { return helixValid; }
u16 HelixGenesisStage(void) { return helixStage; }
static u16 ReadIndividualState(void) { return AuroraIndividualReadState(save.pokedex.filler, 104); }
static u16 VarGet(u16 id) { assert(id == VAR_SIGNAL_QUEST_STATE); return quest; }
static u32 GetBoxMonData(struct BoxPokemon *mon, u32 field) {
    switch (field) {
    case MON_DATA_SPECIES: return mon->species;
    case MON_DATA_IS_EGG: return mon->egg;
    case MON_DATA_SANITY_IS_BAD_EGG: return mon->bad;
    default: assert(false); return 0;
    }
}
static u32 GetMonData(struct Pokemon *mon, u32 field) { return field == MON_DATA_HP ? mon->hp : GetBoxMonData(&mon->box, field); }
static struct BoxPokemon *GetBoxedMonPtr(u8 box, u8 slot) { assert(box < TOTAL_BOXES_COUNT && slot < IN_BOX_COUNT); return &storage[box][slot]; }
static void CreateMonWithIVs(struct Pokemon *mon, u16 species, u8 level, u32 personality, u32 ot, u8 iv) {
    (void)ot; memset(mon, 0, sizeof(*mon));
    mon->box = (struct BoxPokemon){personality, READ_OTID_FROM_SAVE, species, false, false};
    mon->level = level; mon->iv = iv; mon->hp = 20; created++;
}
static u32 birthCalls;
void RecordMonBirthDate(struct Pokemon *mon) { assert(mon->box.species != 0); birthCalls++; }
static void SetMonMoveSlot(struct Pokemon *mon, u16 move, u8 slot) { assert(slot < 4); mon->moves[slot] = move; }
static u8 CalculatePlayerPartyCount(void) { u8 count = 0; while (count < PARTY_SIZE && gParties[0][count].box.species) count++; return count; }
static void FlagSet(u16 flag) { assert(flag == FLAG_SYS_POKEMON_GET); pokemonFlag = 1; }

/* PRODUCTION_COMPANION */

static void reset(void) {
    memset(&save, 0, sizeof(save)); memset(gParties, 0, sizeof(gParties)); memset(storage, 0, sizeof(storage));
    created = pokemonFlag = birthCalls = 0; quest = SIGNAL_QUEST_REPORTED; gBattleOutcome = 0;
    helixStage = 0; helixValid = TRUE;
    memset(&gBattleResults, 0, sizeof(gBattleResults));
}
static void expectIdentityUnchanged(const struct AuroraIndividualRecord *before) {
    struct AuroraIndividualRecord after; memcpy(&after, save.pokedex.filler, sizeof(after));
    assert(AuroraIndividualValidateRecord(&after)); assert(after.flags == AURORA_INDIVIDUAL_ISSUED);
    assert(memcmp(before->individualId, after.individualId, 64) == 0);
}
int main(void) {
    struct AuroraIndividualRecord legacy;
    struct Pokemon held, full[PARTY_SIZE];
    u8 saved[104];
    reset();
    JoinAuroraIndividualParty(); assert(gSpecialVar_Result == AI_BRIDGE_RESULT_INVALID && created == 0);
    CommitAuthoredIndividual(AURORA_INDIVIDUAL_PRESENT);
    memcpy(&legacy, save.pokedex.filler, sizeof(legacy));
    for (u32 i = 0; i < PARTY_SIZE; i++) gParties[0][i].box.species = 1;
    memcpy(full, gParties[0], sizeof(full)); memcpy(saved, save.pokedex.filler, 104);
    JoinAuroraIndividualParty();
    assert(gSpecialVar_Result == AURORA_INDIVIDUAL_RESULT_PARTY_FULL && created == 0);
    assert(memcmp(full, gParties[0], sizeof(full)) == 0 && memcmp(saved, save.pokedex.filler, 104) == 0);
    memset(gParties, 0, sizeof(gParties));
    JoinAuroraIndividualParty();
    assert(gSpecialVar_Result == AURORA_INDIVIDUAL_PARTY && created == 1 && pokemonFlag == 1);
    assert(gParties[0][0].level == 5 && gParties[0][0].iv == 15 && gParties[0][0].moves[0] == MOVE_WATER_GUN);
    expectIdentityUnchanged(&legacy); held = gParties[0][0];
    for (u32 i = 0; i < 10; i++) JoinAuroraIndividualParty();
    assert(created == 1 && memcmp(&held, &gParties[0][0], sizeof(held)) == 0);
    storage[13][29] = held.box; memset(gParties, 0, sizeof(gParties));
    JoinAuroraIndividualParty(); assert(gSpecialVar_Result == AURORA_INDIVIDUAL_BOXED && created == 1);
    // Legacy record with an existing PC individual adopts it, never duplicates.
    CommitAuthoredIndividual(AURORA_INDIVIDUAL_PRESENT);
    JoinAuroraIndividualParty(); assert(gSpecialVar_Result == AURORA_INDIVIDUAL_BOXED && created == 1); expectIdentityUnchanged(&legacy);
    memset(storage, 0, sizeof(storage));
    JoinAuroraIndividualParty(); assert(gSpecialVar_Result == AURORA_INDIVIDUAL_MISSING && created == 1);
    // An unrelated same-species mon cannot impersonate the immutable individual.
    gParties[0][0] = held; gParties[0][0].box.personality++;
    GetAuroraIndividualPartyState(); assert(gSpecialVar_Result == AURORA_INDIVIDUAL_MISSING);
    gParties[0][0] = held; gParties[0][0].box.otId++;
    GetAuroraIndividualPartyState(); assert(gSpecialVar_Result == AURORA_INDIVIDUAL_MISSING);
    gParties[0][0] = held; GetAuroraIndividualBattleReady(); assert(gSpecialVar_Result == TRUE);
    gParties[0][0].hp = 0; GetAuroraIndividualBattleReady(); assert(gSpecialVar_Result == FALSE);
    gParties[0][0] = held; gBattleOutcome = B_OUTCOME_WON; gBattleResults.playerMon1Species = 1;
    GetAuroraIndividualBattleWon(); assert(gSpecialVar_Result == FALSE);
    gBattleResults.playerMon1Species = SPECIES_LUMIFIN; GetAuroraIndividualBattleWon(); assert(gSpecialVar_Result == TRUE);
    save.pokedex.filler[30] ^= 1;
    memcpy(saved, save.pokedex.filler, 104); JoinAuroraIndividualParty();
    assert(gSpecialVar_Result == AI_BRIDGE_RESULT_INVALID && created == 1 && memcmp(saved, save.pokedex.filler, 104) == 0);
    assert(birthCalls == 0); // Legacy adoption and retries cannot invent birth dates.
    reset(); CreateAuthoredCompanion(0, TRUE); assert(birthCalls == 1);
    // A Helix journey cannot mint from a cached old specimen-only record.
    for (u16 stage = 1; stage <= 6; stage++) {
        reset(); CommitAuthoredIndividual(AURORA_INDIVIDUAL_PRESENT);
        memcpy(saved, save.pokedex.filler, sizeof(saved)); helixStage = stage;
        JoinAuroraIndividualParty();
        assert(gSpecialVar_Result == AI_BRIDGE_RESULT_INVALID && created == 0 && birthCalls == 0);
        assert(memcmp(saved, save.pokedex.filler, sizeof(saved)) == 0);
    }
    // Invalid/nonzero Helix binding must not masquerade as an empty legacy save.
    reset(); CommitAuthoredIndividual(AURORA_INDIVIDUAL_PRESENT);
    memcpy(saved, save.pokedex.filler, sizeof(saved)); helixValid = FALSE;
    JoinAuroraIndividualParty();
    assert(gSpecialVar_Result == AI_BRIDGE_RESULT_INVALID && created == 0);
    assert(memcmp(saved, save.pokedex.filler, sizeof(saved)) == 0);
    // Already owned party/PC individuals remain usable, without another issue.
    reset(); CreateAuthoredCompanion(0, FALSE); held = gParties[0][0]; helixStage = 6;
    memcpy(saved, save.pokedex.filler, sizeof(saved));
    JoinAuroraIndividualParty();
    assert(gSpecialVar_Result == AURORA_INDIVIDUAL_PARTY && created == 1);
    assert(memcmp(saved, save.pokedex.filler, sizeof(saved)) == 0);
    assert(memcmp(&held, &gParties[0][0], sizeof(held)) == 0);
    storage[13][29] = held.box; memset(gParties, 0, sizeof(gParties));
    JoinAuroraIndividualParty();
    assert(gSpecialVar_Result == AURORA_INDIVIDUAL_BOXED && created == 1 && birthCalls == 0);
    assert(memcmp(saved, save.pokedex.filler, sizeof(saved)) == 0);
    puts("party capacity, legacy adoption, PC duplicate prevention, native identity and battle participation passed");
    return 0;
}
