#ifndef GUARD_HELIX_FORECAST_H
#define GUARD_HELIX_FORECAST_H
#include "helix_decisions.h"
#define HELIX_FORECAST_MAGIC 0x3143464A
#define HELIX_FORECAST_LEASE_MAGIC 0x314C4346
#define HELIX_FORECAST_DEADLINE 30
#define HELIX_FORECAST_LEASE_FRAMES 18
#define HELIX_FORECAST_PENDING 0
#define HELIX_FORECAST_READY 1
#define HELIX_FORECAST_UNAVAILABLE 2
#define HELIX_FORECAST_STALE 3
struct HelixForecastRequest {
    u32 sequence, magic;
    u16 version, size;
    u32 requestId, publishedFrame, deadlineFrame, battleEpoch, revision, stateHash, snapshotSequence, sessionTag, adapterEpoch;
    u16 selfSlot, opponentSlot, status, reserved;
    struct HelixDecisionSnapshot snapshot;
    u32 sequenceEnd;
};
struct HelixForecastReply {
    u32 sequence, magic;
    u16 version, size;
    u32 requestId, battleEpoch, revision, stateHash, snapshotSequence, deadlineFrame, sessionTag, adapterEpoch;
    u16 selfSlot, opponentSlot, status, n;
    u16 counts[4]; // Neither, self only, opponent only, both faint.
    u16 selfLossMin, selfLossMax, opponentLossMin, opponentLossMax;
    u32 evidenceTag[4], reserved[2], sequenceEnd;
};
struct HelixForecastLease { u32 sessionTag, adapterEpoch, counter, magic; };
extern volatile struct HelixForecastRequest gHelixForecastRequest;
extern volatile struct HelixForecastReply gHelixForecastReply;
extern volatile struct HelixForecastLease gHelixForecastLease;
extern const volatile u32 gHelixForecastDescriptor[16];
bool32 HelixForecastBegin(const struct HelixDecisionSnapshot *snapshot, u16 selfSlot, u16 opponentSlot);
u16 HelixForecastPoll(const struct HelixDecisionSnapshot *current, struct HelixForecastReply *out);
void HelixForecastCancel(void);
#endif
