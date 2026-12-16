#ifndef GUARD_HELIX_DECISIONS_H
#define GUARD_HELIX_DECISIONS_H

// JEV1 is read-only production telemetry, never an action mailbox.
#define HELIX_DECISION_MAGIC 0x3156454A
#define HELIX_DECISION_VERSION 1
#define HELIX_DECISION_POLICY 1 // Original NOA tutorial: both accepted kits/stats.
#define HELIX_DECISION_TRAINING_POLICY 3 // Consented BRISA training, public Protect state.
#define HELIX_DECISION_CATALOG_POLICY 2 // Authenticated optional TALO/BRISA kits.
#ifndef HELIX_EXPANSION_CATALOG_ENABLED
#define HELIX_EXPANSION_CATALOG_ENABLED 0
#endif
#if HELIX_EXPANSION_CATALOG_ENABLED
#include "helix_content_expansion.h"
#else
#define HelixExpansionBattleIsActive() FALSE
#define HelixExpansionOpponentIdentity() 0
#endif
#define HELIX_DECISION_PUBLIC_IDENTITY(policy, opponent) \
    (((policy) == HELIX_DECISION_POLICY && (opponent) == 3) \
     || ((policy) == HELIX_DECISION_CATALOG_POLICY && ((opponent) == 4 || (opponent) == 5)) \
     || ((policy) == HELIX_DECISION_TRAINING_POLICY && (opponent) == 6))
#define HELIX_DECISION_INACTIVE 0
#define HELIX_DECISION_READY 1
#define HELIX_DECISION_UNSUPPORTED 2
#define HELIX_DECISION_NOT_MENU 3
#define HELIX_DECISION_BAD_BATTLE (1u << 0)
#define HELIX_DECISION_BAD_INDIVIDUAL (1u << 1)
#define HELIX_DECISION_BAD_MOVE (1u << 2)
#define HELIX_DECISION_ITEM_ABILITY (1u << 3)
#define HELIX_DECISION_FIELD (1u << 4)
#define HELIX_DECISION_VOLATILE (1u << 5)
#define HELIX_DECISION_GIMMICK (1u << 6)
#define HELIX_DECISION_NO_MOVES (1u << 7)
#define HELIX_DECISION_STATUS (1u << 8)

struct HelixDecisionBattler
{
    u16 species, hp, maxHp, attack, defense, speed, spAttack, spDefense;
    u16 moves[4];
    u8 pp[4];
    s8 stages[8];
    u8 types[3], level;
    u16 item, ability;
    u32 status;
    u8 confusionTurns, resolved, legalMask, protectUses; // Byte51: engine raw counter; policy3 only.
    u16 lastMove, disabledMove, encoredMove, choicedMove;
    u8 tauntTurns, encoreTurns, throatChopTurns, lastResultingWasProtect; // Byte63: public history; policy3 only.
};
struct HelixDecisionSnapshot
{
    u32 sequence, magic;
    u16 version, size;
    u32 battleEpoch, revision, frame, stateHash, unsupported;
    u16 turn, weather;
    u32 field, sides[2];
    u8 status, menu, legalMask, opponentLegalMask;
    u8 founder, reservedLanguage, battlerCount, knowledgePolicy;
    u32 battleFlags, reserved;
    struct HelixDecisionBattler battlers[2];
    u32 sequenceEnd;
};
extern volatile struct HelixDecisionSnapshot gHelixDecisionSnapshot;
extern const volatile u32 gHelixDecisionDescriptor[16];
void HelixDecisionsPublish(u32 battler, u32 menu);
void HelixDecisionsTick(void);
void HelixDecisionsInvalidate(void);
void HelixDecisionsBeginBattle(void);

#endif
