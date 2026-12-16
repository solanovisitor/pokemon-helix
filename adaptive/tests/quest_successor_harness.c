#include "helix_quest_successor.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
static struct HelixContentStorage store,oldSave;
static struct HqpProgram resident,proposal,oldProgram;
static struct HqsBinding binding;
static u32 effects;
static u32 Effect(void *unused) {(void)unused;effects++;return 1;}
static void Setup(void)
{
    const u8 branch[16]={1},zero[256]={0};u32 slot;
    struct HelixContentLegacyGeometry geo={15568,3884,1624,34144,{0}};
    memcpy(geo.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(!HelixContentStorage_Migrate(&store,zero,256,&geo,branch,7));
    memset(&resident,0,sizeof(resident));
    resident.magic=HQP_MAGIC;resident.version=1;resident.size=sizeof(resident);
    resident.nodeCount=5;resident.serial=1;resident.revision=1;resident.instance[0]=2;resident.package[0]=3;
    resident.textSize=2;resident.text[0]=0xbb;resident.text[1]=0xff;
    resident.nodes[0]=(struct HqpNode){HQP_ACTION,3,1,HQP_EXIT,0,2,0,0,0,0,0};
    resident.nodes[1]=(struct HqpNode){HQP_CHECKPOINT,0,2,HQP_EXIT,0,2,0,0,0,0,0};
    resident.nodes[2]=(struct HqpNode){HQP_ACTION,4,3,HQP_EXIT,0,2,1,0,0,0,0};
    resident.nodes[3]=(struct HqpNode){HQP_ACTION,5,4,HQP_EXIT,0,2,0,0,0,0,0};
    resident.nodes[4]=(struct HqpNode){HQP_END,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,0,0};
    resident.crc=HqpChecksum(&resident);assert(HqpValidate(&resident,HQS_CAPABILITIES));
    assert(!HelixContentStorage_AdmitAt(&store,0,1,resident.instance,resident.package,1,&slot));
    effects=0;
    assert(!HelixContentStorage_StageEffect(&store,0,1,0,resident.crc,1));
    assert(!HelixContentStorage_CommitEffect(&store,0,1,0,resident.crc,1,Effect,NULL));
    assert(!HelixContentStorage_SetCheckpoint(&store,0,1,1));
    assert(!HelixContentStorage_BindSave(&store,7));oldSave=store;oldProgram=resident;
    assert(HqsBind(&store,0,&resident,&binding)==HQS_OK);
    proposal=resident;proposal.revision=2;proposal.package[0]=4;
    proposal.nodes[2].argument=2;proposal.nodes[3].capability=6;proposal.crc=HqpChecksum(&proposal);
}
static void Accepted(void)
{
    u32 mutation,mask,cost;Setup();mutation=store.mutationRevision;
    assert(HqsFutureInfo(&proposal,1,&mask,&cost)==HQS_OK && cost==1 && mask==((1u<<4)|(1u<<6)));
    assert(HqsCheckGoal(&resident,&proposal,1,2)==HQS_OK);
    assert(HqsCheckGoal(&resident,&proposal,1,1)==HQS_INVALID);
    assert(HqsCheckGoal(&resident,&proposal,1,3)==HQS_INVALID);
    assert(HqsCheckGoal(&resident,&resident,1,0)==HQS_INVALID);
    assert(HqsApply(&store,&resident,&proposal,&binding,0)==HQS_NO_CONSENT);
    assert(!memcmp(&store,&oldSave,sizeof(store)) && !memcmp(&resident,&oldProgram,sizeof(resident)));
    assert(HqsApply(&store,&resident,&proposal,&binding,1)==HQS_OK);
    assert(store.mutationRevision==mutation+1 && store.slots[0].programRevision==2 && store.slots[0].checkpoint==1);
    assert(store.slots[0].committedEffects[0]==1 && store.nextSerial==2 && effects==1);
    assert(store.savedMutationRevision==mutation && !memcmp(&resident,&proposal,sizeof(resident)));
    mutation=store.mutationRevision;assert(HqsApply(&store,&resident,&proposal,&binding,1)==HQS_ALREADY);
    assert(store.mutationRevision==mutation && effects==1);
}
static void Prefix(void)
{
    Setup();proposal.nodes[0].capability=2;proposal.crc=HqpChecksum(&proposal);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_PREFIX_CHANGED);
    Setup();proposal.nodes[0].argument=1;proposal.crc=HqpChecksum(&proposal);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_PREFIX_CHANGED);
    Setup();proposal.textSize=4;proposal.text[2]=0xbc;proposal.text[3]=0xff;proposal.nodes[0].textOffset=2;proposal.crc=HqpChecksum(&proposal);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_PREFIX_CHANGED);
    assert(!memcmp(&store,&oldSave,sizeof(store)));
}
static void StaleAndPending(void)
{
    Setup();assert(!HelixContentStorage_StageEffect(&store,0,1,2,resident.crc,2));
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_STALE);
    assert(HqsBind(&store,0,&resident,&binding)==HQS_UNSAFE);
    Setup();binding.oldPackage[0]^=1;assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_STALE);
    Setup();binding.generation++;assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_STALE);
    Setup();proposal.serial++;proposal.crc=HqpChecksum(&proposal);assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_STALE);
    Setup();proposal.revision=3;proposal.crc=HqpChecksum(&proposal);assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_INVALID);
}
static void CorruptAndUnsafe(void)
{
    u32 i,bit;struct HqpProgram valid;
    Setup();valid=proposal;
    for(i=0;i<sizeof(proposal);i++) for(bit=0;bit<8;bit++) {
        proposal=valid;((u8 *)&proposal)[i]^=1u<<bit;
        assert(HqsApply(&store,&resident,&proposal,&binding,1)!=HQS_OK);
        assert(!memcmp(&store,&oldSave,sizeof(store)) && !memcmp(&resident,&oldProgram,sizeof(resident)));
    }
    Setup();assert(!HelixContentStorage_SetCheckpoint(&store,0,1,2));assert(HqsBind(&store,0,&resident,&binding)==HQS_UNSAFE);
    Setup();store.slots[0].committedEffects[0]|=1u<<2;store.crc=HelixContentStorage_Crc(&store);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_UNSAFE);
}
static void ContinueAndRollback(void)
{
    struct HelixContentStorage current;
    Setup();assert(HqsApply(&store,&resident,&proposal,&binding,1)==HQS_OK);
    assert(!HelixContentStorage_BindSave(&store,8));current=store;
    resident=oldProgram;assert(HqsBind(&store,0,&resident,&binding)==HQS_STALE);
    resident=proposal;assert(HqsBind(&store,0,&resident,&binding)==HQS_OK);
    store=oldSave;assert(HqsBind(&store,0,&resident,&binding)==HQS_STALE);
    resident=oldProgram;assert(HqsBind(&store,0,&resident,&binding)==HQS_OK);
    assert(current.slots[0].programRevision==2 && store.slots[0].programRevision==1 && effects==1);
}
static void ChoiceAndCost(void)
{
    u32 mask,cost;Setup();resident.nodes[1]=(struct HqpNode){HQP_CHOICE,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,2,0};
    resident.choiceCount=2;resident.choices[0]=(struct HqpChoice){2,0,0,2,0};resident.choices[1]=(struct HqpChoice){3,0,0,2,0};
    resident.crc=HqpChecksum(&resident);proposal=resident;proposal.revision=2;proposal.package[0]=4;
    proposal.nodes[3].capability=6;proposal.crc=HqpChecksum(&proposal);
    assert(HqsBind(&store,0,&resident,&binding)==HQS_OK);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_OK);
    assert(HqsFutureInfo(&proposal,1,&mask,&cost)==HQS_OK && cost==1);
    /* A discarded branch is not a different future at this checkpoint. */
    struct HqpProgram savedResident=resident,savedProposal=proposal;
    resident.nodes[0]=(struct HqpNode){HQP_CHOICE,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,2,0};
    resident.choices[0].target=1;resident.choices[1].target=2;
    resident.nodes[1]=(struct HqpNode){HQP_CHECKPOINT,0,4,HQP_EXIT,0,2,0,0,0,0,0};
    resident.crc=HqpChecksum(&resident);proposal=resident;proposal.revision=2;proposal.package[0]=4;
    proposal.nodes[3].capability=6;proposal.crc=HqpChecksum(&proposal);
    assert(HqpValidate(&resident,HQS_CAPABILITIES) && HqpValidate(&proposal,HQS_CAPABILITIES));
    assert(HqsCheckGoal(&resident,&proposal,1,0)==HQS_INVALID);
    resident=savedResident;proposal=savedProposal;
    /* A prefix CHOICE cannot change its labels or targets after progression. */
    assert(!HelixContentStorage_SetCheckpoint(&store,0,1,4));resident.nodes[4].op=HQP_CHECKPOINT;
    resident.nodeCount=6;resident.nodes[4].next=5;resident.nodes[5]=oldProgram.nodes[4];resident.crc=HqpChecksum(&resident);
    proposal=resident;proposal.revision=2;proposal.package[0]=4;proposal.choices[0].target=3;proposal.crc=HqpChecksum(&proposal);
    /* target2 must remain reachable to keep the graph valid. */
    proposal.choices[1].target=2;proposal.crc=HqpChecksum(&proposal);
    assert(HqsBind(&store,0,&resident,&binding)==HQS_OK);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_PREFIX_CHANGED);
}
int main(int argc,char **argv) {void (*cases[])(void)={Accepted,Prefix,StaleAndPending,CorruptAndUnsafe,ContinueAndRollback,ChoiceAndCost};assert(argc==2);cases[atoi(argv[1])]();puts("successor case passed");return 0;}
