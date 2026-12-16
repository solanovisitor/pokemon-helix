#ifndef GUARD_HELIX_AI_PROBE_H
#define GUARD_HELIX_AI_PROBE_H
// Proof ROM only: never included by the production jev/native overlay.
#define HELIX_AI_PROBE_MAGIC 0x3141504A
struct HelixAiProbeRequest {u32 magic, request, stateHash, seed;};
struct HelixAiProbeView {
    u32 sequence, magic;
    u16 version, size;
    u32 request, stateHash;
    u16 turn, status;
    u8 legalMask, slot, target, action;
    u32 limitations, flags[4], rngBefore[8], rngAfter[8];
    u16 move;
    u8 shouldSwitch, scored;
    u32 knowledgeHash, sequenceEnd;
};
extern volatile struct HelixAiProbeRequest gHelixAiProbeRequest;
extern volatile struct HelixAiProbeView gHelixAiProbeView;
extern const volatile u32 gHelixAiProbeDescriptor[16];
bool32 HelixAiProbeTick(u32 battler);
#endif
