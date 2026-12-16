#include "helix_dynamic_history.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
static struct HelixContentStorage store,saved;
static struct HelixHistoryMailbox request;
static u32 slot;
static void Setup(void)
{
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    const u8 zero[256]={0},id[16]={1},instance[16]={2},pin[32]={3};
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(!HelixContentStorage_Migrate(&store,zero,256,&geometry,id,7));
    assert(!HelixContentStorage_AdmitAt(&store,0,1,instance,pin,1,&slot));
    HelixHistoryAfterLoad(&store,7,10);
    assert(!HelixContentStorage_Complete(&store,slot,1,1));
    assert(!HelixContentStorage_BindSave(&store,8));
    HelixHistorySaved(&store,8,20);
    saved=store;
    memset(&request,0,sizeof(request));
    request.magic=HELIX_HISTORY_MAILBOX_MAGIC;request.version=3;request.bytes=256;
    request.state=1;request.sequence=1;request.command=1;request.expectedMutation=store.mutationRevision;
    request.savedGeneration=8;request.slot=slot;request.serial=1;
    request.receiptRevision=store.slots[slot].receiptRevision;request.archiveAck=1;
    memcpy(request.storeId,store.storeId,16);memcpy(request.instanceId,store.slots[slot].instanceId,16);
    memcpy(request.contentHash,store.slots[slot].contentHash,32);
    {
        struct HelixHistoryLink *link=(struct HelixHistoryLink *)request.reserved;
        memcpy(link->parent,store.archiveHead,16);link->checkpoint=store.slots[slot];
        link->operation=HELIX_ARCHIVE_RETIRE;link->ordinal=store.archiveCount+1;
    }
    request.requestCrc=HelixHistoryRequestCrc(&request);
}
static u32 Poll(u32 generation)
{
    memcpy((void *)&gHelixDynamicHistoryMailbox,&request,sizeof(request));
    HelixHistoryPoll(&store,generation,30,1);
    assert(gHelixDynamicHistoryMailbox.state==2);
    return gHelixDynamicHistoryMailbox.result;
}
static void RetireAndReuse(void)
{
    const u8 instance[16]={4},pin[32]={5};u32 revision;
    Setup();revision=store.mutationRevision;
    assert(Poll(8)==HELIX_HISTORY_OK);
    assert(store.mutationRevision==revision+1 && store.savedMutationRevision==revision);
    assert(store.slots[0].status==0 && saved.slots[0].status==HELIX_CONTENT_SLOT_COMPLETE);
    assert(gHelixDynamicEventRing.events[2].kind==HELIX_HISTORY_RETIRED);
    assert(gHelixDynamicEventRing.events[2].serial==1 && gHelixDynamicEventRing.events[2].instanceId[0]==2);
    assert(!HelixContentStorage_AdmitAt(&store,0,2,instance,pin,1,&slot));
    assert(store.slots[0].serial==2 && store.nextSerial==3);
    assert(Poll(8)==HELIX_HISTORY_ALREADY);
    assert(store.slots[0].serial==2);
}
static void ReplaysAndLoad(void)
{
    u32 epoch;Setup();assert(Poll(8)==HELIX_HISTORY_OK);epoch=gHelixDynamicEventRing.epoch;
    assert(Poll(8)==HELIX_HISTORY_ALREADY);
    assert(!HelixContentStorage_BindSave(&store,9));HelixHistoryAfterLoad(&store,9,50);
    assert(gHelixDynamicEventRing.epoch==epoch+1 && gHelixDynamicEventRing.count==1);
    assert(Poll(8)==HELIX_HISTORY_STALE);
    request.expectedMutation=store.mutationRevision;request.savedGeneration=9;
    request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(9)==HELIX_HISTORY_MISSING);
    store=saved;HelixHistoryAfterLoad(&store,8,60);
    request.expectedMutation=store.mutationRevision;request.savedGeneration=8;
    request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(8)==HELIX_HISTORY_OK); /* Old save legitimately retains the completed pin. */
}
static void Corruption(void)
{
    struct HelixHistoryMailbox original;u32 byte,bit;Setup();original=request;
    for(byte=0;byte<sizeof(request);byte++) for(bit=0;bit<8;bit++) {
        request=original;((u8 *)&request)[byte]^=1u<<bit;
        if(byte>=12 && byte<16) { /* State is the transport publish gate. */ continue; }
        assert(Poll(8)!=HELIX_HISTORY_OK);assert(!memcmp(&store,&saved,sizeof(store)));
    }
    request=original;request.contentHash[0]^=1;request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(8)==HELIX_HISTORY_STALE);
    request=original;request.storeId[0]^=1;request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(8)==HELIX_HISTORY_STALE);
}
static void UnverifiedSave(void)
{
    Setup();HelixHistoryAfterLoad(&store,8,1);
    /* New completion after the last verified write; BindSave alone cannot count. */
    store.slots[0].status=HELIX_CONTENT_SLOT_ACTIVE;store.slots[0].outcome=0;store.crc=HelixContentStorage_Crc(&store);
    assert(!HelixContentStorage_Complete(&store,0,1,2));
    assert(!HelixContentStorage_BindSave(&store,8));
    request.expectedMutation=store.mutationRevision;request.receiptRevision=store.slots[0].receiptRevision;
    request.requestCrc=HelixHistoryRequestCrc(&request);
    ((struct HelixHistoryLink *)request.reserved)->checkpoint=store.slots[slot];
    request.requestCrc=HelixHistoryRequestCrc(&request);
    saved=store;assert(Poll(8)==HELIX_HISTORY_UNSAVED);assert(!memcmp(&store,&saved,sizeof(store)));
    HelixHistorySaved(&store,8,4);assert(Poll(8)==HELIX_HISTORY_OK);
}
static void BoundedRing(void)
{
    u32 i;Setup();
    for(i=0;i<40;i++) HelixHistoryRecord(&store,8,100+i,0,3,HELIX_HISTORY_PRESENTED,0,HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE);
    assert(gHelixDynamicEventRing.count==16 && gHelixDynamicEventRing.lastSequence==42);
    assert(gHelixDynamicEventRing.dropped==26);
    assert(gHelixDynamicEventRing.publishBegin==gHelixDynamicEventRing.publishEnd && !(gHelixDynamicEventRing.publishEnd&1));
    for(i=0;i<16;i++) {
        const volatile struct HelixHistoryEvent *e=&gHelixDynamicEventRing.events[i];
        assert(e->sequence>=27 && e->sequence<=42 && e->kind==HELIX_HISTORY_PRESENTED);
        assert(e->choice==HELIX_HISTORY_NONE && e->serial==1);
    }
    HelixHistoryAfterLoad(&saved,8,200);
    assert(gHelixDynamicEventRing.count==1 && gHelixDynamicEventRing.events[0].kind==HELIX_HISTORY_LOADED);
}
static void DeferredAndExhaustion(void)
{
    Setup();memcpy((void *)&gHelixDynamicHistoryMailbox,&request,sizeof(request));
    HelixHistoryPoll(&store,8,0,0);assert(gHelixDynamicHistoryMailbox.state==1 && !memcmp(&store,&saved,sizeof(store)));
    request.savedGeneration=7;request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(8)==HELIX_HISTORY_STALE);
    Setup();store.mutationRevision=0xffffffffu;store.crc=HelixContentStorage_Crc(&store);
    request.expectedMutation=store.mutationRevision;request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(8)==HELIX_HISTORY_EXHAUSTED);
}
static void MigratedBinding(void)
{
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    const u8 zero[256]={0},id[16]={1};
    struct HelixHistoryRing ring;struct HelixHistoryMailbox mailbox;
    struct HelixContentStorage pristine;u32 epoch;
    Setup();assert(Poll(8)==HELIX_HISTORY_OK);epoch=gHelixDynamicEventRing.epoch;
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(!HelixContentStorage_Migrate(&store,zero,256,&geometry,id,8));pristine=store;
    ring=gHelixDynamicEventRing;mailbox=gHelixDynamicHistoryMailbox;
    assert(!HelixHistoryBindStorage(&store,7));
    assert(!memcmp(&ring,(const void *)&gHelixDynamicEventRing,sizeof(ring)));
    assert(!memcmp(&mailbox,(const void *)&gHelixDynamicHistoryMailbox,sizeof(mailbox)));
    assert(!memcmp(&pristine,&store,sizeof(store)));
    store.crc^=1;assert(!HelixHistoryBindStorage(&store,8));store=pristine;
    assert(HelixHistoryBindStorage(&store,8));
    assert(!memcmp(&pristine,&store,sizeof(store)));
    assert(gHelixDynamicEventRing.epoch==epoch+1 && !gHelixDynamicEventRing.count && !gHelixDynamicEventRing.lastSequence);
    assert(!memcmp((const void *)gHelixDynamicEventRing.storeId,id,16));
    assert(gHelixDynamicEventRing.savedGeneration==8 && !gHelixDynamicHistoryMailbox.state);
    /* An old acknowledgement is no longer ALREADY, and a RAM header alone
     * cannot recover the previous successful-save authority. */
    assert(Poll(8)==HELIX_HISTORY_STALE);
    store=saved;assert(Poll(8)==HELIX_HISTORY_UNSAVED);
    ring=gHelixDynamicEventRing;mailbox=gHelixDynamicHistoryMailbox;
    assert(!HelixHistoryBindStorage(&store,8));
    assert(!memcmp(&ring,(const void *)&gHelixDynamicEventRing,sizeof(ring)));
    assert(!memcmp(&mailbox,(const void *)&gHelixDynamicHistoryMailbox,sizeof(mailbox)));
    HelixHistorySaved(&store,8,99);assert(Poll(8)==HELIX_HISTORY_OK);
    store=pristine;assert(!HelixContentStorage_BindSave(&store,8));
    assert(!HelixHistoryBindStorage(&store,8)); /* Already-saved storage is not migration. */
}

static void UpgradeNeedsSave(void)
{
    struct HelixContentStorage before;u32 epoch;
    Setup();store.version=2;store.crc=HelixContentStorage_Crc(&store);before=store;
    HelixHistoryAfterLoad(&store,8,1);epoch=gHelixDynamicEventRing.epoch;
    assert(!HelixContentStorage_UpgradeV2(&store));assert(HelixHistoryBindUpgrade(&store,8));
    assert(gHelixDynamicEventRing.epoch==epoch+1 && !gHelixDynamicEventRing.count);
    assert(!memcmp(store.slots,before.slots,sizeof(store.slots)));
    request.expectedMutation=store.mutationRevision;request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(8)==HELIX_HISTORY_UNSAVED && !store.archiveCount);
    assert(!HelixContentStorage_BindSave(&store,9));request.savedGeneration=9;request.requestCrc=HelixHistoryRequestCrc(&request);
    assert(Poll(9)==HELIX_HISTORY_UNSAVED && !store.archiveCount); /* A RAM watermark is insufficient. */
    HelixHistorySaved(&store,9,2);assert(Poll(9)==HELIX_HISTORY_OK && store.archiveCount==1);
    before=store;assert(Poll(9)==HELIX_HISTORY_ALREADY && !memcmp(&before,&store,sizeof(store)));
}

int main(int argc,char **argv)
{
    void (*cases[])(void)={RetireAndReuse,ReplaysAndLoad,Corruption,UnverifiedSave,BoundedRing,DeferredAndExhaustion,MigratedBinding,UpgradeNeedsSave};
    assert(argc==2);cases[atoi(argv[1])]();puts("history case passed");return 0;
}
