#include "global.h"
#include "helix_exercise.h"
#include "helix_replay.h"
#include "main.h"
#include "pokemon.h"
#include "battle.h"
STATIC_ASSERT(sizeof(struct HelixExerciseContext) == 64, HelixExerciseContextSize);
STATIC_ASSERT(sizeof(struct HelixExerciseOffer) == 96, HelixExerciseOfferSize);
STATIC_ASSERT(sizeof(struct HelixExerciseLease) == 16, HelixExerciseLeaseSize);
EWRAM_DATA volatile struct HelixExerciseContext gHelixExerciseContext = {0};
EWRAM_DATA volatile struct HelixExerciseOffer gHelixExerciseOffer = {0};
EWRAM_DATA volatile struct HelixExerciseLease gHelixExerciseLease = {0};
const volatile u32 gHelixExerciseDescriptor[16] = {HELIX_EXERCISE_MAGIC, 1, 64, 96, 16, 60, 92, 56, 44, 60, 68, 0, 0, 0, 0, 0};
static EWRAM_DATA struct HelixExerciseLease sLease = {0};
static EWRAM_DATA u32 sLeaseFrame = 0, sNonce = 0, sConsumedNonce = 0;
static u32 HashBytes(u32 hash, const void *data, u32 size) {
    const u8 *bytes = data; u32 i;
    for (i = 0; i < size; i++) hash = (hash ^ bytes[i]) * 16777619u;
    return hash;
}
void HelixExerciseReset(void) {
    memset((void *)&gHelixExerciseContext, 0, sizeof(gHelixExerciseContext));
    memset((void *)&gHelixExerciseOffer, 0, sizeof(gHelixExerciseOffer));
    memset((void *)&gHelixExerciseLease, 0, sizeof(gHelixExerciseLease));
    memset(&sLease, 0, sizeof(sLease)); sLeaseFrame = sNonce = sConsumedNonce = 0;
}
static bool32 LeaseValid(void) {
    return sLease.magic == HELIX_EXERCISE_LEASE_MAGIC && sLease.session && sLease.adapterEpoch
        && sLease.counter && gMain.vblankCounter1 >= sLeaseFrame && gMain.vblankCounter1 - sLeaseFrame <= 120;
}
void HelixExerciseTick(void) {
    struct HelixExerciseContext context; struct HelixExerciseLease lease;
    u32 seq = (gHelixExerciseContext.sequence + 1) | 1;
    memcpy(&lease, (const void *)&gHelixExerciseLease, sizeof(lease));
    if (lease.magic == HELIX_EXERCISE_LEASE_MAGIC && lease.session && lease.adapterEpoch && lease.counter
        && memcmp(&lease, &sLease, sizeof(lease))) {
        sLease = lease; sLeaseFrame = gMain.vblankCounter1;
    }
    memset(&context, 0, sizeof(context));
    context.magic = HELIX_EXERCISE_MAGIC; context.version = 1; context.size = sizeof(context);
    context.session = sLease.session; context.adapterEpoch = sLease.adapterEpoch;
    if (gHelixExerciseDescriptor[0] == HELIX_EXERCISE_MAGIC && gHelixExerciseDescriptor[2] == 64
        && gHelixExerciseDescriptor[3] == 96 && LeaseValid()) HelixPracticeExerciseContext(&context);
    context.latestSerial = gHelixReplayRing.serial;
    context.frame = gMain.vblankCounter1;
    // Exclude seqlock, nonce and frame: unchanged eligible context survives polling.
    if (!sNonce || memcmp((u8 *)&context + 12, (const u8 *)(const void *)&gHelixExerciseContext + 12, 8)
        || memcmp((u8 *)&context + 24, (const u8 *)(const void *)&gHelixExerciseContext + 24, 28)
        || memcmp((u8 *)&context + 56, (const u8 *)(const void *)&gHelixExerciseContext + 56, 4)) {
        sNonce++; if (!sNonce) sNonce++;
    }
    context.nonce = sNonce; context.sequence = seq + 1; context.sequenceEnd = seq + 1;
    gHelixExerciseContext.sequence = seq;
    memcpy((u8 *)(void *)&gHelixExerciseContext + 4, (u8 *)&context + 4, sizeof(context) - 4);
    gHelixExerciseContext.sequence = seq + 1;
}
bool32 HelixExercisePeek(struct HelixExerciseOffer *offer) {
    struct HelixReplayEvent event; struct HelixExerciseContext context;
    u32 seq, ringSeq, i; bool32 evidence = FALSE;
    HelixExerciseTick(); memcpy(&context, (const void *)&gHelixExerciseContext, sizeof(context));
    seq = gHelixExerciseOffer.sequence; memcpy(offer, (const void *)&gHelixExerciseOffer, sizeof(*offer));
    if (!seq || (seq & 1) || seq != offer->sequence || seq != offer->sequenceEnd
        || seq != gHelixExerciseOffer.sequence || !LeaseValid() || !context.status
        || sConsumedNonce == context.nonce || offer->magic != HELIX_EXERCISE_MAGIC
        || offer->version != 1 || offer->size != sizeof(*offer)
        || memcmp((u8 *)offer + 12, (u8 *)&context + 12, 30)
        || offer->style > 3 || offer->goalSlot > 3 || offer->originalSlot > 3
        || offer->goalSlot == offer->originalSlot || offer->opposedSlot > 3 || offer->source > 2
        || !offer->eventSerial || offer->eventSerial > context.latestSerial
        || context.latestSerial - offer->eventSerial >= HELIX_REPLAY_CAPACITY) return FALSE;
    for (i = 0; i < sizeof(offer->reserved); i++) if (offer->reserved[i]) return FALSE;
    for (i = 0; i < sizeof(offer->evidenceTag); i++) if (offer->evidenceTag[i]) evidence = TRUE;
    if (!evidence) return FALSE;
    ringSeq = gHelixReplayRing.sequence;
    if (!ringSeq || ringSeq & 1 || gHelixReplayRing.magic != HELIX_REPLAY_MAGIC
        || gHelixReplayRing.size != sizeof(gHelixReplayRing) || gHelixReplayRing.sequenceEnd != ringSeq) return FALSE;
    memcpy(&event, (const void *)&gHelixReplayRing.events[(offer->eventSerial - 1) % HELIX_REPLAY_CAPACITY], sizeof(event));
    if (gHelixReplayRing.sequence != ringSeq || gHelixReplayRing.sequenceEnd != ringSeq
        || !gHelixReplayRing.events[(context.latestSerial - 1) % HELIX_REPLAY_CAPACITY].outcome
        || gHelixReplayRing.events[(context.latestSerial - 1) % HELIX_REPLAY_CAPACITY].before.battleEpoch != offer->battleEpoch
        || event.serial != offer->eventSerial || event.complete != 1
        || event.before.magic != HELIX_DECISION_MAGIC || event.before.version != HELIX_DECISION_VERSION
        || event.before.size != sizeof(event.before) || !event.before.sequence || event.before.sequence & 1
        || event.before.sequence != event.before.sequenceEnd
        || event.before.status != HELIX_DECISION_READY || event.before.unsupported
        || event.before.battleEpoch != offer->battleEpoch || event.before.stateHash != offer->stateHash
        || HashBytes(2166136261u, &event, sizeof(event)) != offer->eventFnv
        || !(event.before.legalMask & (1u << offer->goalSlot))
        || !(event.before.legalMask & (1u << offer->originalSlot))
        || !(event.before.opponentLegalMask & (1u << offer->opposedSlot))
        || event.selfMove != event.before.battlers[0].moves[offer->originalSlot]
        || event.opponentMove != event.before.battlers[1].moves[offer->opposedSlot]
        || GetMonData(&gParties[B_TRAINER_PLAYER][0], MON_DATA_MOVE1 + offer->goalSlot)
           != event.before.battlers[0].moves[offer->goalSlot]) return FALSE;
    return TRUE;
}
void HelixExerciseConsume(void) { sConsumedNonce = gHelixExerciseContext.nonce; }
u32 HelixExerciseStamp(const struct HelixExerciseOffer *offer) {
    u16 completed = offer->completed + 1;
    u32 hash = HashBytes(2166136261u, (const u8 *)offer + 42, 42);
    hash = HashBytes(hash, &completed, sizeof(completed));
    hash = HashBytes(hash, offer->ownerTag, sizeof(offer->ownerTag));
    return hash ? hash : 1;
}
