#ifndef GUARD_HELIX_FIELD_DECISIONS_H
#define GUARD_HELIX_FIELD_DECISIONS_H
#define HELIX_FIELD_MAGIC 0x3146564A
#define HELIX_FIELD_LEASE_MAGIC 0x314C464A
#define HELIX_FIELD_VERSION 1
#define HELIX_FIELD_DEADLINE 90
#define HELIX_FIELD_LEASE_FRAMES 18
struct HelixFieldDecisionSnapshot {
    u32 sequence, magic;
    u16 version, size;
    u32 requestId, publishedFrame, deadlineFrame, stateHash, candidateHash;
    u16 questRevision, gardenRaw, kind, legalMask, fallbackId, recipe, condition, flags, policyVersion, status;
    u32 namespaceTag, profileTag, sessionTag, epoch, reserved, reserved2, sequenceEnd;
};
struct HelixFieldDecisionReply {
    u32 sequence, magic;
    u16 version, size;
    u32 requestId, stateHash, candidateHash, deadlineFrame, snapshotSequence;
    u16 selectedId, source;
    u32 sessionTag, epoch, sequenceEnd;
};
struct HelixFieldDecisionLease { u32 sessionTag, epoch, counter, magic; };
struct HelixFieldBattleMon {
    u16 hp, maxHp, moves[4];
    u8 pp[4];
    s8 stages[8];
    u16 lastMove, reserved;
};
struct HelixFieldBattleTail {
    u8 battler, style, playerLegalMask, opponentLegalMask;
    u16 turn, reserved;
    struct HelixFieldBattleMon battlers[2];
};
extern volatile struct HelixFieldBattleTail gHelixFieldBattleTail;
extern volatile struct HelixFieldDecisionSnapshot gHelixFieldDecisionSnapshot;
extern volatile struct HelixFieldDecisionReply gHelixFieldDecisionReply;
extern volatile struct HelixFieldDecisionLease gHelixFieldDecisionLease;
extern const volatile u32 gHelixFieldDecisionDescriptor[16];
void StartHelixFieldAdvice(void);
void BufferHelixFieldAdvice(void);
void ClearHelixFieldAdvice(void);
// Optional kind-6 opponent / kind-7 coach owner: no task, no script resumption, no action application.
// Caller owns full battle state revalidation and its native fallback.
bool32 HelixFieldPublishExternal(struct HelixFieldDecisionSnapshot *snapshot, const struct HelixFieldBattleTail *battle, u16 budgetFrames);
u16 HelixFieldPollExternal(const struct HelixFieldDecisionSnapshot *expected, u16 *source);

void HelixFieldCancelExternal(const struct HelixFieldDecisionSnapshot *expected);
#endif
