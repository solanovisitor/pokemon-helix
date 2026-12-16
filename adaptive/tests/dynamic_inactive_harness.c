#include "helix_dynamic_history.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
static struct HelixContentStorage store;
static struct HelixHistoryLink links[512];
static u32 generation=10,frame=1,effects;
static u32 Apply(void *unused) {(void)unused;++effects;return 1;}
static void Save(void)
{ assert(!HelixContentStorage_BindSave(&store,++generation));HelixHistorySaved(&store,generation,++frame); }
static void Setup(void)
{
    const u8 zero[256]={0},id[16]={1},instance[16]={2},pin[32]={3};u32 slot;
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(!HelixContentStorage_Migrate(&store,zero,256,&geometry,id,generation));
    assert(!HelixContentStorage_AdmitAt(&store,0,1,instance,pin,2,&slot));
    assert(!HelixContentStorage_StageEffect(&store,0,1,2,33,44));
    assert(!HelixContentStorage_CommitEffect(&store,0,1,2,33,44,Apply,NULL));
    assert(!HelixContentStorage_SetCheckpoint(&store,0,1,3));
    HelixHistoryAfterLoad(&store,generation,++frame);Save();
}
static struct HelixHistoryLink MakeLink(u32 operation,const struct HelixContentCheckpoint *checkpoint)
{
    struct HelixHistoryLink link;memset(&link,0,sizeof(link));
    memcpy(link.parent,store.archiveHead,16);link.ordinal=store.archiveCount+1;
    link.operation=operation>=1 && operation<=3?operation+0x500:operation;link.checkpoint=*checkpoint;return link;
}
static void Deliver(const struct HelixHistoryLink *link,u32 target)
{
    struct HelixHistoryMailbox m=gHelixDynamicHistoryMailbox;
    m.state=1;m.serial=target;m.archiveAck=1;m.result=m.resultMutation=m.resultGeneration=0;
    m.receiptRevision=link->checkpoint.receiptRevision;
    memcpy(m.instanceId,link->checkpoint.instanceId,16);memcpy(m.contentHash,link->checkpoint.contentHash,32);
    memcpy(m.reserved,link,128);m.requestCrc=HelixHistoryRequestCrc(&m);
    gHelixDynamicHistoryMailbox=m;HelixHistoryPoll(&store,generation,++frame,1);
}
static void Park(u32 slot)
{
    struct HelixContentStorage before=store;struct HelixHistoryLink link=MakeLink(2,&store.slots[slot]);
    assert(!HelixHistoryBegin(&store,generation,++frame,slot,2,0));
    Deliver(&link,store.slots[slot].serial);
    assert(gHelixDynamicHistoryMailbox.state==4 && !memcmp(&before,&store,256));
    assert(!HelixHistoryConfirm(&store,generation,++frame));
    links[link.ordinal-1]=link;assert(!store.slots[slot].status);Save();
}
static u32 Proof(u32 slot,u32 target)
{
    u32 ordinal=store.archiveCount;
    assert(!HelixHistoryBegin(&store,generation,++frame,slot,3,0));
    while(gHelixDynamicHistoryMailbox.state==3) {
        assert(ordinal);frame+=1000;Deliver(&links[--ordinal],target);
    }
    return gHelixDynamicHistoryMailbox.state;
}
static void Restore(u32 slot,u32 target)
{
    struct HelixHistoryLink link;struct HelixContentStorage before=store;
    assert(Proof(slot,target)==4);assert(!memcmp(&before,&store,256));
    link=MakeLink(3,&((const struct HelixHistoryLink *)gHelixDynamicHistoryMailbox.reserved)->checkpoint);
    assert(!HelixHistoryConfirm(&store,generation,++frame));links[link.ordinal-1]=link;Save();
}
static void Roundtrip(void)
{
    struct HelixContentCheckpoint checkpoint;struct HelixContentStorage before;u32 calls;
    Setup();checkpoint=store.slots[0];calls=effects;Park(0);Restore(1,1);
    assert(store.archiveCount==2 && store.nextSerial==2 && !store.slots[0].status);
    assert(!memcmp(&checkpoint,&store.slots[1],96));
    assert(HelixContentStorage_StageEffect(&store,1,1,2,33,44)==HELIX_STORAGE_ALREADY);
    assert(HelixContentStorage_CommitEffect(&store,1,1,2,33,44,Apply,NULL)==HELIX_STORAGE_ALREADY);
    assert(effects==calls);before=store;
    assert(HelixHistoryConfirm(&store,generation,++frame)!=HELIX_HISTORY_OK && !memcmp(&store,&before,256));
    assert(gHelixDynamicEventRing.events[(gHelixDynamicEventRing.lastSequence-2)%16].kind==HELIX_HISTORY_RESTORED);
}
static void LatestOperation(void)
{
    struct HelixContentStorage before;
    Setup();Park(0);Restore(1,1);before=store;
    assert(Proof(0,1)==2 && gHelixDynamicHistoryMailbox.result==HELIX_HISTORY_STALE);
    assert(!memcmp(&store,&before,256));
    assert(!HelixHistoryBegin(&store,generation,++frame,0,3,0));
    Deliver(&links[0],1);assert(gHelixDynamicHistoryMailbox.state==2);assert(!memcmp(&store,&before,256));
    assert(!HelixContentStorage_Complete(&store,1,1,1));Save();
    {struct HelixHistoryLink retired=MakeLink(1,&store.slots[1]);
     assert(!HelixContentStorage_Retire(&store,1,1,retired.checkpoint.instanceId,retired.checkpoint.contentHash,
         retired.checkpoint.receiptRevision,generation,1));links[retired.ordinal-1]=retired;Save();}
    before=store;assert(Proof(0,1)==2 && !memcmp(&store,&before,256));
}
static void CancelAndDamage(void)
{
    struct HelixContentStorage before;struct HelixHistoryLink bad;u32 byte;
    Setup();Park(0);before=store;
    for(byte=0;byte<128;byte++) {
        assert(!HelixHistoryBegin(&store,generation,++frame,0,3,0));bad=links[0];((u8 *)&bad)[byte]^=1;
        Deliver(&bad,1);assert(gHelixDynamicHistoryMailbox.state==2);
        assert(!memcmp(&store,&before,256));
    }
    assert(Proof(0,1)==4);HelixHistoryCancel();
    assert(HelixHistoryConfirm(&store,generation,++frame)!=0 && !memcmp(&store,&before,256));
    assert(Proof(0,1)==4);gHelixDynamicHistoryMailbox.reserved[30]^=1;
    assert(HelixHistoryConfirm(&store,generation,++frame)!=0 && !memcmp(&store,&before,256));
    assert(Proof(0,1)==4);HelixHistoryAfterLoad(&store,generation,++frame);
    assert(!HelixHistoryBusy() && HelixHistoryConfirm(&store,generation,++frame)!=0 && !memcmp(&store,&before,256));
    assert(Proof(0,1)==4);frame+=1800;HelixHistoryPoll(&store,generation,frame,0);
    assert(!HelixHistoryBusy() && !memcmp(&store,&before,256));
    assert(Proof(0,1)==4);gHelixDynamicHistoryMailbox.state=5;HelixHistoryPoll(&store,generation,++frame,0);
    assert(!HelixHistoryBusy() && !memcmp(&store,&before,256));
}
static void SaveAuthority(void)
{
    struct HelixContentStorage before;Setup();
    assert(!HelixContentStorage_SetCheckpoint(&store,0,1,4));before=store;
    assert(HelixHistoryBegin(&store,generation,++frame,0,2,0)==HELIX_HISTORY_UNSAVED);
    assert(!memcmp(&store,&before,256));assert(!HelixContentStorage_BindSave(&store,generation));
    assert(HelixHistoryBegin(&store,generation,++frame,0,2,0)==HELIX_HISTORY_UNSAVED);
    Save();assert(!HelixContentStorage_StageEffect(&store,0,1,5,55,66));Save();
    assert(HelixHistoryBegin(&store,generation,++frame,0,2,0)==HELIX_HISTORY_STALE);
    assert(!HelixContentStorage_CancelPending(&store));Save();Park(0);
    assert(Proof(0,1)==4);before=store;
    store.mutationRevision++;store.crc=HelixContentStorage_Crc(&store);
    assert(HelixHistoryConfirm(&store,generation,++frame)!=0);
    store=before;HelixHistoryAfterLoad(&store,generation,++frame);Restore(0,1);
}
static void ManyLinks(void)
{
    const u8 instance[16]={4},pin[32]={5};u32 slot,i;struct HelixContentCheckpoint cp;
    Setup();cp=store.slots[0];Park(0);
    assert(!HelixContentStorage_AdmitAt(&store,1,2,instance,pin,1,&slot));Save();
    for(i=0;i<80;i++){Park(1);Restore(1,2);}
    assert(store.archiveCount==161 && store.nextSerial==3 && !HelixContentStorage_Validate(&store));
    Restore(0,1);assert(!memcmp(&cp,&store.slots[0],96));
    assert(store.slots[1].serial==2 && store.archiveCount==162);
}
static void MigrationRollback(void)
{
    struct HelixContentStorage predecessor,parked;struct HelixContentCheckpoint cp;
    Setup();store.version=3;store.crc=HelixContentStorage_Crc(&store);predecessor=store;cp=store.slots[0];
    HelixHistoryAfterLoad(&store,generation,++frame);
    assert(!HelixContentStorage_UpgradeV2(&store));assert(store.version==5);
    assert(!memcmp(&cp,&store.slots[0],96) && !memcmp(store.archiveHead,predecessor.archiveHead,16));
    assert(HelixHistoryBindUpgrade(&store,generation));
    assert(HelixHistoryBegin(&store,generation,++frame,0,2,0)==HELIX_HISTORY_UNSAVED);
    Save();Park(0);parked=store;Restore(1,1);
    store=parked;HelixHistoryAfterLoad(&store,generation=store.savedGeneration,++frame);Restore(0,1);
    assert(!memcmp(&cp,&store.slots[0],96));
    store=predecessor;HelixHistoryAfterLoad(&store,generation=store.savedGeneration,++frame);
    assert(!HelixContentStorage_UpgradeV2(&store));assert(HelixHistoryBindUpgrade(&store,generation));Save();
    assert(HelixHistoryBegin(&store,generation,++frame,1,3,0)==HELIX_HISTORY_MISSING);
    assert(!memcmp(&cp,&store.slots[0],96));
}
static void Enumeration(void)
{
    const u8 instance[16]={4},pin[32]={5};u32 slot;struct HelixContentStorage before;
    Setup();Park(0);assert(!HelixContentStorage_AdmitAt(&store,1,2,instance,pin,1,&slot));Save();Park(1);before=store;
    assert(Proof(0,2)==4 && HelixHistoryCandidate()==2);
    assert(!HelixHistoryBegin(&store,generation,++frame,0,3,2));
    Deliver(&links[1],2);assert(gHelixDynamicHistoryMailbox.state==2 && !memcmp(&before,&store,256));
    assert(!HelixHistoryBegin(&store,generation,++frame,0,3,2));
    Deliver(&links[1],1);assert(gHelixDynamicHistoryMailbox.state==3);
    Deliver(&links[0],1);assert(gHelixDynamicHistoryMailbox.state==4 && HelixHistoryCandidate()==1);
    assert(!memcmp(&before,&store,256));
}

static void LegacyPrefix(void)
{
    struct HelixHistoryLink legacy;u8 oldHead[16];u32 slot;
    const u8 instance[16]={4},pin[32]={5};struct HelixContentStorage old;
    Setup();assert(!HelixContentStorage_Complete(&store,0,1,1));Save();
    legacy=MakeLink(0,&store.slots[0]);
    HelixContentStorage_ArchiveHead(store.storeId,legacy.parent,1,&legacy.checkpoint,oldHead);
    store.version=3;memcpy(store.archiveHead,oldHead,16);store.archiveCount=1;
    memset(&store.slots[0],0,96);++store.mutationRevision;store.crc=HelixContentStorage_Crc(&store);
    assert(!HelixContentStorage_ValidateReadable(&store));old=store;links[0]=legacy;
    assert(!HelixContentStorage_UpgradeV2(&store));assert(HelixHistoryBindUpgrade(&store,generation));
    assert(!memcmp(store.archiveHead,old.archiveHead,16) && store.archiveCount==1);Save();
    assert(!HelixContentStorage_AdmitAt(&store,0,2,instance,pin,1,&slot));Save();Park(0);
    old=store;assert(Proof(1,1)==2 && !memcmp(&old,&store,256));Restore(1,2);
    assert(store.slots[1].serial==2 && store.archiveCount==3 && !HelixContentStorage_Validate(&store));
}
static void Vectors(void)
{
    u8 id[16],parent[16]={0},head[16];struct HelixContentCheckpoint cp;u32 op,i;
    memset(id,'s',16);memset(&cp,0,sizeof(cp));memset(cp.instanceId,'i',16);memset(cp.contentHash,'p',32);
    cp.serial=1;cp.programRevision=2;cp.checkpoint=6;cp.pendingEffect=255;cp.committedEffects[0]=28;cp.receiptRevision=11;
    for(op=0;op<4;op++) {
        cp.status=op<2?2:1;cp.outcome=op<2?1:0;
        HelixContentStorage_OperationHead(id,parent,1,op,&cp,head);
        printf("head%u=",op);for(i=0;i<16;i++)printf("%02x",head[i]);puts("");
    }
}
int main(int argc,char **argv)
{
    void (*cases[])(void)={Roundtrip,LatestOperation,CancelAndDamage,SaveAuthority,ManyLinks,MigrationRollback,Enumeration,LegacyPrefix,Vectors};
    assert(argc==2);cases[atoi(argv[1])]();puts("inactive case passed");return 0;
}
