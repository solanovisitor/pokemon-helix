#ifndef GUARD_HELIX_NPC_CONTEXT_H
#define GUARD_HELIX_NPC_CONTEXT_H
#include "helix_dynamic.h"
#include "helix_trainer_extras.h"
#define HELIX_NPC_CONTEXT_MAGIC 0x31434e48u
struct HelixNpcContext {
    u32 magic,version,bytes,publishBegin;
    u32 epoch,request,npc,motivation,quest,sequence,nativeEpoch,historyPublication;
    u32 frame,available,reserved,publishEnd;
    struct HelixTrainerSnapshot snapshot;
    struct HelixTrainerExtras extras;
};
extern volatile struct HelixNpcContext gHelixNpcContext;
extern const u32 gHelixNpcContextDescriptor[16];
void HelixNpcContextCapture(void);
void HelixNpcContextReset(void);
void BufferHelixNpcConversation(void);
void BufferHelixNpcUnavailable(void);
/* Read-only captures into caller-owned storage; never initialize a save. */
bool32 HelixDynamicCaptureInto(u32 sequence,struct HelixTrainerSnapshot *out);
void HelixTrainerExtrasCaptureInto(volatile struct HelixTrainerExtras *out,
    u32 sequence,u32 trainerId,u32 generation,const u8 *storeId);
#endif
