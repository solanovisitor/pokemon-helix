#include "global.h"
#include "battle.h"
#include "battle_controllers.h"
#include "battle_setup.h"
#include "helix_genesis.h"
#include "helix_decisions.h"
#include "helix_practice.h"
#include "helix_tactical_training.h"
#include "constants/items.h"
#include "constants/trainers.h"

STATIC_ASSERT(sizeof(struct HelixDecisionBattler) == 64, HelixDecisionBattlerSize);
STATIC_ASSERT(sizeof(struct HelixDecisionSnapshot) == 196, HelixDecisionSnapshotSize);
STATIC_ASSERT(NUM_BATTLE_STATS == 8, HelixDecisionStageCount);
EWRAM_DATA volatile struct HelixDecisionSnapshot gHelixDecisionSnapshot = {0};
EWRAM_DATA static u32 sEpoch = 0;
EWRAM_DATA static u32 sRevision = 0;
EWRAM_DATA static u32 sMenu = 0;
EWRAM_DATA static bool8 sActive = FALSE;

const volatile u32 gHelixDecisionDescriptor[16] = {
    HELIX_DECISION_MAGIC, HELIX_DECISION_VERSION, sizeof(struct HelixDecisionSnapshot),
    sizeof(struct HelixDecisionBattler), 64, 128, 192, 24,
    28, 32, 48, 50, 12, 16, 20, HELIX_DECISION_POLICY,
};

static void Store(struct HelixDecisionSnapshot *next)
{
    u32 seq = gHelixDecisionSnapshot.sequence + 2;
    if (seq < 2) seq = 2;
    gHelixDecisionSnapshot.sequence = seq - 1;
    asm volatile ("" ::: "memory");
    next->magic = HELIX_DECISION_MAGIC;
    next->version = HELIX_DECISION_VERSION;
    next->size = sizeof(*next);
    // Authentication can cross VBlank. Date the completed publication, not
    // the beginning of validation; consumers still require this exact frame.
    next->frame = gMain.vblankCounter1;
    next->sequence = seq - 1;
    next->sequenceEnd = seq;
    gHelixDecisionSnapshot = *next;
    asm volatile ("" ::: "memory");
    gHelixDecisionSnapshot.sequence = seq;
}

void HelixDecisionsInvalidate(void)
{
    struct HelixDecisionSnapshot next = {0};
    if (gHelixDecisionSnapshot.status != HELIX_DECISION_INACTIVE)
        sRevision++;
    next.battleEpoch = sEpoch;
    next.revision = sRevision;
    next.frame = gMain.vblankCounter1;
    Store(&next);
    sMenu = 0;
    sActive = FALSE;
}

void HelixDecisionsBeginBattle(void)
{
    sEpoch++;
    HelixDecisionsInvalidate();
}

void HelixDecisionsPublish(u32 battler, u32 menu)
{
    if (gHelixDecisionDescriptor[0] != HELIX_DECISION_MAGIC
        || gHelixDecisionDescriptor[1] != HELIX_DECISION_VERSION
        || gHelixDecisionDescriptor[2] != sizeof(struct HelixDecisionSnapshot)) return;
    if (battler == 0 && (menu == 1 || menu == 2))
    {
        sMenu = menu;
        // Controller input runs in CB1, before the ordinary CB2 observer tick.
        // Give advice/replay current-frame facts, then retain the menu marker
        // so CB2 can revalidate after native input has changed controller state.
        HelixDecisionsTick();
        sMenu = menu;
    }
}

static bool32 IsCoveredMove(u16 move, bool32 training)
{
    return move == MOVE_NONE || move == MOVE_TACKLE || move == MOVE_WATER_GUN
        || move == MOVE_CONFUSION || move == MOVE_GROWL || move == MOVE_SWIFT
        || (training && move == MOVE_PROTECT) || move == MOVE_HARDEN || move == MOVE_QUICK_ATTACK || move == MOVE_MUD_SLAP;
}

static bool32 HasUnsupportedVolatile(const struct BattlePokemon *mon, bool32 training)
{
    // Reject mechanical volatiles outside confusion. Move-end increments the
    // Metronome counter even without its item; ITEM_NONE is enforced below, so
    // this bookkeeping cannot affect the accepted moves or their legality.
    struct Volatiles rest = mon->volatiles;
    struct Volatiles zero = {0};
    rest.confusionTimer = 0;
    if (training) rest.consecutiveMoveUses = 0;
    rest.usedMoves = 0;
    rest.metronomeItemCounter = 0;
    // A previous confusion self-hit sets this bookkeeping bit. Its only
    // mechanical readers require rampage or uproar, both rejected below.
    rest.unableToUseMove = 0;
    rest.weatherAbilityDone = 0;
    rest.terrainAbilityDone = 0;
    return memcmp(&rest, &zero, sizeof(rest)) != 0;
}

static u32 ReadBattler(struct HelixDecisionBattler *out, u32 battler, u16 resolved, bool32 training)
{
    const struct BattlePokemon *mon = &gBattleMons[battler];
    u32 flags = 0, i;
    out->species = mon->species;
    out->hp = mon->hp;
    out->maxHp = mon->maxHP;
    out->attack = mon->attack;
    out->defense = mon->defense;
    out->speed = mon->speed;
    out->spAttack = mon->spAttack;
    out->spDefense = mon->spDefense;
    out->level = mon->level;
    out->item = mon->item;
    out->ability = mon->ability;
    out->status = mon->status1;
    out->confusionTurns = mon->volatiles.confusionTimer != 0; // Public condition, never hidden duration.
    out->resolved = resolved;
    if (training)
    {
        out->protectUses = mon->volatiles.consecutiveMoveUses;
        out->lastResultingWasProtect = gLastResultingMoves[battler] == MOVE_PROTECT;
    }
    out->lastMove = gLastMoves[battler];
    out->disabledMove = mon->volatiles.disabledMove;
    out->encoredMove = mon->volatiles.encoredMove;
    out->choicedMove = gBattleStruct->choicedMove[battler];
    out->tauntTurns = mon->volatiles.tauntTimer != 0;
    out->encoreTurns = mon->volatiles.encoreTimer != 0;
    out->throatChopTurns = mon->volatiles.throatChopTimer != 0;
    for (i = 0; i < 3; i++) out->types[i] = mon->types[i];
    for (i = 0; i < 8; i++) out->stages[i] = mon->statStages[i];
    for (i = 0; i < 4; i++)
    {
        out->moves[i] = mon->moves[i];
        out->pp[i] = mon->pp[i];
        if (!IsCoveredMove(mon->moves[i], training)) flags |= HELIX_DECISION_BAD_MOVE;
        if (mon->moves[i] != MOVE_NONE && mon->pp[i] != 0) out->legalMask |= 1u << i;
    }
    if (mon->item != ITEM_NONE || mon->ability != ABILITY_ILLUMINATE)
        flags |= HELIX_DECISION_ITEM_ABILITY;
    // Hearts 0..2 have identical combat behavior for the eight covered moves.
    // Native affection survival begins at three; retain that unsupported gate.
    if (mon->status1 != 0 || mon->affectionHearts >= AFFECTION_THREE_HEARTS)
        flags |= HELIX_DECISION_STATUS;
    if (HasUnsupportedVolatile(mon, training)) flags |= HELIX_DECISION_VOLATILE;
    if (training)
    {
        const u16 expected[2][4] = {{MOVE_TACKLE, MOVE_WATER_GUN, MOVE_HARDEN, MOVE_PROTECT},
            {MOVE_WATER_GUN, MOVE_QUICK_ATTACK, MOVE_MUD_SLAP, MOVE_PROTECT}};
        for (i = 0; i < 4; i++)
        {
            u16 wanted = expected[battler][i];
            if (mon->moves[i] != wanted) flags |= HELIX_DECISION_BAD_MOVE;
        }
        for (i = 0; i < 3; i++) if (mon->types[i] >= 21) flags |= HELIX_DECISION_FIELD;
        for (i = 0; i < 8; i++) if (mon->statStages[i] > 12) flags |= HELIX_DECISION_VOLATILE;
    }
    if (!out->legalMask) flags |= HELIX_DECISION_NO_MOVES;
    return flags;
}

static u32 StateHash(const struct HelixDecisionSnapshot *next)
{
    // Context hash, not authentication. SHA-256/ROM/ELF binding is host-owned.
    const u8 *bytes = (const u8 *)next;
    u32 hash = 2166136261u, i;
    for (i = 28; i < 192; i++) hash = (hash ^ bytes[i]) * 16777619u;
    return hash;
}

void HelixDecisionsTick(void)
{
    struct HelixDecisionSnapshot next = {0};
    struct FieldTimer noField = {0};
    u32 menu = sMenu, i;
    u16 expansionIdentity, opponentIdentity, trainingIdentity;
    sMenu = 0;
    if (!gMain.inBattle || !gBattleStruct || gBattleOutcome
        || (TRAINER_BATTLE_PARAM.opponentA != TRAINER_HELIX_NOA
            && (TRAINER_BATTLE_PARAM.opponentA != TRAINER_HELIX_PRACTICE || !HelixPractice_IsActive())))
    {
        if (sActive || gHelixDecisionSnapshot.status != HELIX_DECISION_INACTIVE)
            HelixDecisionsInvalidate();
        return;
    }
    if (menu != 2 || gBattlerControllerFuncs[0] != HandleInputChooseMove
        || !(gBattleControllerExecFlags & 1u))
    {
        if (gHelixDecisionSnapshot.status != HELIX_DECISION_INACTIVE)
            HelixDecisionsInvalidate();
        return;
    }
    if (!sActive) sActive = TRUE;
    // Validate the optional opponent once for this publication. Repeated
    // owner/party validation adds latency and could mix separate observations.
    trainingIdentity = HelixTrainingOpponentIdentity();
    expansionIdentity = trainingIdentity ? 0 : HelixExpansionOpponentIdentity();
    opponentIdentity = trainingIdentity ? trainingIdentity : expansionIdentity ? expansionIdentity : gHelixGenesisResolvedBattlers[1];
    next.battleEpoch = sEpoch;
    next.battlerCount = gBattlersCount;
    next.battleFlags = gBattleTypeFlags;
    next.knowledgePolicy = trainingIdentity ? HELIX_DECISION_TRAINING_POLICY : expansionIdentity ? HELIX_DECISION_CATALOG_POLICY : HELIX_DECISION_POLICY;
    next.menu = menu;
    next.turn = gBattleResults.battleTurnCounter;
    next.weather = gBattleWeather;
    next.field = gFieldStatuses;
    next.sides[0] = gSideStatuses[0];
    next.sides[1] = gSideStatuses[1];
    next.founder = gHelixGenesisResolvedBattlers[0];
    if (gBattlersCount != 2 || !(gBattleTypeFlags & BATTLE_TYPE_TRAINER)
        || (gBattleTypeFlags & (BATTLE_TYPE_LINK | BATTLE_TYPE_RECORDED | BATTLE_TYPE_DOUBLE)))
        next.unsupported |= HELIX_DECISION_BAD_BATTLE;
    if ((next.founder != 1 && next.founder != 2)
        || !HELIX_DECISION_PUBLIC_IDENTITY(next.knowledgePolicy, opponentIdentity))
        next.unsupported |= HELIX_DECISION_BAD_INDIVIDUAL;
    if (gBattleWeather || gFieldStatuses || gSideStatuses[0] || gSideStatuses[1]
        || memcmp(&gFieldTimers, &noField, sizeof(noField)))
        next.unsupported |= HELIX_DECISION_FIELD;
    if (gBattleStruct->gimmick.playerSelect || gBattleStruct->gimmick.toActivate)
        next.unsupported |= HELIX_DECISION_GIMMICK;
    for (i = 0; i < sizeof(gBattleStruct->gimmick.activeGimmick); i++)
        if (((const u8 *)gBattleStruct->gimmick.activeGimmick)[i] != GIMMICK_NONE)
            next.unsupported |= HELIX_DECISION_GIMMICK;
    for (i = 0; i < 2; i++)
        next.unsupported |= ReadBattler(&next.battlers[i], i, i ? opponentIdentity : next.founder, trainingIdentity != 0);
    next.status = HELIX_DECISION_NOT_MENU;
    if (menu == 2 && gBattlerControllerFuncs[0] == HandleInputChooseMove
        && (gBattleControllerExecFlags & 1u) && gBattleMons[0].hp && gBattleMons[1].hp)
    {
        next.status = next.unsupported ? HELIX_DECISION_UNSUPPORTED : HELIX_DECISION_READY;
        if (!next.unsupported)
        {
            next.legalMask = next.battlers[0].legalMask;
            next.opponentLegalMask = next.battlers[1].legalMask;
        }
    }
    // Unsupported candidates must never escape as eligible actions.
    if (next.status != HELIX_DECISION_READY)
        for (i = 0; i < 2; i++) next.battlers[i].legalMask = 0;
    next.stateHash = StateHash(&next);
    if (next.stateHash != gHelixDecisionSnapshot.stateHash) sRevision++;
    next.revision = sRevision;
    Store(&next);
}
