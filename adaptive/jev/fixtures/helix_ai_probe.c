#include "global.h"
#include "battle.h"
#include "battle_ai_main.h"
#include "random.h"
#include "helix_decisions.h"
#include "helix_ai_probe.h"
#include "constants/helix_ai_probe_config.h"
#if HELIX_AI_PROBE_BUILD != 1
#error "Native AI probe requires a separately prepared proof ROM"
#endif
EWRAM_DATA volatile struct HelixAiProbeRequest gHelixAiProbeRequest = {0};
EWRAM_DATA volatile struct HelixAiProbeView gHelixAiProbeView = {0};
const volatile u32 gHelixAiProbeDescriptor[16] = {
    HELIX_AI_PROBE_MAGIC, 1, sizeof(struct HelixAiProbeView), sizeof(struct HelixAiProbeRequest),
    sizeof(struct AiThinkingStruct), sizeof(struct AiLogicData), sizeof(struct AiBattleData),
    sizeof(struct BattleHistory), sizeof(struct AiPartyData), sizeof(struct BattleStruct),
    sizeof(gBattleMons), 120, 20, 22, 32, 1
};
STATIC_ASSERT(sizeof(struct HelixAiProbeView) == 124, AiProbeViewSize);
STATIC_ASSERT(sizeof(struct HelixAiProbeRequest) == 16, AiProbeRequestSize);
static u32 HashBytes(u32 hash, const void *data, u32 size)
{
    const u8 *bytes = data;
    while (size--) hash = (hash ^ *bytes++) * 16777619u;
    return hash;
}
bool32 HelixAiProbeTick(u32 battler)
{
    struct HelixAiProbeView view = {0};
    u32 index, sequence;
    if (battler || gHelixAiProbeRequest.magic != HELIX_AI_PROBE_MAGIC) return FALSE;
    sequence = (gHelixAiProbeView.sequence + 2) & ~1u;
    view.sequence = view.sequenceEnd = sequence;
    view.magic = HELIX_AI_PROBE_MAGIC; view.version = 1; view.size = sizeof(view);
    view.request = gHelixAiProbeRequest.request; view.stateHash = gHelixAiProbeRequest.stateHash;
    view.turn = gBattleResults.battleTurnCounter; view.slot = 255; view.status = 2;
    gHelixAiProbeRequest.magic = 0; // Consume exactly once, including refusal.
    if (gHelixAiProbeDescriptor[2] != sizeof(view) || !view.request
        || gHelixDecisionSnapshot.status != HELIX_DECISION_READY
        || gHelixDecisionSnapshot.menu != 2 || gHelixDecisionSnapshot.stateHash != view.stateHash
        || gBattlersCount != 2 || gBattleOutcome || !gAiThinkingStruct || !gAiLogicData
        || !gAiBattleData || !gAiPartyData || !gBattleHistory || !gBattleStruct
        || gBattleCommunication[0] != 3 || gBattleCommunication[1] != 5
        || (gBattleControllerExecFlags & 2) || gChosenActionByBattler[1] != 0) goto publish;
    view.legalMask = gHelixDecisionSnapshot.legalMask;
    view.limitations = gAiLogicData->moveLimitations[0];
    for (index = 0; index < 2; index++) {
        view.flags[index * 2] = gAiThinkingStruct->aiFlags[index];
        view.flags[index * 2 + 1] = gAiThinkingStruct->aiFlags[index] >> 32;
    }
    view.knowledgeHash = HashBytes(2166136261u, gAiThinkingStruct, sizeof(*gAiThinkingStruct));
    view.knowledgeHash = HashBytes(view.knowledgeHash, gAiLogicData, sizeof(*gAiLogicData));
    view.knowledgeHash = HashBytes(view.knowledgeHash, gAiBattleData, sizeof(*gAiBattleData));
    view.knowledgeHash = HashBytes(view.knowledgeHash, gBattleHistory, sizeof(*gBattleHistory));
    view.knowledgeHash = HashBytes(view.knowledgeHash, gAiPartyData, sizeof(*gAiPartyData));
    // Seed only this disposable probe. The runner MUST restore its pristine
    // savestate before any real action. Existing native knowledge stays intact.
    SeedRng(gHelixAiProbeRequest.seed); SeedRng2(gHelixAiProbeRequest.seed);
    memcpy(view.rngBefore, &gRngValue, sizeof(gRngValue));
    memcpy(view.rngBefore + 4, &gRng2Value, sizeof(gRng2Value));
    ComputeAiBattlerDecisions(B_BATTLER_0); // Includes native setup and move scoring.
    memcpy(view.rngAfter, &gRngValue, sizeof(gRngValue));
    memcpy(view.rngAfter + 4, &gRng2Value, sizeof(gRng2Value));
    view.slot = gAiBattleData->chosenMoveIndex[0];
    view.target = gAiBattleData->chosenTarget[0]; view.action = gAiThinkingStruct->aiAction;
    view.shouldSwitch = gAiLogicData->shouldSwitch; view.scored = gAiLogicData->battlerMovesScored;
    if (view.slot < 4 && (view.legalMask & (1u << view.slot))) {
        view.move = gBattleMons[0].moves[view.slot]; view.status = 1;
    } else view.status = 3;
publish:
    gHelixAiProbeView.sequence = sequence | 1;
    memcpy((void *)((u8 *)&gHelixAiProbeView + 4), (u8 *)&view + 4, sizeof(view) - 4);
    gHelixAiProbeView.sequence = sequence;
    return TRUE; // Never advance player input in a probe frame.
}
