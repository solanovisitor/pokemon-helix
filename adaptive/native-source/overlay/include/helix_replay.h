#ifndef GUARD_HELIX_REPLAY_H
#define GUARD_HELIX_REPLAY_H
#include "helix_decisions.h"
#define HELIX_REPLAY_CAPACITY 8
#define HELIX_REPLAY_MAGIC 0x3152564A
struct HelixReplayEvent {
    struct HelixDecisionSnapshot before;
    u32 serial;
    u16 selfMove, opponentMove, selfHpAfter, opponentHpAfter;
    u16 turnAfter;
    u8 outcome, complete;
};
struct HelixReplayRing {
    u32 sequence, magic, serial;
    u16 count, size;
    struct HelixReplayEvent events[HELIX_REPLAY_CAPACITY];
    u32 sequenceEnd;
};
extern volatile struct HelixReplayRing gHelixReplayRing;
extern const volatile u32 gHelixReplayDescriptor[8];
void HelixReplayReset(void);
void HelixReplayBeforeChoice(u32 battler, u32 slot);
void HelixReplayFinishTurn(void);
void HelixReplayEndBattle(void);
#endif
