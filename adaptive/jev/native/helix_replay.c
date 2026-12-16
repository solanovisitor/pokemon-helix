#include "global.h"
#include "battle.h"
#include "helix_replay.h"

STATIC_ASSERT(sizeof(struct HelixReplayEvent) == 212, HelixReplayEventSize);
STATIC_ASSERT(sizeof(struct HelixReplayRing) == 1716, HelixReplayRingSize);
EWRAM_DATA volatile struct HelixReplayRing gHelixReplayRing = {0};
static EWRAM_DATA struct HelixReplayEvent sPending = {0};
static EWRAM_DATA bool8 sArmed = FALSE;
const volatile u32 gHelixReplayDescriptor[8] = {HELIX_REPLAY_MAGIC, 1, sizeof(struct HelixReplayRing), sizeof(struct HelixReplayEvent), HELIX_REPLAY_CAPACITY, 16, 1712, sizeof(struct HelixDecisionSnapshot)};

void HelixReplayReset(void)
{
    u32 sequence = (gHelixReplayRing.sequence + 1) | 1u;
    sArmed = FALSE;
    memset(&sPending, 0, sizeof(sPending));
    gHelixReplayRing.sequence = sequence;
    memset((u8 *)(void *)&gHelixReplayRing + 4, 0, sizeof(gHelixReplayRing) - 4);
    if (gHelixReplayDescriptor[0] == HELIX_REPLAY_MAGIC) {
        gHelixReplayRing.magic = HELIX_REPLAY_MAGIC;
        gHelixReplayRing.size = sizeof(gHelixReplayRing);
    }
    gHelixReplayRing.sequenceEnd = sequence + 1;
    gHelixReplayRing.sequence = sequence + 1;
}
void HelixReplayBeforeChoice(u32 battler, u32 slot)
{
    const volatile struct HelixDecisionSnapshot *s = &gHelixDecisionSnapshot;
    u32 sequence = s->sequence, who, i;
    sArmed = FALSE;
    if (battler || slot >= 4 || !sequence || s->status != HELIX_DECISION_READY
        || s->magic != HELIX_DECISION_MAGIC || s->version != HELIX_DECISION_VERSION
        || s->size != sizeof(*s) || s->sequenceEnd != sequence || (sequence & 1)
        || !s->battleEpoch || s->unsupported || s->menu != 2
        || !gMain.inBattle || gBattleOutcome || gBattlersCount != 2
        || s->turn != gBattleResults.battleTurnCounter || s->battleFlags != gBattleTypeFlags
        || gMain.vblankCounter1 < s->frame || gMain.vblankCounter1 - s->frame > 2
        || !(s->legalMask & (1u << slot)) || !gBattleMons[0].pp[slot]
        || gHelixReplayRing.magic != HELIX_REPLAY_MAGIC
        || gHelixReplayRing.size != sizeof(gHelixReplayRing)) return;
    // Verify the currently offered public state, without legality/AI/RNG helpers.
    for (who = 0; who < 2; who++) {
        if (s->battlers[who].hp != gBattleMons[who].hp
            || s->battlers[who].maxHp != gBattleMons[who].maxHP) return;
        for (i = 0; i < 4; i++)
            if (s->battlers[who].moves[i] != gBattleMons[who].moves[i]
                || s->battlers[who].pp[i] != gBattleMons[who].pp[i]) return;
    }
    memset(&sPending, 0, sizeof(sPending));
    memcpy(&sPending.before, (const void *)s, sizeof(*s));
    if (s->sequence != sequence || s->sequenceEnd != sequence) return;
    // No pending opponent choice is read or published at this boundary.
    sPending.selfMove = s->battlers[0].moves[slot];
    sArmed = TRUE;
}
static bool32 TerminalStatsUnchanged(void)
{
    u32 who;
    for (who = 0; who < 2; who++) {
        const struct BattlePokemon *mon = &gBattleMons[who];
        const struct HelixDecisionBattler *before = &sPending.before.battlers[who];
        if (mon->maxHP != before->maxHp || mon->level != before->level
            || mon->attack != before->attack || mon->defense != before->defense
            || mon->speed != before->speed || mon->spAttack != before->spAttack
            || mon->spDefense != before->spDefense) return FALSE;
    }
    return TRUE;
}
static void Finish(bool32 terminal)
{
    u32 sequence, serial, index, slot;
    bool32 legalOpponent = FALSE;
    if (!sArmed) return;
    sArmed = FALSE;
    if (!gMain.inBattle || gBattlersCount != 2
        || sPending.before.battleEpoch != gHelixDecisionSnapshot.battleEpoch
        || sPending.before.turn != gBattleResults.battleTurnCounter
        || sPending.selfMove != gChosenMoveByBattler[0]) return;
    for (slot = 0; slot < 4; slot++)
        if ((sPending.before.opponentLegalMask & (1u << slot))
            && sPending.before.battlers[1].moves[slot] == gChosenMoveByBattler[1]) legalOpponent = TRUE;
    if (!legalOpponent || (terminal && !TerminalStatsUnchanged()) || gBattleMons[0].hp > sPending.before.battlers[0].maxHp
        || gBattleMons[1].hp > sPending.before.battlers[1].maxHp
        || (terminal && ((gBattleOutcome < 1 || gBattleOutcome > 3)
            || (gBattleMons[0].hp && gBattleMons[1].hp)))
        || (!terminal && gBattleOutcome)) return;
    sPending.opponentMove = gChosenMoveByBattler[1];
    sPending.selfHpAfter = gBattleMons[0].hp;
    sPending.opponentHpAfter = gBattleMons[1].hp;
    sPending.turnAfter = gBattleResults.battleTurnCounter + (terminal ? 0 : 1);
    sPending.outcome = terminal ? gBattleOutcome : 0;
    sPending.complete = 1;
    serial = gHelixReplayRing.serial + 1;
    if (!serial) { HelixReplayReset(); return; }
    sPending.serial = serial;
    index = (serial - 1) % HELIX_REPLAY_CAPACITY;
    sequence = (gHelixReplayRing.sequence + 1) | 1;
    gHelixReplayRing.sequence = sequence;
    memcpy((void *)&gHelixReplayRing.events[index], &sPending, sizeof(sPending));
    gHelixReplayRing.serial = serial;
    if (gHelixReplayRing.count < HELIX_REPLAY_CAPACITY) gHelixReplayRing.count++;
    gHelixReplayRing.sequenceEnd = sequence + 1;
    gHelixReplayRing.sequence = sequence + 1;
}
void HelixReplayFinishTurn(void) { Finish(FALSE); }
void HelixReplayEndBattle(void) { Finish(TRUE); sArmed = FALSE; }
