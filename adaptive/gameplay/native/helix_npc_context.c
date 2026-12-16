/* One synchronous observation at GBA1 request creation, never a frame job. */
#include "global.h"
#include <stddef.h>
#include "ai_bridge.h"
#include "helix_npc_context.h"
#include "helix_content_storage.h"
#include "helix_dynamic_history.h"
#include "helix_dynamic_successor.h"
#include "main.h"
#include "save.h"
#include "event_data.h"
#include "string_util.h"
#include "helix_preferences.h"
STATIC_ASSERT(sizeof(struct HelixNpcContext)==3244,HelixNpcContextSize);
STATIC_ASSERT(offsetof(struct HelixNpcContext,snapshot)==64,HelixNpcContextSnapshot);
STATIC_ASSERT(offsetof(struct HelixNpcContext,extras)==2976,HelixNpcContextExtras);
EWRAM_DATA volatile struct HelixNpcContext gHelixNpcContext={0};
const u32 gHelixNpcContextDescriptor[16]={1,3244,64,2912,2976,268,12,60,16,20,36,40,44,HELIX_NPC_CONTEXT_MAGIC,1,0};
void HelixNpcContextReset(void)
{ memset((void *)&gHelixNpcContext,0,sizeof(gHelixNpcContext)); }
void BufferHelixNpcConversation(void)
{
    static const u8 *const text[2]={COMPOUND_STRING("Talk about your journey?$"),COMPOUND_STRING("Conversar sobre sua jornada?$")};
    StringCopy(gStringVar4,text[HelixPreferences_LoadLanguage()==1]);
}
void BufferHelixNpcUnavailable(void)
{
    static const u8 *const text[2]={COMPOUND_STRING("Let's talk another time.\nMy usual work is still here.$"),COMPOUND_STRING("Vamos conversar outra hora.\nMeu trabalho continua aqui.$")};
    StringCopy(gStringVar4,text[HelixPreferences_LoadLanguage()==1]);
}
void HelixNpcContextCapture(void)
{
    const struct HelixContentStorage *store;
    u32 publication=(gHelixNpcContext.publishBegin+2)&0xfffffffeu,i;
    if(((const volatile u32 *)gHelixNpcContextDescriptor)[13]!=HELIX_NPC_CONTEXT_MAGIC) return;
    if(!publication) publication=2;
    gHelixNpcContext.publishBegin=publication-1;
    asm volatile("" ::: "memory");
    memset((void *)&gHelixNpcContext.snapshot,0,sizeof(gHelixNpcContext.snapshot)+sizeof(gHelixNpcContext.extras));
    gHelixNpcContext.magic=HELIX_NPC_CONTEXT_MAGIC;gHelixNpcContext.version=1;gHelixNpcContext.bytes=sizeof(gHelixNpcContext);
    gHelixNpcContext.epoch=gAiBridgeMailbox.epoch;gHelixNpcContext.request=gAiBridgeMailbox.request;
    gHelixNpcContext.npc=gAiBridgeMailbox.npc;gHelixNpcContext.motivation=gAiBridgeMailbox.motivation;
    gHelixNpcContext.quest=gAiBridgeMailbox.quest;gHelixNpcContext.sequence=0;
    gHelixNpcContext.nativeEpoch=0;
    gHelixNpcContext.historyPublication=0;
    gHelixNpcContext.frame=gMain.vblankCounter1;gHelixNpcContext.available=0;gHelixNpcContext.reserved=0;
    if(!gSaveBlock1Ptr || !gSaveBlock2Ptr || !gSaveBlock3Ptr || gMain.inBattle
        || gHelixDynamicMailbox.state || HelixSuccessorBusy() || gHelixDynamicMailbox.sequence==0xffffffffu) goto done;
    /* An explicit NPC request may initialize metadata, but never save or apply
     * an effect. Capture the observation identity after its history rebind. */
    if(!HelixDynamicEnsureStorage()) goto done;
    gHelixNpcContext.nativeEpoch=gHelixDynamicEventRing.epoch;
    gHelixNpcContext.historyPublication=gHelixDynamicEventRing.publishBegin;
    store=(const struct HelixContentStorage *)gSaveBlock1Ptr->helixContentStorage;
    if(HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK) goto done;
    for(i=0;i<HELIX_CONTENT_STORAGE_SLOTS;i++)
        if(store->slots[i].status!=HELIX_CONTENT_SLOT_FREE
            && store->slots[i].pendingEffect!=HELIX_CONTENT_STORAGE_NO_EFFECT) goto done;
    gHelixNpcContext.sequence=++gHelixDynamicMailbox.sequence;
    if(!HelixDynamicCaptureInto(gHelixNpcContext.sequence,(struct HelixTrainerSnapshot *)&gHelixNpcContext.snapshot)) goto done;
    HelixTrainerExtrasCaptureInto(&gHelixNpcContext.extras,gHelixNpcContext.sequence,
        gHelixNpcContext.snapshot.header[5],gSaveCounter,store->storeId);
    if(gHelixNpcContext.extras.snapshotSequence!=gHelixNpcContext.sequence) goto done;
    gHelixNpcContext.available=1;
done:
    if(!gHelixNpcContext.available)
        memset((void *)&gHelixNpcContext.snapshot,0,sizeof(gHelixNpcContext.snapshot)+sizeof(gHelixNpcContext.extras));
    gHelixNpcContext.publishEnd=publication;
    asm volatile("" ::: "memory");
    gHelixNpcContext.publishBegin=publication;
}
