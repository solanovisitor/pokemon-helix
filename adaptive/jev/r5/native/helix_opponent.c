// Optional practice-only public style selector with a bounded external lease.
#include "global.h"
#include "battle.h"
#include "battle_controllers.h"
#include "battle_setup.h"
#include "helix_genesis.h"
#include "helix_decisions.h"
#include "helix_practice.h"
#include "helix_opponent.h"
#include "helix_tactical_training.h"
#include "helix_tactical_policy.h"
#include "helix_field_decisions.h"
#ifndef HELIX_PRACTICE_STYLES_ENABLED
#define HELIX_PRACTICE_STYLES_ENABLED 0
#endif
#include "constants/items.h"
#include "constants/trainers.h"

EWRAM_DATA volatile u16 gHelixOpponentView[12] = {0};
const volatile u32 gHelixOpponentDescriptor[8] = {
    HELIX_OPPONENT_POLICY, sizeof(gHelixOpponentView), TRAINER_HELIX_PRACTICE,
    HELIX_OPPONENT_STYLE_COUNT, HELIX_OPPONENT_SOURCE_LOCAL, HELIX_OPPONENT_SOURCE_NATIVE,
    HELIX_OPPONENT_NO_SLOT, HELIX_PRACTICE_STYLES_ENABLED,
};

struct OpponentPublicContext {
    struct HelixFieldBattleTail battle;
    u32 generation, battleFlags;
    u16 trainer, founders[2], stats[2][5], abilities[2];
    u8 types[2][3], confused[2];
};
static EWRAM_DATA struct OpponentPublicContext sOpponentContext = {0};
static EWRAM_DATA struct HelixFieldDecisionSnapshot sOpponentRequest = {0};
static EWRAM_DATA u32 sOpponentGeneration = 0;
static EWRAM_DATA bool8 sOpponentPending = FALSE;

void HelixOpponentReset(void)
{
    u32 i;
    if (sOpponentPending) HelixFieldCancelExternal(&sOpponentRequest);
    sOpponentPending = FALSE;
    if (++sOpponentGeneration == 0) sOpponentGeneration = 1;
    for (i = 0; i < 12; i++) gHelixOpponentView[i] = 0;
}

static bool32 SupportedMove(u16 move, bool32 training)
{
    return move == MOVE_NONE || move == MOVE_TACKLE || move == MOVE_WATER_GUN
        || move == MOVE_CONFUSION || move == MOVE_GROWL
        || (training && move == MOVE_PROTECT) || move == MOVE_SWIFT || move == MOVE_HARDEN
        || move == MOVE_QUICK_ATTACK || move == MOVE_MUD_SLAP;
}

static bool32 SupportedMon(const struct BattlePokemon *mon, bool32 training)
{
    struct Volatiles rest = mon->volatiles, zero = {0};
    u32 i;
    // Affection's first mechanical effect starts at three hearts. Lower values
    // are inert for this move kit; leave the actual engine/owned mon untouched.
    if (!mon->hp || mon->hp > mon->maxHP || mon->item != ITEM_NONE
        || mon->ability != ABILITY_ILLUMINATE || mon->status1
        || mon->affectionHearts >= AFFECTION_THREE_HEARTS)
        return FALSE;
    // Remaining confusion duration is ignored; the selector only sees condition.
    rest.confusionTimer = 0;
    if (training) rest.consecutiveMoveUses = 0;
    rest.usedMoves = 0;
    // Native move-end updates this even without Metronome. The ITEM_NONE gate
    // above makes it inert; clear only our copy, never the engine's counter.
    rest.metronomeItemCounter = 0;
    // Previous-turn inability only affects unsupported rampage/uproar timers.
    // Confusion self-hits can set it with this kit; do not erase the live bit.
    rest.unableToUseMove = 0;
    rest.weatherAbilityDone = 0;
    rest.terrainAbilityDone = 0;
    if (memcmp(&rest, &zero, sizeof(rest))) return FALSE;
    for (i = 0; i < 4; i++) if (!SupportedMove(mon->moves[i], training)) return FALSE;
    return TRUE;
}

u16 HelixOpponentGetLegalMask(u32 battler)
{
    struct FieldTimer noField = {0};
    u32 i, mask = 0;
    if (battler != 1 || !HelixPractice_IsActive()
        || TRAINER_BATTLE_PARAM.opponentA != TRAINER_HELIX_PRACTICE
        || !gMain.inBattle || !gBattleStruct || gBattleOutcome || gBattlersCount != 2
        || !(gBattleTypeFlags & BATTLE_TYPE_TRAINER)
        || (gBattleTypeFlags & (BATTLE_TYPE_LINK | BATTLE_TYPE_RECORDED | BATTLE_TYPE_DOUBLE))
        || (gHelixGenesisResolvedBattlers[0] != 1 && gHelixGenesisResolvedBattlers[0] != 2)
        || (HelixTrainingIsActive() ? HelixTrainingOpponentIdentity() != 6 : HelixExpansionBattleIsActive()
            ? (HelixExpansionOpponentIdentity() != 4 && HelixExpansionOpponentIdentity() != 5)
            : gHelixGenesisResolvedBattlers[1] != 3)
        || gBattleWeather || gFieldStatuses || gSideStatuses[0] || gSideStatuses[1]
        || memcmp(&gFieldTimers, &noField, sizeof(noField))
        || gBattleStruct->gimmick.playerSelect || gBattleStruct->gimmick.toActivate)
        return 0;
    for (i = 0; i < sizeof(gBattleStruct->gimmick.activeGimmick); i++)
        if (((const u8 *)gBattleStruct->gimmick.activeGimmick)[i] != GIMMICK_NONE) return 0;
    if (!SupportedMon(&gBattleMons[0], HelixTrainingIsActive()) || !SupportedMon(&gBattleMons[1], HelixTrainingIsActive())) return 0;
    for (i = 0; i < 4; i++)
        if (gBattleMons[1].moves[i] && gBattleMons[1].pp[i]) mask |= 1u << i;
    return mask;
}

static u16 FindMove(u32 mask, u16 move)
{
    u32 i;
    for (i = 0; i < 4; i++)
        if ((mask & (1u << i)) && gBattleMons[1].moves[i] == move) return i;
    return HELIX_OPPONENT_NO_SLOT;
}

static u16 HighestBasePower(u32 mask)
{
    u32 i, power, bestPower = 0;
    u16 best = HELIX_OPPONENT_NO_SLOT;
    for (i = 0; i < 4; i++)
    {
        if (!(mask & (1u << i))) continue;
        switch (gBattleMons[1].moves[i])
        {
        case MOVE_SWIFT: power = 60; break;
        case MOVE_CONFUSION: power = 50; break;
        case MOVE_TACKLE: case MOVE_WATER_GUN: case MOVE_QUICK_ATTACK: power = 40; break;
        case MOVE_MUD_SLAP: power = 20; break;
        default: power = 0; break;
        }
        if (best == HELIX_OPPONENT_NO_SLOT || power > bestPower)
        { best = i; bestPower = power; }
    }
    return best;
}

static void TrainingPublic(struct HelixDecisionBattler *out, u32 battler)
{
    const struct BattlePokemon *mon = &gBattleMons[battler];
    memset(out, 0, sizeof(*out));
    memcpy(out->moves, mon->moves, sizeof(out->moves));
    memcpy(out->pp, mon->pp, sizeof(out->pp));
    memcpy(out->types, mon->types, sizeof(out->types));
    memcpy(out->stages, mon->statStages, sizeof(out->stages));
    out->ability = mon->ability;
    out->lastMove = gLastMoves[battler];
    out->protectUses = mon->volatiles.consecutiveMoveUses;
    out->lastResultingWasProtect = gLastResultingMoves[battler] == MOVE_PROTECT;
}

u16 HelixOpponentSelectSlot(u32 style, u32 legalMask)
{
    u16 slot = HELIX_OPPONENT_NO_SLOT;
    u32 i;
    bool32 physicalThreat = FALSE;
    if (style >= HELIX_OPPONENT_STYLE_COUNT || !legalMask || (legalMask & ~15u))
        return HELIX_OPPONENT_NO_SLOT;
    if (HelixTrainingIsActive())
    {
        struct HelixDecisionBattler self, opponent;
        TrainingPublic(&self, 1); TrainingPublic(&opponent, 0);
        if (HelixTacticalGuardTurn(gBattleResults.battleTurnCounter, &self, legalMask))
            return FindMove(legalMask, MOVE_PROTECT);
        if (HelixTacticalAccuracySetupUseful(&opponent))
            slot = FindMove(legalMask, MOVE_MUD_SLAP);
        if (slot == HELIX_OPPONENT_NO_SLOT)
            slot = HelixTacticalPressureSlot(&self, &opponent, legalMask);
        return slot != HELIX_OPPONENT_NO_SLOT ? slot : HighestBasePower(legalMask);
    }
    // This public tutorial discloses both move kits; no pending player action,
    // private duration, RNG, AI score, or unseen party is read here.
    for (i = 0; i < 4; i++)
        if ((gBattleMons[0].moves[i] == MOVE_TACKLE || gBattleMons[0].moves[i] == MOVE_QUICK_ATTACK)
            && gBattleMons[0].pp[i]) physicalThreat = TRUE;
    switch (style)
    {
    case HELIX_OPPONENT_TUTOR:
        // Reproducible exercise: defense, resistance, then a special attack.
        if (gBattleResults.battleTurnCounter % 3 == 0 && gBattleMons[1].statStages[STAT_DEF] < MAX_STAT_STAGE)
            slot = FindMove(legalMask, MOVE_HARDEN);
        else if (gBattleResults.battleTurnCounter % 3 == 1)
            slot = FindMove(legalMask, MOVE_WATER_GUN);
        break;
    case HELIX_OPPONENT_CAUTIOUS:
        if (physicalThreat && (u32)gBattleMons[1].hp * 3 > gBattleMons[1].maxHP
            && gBattleMons[1].statStages[STAT_DEF] < DEFAULT_STAT_STAGE + 2)
            slot = FindMove(legalMask, MOVE_HARDEN);
        break;
    case HELIX_OPPONENT_TACTICAL:
        // One visible accuracy drop; never claim a future miss or a KO forecast.
        if (gBattleMons[0].statStages[STAT_ACC] >= DEFAULT_STAT_STAGE
            && gBattleMons[0].types[0] != TYPE_FLYING && gBattleMons[0].types[1] != TYPE_FLYING
            && gBattleMons[0].types[2] != TYPE_FLYING)
            slot = FindMove(legalMask, MOVE_MUD_SLAP);
        if (slot != HELIX_OPPONENT_NO_SLOT) break;
        if (gLastMoves[0] == MOVE_TACKLE && gBattleMons[1].statStages[STAT_DEF] < DEFAULT_STAT_STAGE + 1)
            slot = FindMove(legalMask, MOVE_HARDEN);
        else if (gBattleMons[0].statStages[STAT_DEF] <= DEFAULT_STAT_STAGE
                 && gBattleMons[1].statStages[STAT_ATK] >= DEFAULT_STAT_STAGE)
            slot = FindMove(legalMask, MOVE_TACKLE);
        break;
    case HELIX_OPPONENT_AGGRESSIVE:
        // Authored tempo preference, not an estimate of damage or victory.
        slot = FindMove(legalMask, MOVE_QUICK_ATTACK);
        break;
    }
    return slot != HELIX_OPPONENT_NO_SLOT ? slot : HighestBasePower(legalMask);
}


static void CaptureContext(struct OpponentPublicContext *out, u16 style, u16 mask)
{
    u32 who, i;
    memset(out, 0, sizeof(*out));
    out->battle.battler = 1;out->battle.style = style;
    out->battle.opponentLegalMask = mask;
    out->battle.turn = gBattleResults.battleTurnCounter;
    out->battle.reserved = HelixExpansionBattleIsActive() ? HelixExpansionOpponentIdentity() : 0;
    out->generation = sOpponentGeneration;out->battleFlags = gBattleTypeFlags;
    out->trainer = TRAINER_BATTLE_PARAM.opponentA;
    for (who = 0; who < 2; who++)
    {
        const struct BattlePokemon *mon = &gBattleMons[who];
        struct HelixFieldBattleMon *public = &out->battle.battlers[who];
        public->hp = mon->hp;public->maxHp = mon->maxHP;
        public->lastMove = gLastMoves[who];
        for (i = 0; i < 4; i++)
        {
            public->moves[i] = mon->moves[i];public->pp[i] = mon->pp[i];
            if (who == 0 && mon->moves[i] && mon->pp[i]) out->battle.playerLegalMask |= 1u << i;
        }
        memcpy(public->stages, mon->statStages, sizeof(public->stages));
        out->stats[who][0] = mon->attack;out->stats[who][1] = mon->defense;
        out->stats[who][2] = mon->speed;out->stats[who][3] = mon->spAttack;out->stats[who][4] = mon->spDefense;
        out->founders[who] = gHelixGenesisResolvedBattlers[who];out->abilities[who] = mon->ability;
        memcpy(out->types[who], mon->types, 3);
        out->confused[who] = mon->volatiles.confusionTimer != 0;
    }
}

static u32 ContextHash(const struct OpponentPublicContext *context)
{
    const u8 *bytes = (const u8 *)context;
    u32 i, hash = 2166136261u;
    for (i = 0; i < sizeof(*context); i++) hash = (hash ^ bytes[i]) * 16777619u;
    return hash;
}

u32 HelixOpponentChooseMove(u32 battler)
{
    struct OpponentPublicContext current, verified;
    struct HelixFieldDecisionSnapshot request = {0};
    u16 mask, slot, move, target, style, decision, replySource;
    u16 source = HELIX_OPPONENT_SOURCE_LOCAL, reason = HELIX_OPPONENT_REASON_POWER;
    bool32 resumed = sOpponentPending;
    if (!HELIX_PRACTICE_STYLES_ENABLED) return HELIX_OPPONENT_FALLBACK;
    if (battler != 1) return HELIX_OPPONENT_FALLBACK;
    if (!HelixPractice_IsActive() || TRAINER_BATTLE_PARAM.opponentA != TRAINER_HELIX_PRACTICE)
    {
        if (sOpponentPending) HelixOpponentReset();
        return HELIX_OPPONENT_FALLBACK;
    }
    style = HelixPractice_Style();mask = HelixOpponentGetLegalMask(battler);
    slot = HelixOpponentSelectSlot(style, mask);
    gHelixOpponentView[0] = gHelixOpponentDescriptor[0];gHelixOpponentView[1] = style;
    gHelixOpponentView[2] = HELIX_OPPONENT_SOURCE_NATIVE;gHelixOpponentView[3] = 2;
    gHelixOpponentView[4] = HELIX_OPPONENT_NO_SLOT;gHelixOpponentView[5] = 0;gHelixOpponentView[6] = 0;
    gHelixOpponentView[7] = mask;gHelixOpponentView[8] = HELIX_OPPONENT_REASON_UNSUPPORTED;
    gHelixOpponentView[9] = gBattleResults.battleTurnCounter;
    if (slot == HELIX_OPPONENT_NO_SLOT)
    {
        if (sOpponentPending) HelixFieldCancelExternal(&sOpponentRequest);
        sOpponentPending = FALSE;return HELIX_OPPONENT_FALLBACK;
    }
    CaptureContext(&current, style, mask);
    if (sOpponentPending)
    {
        if (memcmp(&current, &sOpponentContext, sizeof(current)))
            decision = 65535;
        else
            decision = HelixFieldPollExternal(&sOpponentRequest, &replySource);
        if (decision == 0)
        {
            gHelixOpponentView[2] = HELIX_OPPONENT_SOURCE_PENDING;gHelixOpponentView[3] = 3;
            return HELIX_OPPONENT_WAITING;
        }
        HelixFieldCancelExternal(&sOpponentRequest);sOpponentPending = FALSE;
        if (decision >= 11 && decision <= 14 && replySource <= 2
            && (replySource != 0 || decision == slot + 11)
            && (mask & (1u << (decision - 11))))
        {
            slot = decision - 11;
            source = replySource == 2 ? HELIX_OPPONENT_SOURCE_JEV
                : replySource == 1 ? HELIX_OPPONENT_SOURCE_FIXTURE : HELIX_OPPONENT_SOURCE_LOCAL;
        }
    }
    // Field tail v1/v2 lacks actual types/abilities and Protect history. No
    // policy3 external request may use that insufficient projection.
    if (!resumed && !HelixTrainingIsActive())
    {
        request.kind = 6;request.policyVersion = current.battle.reserved
            ? HELIX_DECISION_CATALOG_POLICY : HELIX_OPPONENT_POLICY;
        request.legalMask = mask << 11;request.fallbackId = slot + 11;
        request.recipe = gHelixGenesisResolvedBattlers[0];request.stateHash = ContextHash(&current);
        if (HelixFieldPublishExternal(&request, &current.battle, 30))
        {
            sOpponentRequest = request;sOpponentContext = current;sOpponentPending = TRUE;
            gHelixOpponentView[2] = HELIX_OPPONENT_SOURCE_PENDING;gHelixOpponentView[3] = 3;
            return HELIX_OPPONENT_WAITING;
        }
    }
    if (mask != HelixOpponentGetLegalMask(battler) || !(mask & (1u << slot))) return HELIX_OPPONENT_FALLBACK;
    CaptureContext(&verified, HelixPractice_Style(), mask);
    if (memcmp(&current, &verified, sizeof(current))) return HELIX_OPPONENT_FALLBACK;
    move = gBattleMons[battler].moves[slot];target = (move == MOVE_HARDEN || move == MOVE_PROTECT) ? battler : 0;
    if (HelixTrainingIsActive()) reason = move == MOVE_PROTECT ? HELIX_OPPONENT_REASON_GUARD : HELIX_OPPONENT_REASON_PUBLIC_PRESSURE;
    else if (style == HELIX_OPPONENT_TUTOR) reason = HELIX_OPPONENT_REASON_TUTOR;
    else if (move == MOVE_HARDEN) reason = HELIX_OPPONENT_REASON_DEFENSE;
    else if (style == HELIX_OPPONENT_TACTICAL && move == MOVE_TACKLE) reason = HELIX_OPPONENT_REASON_CATEGORY;
    // Only the ordinary controller response is written. The engine still checks
    // legality and consumes PP, damage, effects, and RNG through its usual path.
    BtlController_EmitTwoReturnValues(battler, B_COMM_TO_ENGINE, B_ACTION_EXEC_SCRIPT, slot | (target << 8));
    gHelixOpponentView[2] = source;gHelixOpponentView[3] = 1;
    gHelixOpponentView[4] = slot;gHelixOpponentView[5] = move;gHelixOpponentView[6] = target;
    gHelixOpponentView[8] = reason;
    if (gHelixOpponentView[10] < 0xFFFF) gHelixOpponentView[10]++;
    return HELIX_OPPONENT_EMITTED;
}
