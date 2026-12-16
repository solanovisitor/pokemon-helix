#ifndef GUARD_HELIX_OPPONENT_H
#define GUARD_HELIX_OPPONENT_H

#define HELIX_OPPONENT_POLICY 1
#define HELIX_OPPONENT_TUTOR 0
#define HELIX_OPPONENT_CAUTIOUS 1
#define HELIX_OPPONENT_AGGRESSIVE 2
#define HELIX_OPPONENT_TACTICAL 3
#define HELIX_OPPONENT_STYLE_COUNT 4
#define HELIX_OPPONENT_NO_SLOT 0xFFFF
#define HELIX_OPPONENT_SOURCE_JEV 0
#define HELIX_OPPONENT_SOURCE_LOCAL 1
#define HELIX_OPPONENT_SOURCE_NATIVE 2
#define HELIX_OPPONENT_SOURCE_FIXTURE 3
#define HELIX_OPPONENT_SOURCE_PENDING 4
#define HELIX_OPPONENT_FALLBACK 0
#define HELIX_OPPONENT_EMITTED 1
#define HELIX_OPPONENT_WAITING 2
#define HELIX_OPPONENT_REASON_TUTOR 1
#define HELIX_OPPONENT_REASON_DEFENSE 2
#define HELIX_OPPONENT_REASON_POWER 3
#define HELIX_OPPONENT_REASON_CATEGORY 4
#define HELIX_OPPONENT_REASON_UNSUPPORTED 5
#define HELIX_OPPONENT_REASON_GUARD 6
#define HELIX_OPPONENT_REASON_PUBLIC_PRESSURE 7

// Read-only observation of a proposal, not an effect/persistence receipt:
// version,style,source,result,slot,move,target,legalMask,reason,turn,count,reserved.
extern volatile u16 gHelixOpponentView[12];
extern const volatile u32 gHelixOpponentDescriptor[8];
void HelixOpponentReset(void);
u16 HelixOpponentGetLegalMask(u32 battler);
u16 HelixOpponentSelectSlot(u32 style, u32 legalMask);
// Controller hook: 0 falls through to native AI, 1 completes controller, 2 returns waiting.
u32 HelixOpponentChooseMove(u32 battler);

#endif
