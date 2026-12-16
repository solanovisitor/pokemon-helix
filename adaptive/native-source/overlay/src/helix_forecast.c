// Retained engine samples only. No model, engine simulation, or network calls.
#include "global.h"
#include <stddef.h>
#include "helix_forecast.h"
#include "main.h"

STATIC_ASSERT(sizeof(struct HelixForecastRequest) == 256, HelixForecastRequestSize);
STATIC_ASSERT(offsetof(struct HelixForecastRequest, snapshot) == 56, HelixForecastSnapshotOffset);
STATIC_ASSERT(sizeof(struct HelixForecastReply) == 96, HelixForecastReplySize);
STATIC_ASSERT(offsetof(struct HelixForecastReply, counts) == 52, HelixForecastCountsOffset);
STATIC_ASSERT(sizeof(struct HelixForecastLease) == 16, HelixForecastLeaseSize);
const volatile u32 gHelixForecastDescriptor[16] = {
    HELIX_FORECAST_MAGIC, 1, 256, 96, 16, 56, 252, 92, 48, 50, 52, 0, 0, 0, 0, 0
};
EWRAM_DATA volatile struct HelixForecastRequest gHelixForecastRequest = {0};
EWRAM_DATA volatile struct HelixForecastReply gHelixForecastReply = {0};
EWRAM_DATA volatile struct HelixForecastLease gHelixForecastLease = {0};
static EWRAM_DATA struct HelixForecastRequest sForecastExpected = {0};
static EWRAM_DATA u32 sForecastRequestId = 0, sForecastLeaseCounter = 0, sForecastLeaseFrame = 0;
static EWRAM_DATA bool8 sForecastActive = FALSE;

static void Store(struct HelixForecastRequest *request)
{
    u32 seq = gHelixForecastRequest.sequence + 2;
    if (seq < 2) seq = 2;
    request->sequence = seq - 1; request->sequenceEnd = seq;
    gHelixForecastRequest.sequence = seq - 1;
    asm volatile ("" ::: "memory");
    gHelixForecastRequest = *request;
    asm volatile ("" ::: "memory");
    gHelixForecastRequest.sequence = seq;
}
void HelixForecastCancel(void)
{
    struct HelixForecastRequest empty = {0};
    sForecastActive = FALSE;
    memset(&sForecastExpected, 0, sizeof(sForecastExpected));
    memset((void *)&gHelixForecastReply, 0, sizeof(gHelixForecastReply));
    Store(&empty);
}
static bool32 ValidSnapshot(const struct HelixDecisionSnapshot *snapshot)
{
    const u8 *bytes = (const u8 *)snapshot;
    u32 i, hash = 2166136261u;
    // No v3 engine corpus or multi-turn value model is admitted.
    if (!snapshot || snapshot->knowledgePolicy == HELIX_DECISION_TRAINING_POLICY
        || snapshot->magic != HELIX_DECISION_MAGIC || snapshot->version != 1
        || snapshot->size != sizeof(*snapshot) || !snapshot->sequence || (snapshot->sequence & 1)
        || snapshot->sequence != snapshot->sequenceEnd || snapshot->frame != gMain.vblankCounter1
        || snapshot->status != HELIX_DECISION_READY || snapshot->unsupported || snapshot->menu != 2
        || snapshot->battlerCount != 2
        || !HELIX_DECISION_PUBLIC_IDENTITY(snapshot->knowledgePolicy, snapshot->battlers[1].resolved)
        || !snapshot->battleEpoch || !snapshot->revision || !snapshot->legalMask || (snapshot->legalMask & ~15)
        || !snapshot->opponentLegalMask || (snapshot->opponentLegalMask & ~15)
        || (snapshot->founder != 1 && snapshot->founder != 2)
        || snapshot->battlers[0].resolved != snapshot->founder
        || !snapshot->battlers[0].hp || !snapshot->battlers[1].hp
        || snapshot->battlers[0].hp > 999 || snapshot->battlers[1].hp > 999) return FALSE;
    for (i = 28; i < 192; i++) hash = (hash ^ bytes[i]) * 16777619u;
    return hash == snapshot->stateHash;
}
bool32 HelixForecastBegin(const struct HelixDecisionSnapshot *snapshot, u16 selfSlot, u16 opponentSlot)
{
    struct HelixForecastRequest request = {0};
    struct HelixForecastLease lease = gHelixForecastLease;
    HelixForecastCancel();
    // Real volatile reads both retain this ROM ABI under section GC and reject
    // a mismatched descriptor before publishing a host-visible request.
    if (gHelixForecastDescriptor[0] != HELIX_FORECAST_MAGIC
        || gHelixForecastDescriptor[1] != 1
        || gHelixForecastDescriptor[2] != sizeof(struct HelixForecastRequest)
        || gHelixForecastDescriptor[3] != sizeof(struct HelixForecastReply)
        || !ValidSnapshot(snapshot) || selfSlot > 3 || opponentSlot > 3
        || !(snapshot->legalMask & (1u << selfSlot)) || !(snapshot->opponentLegalMask & (1u << opponentSlot))
        || lease.magic != HELIX_FORECAST_LEASE_MAGIC || !lease.sessionTag || !lease.adapterEpoch
        || sForecastRequestId == 0xFFFFFFFFu || gMain.vblankCounter1 > 0xFFFFFFFFu - HELIX_FORECAST_DEADLINE) return FALSE;
    request.magic = HELIX_FORECAST_MAGIC; request.version = 1; request.size = sizeof(request);
    request.requestId = ++sForecastRequestId; request.publishedFrame = gMain.vblankCounter1;
    request.deadlineFrame = request.publishedFrame + HELIX_FORECAST_DEADLINE;
    request.battleEpoch = snapshot->battleEpoch; request.revision = snapshot->revision;
    request.stateHash = snapshot->stateHash; request.snapshotSequence = snapshot->sequence;
    request.sessionTag = lease.sessionTag; request.adapterEpoch = lease.adapterEpoch;
    request.selfSlot = selfSlot; request.opponentSlot = opponentSlot; request.status = 1; request.snapshot = *snapshot;
    Store(&request); sForecastExpected = gHelixForecastRequest; sForecastActive = TRUE;
    sForecastLeaseCounter = lease.counter; sForecastLeaseFrame = request.publishedFrame;
    return TRUE;
}
static bool32 CountRange(u16 count, u16 n, u16 lo, u16 hi, u16 hp)
{
    return lo <= hi && hi <= hp && (count ? hi == hp : hi < hp)
        && (count == n ? lo == hp : lo < hp);
}
u16 HelixForecastPoll(const struct HelixDecisionSnapshot *current, struct HelixForecastReply *out)
{
    struct HelixForecastReply reply;
    u32 i, sum = 0, evidence = 0, seq, now = gMain.vblankCounter1;
    u16 result = HELIX_FORECAST_UNAVAILABLE;
    if (out) memset(out, 0, sizeof(*out));
    if (!sForecastActive) return HELIX_FORECAST_UNAVAILABLE;
    if (!ValidSnapshot(current) || current->battleEpoch != sForecastExpected.battleEpoch
        || current->revision != sForecastExpected.revision || current->stateHash != sForecastExpected.stateHash)
    { HelixForecastCancel(); return HELIX_FORECAST_STALE; }
    if (gHelixForecastRequest.sequence != sForecastExpected.sequence
        || gHelixForecastLease.magic != HELIX_FORECAST_LEASE_MAGIC
        || gHelixForecastLease.sessionTag != sForecastExpected.sessionTag
        || gHelixForecastLease.adapterEpoch != sForecastExpected.adapterEpoch
        || now < sForecastExpected.publishedFrame || now >= sForecastExpected.deadlineFrame) goto done;
    if (gHelixForecastLease.counter != sForecastLeaseCounter)
    { sForecastLeaseCounter = gHelixForecastLease.counter; sForecastLeaseFrame = now; }
    if (now - sForecastLeaseFrame > HELIX_FORECAST_LEASE_FRAMES) goto done;
    seq = gHelixForecastReply.sequence;
    if (!seq || (seq & 1)) return HELIX_FORECAST_PENDING;
    reply = gHelixForecastReply;
    if (seq != reply.sequenceEnd || seq != gHelixForecastReply.sequence) return HELIX_FORECAST_PENDING;
    if (reply.magic != HELIX_FORECAST_MAGIC || reply.version != 1 || reply.size != sizeof(reply)
        || reply.requestId != sForecastExpected.requestId || reply.battleEpoch != sForecastExpected.battleEpoch
        || reply.revision != sForecastExpected.revision || reply.stateHash != sForecastExpected.stateHash
        || reply.snapshotSequence != sForecastExpected.snapshotSequence || reply.deadlineFrame != sForecastExpected.deadlineFrame
        || reply.sessionTag != sForecastExpected.sessionTag || reply.adapterEpoch != sForecastExpected.adapterEpoch
        || reply.selfSlot != sForecastExpected.selfSlot || reply.opponentSlot != sForecastExpected.opponentSlot
        || reply.reserved[0] || reply.reserved[1] || (reply.status != 1 && reply.status != 2)) goto done;
    for (i = 0; i < 4; i++) { sum += reply.counts[i]; evidence |= reply.evidenceTag[i]; }
    if (reply.status == 2)
    {
        if (sum || reply.n || evidence || reply.selfLossMin || reply.selfLossMax || reply.opponentLossMin || reply.opponentLossMax) goto done;
        goto done;
    }
    if (!reply.n || reply.n > 256 || sum != reply.n || !evidence
        || !CountRange(reply.counts[1] + reply.counts[3], reply.n, reply.selfLossMin, reply.selfLossMax, current->battlers[0].hp)
        || !CountRange(reply.counts[2] + reply.counts[3], reply.n, reply.opponentLossMin, reply.opponentLossMax, current->battlers[1].hp)) goto done;
    result = HELIX_FORECAST_READY;
    if (out) *out = reply;
done:
    HelixForecastCancel(); return result;
}
