// PROOF ROM ONLY. This file is deliberately outside jev/native's automatic glob.
#include "global.h"
#include "battle.h"
#include "battle_setup.h"
#include "event_data.h"
#include "helix_engine_fixture.h"
#include "main.h"
#include "pokemon.h"
#include "script_menu.h"
#include "task.h"
#include "constants/moves.h"
#include "constants/species.h"
#include "constants/trainers.h"

STATIC_ASSERT(sizeof(struct HelixEngineFixtureView) == 52, EngineFixtureViewSize);
const u32 gHelixEngineFixtureDescriptor[8] = {
    HELIX_ENGINE_FIXTURE_MAGIC, 1, 52, TRAINER_HELIX_ENGINE_FIXTURE, HELIX_ENGINE_FIXTURE_CASE_COUNT, 1, 2, 3
};
EWRAM_DATA volatile struct HelixEngineFixtureView gHelixEngineFixtureView = {0};
static EWRAM_DATA struct {
    u16 phase, scenario, count;
    struct Pokemon party[PARTY_SIZE];
    struct Bag bag;
    u32 money, key;
    u8 trainer[4], namespace[12], genesis[52];
} sFixture = {0};
static EWRAM_DATA u32 sFixtureEpoch = 0;

static void Store(struct HelixEngineFixtureView *view)
{
    u32 seq = gHelixEngineFixtureView.sequence + 2;
    if (seq < 2) seq = 2;
    view->sequence = seq - 1; view->sequenceEnd = seq;
    gHelixEngineFixtureView.sequence = seq - 1;
    asm volatile ("" ::: "memory");
    gHelixEngineFixtureView = *view;
    asm volatile ("" ::: "memory");
    gHelixEngineFixtureView.sequence = seq;
}
static bool32 SameOwner(void)
{
    return sFixture.phase && gSaveBlock1Ptr && gSaveBlock2Ptr && gSaveBlock3Ptr
        && !memcmp(sFixture.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        && !memcmp(sFixture.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12)
        && !memcmp(sFixture.genesis, gSaveBlock1Ptr->filler1, sizeof(sFixture.genesis));
}
static void RestoreFixturePocket(struct ItemSlot *slots, u32 count, u16 keyDelta)
{
    u32 i;
    for (i = 0; i < count; i++) slots[i].quantity ^= keyDelta;
}
static void RestoreFixtureResources(void)
{
    u32 keyDelta = sFixture.key ^ gSaveBlock2Ptr->encryptionKey;
    RestoreFixturePocket(sFixture.bag.items, ARRAY_COUNT(sFixture.bag.items), keyDelta);
    RestoreFixturePocket(sFixture.bag.keyItems, ARRAY_COUNT(sFixture.bag.keyItems), keyDelta);
    RestoreFixturePocket(sFixture.bag.pokeBalls, ARRAY_COUNT(sFixture.bag.pokeBalls), keyDelta);
    RestoreFixturePocket(sFixture.bag.TMsHMs, ARRAY_COUNT(sFixture.bag.TMsHMs), keyDelta);
    RestoreFixturePocket(sFixture.bag.berries, ARRAY_COUNT(sFixture.bag.berries), keyDelta);
    gSaveBlock1Ptr->bag = sFixture.bag;
    gSaveBlock1Ptr->money = sFixture.money ^ keyDelta;
}
void HelixEngineFixtureReset(void)
{
    memset(&sFixture, 0, sizeof(sFixture));
    memset((void *)&gHelixEngineFixtureView, 0, sizeof(gHelixEngineFixtureView));
    sFixtureEpoch = 0;
}
bool32 HelixEngineFixtureActive(void)
{
    return SameOwner() && TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_ENGINE_FIXTURE;
}

// All construction is ordinary native Pokemon code. No accepted Helix identity,
// profile, stat or existing individual's HP is edited. The original party is
// retained separately before the temporary party is installed.
static void CreateFixtureMon(struct Pokemon *mon, bool32 player)
{
    u16 scenario = sFixture.scenario;
    bool32 fish = (scenario == 2 && player) || (scenario >= 3 && !player);
    u16 species = fish ? SPECIES_MAGIKARP : SPECIES_GEODUDE;
    // Proof-only one-HP finishers use the engine's always-hit move. Tackle's
    // native accuracy roll can miss and legitimately produce neither-faints.
    u16 move = scenario == 1 ? MOVE_HARDEN : fish ? MOVE_SPLASH
        : scenario == 4 ? MOVE_EXPLOSION : MOVE_SWIFT;
    u32 value = 0, slot;
#if HELIX_CATALOG_FIXTURE_BUILD
    if (scenario >= 5)
    {
        // Eight explicit native-engine cases. Stat stages and RNG are never
        // injected. Floors and later misses must emerge through ordinary turns.
        species = player ? SPECIES_GEODUDE : SPECIES_CHANSEY;
        move = player ? MOVE_MUD_SLAP : MOVE_SPLASH;
        if (scenario == 5) { species = player ? SPECIES_GEODUDE : SPECIES_MAGIKARP; move = player ? MOVE_QUICK_ATTACK : MOVE_TACKLE; }
        if (scenario == 6) { species = SPECIES_GEODUDE; move = MOVE_QUICK_ATTACK; }
        if (scenario == 7 || scenario == 10) { if (!player) move = MOVE_TACKLE; }
        if (scenario == 9 && !player) species = SPECIES_ZUBAT;
        if (scenario == 11) { species = SPECIES_GEODUDE; move = player ? MOVE_QUICK_ATTACK : MOVE_HARDEN; }
        if (scenario == 12 && player) move = MOVE_QUICK_ATTACK;
    }
#endif
    // All temporary mons are level 5: current-generation obedience also checks
    // an owned mon's met level. Always-hit damage is sufficient against one HP.
    CreateMonWithIVs(mon, species, 5, player || scenario == 6 ? 0xA17E1201u : 0xA17E1202u,
        player ? OTID_STRUCT_PLAYER_ID : OTID_STRUCT_PRESET(0xF17E0002u), 15);
    for (slot = 0; slot < 4; slot++) SetMonMoveSlot(mon, slot ? MOVE_NONE : move, slot);
#if HELIX_CATALOG_FIXTURE_BUILD
    if (scenario == 5 || scenario == 6 || (scenario == 12 && player))
    {
        if (scenario == 12 && player) SetMonMoveSlot(mon, MOVE_MUD_SLAP, 1);
        value = 1; SetMonData(mon, MON_DATA_PP1, &value);
        if (scenario == 12 && player) SetMonData(mon, MON_DATA_PP2, &value);
        value = 0;
    }
#endif
    SetMonData(mon, MON_DATA_ABILITY_NUM, &value);
    SetMonData(mon, MON_DATA_HELD_ITEM, &value);
    value = BLOCK_AI_DYNAMAX; SetMonData(mon, MON_DATA_DYNAMAX_LEVEL, &value);
    value = TYPE_MYSTERY; SetMonData(mon, MON_DATA_TERA_TYPE, &value);
    if ((scenario == 2 && player) || (scenario == 3 && !player) || scenario == 4 || scenario == 5)
    { value = 1; SetMonData(mon, MON_DATA_HP, &value); }
}

void PrepareHelixEngineFixture(void)
{
    struct HelixEngineFixtureView view = {0};
    u16 scenario = gSpecialVar_0x8004;
    gSpecialVar_Result = 0;
    if (gMain.inBattle || sFixture.phase || scenario < 1 || scenario > HELIX_ENGINE_FIXTURE_CASE_COUNT
        || !gSaveBlock1Ptr || !gSaveBlock2Ptr || !gSaveBlock3Ptr
        || gPartiesCount[0] > PARTY_SIZE || sFixtureEpoch == 0xFFFFFFFFu) return;
    sFixture.key = gSaveBlock2Ptr->encryptionKey; sFixture.money = gSaveBlock1Ptr->money;
    sFixture.bag = gSaveBlock1Ptr->bag; sFixture.count = gPartiesCount[0];
    memcpy(sFixture.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    memcpy(sFixture.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    memcpy(sFixture.genesis, gSaveBlock1Ptr->filler1, sizeof(sFixture.genesis));
    memcpy(sFixture.party, gParties[0], sizeof(sFixture.party));
    sFixture.scenario = scenario; sFixture.phase = 1;
    memset(gParties[0], 0, sizeof(sFixture.party));
    CreateFixtureMon(&gParties[0][0], TRUE); gPartiesCount[0] = 1;
    view.magic = HELIX_ENGINE_FIXTURE_MAGIC; view.version = 1; view.size = sizeof(view);
    view.scenario = scenario; view.phase = 1; view.epoch = ++sFixtureEpoch; Store(&view);
    gSpecialVar_Result = 1;
}
bool32 HelixEngineFixtureCreateParty(struct Pokemon *party, u16 trainer)
{
    struct HelixEngineFixtureView view;
    if (trainer != TRAINER_HELIX_ENGINE_FIXTURE || sFixture.phase != 1 || !SameOwner()) return FALSE;
    memset(party, 0, PARTY_SIZE * sizeof(*party)); CreateFixtureMon(&party[0], FALSE);
    sFixture.phase = 2; view = gHelixEngineFixtureView; view.phase = 2; Store(&view);
    return TRUE;
}
void HelixEngineFixtureObserve(u32 battler)
{
    struct HelixEngineFixtureView view = gHelixEngineFixtureView;
    u32 i;
    if (battler || !gMain.inBattle || !HelixEngineFixtureActive() || sFixture.phase != 2
        || gBattleOutcome || view.phase != 2 || gBattlersCount != 2) return;
    for (i = 0; i < 2; i++)
    {
        view.beforeHp[i] = gBattleMons[i].hp; view.maxHp[i] = gBattleMons[i].maxHP;
        view.moves[i] = gBattleMons[i].moves[0];
    }
    view.turnBefore = gBattleResults.battleTurnCounter; view.phase = 3; Store(&view);
}
static void RecordComplete(void)
{
    struct HelixEngineFixtureView view = gHelixEngineFixtureView;
    u32 i;
    if (!HelixEngineFixtureActive() || sFixture.phase != 2 || view.phase != 3 || view.completed) return;
    for (i = 0; i < 2; i++) view.afterHp[i] = gBattleMons[i].hp;
    view.faintClass = (!view.afterHp[0]) | ((!view.afterHp[1]) << 1);
    view.turnAfter = gBattleResults.battleTurnCounter;
    view.outcome = gBattleOutcome; view.completed = 1; view.phase = 4; Store(&view);
}
void HelixEngineFixtureFinishTurn(void) { RecordComplete(); }
void HelixEngineFixtureCaptureOutcome(void)
{
    if (gBattleOutcome >= B_OUTCOME_WON && gBattleOutcome <= B_OUTCOME_DREW) RecordComplete();
}
void FinishHelixEngineFixture(void)
{
    struct HelixEngineFixtureView view = gHelixEngineFixtureView;
    gSpecialVar_Result = 0;
    if (gMain.inBattle) return;
    if (SameOwner())
    {
        memcpy(gParties[0], sFixture.party, sizeof(sFixture.party)); gPartiesCount[0] = sFixture.count;
        RestoreFixtureResources();
        gSpecialVar_Result = 1;
    }
    memset(&sFixture, 0, sizeof(sFixture));
    view.phase = 5; Store(&view); // Retain observed evidence; no save receipt.
}
#define FIXTURE_OPTION(text) {COMPOUND_STRING(text), {NULL}}
static const struct MenuAction sFixtureMenu[] = {
#if HELIX_CATALOG_FIXTURE_BUILD
    FIXTURE_OPTION("Priority KO / PP1"), FIXTURE_OPTION("Equal priority tie"),
    FIXTURE_OPTION("Accuracy drop"), FIXTURE_OPTION("Accuracy floor"),
    FIXTURE_OPTION("Ground immunity"), FIXTURE_OPTION("Later hit or miss"),
    FIXTURE_OPTION("Normal resistance"), FIXTURE_OPTION("PP exhaustion"),
    FIXTURE_OPTION("Leave")
#else
    FIXTURE_OPTION("Neither faints"), FIXTURE_OPTION("Player faints"),
    FIXTURE_OPTION("Opponent faints"), FIXTURE_OPTION("Both faint"), FIXTURE_OPTION("Leave")
#endif
};
void ShowHelixEngineFixtureMenu(void)
{
    u32 task;
    gSpecialVar_Result = 0;
    if (gMain.inBattle || sFixture.phase) return;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS) return;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0, sFixtureMenu, ARRAY_COUNT(sFixtureMenu));
    gSpecialVar_Result = 99;
}
