#include "global.h"
#include "helix_field_decisions.h"
#include "helix_expedition.h"
#include "helix_jev_projects.h"
#include "helix_expansion.h"
#include "helix_signal.h"
#include "helix_genesis.h"
#include "helix_settings.h"
#include "pokemon.h"
#include "field_player_avatar.h"
#include "event_data.h"
#include "script.h"
#include "string_util.h"
#include "task.h"
#include "main.h"
#include "constants/species.h"

STATIC_ASSERT(sizeof(struct HelixFieldDecisionSnapshot) == 80, HelixFieldSnapshotSize);
STATIC_ASSERT(sizeof(struct HelixFieldDecisionReply) == 48, HelixFieldReplySize);
STATIC_ASSERT(sizeof(struct HelixFieldBattleTail) == 64, HelixFieldBattleSize);
STATIC_ASSERT(sizeof(struct HelixFieldDecisionLease) == 16, HelixFieldLeaseSize);
const volatile u32 gHelixFieldDecisionDescriptor[16] = {
    HELIX_FIELD_MAGIC, 1, 80, 48, 16, 76, 44, 24, 28, 36, 38, 60, 64, 90, 18, 64
};
EWRAM_DATA volatile struct HelixFieldBattleTail gHelixFieldBattleTail = {0};
EWRAM_DATA volatile struct HelixFieldDecisionSnapshot gHelixFieldDecisionSnapshot = {0};
EWRAM_DATA volatile struct HelixFieldDecisionReply gHelixFieldDecisionReply = {0};
EWRAM_DATA volatile struct HelixFieldDecisionLease gHelixFieldDecisionLease = {0};
static EWRAM_DATA u32 sFieldRequest = 0;
static EWRAM_DATA u32 sFieldLeaseCounter = 0;
static EWRAM_DATA u32 sFieldLeaseFrame = 0;
static EWRAM_DATA u16 sFieldSelected = 0;
static EWRAM_DATA u16 sFieldSource = 0;
static void Task_HelixFieldAdvice(u8 task);
static u32 FieldHash(u32 hash, const void *data, u32 size)
{
    u32 i;
    for (i = 0; i < size; i++) hash = (hash ^ ((const u8 *)data)[i]) * 16777619u;
    return hash;
}
static u32 FieldCandidatesHash(u16 policy, u16 kind, u16 mask)
{
    u16 values[3] = {policy, kind, mask};
    return FieldHash(2166136261u, values, sizeof(values));
}
static void FieldStoreWithBattle(struct HelixFieldDecisionSnapshot *next, const struct HelixFieldBattleTail *battle)
{
    u32 seq = gHelixFieldDecisionSnapshot.sequence + 2;
    if (seq < 2) seq = 2;
    gHelixFieldDecisionSnapshot.sequence = seq - 1;
    asm volatile ("" ::: "memory");
    if (battle) gHelixFieldBattleTail = *battle;
    else memset((void *)&gHelixFieldBattleTail, 0, sizeof(gHelixFieldBattleTail));
    next->magic = HELIX_FIELD_MAGIC;next->version = 1;next->size = sizeof(*next);
    next->sequence = seq - 1;next->sequenceEnd = seq;
    gHelixFieldDecisionSnapshot = *next;
    asm volatile ("" ::: "memory");
    gHelixFieldDecisionSnapshot.sequence = seq;
}
static void FieldStore(struct HelixFieldDecisionSnapshot *next)
{
    FieldStoreWithBattle(next, NULL);
}
static bool32 FieldContext(u16 kind, struct HelixFieldDecisionSnapshot *out)
{
    struct BoxPokemon mon;
    struct HelixExpeditionSave expedition;
    s16 coords[2];
    u16 species, location = 0;
    u32 hash = 2166136261u;
    memset(out, 0, sizeof(*out));
    if (kind < 1 || kind > 5 || !HelixExpeditionRead(&expedition)
        || HelixSignalInspect(&mon) != HELIX_SIGNAL_READY) return FALSE;
    GetXYCoordsOneStepInFrontOfPlayer(&coords[0], &coords[1]);
    if (gSaveBlock1Ptr->location.mapGroup == 75) {
        if (gSaveBlock1Ptr->location.mapNum == 2 && coords[0] == 11 && coords[1] == 12) location = 1;
        if (gSaveBlock1Ptr->location.mapNum == 1 && coords[0] == 12 && coords[1] == 30) location = 2;
        if (gSaveBlock1Ptr->location.mapNum == 1 && coords[0] == 24 && coords[1] == 14) location = 3;
    }
    if (gSaveBlock1Ptr->location.mapGroup == 2 && gSaveBlock1Ptr->location.mapNum == 5
        && coords[0] == 18 && (coords[1] == 16 || coords[1] == 17)) location = 4;
    if (gSaveBlock1Ptr->location.mapGroup == 2 && gSaveBlock1Ptr->location.mapNum == 5
        && (coords[0] == 14 || coords[0] == 15) && coords[1] == 8) location = 5;
    species = GetBoxMonData(&mon, MON_DATA_SPECIES);
    out->recipe = species == SPECIES_HELIX_FOUNDER_ONE ? 1 : species == SPECIES_HELIX_FOUNDER_TWO ? 2 : 0;
    if (!out->recipe) return FALSE;
    GetHelixJevProjectsState();
    if (!gHelixJevProjectsView.valid || (kind <= 3 && expedition.revision == 65535)
        || (kind >= 4 && gHelixJevProjectsView.revision == 65535)) return FALSE;
    out->kind = kind;out->questRevision = expedition.revision;out->gardenRaw = gHelixExpansionView.raw;
    out->condition = expedition.condition;out->flags = expedition.flags;out->policyVersion = 1;
    if ((kind == 1 || kind == 2) && location == kind + 1 && expedition.flags
        && expedition.cooldownPlace != location) {
        out->legalMask = (1u << kind) | (1u << 3) | (1u << 4);
        out->fallbackId = kind; // accepted aquatic/signal traits exceed social/wait.
    } else if (kind == 3 && location == 5 && (expedition.flags & HELIX_EXPEDITION_INCONCLUSIVE)
        && !(expedition.flags & HELIX_EXPEDITION_CONTROLLED) && expedition.sampleAvailable) {
        out->legalMask = (1u << 5) | (1u << 6);out->fallbackId = 5;
    } else if (kind == 4 && location == 4 && gHelixJevProjectsView.eligiblePairs) {
        out->legalMask = 1u << 7;out->fallbackId = 7;
    } else if (kind == 5 && location == 1) {
        if (gHelixJevProjectsView.gardenEligible) out->legalMask |= 1u << 9;
        if (gHelixJevProjectsView.expeditionEligible) out->legalMask |= 1u << 10;
        out->fallbackId = gHelixJevProjectsView.recommended == 1 ? 9 : gHelixJevProjectsView.recommended == 2 ? 10 : 0;
    }
    if (!out->legalMask || !out->fallbackId) return FALSE;
    hash = FieldHash(hash, &mon, sizeof(mon));
    hash = FieldHash(hash, &expedition, sizeof(expedition));
    hash = FieldHash(hash, &gSaveBlock3Ptr->helixJevProjects, sizeof(gSaveBlock3Ptr->helixJevProjects));
    hash = FieldHash(hash, gSaveBlock1Ptr->filler1, 52);
    hash = FieldHash(hash, gSaveBlock2Ptr->playerTrainerId, 4);
    hash = FieldHash(hash, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    hash = FieldHash(hash, &out->gardenRaw, sizeof(out->gardenRaw));
    hash = FieldHash(hash, &location, sizeof(location));hash = FieldHash(hash, coords, sizeof(coords));
    out->stateHash = hash;
    out->candidateHash = FieldCandidatesHash(out->policyVersion, kind, out->legalMask);
    out->namespaceTag = FieldHash(2166136261u, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    out->profileTag = FieldHash(2166136261u, gHelixGenesisProfileHashes[out->recipe - 1], 32);
    out->status = 1;
    return TRUE;
}
void ClearHelixFieldAdvice(void)
{
    struct HelixFieldDecisionSnapshot empty = {0};
    u8 task = FindTaskIdByFunc(Task_HelixFieldAdvice);
    if (task != TASK_NONE) DestroyTask(task);
    memset((void *)&gHelixFieldDecisionReply, 0, sizeof(gHelixFieldDecisionReply));
    FieldStore(&empty);
}
static void FieldFinish(u16 selected, u16 source, u8 task)
{
    sFieldSelected = selected;sFieldSource = source;
    if (task != TASK_NONE) DestroyTask(task);
    ClearHelixFieldAdvice();
    gSpecialVar_Result = selected;
    if (task != TASK_NONE) ScriptContext_Enable();
}
static void Task_HelixFieldAdvice(u8 task)
{
    struct HelixFieldDecisionSnapshot current;
    struct HelixFieldDecisionReply reply = gHelixFieldDecisionReply;
    struct HelixFieldDecisionSnapshot expected = gHelixFieldDecisionSnapshot;
    u32 now = gMain.vblankCounter1;
    if (JOY_NEW(B_BUTTON)) { FieldFinish(0, 3, task);return; }
    if (!FieldContext(expected.kind, &current) || current.stateHash != expected.stateHash
        || current.candidateHash != expected.candidateHash || now < expected.publishedFrame) {
        FieldFinish(0, 3, task);return;
    }
    if (gHelixFieldDecisionLease.magic != HELIX_FIELD_LEASE_MAGIC
        || gHelixFieldDecisionLease.sessionTag != expected.sessionTag || gHelixFieldDecisionLease.epoch != expected.epoch) {
        FieldFinish(expected.fallbackId, 0, task);return;
    }
    if (gHelixFieldDecisionLease.counter != sFieldLeaseCounter) {
        sFieldLeaseCounter = gHelixFieldDecisionLease.counter;sFieldLeaseFrame = now;
    }
    if (now - sFieldLeaseFrame > HELIX_FIELD_LEASE_FRAMES || now >= expected.deadlineFrame) {
        FieldFinish(expected.fallbackId, 0, task);return;
    }
    if (!reply.sequence || reply.sequence & 1 || reply.sequence != reply.sequenceEnd) return;
    // Consume even invalid input once. No arbitrary string or effect crosses.
    memset((void *)&gHelixFieldDecisionReply, 0, sizeof(gHelixFieldDecisionReply));
    if (reply.magic != HELIX_FIELD_MAGIC || reply.version != 1 || reply.size != sizeof(reply)
        || reply.requestId != expected.requestId || reply.stateHash != expected.stateHash
        || reply.candidateHash != expected.candidateHash || reply.deadlineFrame != expected.deadlineFrame
        || reply.snapshotSequence != expected.sequence || reply.sessionTag != expected.sessionTag
        || reply.epoch != expected.epoch || reply.selectedId < 1 || reply.selectedId > 10
        || !(expected.legalMask & (1u << reply.selectedId)) || reply.source > 2) {
        FieldFinish(expected.fallbackId, 0, task);return;
    }
    FieldFinish(reply.selectedId, reply.source, task);
}
void StartHelixFieldAdvice(void)
{
    struct HelixFieldDecisionSnapshot next;
    u16 kind = gSpecialVar_0x8007, freeTask;
    ClearHelixFieldAdvice();sFieldSelected = 0;sFieldSource = 3;gSpecialVar_Result = 0;
    if (gHelixFieldDecisionDescriptor[0] != HELIX_FIELD_MAGIC || gHelixFieldDecisionDescriptor[2] != 80
        || !FieldContext(kind, &next) || sFieldRequest == 0xFFFFFFFF) return;
    if ((next.legalMask & (next.legalMask - 1)) == 0 || gHelixFieldDecisionLease.magic != HELIX_FIELD_LEASE_MAGIC
        || !gHelixFieldDecisionLease.sessionTag || !gHelixFieldDecisionLease.epoch) {
        FieldFinish(next.fallbackId, 0, TASK_NONE);return;
    }
    for (freeTask = 0; freeTask < NUM_TASKS && gTasks[freeTask].isActive; freeTask++);
    if (freeTask == NUM_TASKS) { FieldFinish(next.fallbackId, 0, TASK_NONE);return; }
    next.requestId = ++sFieldRequest;next.publishedFrame = gMain.vblankCounter1;
    if (next.publishedFrame > 0xFFFFFFFF - HELIX_FIELD_DEADLINE) { FieldFinish(next.fallbackId, 0, TASK_NONE);return; }
    next.deadlineFrame = next.publishedFrame + HELIX_FIELD_DEADLINE;
    next.sessionTag = gHelixFieldDecisionLease.sessionTag;next.epoch = gHelixFieldDecisionLease.epoch;
    sFieldLeaseCounter = gHelixFieldDecisionLease.counter;sFieldLeaseFrame = next.publishedFrame;
    FieldStore(&next);CreateTask(Task_HelixFieldAdvice, 8);gSpecialVar_Result = 99;
}
#define FIELD_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sFieldAdvice[][2] = {
    FIELD_PAIR("Advice unavailable.\nYou can choose the action yourself.$", "Conselho indisponível.\nVocê pode escolher a ação.$"),
    FIELD_PAIR("Observe the water.\nYour partner's saved habits favour it.$", "Observe a água.\nOs hábitos do parceiro a favorecem.$"),
    FIELD_PAIR("Approach the signal.\nYour partner's saved habits favour it.$", "Aproxime-se do sinal.\nOs hábitos do parceiro o favorecem.$"),
    FIELD_PAIR("Stay close together.\nNo observation is completed.$", "Fiquem por perto.\nNenhuma observação é concluída.$"),
    FIELD_PAIR("Wait together.\nThe observations remain open.$", "Aguardem juntos.\nAs observações continuam abertas.$"),
    FIELD_PAIR("Compare sheltered conditions.\nA small span suits a stable marker.$", "Compare condições abrigadas.\nUma faixa pequena serve de marcador.$"),
    FIELD_PAIR("Compare exposed conditions.\nA larger span suits a change sensor.$", "Compare condições expostas.\nUma faixa maior serve de sensor.$"),
    FIELD_PAIR("One prepared pair: NAUTIL and REVA.\nTheir child's habits remain unknown.$", "Um par preparado: NAUTIL e REVA.\nOs hábitos do filhote são incertos.$"),
    FIELD_PAIR("Advice unavailable.$", "Conselho indisponível.$"),
    FIELD_PAIR("Visit LIA in Quiet Garden.\nHer installed project is unfinished.$", "Visite LIA no Jardim da Vazante.\nO projeto dela está inacabado.$"),
    FIELD_PAIR("Prepare the night expedition.\nThat installed project is unfinished.$", "Prepare a expedição noturna.\nEsse projeto está inacabado.$"),
};
void BufferHelixFieldAdvice(void)
{
    const u8 *prefix;
    bool32 pt = gHelixSettingsView.language == 1;
    prefix = sFieldSource == 2 ? (pt ? COMPOUND_STRING("Conselho Jev:\p") : COMPOUND_STRING("Jev advice:\p"))
        : sFieldSource == 1 ? (pt ? COMPOUND_STRING("Conselho de teste local:\p") : COMPOUND_STRING("Local fixture advice:\p"))
        : (pt ? COMPOUND_STRING("Conselho local:\p") : COMPOUND_STRING("Local advice:\p"));
    StringCopy(gStringVar4, prefix);
    StringAppend(gStringVar4, sFieldAdvice[sFieldSelected <= 10 ? sFieldSelected : 0][pt]);
    // Presentation consumes this recommendation. Reopening requests fresh data.
    sFieldSelected = 0;sFieldSource = 3;
}
bool32 HelixFieldPublishExternal(struct HelixFieldDecisionSnapshot *next, const struct HelixFieldBattleTail *battle, u16 budgetFrames)
{
    if (!next || !battle || (next->kind != 6 && next->kind != 7) || (next->policyVersion != 1 && next->policyVersion != 2)
        || (next->policyVersion == 1 ? battle->reserved != 0 : (battle->reserved != 4 && battle->reserved != 5))
        || !budgetFrames || budgetFrames > 30
        || !next->legalMask || (next->legalMask & ~0x7800) || next->fallbackId < 11 || next->fallbackId > 14
        || !(next->legalMask & (1u << next->fallbackId)) || sFieldRequest == 0xFFFFFFFF
        || FindTaskIdByFunc(Task_HelixFieldAdvice) != TASK_NONE
        || gHelixFieldDecisionLease.magic != HELIX_FIELD_LEASE_MAGIC
        || !gHelixFieldDecisionLease.sessionTag || !gHelixFieldDecisionLease.epoch
        || gMain.vblankCounter1 > 0xFFFFFFFF - budgetFrames) return FALSE;
    memset((void *)&gHelixFieldDecisionReply, 0, sizeof(gHelixFieldDecisionReply));
    next->requestId = ++sFieldRequest;next->publishedFrame = gMain.vblankCounter1;
    next->deadlineFrame = next->publishedFrame + budgetFrames;
    next->sessionTag = gHelixFieldDecisionLease.sessionTag;next->epoch = gHelixFieldDecisionLease.epoch;
    next->candidateHash = FieldCandidatesHash(next->policyVersion, next->kind, next->legalMask);next->status = 1;
    sFieldLeaseCounter = gHelixFieldDecisionLease.counter;sFieldLeaseFrame = next->publishedFrame;
    FieldStoreWithBattle(next, battle);*next = gHelixFieldDecisionSnapshot;
    return TRUE;
}
u16 HelixFieldPollExternal(const struct HelixFieldDecisionSnapshot *expected, u16 *source)
{
    struct HelixFieldDecisionReply reply;
    u32 now = gMain.vblankCounter1;
    if (source) *source = 0;
    if (!expected || (expected->kind != 6 && expected->kind != 7) || gHelixFieldDecisionSnapshot.sequence != expected->sequence
        || gHelixFieldDecisionLease.magic != HELIX_FIELD_LEASE_MAGIC
        || gHelixFieldDecisionLease.sessionTag != expected->sessionTag || gHelixFieldDecisionLease.epoch != expected->epoch
        || now < expected->publishedFrame || now >= expected->deadlineFrame) return 65535;
    if (gHelixFieldDecisionLease.counter != sFieldLeaseCounter) {
        sFieldLeaseCounter = gHelixFieldDecisionLease.counter;sFieldLeaseFrame = now;
    }
    if (now - sFieldLeaseFrame > HELIX_FIELD_LEASE_FRAMES) return 65535;
    reply = gHelixFieldDecisionReply;
    if (!reply.sequence || reply.sequence & 1 || reply.sequence != reply.sequenceEnd) return 0;
    memset((void *)&gHelixFieldDecisionReply, 0, sizeof(gHelixFieldDecisionReply));
    if (reply.magic != HELIX_FIELD_MAGIC || reply.version != 1 || reply.size != sizeof(reply)
        || reply.requestId != expected->requestId || reply.stateHash != expected->stateHash
        || reply.candidateHash != expected->candidateHash || reply.deadlineFrame != expected->deadlineFrame
        || reply.snapshotSequence != expected->sequence || reply.sessionTag != expected->sessionTag
        || reply.epoch != expected->epoch || reply.selectedId < 11 || reply.selectedId > 14
        || !(expected->legalMask & (1u << reply.selectedId)) || reply.source > 2) return 65535;
    if (source) *source = reply.source;
    return reply.selectedId;
}

void HelixFieldCancelExternal(const struct HelixFieldDecisionSnapshot *expected)
{
    struct HelixFieldDecisionSnapshot empty = {0};
    if (!expected || (expected->kind != 6 && expected->kind != 7) || !expected->sequence
        || gHelixFieldDecisionSnapshot.kind != expected->kind
        || gHelixFieldDecisionSnapshot.sequence != expected->sequence
        || gHelixFieldDecisionSnapshot.requestId != expected->requestId) return;
    memset((void *)&gHelixFieldDecisionReply, 0, sizeof(gHelixFieldDecisionReply));
    FieldStore(&empty);
}
