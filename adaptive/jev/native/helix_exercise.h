#ifndef GUARD_HELIX_EXERCISE_H
#define GUARD_HELIX_EXERCISE_H
#define HELIX_EXERCISE_MAGIC 0x3158454Au
#define HELIX_EXERCISE_LEASE_MAGIC 0x314C5845u
struct HelixExerciseContext {
    u32 sequence, magic; u16 version, size;
    u32 session, adapterEpoch, nonce, latestSerial, previousStamp, ownerTag[2];
    u16 completed, status;
    u32 practiceCrc, namespaceHash, frame;
    u8 result, goal, observed, receiptVersion;
    u32 sequenceEnd;
};
struct HelixExerciseOffer {
    u32 sequence, magic; u16 version, size;
    u32 session, adapterEpoch, nonce, latestSerial, previousStamp, ownerTag[2];
    u16 completed, style;
    u32 eventSerial, battleEpoch, stateHash, eventFnv;
    u16 goalSlot, originalSlot, opposedSlot, source;
    u8 evidenceTag[16], reserved[8];
    u32 sequenceEnd;
};
struct HelixExerciseLease { u32 session, adapterEpoch, counter, magic; };
extern volatile struct HelixExerciseContext gHelixExerciseContext;
extern volatile struct HelixExerciseOffer gHelixExerciseOffer;
extern volatile struct HelixExerciseLease gHelixExerciseLease;
extern const volatile u32 gHelixExerciseDescriptor[16];
void HelixExerciseReset(void);
void HelixExerciseTick(void);
bool32 HelixExercisePeek(struct HelixExerciseOffer *offer);
void HelixExerciseConsume(void);
u32 HelixExerciseStamp(const struct HelixExerciseOffer *offer);
// Read-only practice receipt and eligibility; never mutates script variables.
bool32 HelixPracticeExerciseContext(struct HelixExerciseContext *context);
#endif
