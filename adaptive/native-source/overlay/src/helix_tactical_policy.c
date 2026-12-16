#include "global.h"
#include "helix_tactical_policy.h"
#include "constants/moves.h"

// Pinned Gen9 rows from src/data/types_info.h; units are half effectiveness.
// No inverse battle, altered move type, held item or ability other than
// disclosed Illuminate is admitted by the production observer.
static const u8 sNormal[21] = {2,2,2,2,2,2,1,2,0,1,2,2,2,2,2,2,2,2,2,2,2};
static const u8 sWater[21] = {2,2,2,2,2,4,4,2,2,2,2,4,1,1,2,2,2,1,2,2,2};
static const u8 sGround[21] = {2,2,2,0,4,2,4,1,2,4,2,4,2,1,4,2,2,2,2,2,2};

bool32 HelixTacticalAccuracySetupUseful(const struct HelixDecisionBattler *opponent)
{
    u32 i;
    if (!opponent || opponent->ability == 35 || opponent->stages[6] < 6) return FALSE;
    for (i = 0; i < 3; i++) if (opponent->types[i] == 3) return FALSE;
    return TRUE;
}

static u32 StageNumerator(u8 stage) { return stage >= 6 ? stage - 4 : 2; }
static u32 StageDenominator(u8 stage) { return stage >= 6 ? 2 : 8 - stage; }

u16 HelixTacticalPressureSlot(const struct HelixDecisionBattler *self,
    const struct HelixDecisionBattler *opponent, u16 mask)
{
    u32 slot, i, bestScore = 0;
    u16 best = 0xFFFF;
    if (!self || !opponent || !mask || (mask & ~15u)) return best;
    for (i = 0; i < 3; i++)
        if (self->types[i] >= 21 || opponent->types[i] >= 21) return best;
    for (i = 0; i < 8; i++)
        if (self->stages[i] < 0 || self->stages[i] > 12
            || opponent->stages[i] < 0 || opponent->stages[i] > 12) return best;
    for (slot = 0; slot < 4; slot++)
    {
        const u8 *matchups;
        u32 power, type, attackStage, defenseStage, score;
        u16 move = self->moves[slot];
        bool32 physical;
        if (!(mask & (1u << slot)) || !self->pp[slot]) continue;
        if (move == MOVE_TACKLE || move == MOVE_QUICK_ATTACK || move == MOVE_SWIFT)
        { power = move == MOVE_SWIFT ? 60 : 40; type = 1; matchups = sNormal; }
        else if (move == MOVE_WATER_GUN) { power = 40; type = 12; matchups = sWater; }
        else if (move == MOVE_MUD_SLAP) { power = 20; type = 5; matchups = sGround; }
        else continue;
        physical = move == MOVE_TACKLE || move == MOVE_QUICK_ATTACK;
        attackStage = self->stages[physical ? 1 : 4];
        defenseStage = opponent->stages[physical ? 2 : 5];
        score = power * 64;
        for (i = 0; i < 3; i++)
            if (self->types[i] == type) { score = score * 3 / 2; break; }
        for (i = 0; i < 3; i++)
            if ((i == 0 || opponent->types[i] != opponent->types[0])
                && (i < 2 || opponent->types[i] != opponent->types[1]))
                score = score * matchups[opponent->types[i]] / 2;
        score = score * StageNumerator(attackStage) * StageDenominator(defenseStage)
            / (StageDenominator(attackStage) * StageNumerator(defenseStage));
        if (best == 0xFFFF || score > bestScore) { best = slot; bestScore = score; }
    }
    return best;
}

bool32 HelixTacticalGuardTurn(u16 turn, const struct HelixDecisionBattler *opponent, u16 mask)
{
    u32 slot;
    if (turn & 1) return FALSE;
    for (slot = 0; slot < 4; slot++)
        if ((mask & (1u << slot)) && opponent->moves[slot] == MOVE_PROTECT && opponent->pp[slot]) return TRUE;
    return FALSE;
}
