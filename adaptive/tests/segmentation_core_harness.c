#include "helix_quest_successor.h"
#include "helix_dynamic_history.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static struct HelixContentStorage store;
static struct HqpProgram resident,proposal;
static struct HqsBinding binding;
static u32 generation=10,frame=1,calls,steps,effects[3][32],currentNode;
static int Available(uint8_t cap,uint16_t arg,uint16_t condition,void *context)
{(void)arg;(void)condition;(void)context;return cap>=1 && cap<=9;}
static u32 Effect(void *context)
{u32 segment=store.slots[0].segmentOrdinal;(void)context;assert(segment<3);assert(++effects[segment][currentNode]==1);++calls;return 1;}
static int Execute(uint8_t node,uint8_t cap,uint16_t arg,void *context)
{
 u32 segment=HqpSegment(&resident),previous=calls;(void)cap;(void)arg;(void)context;currentNode=node;
 assert(!HelixContentStorage_StageSegmentEffect(&store,0,1,segment,node,resident.crc,99));
 assert(!HelixContentStorage_CommitSegmentEffect(&store,0,1,segment,node,resident.crc,99,Effect,NULL));
 assert(HelixContentStorage_CommitSegmentEffect(&store,0,1,segment,node,resident.crc,99,Effect,NULL)==HELIX_STORAGE_ALREADY);
 assert(calls==previous+1);return 1;
}
static const struct HqpHandlers handlers={1022,Available,Available,Execute,NULL};
static void Program(struct HqpProgram *p,u32 segment,u32 revision,u32 terminal)
{
 u32 i;memset(p,0,sizeof(*p));p->magic=HQP_MAGIC;p->version=2;p->size=sizeof(*p);
 p->serial=1;p->revision=revision;p->reserved2=segment;p->instance[0]=9;p->package[0]=revision;
 p->nodeCount=20;p->textSize=2;p->text[0]=0xBB;p->text[1]=0xFF;
 for(i=0;i<19;i++)p->nodes[i]=(struct HqpNode){i==0?HQP_ACTION:HQP_OBSERVE,i==0?4:1,i+1,HQP_EXIT,0,2,i==0?1:0,0,0,0,0};
 p->nodes[19]=(struct HqpNode){terminal,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,0,0};p->crc=HqpChecksum(p);
 assert(HqpValidate(p,1022));
}
static void SaveLoad(void)
{
 struct HelixContentStorage bytes;
 assert(!HelixContentStorage_BindSave(&store,++generation));HelixHistorySaved(&store,generation,++frame);
 bytes=store;memset(&store,0,sizeof(store));store=bytes;HelixHistoryAfterLoad(&store,generation,++frame);
 assert(HelixHistoryFullySaved(&store,generation));
}
static void Setup(void)
{
 u32 slot;u8 zero[256]={0},id[16]={'s'};struct HelixContentLegacyGeometry g={15568,3884,1624,34144,{0}};
 memcpy(g.layoutHash,gHelixContentLegacyLayoutHash,32);assert(!HelixContentStorage_Migrate(&store,zero,256,&g,id,generation));
 memset(effects,0,sizeof(effects));calls=steps=0;Program(&resident,0,1,HQP_NEXT_SEGMENT);
 assert(!HelixContentStorage_AdmitSegmentAt(&store,0,1,resident.instance,resident.package,1,0,&slot));assert(slot==0);
 HelixHistoryAfterLoad(&store,generation,++frame);
}
static int Step(void)
{
 struct HqpCursor cursor;int result;
 assert(HqpStart(&resident,&cursor,1022)==HQP_WAITING);cursor.node=store.slots[0].checkpoint;
 result=HqpStep(&resident,&cursor,resident.nodes[cursor.node].op==HQP_ACTION?0:HQP_POLL,&handlers);++steps;
 if(result==HQP_ADVANCED)assert(!HelixContentStorage_SetCheckpoint(&store,0,1,cursor.node));
 return result;
}
static void Boundary(void)
{while(Step()==HQP_ADVANCED){}assert(store.slots[0].status==1 && store.slots[0].checkpoint==19);SaveLoad();}
static void Bind(void)
{assert(HqtBind(&store,0,&resident,&binding)==HQS_OK);Program(&proposal,HqpSegment(&resident)+1,resident.revision+1,HQP_NEXT_SEGMENT);}
static void LongEpisode(void)
{
 u32 segment,slot;struct HelixContentCheckpoint old;u8 head[16];struct HelixContentStorage before;
 Setup();
 for(segment=0;segment<3;segment++) {
  Boundary();assert(calls==segment+1 && store.slots[0].committedEffects[0]==1);
  if(segment==2) {
   assert(resident.nodes[19].op==HQP_END);assert(Step()==HQP_COMPLETE);
   assert(!HelixContentStorage_Complete(&store,0,1,1));break;
  }
  Bind();if(segment==1){proposal.nodes[19].op=HQP_END;proposal.crc=HqpChecksum(&proposal);}
  old=store.slots[0];HelixContentStorage_OperationHead(store.storeId,store.archiveHead,store.archiveCount+1,HELIX_ARCHIVE_SEGMENT,&old,head);
  assert(HqtApply(&store,&resident,&proposal,&binding,1,1)==HQS_OK);
  assert(!memcmp(head,store.archiveHead,16) && store.archiveCount==segment+1);
  assert(store.slots[0].segmentOrdinal==segment+1 && !store.slots[0].committedEffects[0] && !store.slots[0].checkpoint);
  assert(store.nextSerial==2 && calls==segment+1 && store.slots[0].status==1);
  before=store;assert(HqtApply(&store,&resident,&proposal,&binding,1,1)!=HQS_OK);assert(!memcmp(&before,&store,256));
  assert(HelixContentStorage_StageSegmentEffect(&store,0,1,segment,0,123,3)==HELIX_STORAGE_STALE);
  assert(HelixContentStorage_CommitSegmentEffect(&store,0,1,segment,0,123,3,Effect,NULL)==HELIX_STORAGE_STALE);
  assert(HelixContentStorage_AdmitSegmentAt(&store,0,1,old.instanceId,old.contentHash,old.programRevision,segment,&slot)==HELIX_STORAGE_STALE);
  SaveLoad();
 }
 assert(steps>32 && calls==3 && store.archiveCount==2 && store.slots[0].status==2);
 printf("{\"steps\":%u,\"effects\":%u,\"segments\":3,\"archive_links\":%u}\n",steps,calls,store.archiveCount);
}
static void BoundaryGuards(void)
{
 struct HelixContentStorage before;struct HqpCursor c={0,HQP_WAITING,0};u32 i;
 Setup();assert(HqtBind(&store,0,&resident,&binding)==HQS_UNSAFE);Boundary();Bind();before=store;
 assert(HqtApply(&store,&resident,&proposal,&binding,1,0)==HQS_NO_CONSENT);
 assert(HqtApply(&store,&resident,&proposal,&binding,0,1)==HQS_NO_CONSENT);assert(!memcmp(&before,&store,256));
 resident.nodes[19].op=HQP_END;resident.crc=HqpChecksum(&resident);assert(HqtBind(&store,0,&resident,&binding)==HQS_UNSAFE);
 resident.nodes[19].op=HQP_NEXT_SEGMENT;resident.crc=HqpChecksum(&resident);
 for(i=0;i<2;i++) {
  store.slots[0].committedEffects[0]=1u<<(19+i);store.crc=HelixContentStorage_Crc(&store);
  assert(HqtBind(&store,0,&resident,&binding)==HQS_UNSAFE);
 }store=before;
 assert(!HelixContentStorage_StageSegmentEffect(&store,0,1,0,2,resident.crc,88));
 assert(HqtBind(&store,0,&resident,&binding)==HQS_UNSAFE);
 assert(!HelixContentStorage_CancelPending(&store));assert(HqtBind(&store,0,&resident,&binding)==HQS_UNSAFE);
 assert(!HelixContentStorage_BindSave(&store,++generation));assert(!HelixHistoryFullySaved(&store,generation));
 assert(HqtBind(&store,0,&resident,&binding)==HQS_UNSAFE);SaveLoad();Bind();
 c.node=19;c.status=HQP_WAITING;assert(HqpStep(&resident,&c,HQP_POLL,&handlers)==HQP_SEGMENT_WAIT);
 assert(HqpStep(&resident,&c,HQP_CANCEL,&handlers)==HQP_PAUSED);assert(store.slots[0].status==1);
 resident.version=1;resident.crc=HqpChecksum(&resident);assert(!HqpValidate(&resident,1022));
 resident.nodes[19].op=HQP_END;resident.crc=HqpChecksum(&resident);assert(HqpValidate(&resident,1022));
 resident.reserved2=1;resident.crc=HqpChecksum(&resident);assert(!HqpValidate(&resident,1022));
}
static void BindingAndCorruption(void)
{
 struct HqpProgram valid;struct HqsBinding saved;struct HelixContentStorage before;u32 i;
 Setup();Boundary();Bind();valid=proposal;saved=binding;before=store;
 for(i=0;i<sizeof(proposal);i++){((u8 *)&proposal)[i]^=1;assert(HqtCheck(&store,&resident,&proposal,&binding)!=HQS_OK);((u8 *)&proposal)[i]^=1;}
 for(i=0;i<sizeof(binding);i++){((u8 *)&binding)[i]^=1;assert(HqtCheck(&store,&resident,&proposal,&binding)!=HQS_OK);((u8 *)&binding)[i]^=1;}
 for(i=0;i<7;i++) {
  proposal=valid;
  switch(i){case 0:proposal.serial++;break;case 1:proposal.instance[0]++;break;case 2:proposal.revision++;break;
   case 3:proposal.reserved2=0;break;case 4:proposal.locale=1;break;case 5:memcpy(proposal.package,resident.package,32);break;
   case 6:proposal.version=1;proposal.reserved2=0;proposal.nodes[19].op=HQP_END;break;}
  proposal.crc=HqpChecksum(&proposal);assert(HqtCheck(&store,&resident,&proposal,&binding)!=HQS_OK);
 }proposal=valid;assert(!memcmp(&before,&store,256));
 HelixHistoryAfterLoad(&store,generation,++frame);assert(HqtCheck(&store,&resident,&proposal,&saved)==HQS_STALE);
}
static void Migration(void)
{
 struct HelixContentStorage before;u32 v;
 for(v=2;v<=4;v++) {
  Setup();Boundary();store.version=v;store.crc=HelixContentStorage_Crc(&store);before=store;
  assert(!HelixContentStorage_ValidateReadable(&store));assert(HelixContentStorage_Validate(&store)==HELIX_STORAGE_INVALID);
  assert(!HelixContentStorage_UpgradeV2(&store));assert(store.version==5 && !memcmp(store.slots,before.slots,192));
  assert(!memcmp(store.archiveHead,before.archiveHead,16) && store.savedMutationRevision==before.savedMutationRevision);
  store=before;store.slots[0].segmentOrdinal=1;store.slots[0].programRevision=2;store.crc=HelixContentStorage_Crc(&store);
  assert(HelixContentStorage_ValidateReadable(&store)==HELIX_STORAGE_INVALID);
  store=before;store.slots[0].pendingEffect=2;store.slots[0].pendingBinding=123;store.slots[0].pendingToken=99;store.crc=HelixContentStorage_Crc(&store);
  assert(!HelixContentStorage_UpgradeV2(&store));assert(store.slots[0].pendingEffect==255 && !store.slots[0].pendingToken);
  assert(store.slots[0].committedEffects[0]==1 && store.savedMutationRevision<store.mutationRevision);
 }
 Setup();store.version=6;store.crc=HelixContentStorage_Crc(&store);before=store;
 assert(HelixContentStorage_UpgradeV2(&store)==HELIX_STORAGE_INVALID && !memcmp(&before,&store,256));
 Setup();store.slots[0].reserved[0]=1;store.crc=HelixContentStorage_Crc(&store);assert(HelixContentStorage_Validate(&store)==HELIX_STORAGE_INVALID);
}
static void Exhaustion(void)
{
 struct HelixContentStorage before;
 Setup();Boundary();resident.revision=0xffffffffu;resident.crc=HqpChecksum(&resident);store.slots[0].programRevision=resident.revision;store.crc=HelixContentStorage_Crc(&store);SaveLoad();
 assert(HqtBind(&store,0,&resident,&binding)==HQS_EXHAUSTED);
 Setup();Boundary();store.mutationRevision=0xffffffffu;store.crc=HelixContentStorage_Crc(&store);SaveLoad();before=store;
 assert(HqtBind(&store,0,&resident,&binding)==HQS_EXHAUSTED);assert(!memcmp(&before,&store,256));
}
static void LegacyAndVectors(void)
{
 struct HelixContentCheckpoint cp;u8 id[16],zero[16]={0},head[16];u32 op,i;
 Setup();store.nextSerial=3;store.mutationRevision=100;store.crc=HelixContentStorage_Crc(&store);
 memset(&cp,0,96);memset(cp.instanceId,'i',16);memset(cp.contentHash,'p',32);cp.serial=1;cp.programRevision=2;
 cp.checkpoint=6;cp.status=2;cp.pendingEffect=255;cp.committedEffects[0]=28;cp.receiptRevision=11;cp.outcome=1;memset(id,'s',16);
 for(op=0;op<4;op++) {
  if(op>=2){cp.status=1;cp.outcome=0;}
  assert(!HelixContentStorage_CheckArchived(&store,&cp,op));
  HelixContentStorage_OperationHead(id,zero,1,op,&cp,head);printf("%u:",op);for(i=0;i<16;i++)printf("%02x",head[i]);puts("");
 }
 cp.segmentOrdinal=1;cp.programRevision=3;
 assert(HelixContentStorage_CheckArchived(&store,&cp,2)==HELIX_STORAGE_INVALID);
 for(op=HELIX_ARCHIVE_RETIRE;op<=HELIX_ARCHIVE_SEGMENT;op++) {
  cp.status=op==HELIX_ARCHIVE_RETIRE?2:1;cp.outcome=op==HELIX_ARCHIVE_RETIRE?1:0;
  assert(!HelixContentStorage_CheckArchived(&store,&cp,op));HelixContentStorage_OperationHead(id,zero,1,op,&cp,head);
  printf("%u:",op);for(i=0;i<16;i++)printf("%02x",head[i]);puts("");
 }
}
static void Rollback(void)
{
 struct HelixContentStorage old,accepted;struct HqpProgram previous;struct HqsBinding stale;u32 slot;
 Setup();Boundary();old=store;previous=resident;Bind();stale=binding;
 assert(!HqtApply(&store,&resident,&proposal,&binding,1,1));SaveLoad();accepted=store;
 assert(HelixContentStorage_AdmitSegmentAt(&store,0,1,previous.instance,previous.package,previous.revision,0,&slot)==HELIX_STORAGE_STALE);
 assert(!memcmp(&accepted,&store,256));store=old;resident=previous;generation=store.savedGeneration;
 HelixHistoryAfterLoad(&store,generation,++frame);assert(HqtApply(&store,&resident,&proposal,&stale,1,1)==HQS_STALE);
 assert(!memcmp(&old,&store,256));Bind();assert(!HqtApply(&store,&resident,&proposal,&binding,1,1));
 assert(!memcmp(store.archiveHead,accepted.archiveHead,16)); /* Same parent and exact raw old cp: deterministic branch commitment. */
}
static void Reply(const struct HelixHistoryLink *link,u32 target)
{
 struct HelixHistoryMailbox m=gHelixDynamicHistoryMailbox;m.state=1;m.serial=target;m.archiveAck=1;
 m.receiptRevision=link->checkpoint.receiptRevision;m.result=m.resultMutation=m.resultGeneration=0;
 memcpy(m.instanceId,link->checkpoint.instanceId,16);memcpy(m.contentHash,link->checkpoint.contentHash,32);
 memcpy(m.reserved,link,128);m.requestCrc=HelixHistoryRequestCrc(&m);gHelixDynamicHistoryMailbox=m;
 HelixHistoryPoll(&store,generation,++frame,1);
}
static void ParkAndSealAuthority(void)
{
 struct HelixHistoryLink link;struct HelixContentCheckpoint cp;struct HelixContentStorage before;
 Setup();Boundary();Bind();assert(!HqtApply(&store,&resident,&proposal,&binding,1,1));assert(Step()==HQP_ADVANCED);SaveLoad();
 cp=store.slots[0];memset(&link,0,128);memcpy(link.parent,store.archiveHead,16);link.checkpoint=cp;link.ordinal=store.archiveCount+1;link.operation=HELIX_ARCHIVE_SUSPEND;
 assert(!HelixHistoryBegin(&store,generation,++frame,0,2,0));Reply(&link,1);assert(gHelixDynamicHistoryMailbox.state==4);
 assert(!HelixHistoryConfirm(&store,generation,++frame));SaveLoad();assert(!HelixHistoryBegin(&store,generation,++frame,0,3,0));
 Reply(&link,1);assert(gHelixDynamicHistoryMailbox.state==4);assert(!HelixHistoryConfirm(&store,generation,++frame));
 assert(!memcmp(&cp,&store.slots[0],96) && cp.segmentOrdinal==1 && cp.committedEffects[0]==1);SaveLoad();
 /* Seal is not a parked/completed instance: even a hash-valid first occurrence
  * cannot authorize restoring an older segment. */
 link.operation=HELIX_ARCHIVE_SEGMENT;link.ordinal=store.archiveCount+1;memcpy(link.parent,store.archiveHead,16);link.checkpoint=cp;
 HelixContentStorage_OperationHead(store.storeId,link.parent,link.ordinal,link.operation,&cp,store.archiveHead);
 store.archiveCount++;store.mutationRevision++;memset(&store.slots[0],0,96);store.crc=HelixContentStorage_Crc(&store);SaveLoad();before=store;
 assert(!HelixHistoryBegin(&store,generation,++frame,0,3,0));Reply(&link,1);
 assert(gHelixDynamicHistoryMailbox.result==HELIX_HISTORY_STALE && !memcmp(&before,&store,256));
}

static void NonemptyLegacyAncestry(void)
{
 struct HelixContentCheckpoint cp;struct HelixHistoryLink link;struct HelixContentStorage before;u8 head[16];u32 version;
 for(version=3;version<=4;version++) {
  Setup();cp=store.slots[0];cp.serial=2;cp.instanceId[0]=42;cp.receiptRevision=11;
  cp.status=version==3?2:1;cp.outcome=version==3?1:0;store.nextSerial=3;store.mutationRevision=20;
  memset(&link,0,128);link.checkpoint=cp;link.operation=version==3?0:2;link.ordinal=1;
  HelixContentStorage_OperationHead(store.storeId,link.parent,1,link.operation,&cp,store.archiveHead);
  store.version=version;store.archiveCount=1;store.crc=HelixContentStorage_Crc(&store);before=store;
  assert(!HelixContentStorage_ValidateReadable(&store));assert(!HelixContentStorage_UpgradeV2(&store));
  assert(!memcmp(before.archiveHead,store.archiveHead,16) && !memcmp(before.slots,store.slots,192));
  assert(!HelixContentStorage_CheckArchived(&store,&cp,link.operation));SaveLoad();
  assert(!HelixHistoryBegin(&store,generation,++frame,1,3,0));Reply(&link,2);
  if(version==3)assert(gHelixDynamicHistoryMailbox.result==HELIX_HISTORY_STALE);
  else {
   assert(gHelixDynamicHistoryMailbox.state==4);HelixContentStorage_OperationHead(store.storeId,store.archiveHead,2,HELIX_ARCHIVE_RESTORE,&cp,head);
   assert(!HelixHistoryConfirm(&store,generation,++frame));assert(!memcmp(head,store.archiveHead,16));
   assert(!memcmp(&cp,&store.slots[1],96) && store.slots[1].segmentOrdinal==0);
  }
 }
}
static void ReplanInsideSegment(void)
{
 struct HqsBinding b;u32 headCount;
 Setup();Boundary();Bind();proposal.nodes[1].op=HQP_CHECKPOINT;proposal.nodes[1].capability=0;proposal.crc=HqpChecksum(&proposal);
 assert(!HqtApply(&store,&resident,&proposal,&binding,1,1));assert(Step()==HQP_ADVANCED);
 assert(store.slots[0].segmentOrdinal==1 && store.slots[0].committedEffects[0]==1);headCount=store.archiveCount;
 assert(!HqsBind(&store,0,&resident,&b));proposal=resident;proposal.revision++;proposal.package[0]=99;proposal.nodes[2].capability=2;proposal.crc=HqpChecksum(&proposal);
 assert(!HqsApply(&store,&resident,&proposal,&b,1));assert(store.slots[0].segmentOrdinal==1 && store.slots[0].committedEffects[0]==1 && store.archiveCount==headCount);
 assert(HelixContentStorage_StageEffect(&store,0,1,0,resident.crc,99)==HELIX_STORAGE_STALE);
 assert(HelixContentStorage_StageSegmentEffect(&store,0,1,1,0,resident.crc,99)==HELIX_STORAGE_ALREADY && calls==2);
}
static void PreparationGoal(void)
{
 Setup();proposal=resident;proposal.nodes[0].argument=2;proposal.crc=HqpChecksum(&proposal);
 assert(HqsPreparationMethod(&proposal,0)==2);
 assert(HqsCheckGoal(&resident,&proposal,0,2)==HQS_OK);
 assert(HqsCheckGoal(&resident,&proposal,0,1)==HQS_INVALID);
 /* A failed preparation path cannot claim the method was established. */
 proposal.nodes[0].alternate=1;proposal.crc=HqpChecksum(&proposal);
 assert(!HqsPreparationMethod(&proposal,0));assert(HqsCheckGoal(&resident,&proposal,0,2)==HQS_INVALID);
 proposal.nodes[0].alternate=HQP_EXIT;proposal.nodes[19].op=HQP_END;proposal.crc=HqpChecksum(&proposal);
 assert(!HqsPreparationMethod(&proposal,0));assert(HqsCheckGoal(&resident,&proposal,0,2)==HQS_INVALID);
 proposal.nodes[19].op=HQP_NEXT_SEGMENT;proposal.nodes[1].op=HQP_ACTION;proposal.nodes[1].capability=4;
 proposal.nodes[1].argument=1;proposal.crc=HqpChecksum(&proposal);
 assert(!HqsPreparationMethod(&proposal,0));assert(HqsCheckGoal(&resident,&proposal,0,2)==HQS_INVALID);
 proposal=resident;proposal.version=1;proposal.nodes[19].op=HQP_END;proposal.nodes[0].argument=2;proposal.crc=HqpChecksum(&proposal);
 assert(!HqsPreparationMethod(&proposal,0));assert(HqsCheckGoal(&resident,&proposal,0,2)==HQS_INVALID);
}
int main(int argc,char **argv)
{
 void (*cases[])(void)={LongEpisode,BoundaryGuards,BindingAndCorruption,Migration,Exhaustion,LegacyAndVectors,Rollback,ParkAndSealAuthority,NonemptyLegacyAncestry,ReplanInsideSegment,PreparationGoal};
 assert(argc==2);cases[atoi(argv[1])]();return 0;
}
