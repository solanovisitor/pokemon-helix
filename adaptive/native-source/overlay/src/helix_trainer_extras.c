/* Read-only native getters at the exact TGX1 capture boundary. */
#include "global.h"
#include "main.h"
#include "coins.h"
#include "helix_genesis.h"
#include "helix_dynamic.h"
#include "helix_trainer_extras.h"
#include "helix_npc_context.h"
#include <stddef.h>
STATIC_ASSERT(sizeof(struct HelixTrainerExtras)==268,HelixTrainerExtrasSize);
STATIC_ASSERT(offsetof(struct HelixTrainerExtras,publicationEnd)==264,HelixTrainerExtrasEnd);
STATIC_ASSERT(PC_ITEMS_COUNT==HELIX_TRAINER_EXTRAS_PC_SLOTS,HelixTrainerExtrasPcCount);
EWRAM_DATA volatile struct HelixTrainerExtras gHelixTrainerExtras={0};
const u32 gHelixTrainerExtrasDescriptor[12]={HELIX_TRAINER_EXTRAS_MAGIC,1,268,64,50,4,264,16,32,36,48,31};
void HelixTrainerExtrasCaptureInto(volatile struct HelixTrainerExtras *out,u32 sequence,u32 trainerId,u32 generation,const u8 *storeId)
{
    struct HelixTrainerExtras next={0};
    u32 publication=(out->publication+2)&0xfffffffeu,i;
    if(((const volatile u32 *)gHelixTrainerExtrasDescriptor)[0]!=HELIX_TRAINER_EXTRAS_MAGIC || ((const volatile u32 *)gHelixTrainerExtrasDescriptor)[1]!=1) return;
    if(!publication) publication=2;
    next.magic=HELIX_TRAINER_EXTRAS_MAGIC;next.version=1;next.bytes=sizeof(next);
    next.snapshotSequence=sequence;next.trainerId=trainerId;next.saveGeneration=generation;
    next.frame=gMain.vblankCounter1;
    if(gSaveBlock1Ptr && storeId) {
        next.soul=HelixGenesisSoul();
        if(next.soul>=1 && next.soul<=3) next.available|=1;
        else next.soul=0;
        next.coins=GetCoins();next.available|=2;
        next.pcCount=PC_ITEMS_COUNT;
        for(i=0;i<PC_ITEMS_COUNT;i++) next.pc[i]=gSaveBlock1Ptr->pcItems[i];
        next.available|=4;
        next.available|=8;
        if(HelixDynamicTrainingAvailable()) next.available|=16;
        memcpy(next.storeId,storeId,16);
    }
    next.publication=publication-1;next.publicationEnd=publication;
    out->publication=publication-1;
    asm volatile("" ::: "memory");
    *out=next;
    asm volatile("" ::: "memory");
    out->publication=publication;
}

void HelixTrainerExtrasCapture(u32 sequence,u32 trainerId,u32 generation,const u8 *storeId)
{ HelixTrainerExtrasCaptureInto(&gHelixTrainerExtras,sequence,trainerId,generation,storeId); }
