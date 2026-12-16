#include "helix_dynamic_history.h"
#include <stddef.h>
#include <string.h>
#ifdef HELIX_CONTENT_STORAGE_HOST
#define EWRAM_DATA
#endif

typedef char HistoryMailboxSize[sizeof(struct HelixHistoryMailbox)==256?1:-1];
typedef char HistoryRingSize[sizeof(struct HelixHistoryRing)==1088?1:-1];
typedef char HistoryEventSize[sizeof(struct HelixHistoryEvent)==64?1:-1];
typedef char HistoryRequestCrcOffset[offsetof(struct HelixHistoryMailbox,requestCrc)==112?1:-1];
EWRAM_DATA volatile struct HelixHistoryMailbox gHelixDynamicHistoryMailbox={0};
EWRAM_DATA volatile struct HelixHistoryRing gHelixDynamicEventRing={0};
static EWRAM_DATA u8 sLastRequest[32]={0};
struct HistoryProof {
    u8 root[16],expected[16],storeId[16],reviewHash[32];
    u32 mutation,generation,epoch,slot,target,remaining,sequence,started,command,phase,afterSerial;
};
static EWRAM_DATA struct HistoryProof sProof={0};
typedef char HistoryProofSize[sizeof(struct HistoryProof)==124?1:-1];
typedef char HistoryLinkSize[sizeof(struct HelixHistoryLink)==128?1:-1];
static EWRAM_DATA u32 sLastRequestValid=0;
static EWRAM_DATA u32 sVerifiedGeneration=0,sVerifiedMutation=0,sVerified=0;
static EWRAM_DATA u8 sVerifiedStore[16]={0};
const u32 gHelixDynamicHistoryDescriptor[16]={3,256,1088,64,16,64,112,256,12,52,
    HELIX_HISTORY_MAILBOX_MAGIC,HELIX_HISTORY_RING_MAGIC,48,64,80,5};

static u32 Zero(const void *data,u32 size)
{
    const u8 *p=data;u32 i;
    for(i=0;i<size;i++) if(p[i]) return 0;
    return 1;
}
u32 HelixHistoryRequestCrc(const struct HelixHistoryMailbox *request)
{
    const u8 *p=(const u8 *)request;u32 crc=0xffffffffu,i,bit;
    if(!request) return 0;
    for(i=0;i<(request->version==1?116u:256u);i++) {
        crc^=(i>=112 && i<128)?0:p[i];
        for(bit=0;bit<8;bit++) crc=(crc>>1)^(0xedb88320u&(0u-(crc&1u)));
    }
    return ~crc;
}

static void ResetRing(const struct HelixContentStorage *store,u32 generation)
{
    u32 epoch=gHelixDynamicEventRing.magic==HELIX_HISTORY_RING_MAGIC
        ?gHelixDynamicEventRing.epoch+1:1;
    if(!epoch) epoch=1;
    memset((void *)&gHelixDynamicEventRing,0,sizeof(gHelixDynamicEventRing));
    gHelixDynamicEventRing.version=2;
    gHelixDynamicEventRing.bytes=sizeof(gHelixDynamicEventRing);
    gHelixDynamicEventRing.epoch=epoch;
    gHelixDynamicEventRing.savedGeneration=generation;
    if(HelixContentStorage_Validate(store)==HELIX_STORAGE_OK)
        memcpy((void *)gHelixDynamicEventRing.storeId,store->storeId,16);
    gHelixDynamicEventRing.publishEnd=2;
    gHelixDynamicEventRing.publishBegin=2;
    __asm__ volatile ("" ::: "memory");
    gHelixDynamicEventRing.magic=HELIX_HISTORY_RING_MAGIC;
}

static void RecordEvent(const struct HelixContentStorage *store,u32 generation,u32 frame,
    u32 slot,u32 node,u32 kind,u32 result,u32 choice,u32 source,u32 effectIndex,const struct HelixContentCheckpoint *explicitCheckpoint)
{
    struct HelixHistoryEvent event;
    u32 publication,index,valid=HelixContentStorage_Validate(store)==HELIX_STORAGE_OK;
    if(kind<HELIX_HISTORY_CHOICE || kind>HELIX_HISTORY_SEGMENT_ACCEPTED || source>4) return;
    if(gHelixDynamicEventRing.magic!=HELIX_HISTORY_RING_MAGIC
        || (valid && memcmp((const void *)gHelixDynamicEventRing.storeId,store->storeId,16)))
        ResetRing(store,generation);
    if(gHelixDynamicEventRing.lastSequence==0xffffffffu) return;
    memset(&event,0,sizeof(event));
    event.sequence=gHelixDynamicEventRing.lastSequence+1;
    event.frame=frame;event.saveGeneration=generation;event.node=node;
    event.kind=kind;event.result=result;event.choice=choice;event.source=source;event.effectIndex=effectIndex;
    if(valid) {
        event.mutationRevision=store->mutationRevision;
        if(slot<HELIX_CONTENT_STORAGE_SLOTS && store->slots[slot].status!=HELIX_CONTENT_SLOT_FREE) {
            const struct HelixContentCheckpoint *checkpoint=explicitCheckpoint?explicitCheckpoint:&store->slots[slot];
            event.serial=checkpoint->serial;
            event.segmentOrdinal=checkpoint->segmentOrdinal;
            memcpy(event.instanceId,checkpoint->instanceId,16);
        }
    }
    publication=(gHelixDynamicEventRing.publishBegin+2)&0xfffffffeu;
    gHelixDynamicEventRing.publishBegin=publication|1;
    gHelixDynamicEventRing.publishEnd=publication|1;
    __asm__ volatile ("" ::: "memory");
    index=(event.sequence-1)%HELIX_HISTORY_EVENTS;
    memcpy((void *)&gHelixDynamicEventRing.events[index],&event,sizeof(event));
    if(gHelixDynamicEventRing.count<HELIX_HISTORY_EVENTS) ++gHelixDynamicEventRing.count;
    else if(gHelixDynamicEventRing.dropped!=0xffffffffu) ++gHelixDynamicEventRing.dropped;
    gHelixDynamicEventRing.lastSequence=event.sequence;
    gHelixDynamicEventRing.savedGeneration=generation;
    __asm__ volatile ("" ::: "memory");
    gHelixDynamicEventRing.publishEnd=publication;
    gHelixDynamicEventRing.publishBegin=publication;
}

void HelixHistoryRecord(const struct HelixContentStorage *store,u32 generation,u32 frame,
    u32 slot,u32 node,u32 kind,u32 result,u32 choice,u32 source,u32 effectIndex)
{
    /* Seal requires its exact pre-transition checkpoint, not the new slot. */
    if(kind==HELIX_HISTORY_SEGMENT_SEALED) return;
    RecordEvent(store,generation,frame,slot,node,kind,result,choice,source,effectIndex,NULL);
}
void HelixHistoryRecordSealed(const struct HelixContentStorage *store,u32 generation,u32 frame,
    u32 slot,const struct HelixContentCheckpoint *old)
{
    const struct HelixContentCheckpoint *current;
    if(slot>=2 || HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK
        || HelixContentStorage_CheckArchived(store,old,HELIX_ARCHIVE_SEGMENT)!=HELIX_STORAGE_OK) return;
    current=&store->slots[slot];
    if(current->status!=HELIX_CONTENT_SLOT_ACTIVE || current->serial!=old->serial
        || memcmp(current->instanceId,old->instanceId,16) || old->segmentOrdinal==0xffffffffu
        || old->programRevision==0xffffffffu || current->segmentOrdinal!=old->segmentOrdinal+1
        || current->programRevision!=old->programRevision+1 || !memcmp(current->contentHash,old->contentHash,32)
        || current->checkpoint || current->committedEffects[0] || current->pendingEffect!=255) return;
    RecordEvent(store,generation,frame,slot,old->checkpoint,HELIX_HISTORY_SEGMENT_SEALED,0,
        HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE,old);
}

static void ClearAuthority(void)
{
    memset((void *)&gHelixDynamicHistoryMailbox,0,sizeof(gHelixDynamicHistoryMailbox));
    gHelixDynamicHistoryMailbox.magic=HELIX_HISTORY_MAILBOX_MAGIC;
    gHelixDynamicHistoryMailbox.version=3;
    gHelixDynamicHistoryMailbox.bytes=sizeof(gHelixDynamicHistoryMailbox);
    memset(&sProof,0,sizeof(sProof));
    sLastRequestValid=0;
    memset(sLastRequest,0,sizeof(sLastRequest));
    sVerified=0;sVerifiedGeneration=0;sVerifiedMutation=0;
    memset(sVerifiedStore,0,sizeof(sVerifiedStore));
}

u32 HelixHistoryBindStorage(const struct HelixContentStorage *store,u32 generation)
{
    /* Only the pristine result of explicit legacy migration may use this path.
     * Its header is unsaved: rebinding observation cannot authorize retirement
     * or fabricate a successful save/load, choice or effect event. */
    if(HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK
        || store->savedGeneration!=generation || store->mutationRevision!=1
        || store->savedMutationRevision || store->nextSerial!=1
        || !Zero(store->slots,sizeof(store->slots))) return 0;
    ClearAuthority();
    ResetRing(store,generation);
    return 1;
}

u32 HelixHistoryBindUpgrade(const struct HelixContentStorage *store,u32 generation)
{
    if(HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK
        || store->savedGeneration!=generation || store->savedMutationRevision>=store->mutationRevision) return 0;
    ClearAuthority();
    ResetRing(store,generation);
    return 1;
}

void HelixHistoryAfterLoad(const struct HelixContentStorage *store,u32 generation,u32 frame)
{
    ClearAuthority();
    sVerified=HelixContentStorage_Validate(store)==HELIX_STORAGE_OK && store->savedGeneration==generation;
    if(sVerified) {
        sVerifiedGeneration=generation;sVerifiedMutation=store->savedMutationRevision;
        memcpy(sVerifiedStore,store->storeId,16);
    }
    ResetRing(store,generation);
    HelixHistoryRecord(store,generation,frame,HELIX_HISTORY_NONE,HELIX_HISTORY_NONE,
        HELIX_HISTORY_LOADED,0,HELIX_HISTORY_NONE,0,HELIX_HISTORY_NONE);
}

void HelixHistorySaved(const struct HelixContentStorage *store,u32 generation,u32 frame)
{
    if(HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK || store->savedGeneration!=generation
        || store->savedMutationRevision!=store->mutationRevision) return;
    sVerified=1;sVerifiedGeneration=generation;sVerifiedMutation=store->savedMutationRevision;
    memcpy(sVerifiedStore,store->storeId,16);
    HelixHistoryRecord(store,generation,frame,HELIX_HISTORY_NONE,HELIX_HISTORY_NONE,
        HELIX_HISTORY_SAVED,0,HELIX_HISTORY_NONE,0,HELIX_HISTORY_NONE);
}

static u32 Retire(struct HelixContentStorage *store,const struct HelixHistoryMailbox *request,u32 generation,u32 frame)
{
    u32 i,result;u8 requestHash[32];
    struct HelixContentStorage before;
    const struct HelixHistoryLink *link=(const struct HelixHistoryLink *)request->reserved;
    if(request->magic!=HELIX_HISTORY_MAILBOX_MAGIC || request->version!=3
        || request->bytes!=sizeof(*request) || request->state!=1 || !request->sequence
        || request->command!=1 || request->archiveAck!=1 || request->slot>=2
        || !request->serial || request->result || request->resultMutation || request->resultGeneration
        || link->operation!=HELIX_ARCHIVE_RETIRE || !Zero(link->reserved,8)
        || request->requestCrc!=HelixHistoryRequestCrc(request)) return HELIX_HISTORY_INVALID;
    if(HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK) return HELIX_HISTORY_UNAVAILABLE;
    if(memcmp(store->storeId,request->storeId,16)) return HELIX_HISTORY_STALE;
    /* Lost ACK: replay is only accepted for the exact cached request and only
     * while the retired serial remains absent in this branch. */
    HelixContentStorage_Sha256((const u8 *)request,sizeof(*request),requestHash);
    if(sLastRequestValid && !memcmp(sLastRequest,requestHash,sizeof(sLastRequest))) {
        for(i=0;i<2;i++) if(store->slots[i].status && store->slots[i].serial==request->serial)
            return HELIX_HISTORY_STALE;
        return HELIX_HISTORY_ALREADY;
    }
    if(store->mutationRevision!=request->expectedMutation || store->savedGeneration!=request->savedGeneration
        || generation!=request->savedGeneration) return HELIX_HISTORY_STALE;
    if(store->slots[request->slot].status==HELIX_CONTENT_SLOT_FREE
        || store->slots[request->slot].serial!=request->serial) return HELIX_HISTORY_MISSING;
    if(store->savedMutationRevision<request->receiptRevision) return HELIX_HISTORY_UNSAVED;
    if(!sVerified || sVerifiedGeneration!=request->savedGeneration
        || sVerifiedMutation<request->receiptRevision || memcmp(sVerifiedStore,store->storeId,16))
        return HELIX_HISTORY_UNSAVED;
    if(memcmp(link->parent,store->archiveHead,16) || link->ordinal!=store->archiveCount+1
        || memcmp(&link->checkpoint,&store->slots[request->slot],96)) return HELIX_HISTORY_STALE;
    before=*store;
    result=HelixContentStorage_Retire(store,request->slot,request->serial,request->instanceId,
        request->contentHash,request->receiptRevision,request->savedGeneration,1);
    if(result==HELIX_STORAGE_EXHAUSTED) return HELIX_HISTORY_EXHAUSTED;
    if(result!=HELIX_STORAGE_OK) return HELIX_HISTORY_STALE;
    memcpy(sLastRequest,requestHash,sizeof(sLastRequest));sLastRequestValid=1;
    /* Preserve the exact retired identity in the event, while using the new
     * mutation revision. This event is unsaved until an ordinary save. */
    before.mutationRevision=store->mutationRevision;
    before.crc=HelixContentStorage_Crc(&before);
    HelixHistoryRecord(&before,generation,frame,request->slot,HELIX_HISTORY_NONE,
        HELIX_HISTORY_RETIRED,0,HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE);
    return HELIX_HISTORY_OK;
}

static u32 ProofBound(const struct HelixContentStorage *store,u32 generation,u32 frame)
{
    return sProof.phase && HelixContentStorage_Validate(store)==HELIX_STORAGE_OK
        && sProof.mutation==store->mutationRevision && sProof.generation==generation
        && store->savedGeneration==generation && sProof.epoch==gHelixDynamicEventRing.epoch
        && !memcmp(sProof.root,store->archiveHead,16) && !memcmp(sProof.storeId,store->storeId,16)
        && frame-sProof.started<1800;
}
u32 HelixHistoryBusy(void) {return sProof.phase!=0;}
u32 HelixHistoryCandidate(void) {return sProof.phase==2?sProof.target:0;}
void HelixHistoryCancel(void)
{
    memset(&sProof,0,sizeof(sProof));
    gHelixDynamicHistoryMailbox.result=HELIX_HISTORY_CANCELLED;
    gHelixDynamicHistoryMailbox.state=0;
}
static void PublishProofRequest(void)
{
    struct HelixHistoryMailbox *m=(struct HelixHistoryMailbox *)&gHelixDynamicHistoryMailbox;
    struct HelixHistoryLink *link=(struct HelixHistoryLink *)m->reserved;
    memset(m,0,sizeof(*m));m->magic=HELIX_HISTORY_MAILBOX_MAGIC;m->version=3;m->bytes=256;
    m->sequence=sProof.sequence;m->command=sProof.command;m->expectedMutation=sProof.mutation;
    m->savedGeneration=sProof.generation;m->slot=sProof.slot;
    m->serial=sProof.target?sProof.target:sProof.afterSerial;m->archiveAck=sProof.target?1:0;
    memcpy(m->storeId,sProof.storeId,16);memcpy(link->parent,sProof.expected,16);
    link->ordinal=sProof.remaining;link->operation=0x500u+sProof.command;
    m->result=HELIX_HISTORY_MORE;
    __asm__ volatile ("" ::: "memory");m->state=3;
}
u32 HelixHistoryBegin(struct HelixContentStorage *store,u32 generation,u32 frame,
    u32 slot,u32 command,u32 afterSerial)
{
    u32 sequence=gHelixDynamicHistoryMailbox.sequence+1,i;
    struct HelixHistoryLink *link;
    if(!sequence || slot>=2 || (command!=2 && command!=3)
        || HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK) return HELIX_HISTORY_INVALID;
    if(store->mutationRevision==0xffffffffu || store->archiveCount==0xffffffffu) return HELIX_HISTORY_EXHAUSTED;
    if(!sVerified || generation!=sVerifiedGeneration || store->savedGeneration!=generation
        || store->savedMutationRevision!=store->mutationRevision || sVerifiedMutation!=store->mutationRevision
        || memcmp(sVerifiedStore,store->storeId,16)) return HELIX_HISTORY_UNSAVED;
    for(i=0;i<2;i++) if(store->slots[i].status && store->slots[i].pendingEffect!=255) return HELIX_HISTORY_STALE;
    if(command==2 && (afterSerial || store->slots[slot].status!=HELIX_CONTENT_SLOT_ACTIVE)) return HELIX_HISTORY_MISSING;
    if(command==3 && (store->slots[slot].status || !store->archiveCount)) return HELIX_HISTORY_MISSING;
    memset(&sProof,0,sizeof(sProof));
    memcpy(sProof.root,store->archiveHead,16);memcpy(sProof.expected,store->archiveHead,16);
    memcpy(sProof.storeId,store->storeId,16);sProof.mutation=store->mutationRevision;
    sProof.generation=generation;sProof.epoch=gHelixDynamicEventRing.epoch;sProof.slot=slot;
    sProof.remaining=store->archiveCount;sProof.sequence=sequence;sProof.started=frame;
    sProof.command=command;sProof.phase=1;sProof.afterSerial=afterSerial;
    if(command==2) sProof.target=store->slots[slot].serial;
    PublishProofRequest();
    if(command==2) {
        link=(struct HelixHistoryLink *)gHelixDynamicHistoryMailbox.reserved;
        memcpy(&link->checkpoint,&store->slots[slot],96);link->ordinal=store->archiveCount+1;
        gHelixDynamicHistoryMailbox.receiptRevision=store->slots[slot].receiptRevision;
        memcpy((void *)gHelixDynamicHistoryMailbox.instanceId,store->slots[slot].instanceId,16);
        memcpy((void *)gHelixDynamicHistoryMailbox.contentHash,store->slots[slot].contentHash,32);
        gHelixDynamicHistoryMailbox.archiveAck=0;
    }
    return HELIX_HISTORY_OK;
}
static u32 ProofResponse(struct HelixContentStorage *store,const struct HelixHistoryMailbox *m,u32 generation,u32 frame)
{
    const struct HelixHistoryLink *link=(const struct HelixHistoryLink *)m->reserved;
    u8 head[16];u32 i;
    if(!ProofBound(store,generation,frame)) return HELIX_HISTORY_STALE;
    if(sProof.phase!=1 || m->magic!=HELIX_HISTORY_MAILBOX_MAGIC || m->version!=3 || m->bytes!=256
        || m->state!=1 || m->command!=sProof.command || m->sequence!=sProof.sequence || m->archiveAck!=1
        || m->expectedMutation!=sProof.mutation || m->savedGeneration!=sProof.generation || m->slot!=sProof.slot
        || memcmp(m->storeId,sProof.storeId,16) || !m->serial || m->serial>=store->nextSerial
        || m->result || m->resultMutation || m->resultGeneration || !Zero(link->reserved,8)
        || m->requestCrc!=HelixHistoryRequestCrc(m)) return HELIX_HISTORY_INVALID;
    if(sProof.target && m->serial!=sProof.target) return HELIX_HISTORY_STALE;
    if(sProof.afterSerial && m->serial>=sProof.afterSerial) return HELIX_HISTORY_STALE;
    sProof.target=m->serial;
    if(sProof.command==2) {
        if(link->operation!=HELIX_ARCHIVE_SUSPEND || link->ordinal!=store->archiveCount+1
            || memcmp(link->parent,store->archiveHead,16) || memcmp(&link->checkpoint,&store->slots[sProof.slot],96))
            return HELIX_HISTORY_STALE;
    } else {
        if(!sProof.remaining || link->ordinal!=sProof.remaining
            || HelixContentStorage_CheckArchived(store,&link->checkpoint,link->operation)!=HELIX_STORAGE_OK)
            return HELIX_HISTORY_INVALID;
        HelixContentStorage_OperationHead(store->storeId,link->parent,link->ordinal,link->operation,&link->checkpoint,head);
        if(memcmp(head,sProof.expected,16) || ((link->ordinal==1)!=Zero(link->parent,16))) return HELIX_HISTORY_STALE;
        if(link->checkpoint.serial!=sProof.target) {
            memcpy(sProof.expected,link->parent,16);--sProof.remaining;
            if(!sProof.remaining) return HELIX_HISTORY_MISSING;
            sProof.started=frame;PublishProofRequest();return HELIX_HISTORY_MORE;
        }
        /* The first occurrence is authoritative. An older SUSPEND cannot undo
         * a RESTORE or completion, even if its bytes and package remain valid. */
        if(link->operation!=HELIX_ARCHIVE_SUSPEND && link->operation!=HELIX_ARCHIVE_V4_SUSPEND) return HELIX_HISTORY_STALE;
        for(i=0;i<2;i++) if(store->slots[i].status && (store->slots[i].serial==sProof.target
            || !memcmp(store->slots[i].instanceId,link->checkpoint.instanceId,16))) return HELIX_HISTORY_STALE;
    }
    if(link->checkpoint.serial!=m->serial || m->receiptRevision!=link->checkpoint.receiptRevision
        || memcmp(m->instanceId,link->checkpoint.instanceId,16) || memcmp(m->contentHash,link->checkpoint.contentHash,32))
        return HELIX_HISTORY_STALE;
    HelixContentStorage_Sha256(m->reserved,128,sProof.reviewHash);sProof.phase=2;sProof.started=frame;
    return HELIX_HISTORY_OK;
}
u32 HelixHistoryConfirm(struct HelixContentStorage *store,u32 generation,u32 frame)
{
    struct HelixHistoryLink link;struct HelixContentStorage before;u8 hash[32];u32 result,slot=sProof.slot,command=sProof.command;
    if(sProof.phase!=2 || !ProofBound(store,generation,frame) || gHelixDynamicHistoryMailbox.state!=4)
        return HELIX_HISTORY_STALE;
    memcpy(&link,(const void *)gHelixDynamicHistoryMailbox.reserved,128);
    HelixContentStorage_Sha256((const u8 *)&link,128,hash);
    if(memcmp(hash,sProof.reviewHash,32)) {HelixHistoryCancel();return HELIX_HISTORY_STALE;}
    before=*store;
    result=command==2?HelixContentStorage_Suspend(store,slot):HelixContentStorage_Restore(store,slot,&link.checkpoint);
    if(result!=HELIX_STORAGE_OK) {HelixHistoryCancel();return HELIX_HISTORY_STALE;}
    /* The event uses the native proof identity, never a host assertion of a
     * completed action. Restoring copies exact receipts; it executes no action. */
    if(command==3) before=*store;
    else {before.mutationRevision=store->mutationRevision;before.crc=HelixContentStorage_Crc(&before);}
    HelixHistoryRecord(&before,generation,frame,slot,link.checkpoint.checkpoint,
        command==2?HELIX_HISTORY_SUSPENDED:HELIX_HISTORY_RESTORED,0,HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE);
    memset(&sProof,0,sizeof(sProof));
    gHelixDynamicHistoryMailbox.result=HELIX_HISTORY_OK;
    gHelixDynamicHistoryMailbox.resultMutation=store->mutationRevision;
    gHelixDynamicHistoryMailbox.resultGeneration=generation;
    gHelixDynamicHistoryMailbox.state=2;
    return HELIX_HISTORY_OK;
}
void HelixHistoryPoll(struct HelixContentStorage *store,u32 generation,u32 frame,u32 allowed)
{
    struct HelixHistoryMailbox request;u32 sequence,result;
    if(((const volatile u32 *)gHelixDynamicHistoryDescriptor)[0]!=3) return;
    if(sProof.phase && (gHelixDynamicHistoryMailbox.state==5 || !ProofBound(store,generation,frame))) HelixHistoryCancel();
    if(gHelixDynamicHistoryMailbox.magic==0 && gHelixDynamicHistoryMailbox.state==0) {
        gHelixDynamicHistoryMailbox.version=3;gHelixDynamicHistoryMailbox.bytes=256;
        gHelixDynamicHistoryMailbox.magic=HELIX_HISTORY_MAILBOX_MAGIC;
    }
    if(!allowed || gHelixDynamicHistoryMailbox.state!=1) return;
    sequence=gHelixDynamicHistoryMailbox.sequence;
    memcpy(&request,(const void *)&gHelixDynamicHistoryMailbox,sizeof(request));
    if(gHelixDynamicHistoryMailbox.state!=1 || gHelixDynamicHistoryMailbox.sequence!=sequence) return;
    if(sProof.phase) {
        result=ProofResponse(store,&request,generation,frame);
        if(result==HELIX_HISTORY_MORE) return;
        if(result==HELIX_HISTORY_OK) {gHelixDynamicHistoryMailbox.state=4;return;}
        memset(&sProof,0,sizeof(sProof));
    } else result=Retire(store,&request,generation,frame);
    gHelixDynamicHistoryMailbox.result=result;
    gHelixDynamicHistoryMailbox.resultMutation=HelixContentStorage_Validate(store)==HELIX_STORAGE_OK?store->mutationRevision:0;
    gHelixDynamicHistoryMailbox.resultGeneration=generation;
    gHelixDynamicHistoryMailbox.state=2;
}

u32 HelixHistoryFullySaved(const struct HelixContentStorage *store,u32 generation)
{
    u32 i;
    if(HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK || !sVerified
        || generation!=sVerifiedGeneration || store->savedGeneration!=generation
        || store->savedMutationRevision!=store->mutationRevision || sVerifiedMutation!=store->mutationRevision
        || memcmp(sVerifiedStore,store->storeId,16)) return 0;
    for(i=0;i<2;i++) if(store->slots[i].status && store->slots[i].pendingEffect!=255) return 0;
    return 1;
}
