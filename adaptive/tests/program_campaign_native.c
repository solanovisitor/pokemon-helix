/* Real interpreter/storage/history campaign; capability effects are explicit
 * deterministic doubles, not native Pokémon mechanics or an emulator claim. */
#include "helix_quest_program.h"
#include "helix_dynamic_history.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static struct HelixContentStorage store;
static struct HqpProgram program; /* One selected resident program, two saved slots. */
static FILE *packages,*journal;
static u32 selected,generation=1,frame=1,interactions,advances,polls,cancels,choices,commits,replays,completed,suspensions,restorations,loads,maxActive;
static u32 sampleCosts,byCapability[10],seen[65],firstAction[65],effectCounts[65][32];
static int Available(uint8_t capability,uint16_t argument,uint16_t condition,void *context)
{ (void)argument;(void)condition;(void)context;return capability>=1 && capability<=9; }
static int Observe(uint8_t capability,uint16_t argument,uint16_t condition,void *context)
{ return Available(capability,argument,condition,context); }
static u32 Effect(void *context)
{
    const struct HqpNode *node=context;u32 serial=store.slots[selected].serial;
    assert(serial && serial<=64 && node>=program.nodes && node<program.nodes+program.nodeCount);
    assert(++effectCounts[serial][node-program.nodes]==1);
    ++commits;++byCapability[node->capability];if(node->capability==4)++sampleCosts;return 1;
}
static int Execute(uint8_t node,uint8_t capability,uint16_t argument,void *context)
{
    u32 serial=store.slots[selected].serial,result,calls=commits;
    (void)capability;(void)argument;(void)context;
    assert(store.slots[selected].checkpoint==node);
    result=HelixContentStorage_StageEffect(&store,selected,serial,node,program.crc,frame);
    assert(result==HELIX_STORAGE_OK || result==HELIX_STORAGE_ALREADY);
    assert(!HelixContentStorage_CommitEffect(&store,selected,serial,node,program.crc,frame,Effect,&program.nodes[node]));
    assert(commits==calls+1);
    /* Replay the exact committed authorization: C must not call the double. */
    assert(HelixContentStorage_CommitEffect(&store,selected,serial,node,program.crc,frame,Effect,&program.nodes[node])==HELIX_STORAGE_ALREADY);
    ++replays;assert(commits==calls+1);return 1;
}
static const struct HqpHandlers handlers={1022,Available,Observe,Execute,NULL};
static void SaveLoad(void)
{
    struct HelixContentStorage persisted;
    assert(!HelixContentStorage_BindSave(&store,++generation));
    HelixHistorySaved(&store,generation,++frame);
    persisted=store;memset(&store,0,sizeof(store));store=persisted;
    HelixHistoryAfterLoad(&store,generation,++frame);++loads;
    assert(!HelixContentStorage_Validate(&store));
}
static void Package(u32 serial)
{
    assert(serial>=1 && serial<=64);assert(!fseek(packages,(serial-1)*sizeof(program),SEEK_SET));
    assert(fread(&program,sizeof(program),1,packages)==1 && program.serial==serial && HqpValidate(&program,1022));
}
static struct HelixHistoryLink Link(u32 op,const struct HelixContentCheckpoint *cp)
{
    struct HelixHistoryLink link;memset(&link,0,sizeof(link));memcpy(link.parent,store.archiveHead,16);
    link.checkpoint=*cp;link.operation=op;link.ordinal=store.archiveCount+1;return link;
}
static void Retain(const struct HelixHistoryLink *link)
{ assert(fwrite(link,sizeof(*link),1,journal)==1 && !fflush(journal)); }
static void Answer(const struct HelixHistoryLink *link,u32 target)
{
    struct HelixHistoryMailbox request=gHelixDynamicHistoryMailbox;
    request.state=1;request.serial=target;request.archiveAck=1;request.result=request.resultMutation=request.resultGeneration=0;
    request.receiptRevision=link->checkpoint.receiptRevision;
    memcpy(request.instanceId,link->checkpoint.instanceId,16);memcpy(request.contentHash,link->checkpoint.contentHash,32);
    memcpy(request.reserved,link,128);request.requestCrc=HelixHistoryRequestCrc(&request);
    gHelixDynamicHistoryMailbox=request;HelixHistoryPoll(&store,generation,++frame,1);
}
static void ParkRestore(void)
{
    struct HelixContentCheckpoint cp=store.slots[selected];struct HelixHistoryLink suspended,restored;u32 calls=commits;
    SaveLoad();suspended=Link(HELIX_ARCHIVE_SUSPEND,&cp);Retain(&suspended);
    assert(!HelixHistoryBegin(&store,generation,++frame,selected,2,0));Answer(&suspended,cp.serial);
    assert(gHelixDynamicHistoryMailbox.state==4 && !memcmp(&store.slots[selected],&cp,96));
    assert(!HelixHistoryConfirm(&store,generation,++frame));++suspensions;SaveLoad();
    assert(!HelixHistoryBegin(&store,generation,++frame,selected,3,0));
    restored=Link(HELIX_ARCHIVE_RESTORE,&cp);Retain(&restored);Answer(&suspended,cp.serial);
    assert(gHelixDynamicHistoryMailbox.state==4 && !store.slots[selected].status);
    assert(!HelixHistoryConfirm(&store,generation,++frame));++restorations;SaveLoad();
    assert(!memcmp(&store.slots[selected],&cp,96) && calls==commits);
}
static void Retire(void)
{
    struct HelixHistoryLink link;struct HelixHistoryMailbox request;struct HelixContentStorage before;
    u32 node,mask=0;
    for(node=0;node<32;node++)if(effectCounts[store.slots[selected].serial][node])mask|=1U<<node;
    assert(store.slots[selected].committedEffects[0]==mask && !store.slots[selected].committedEffects[1]);
    SaveLoad();link=Link(HELIX_ARCHIVE_RETIRE,&store.slots[selected]);Retain(&link);
    memset(&request,0,sizeof(request));request.magic=HELIX_HISTORY_MAILBOX_MAGIC;request.version=3;request.bytes=256;
    request.state=1;request.sequence=completed+100;request.command=1;request.expectedMutation=store.mutationRevision;
    request.savedGeneration=generation;request.slot=selected;request.serial=link.checkpoint.serial;
    request.receiptRevision=link.checkpoint.receiptRevision;request.archiveAck=1;
    memcpy(request.storeId,store.storeId,16);memcpy(request.instanceId,link.checkpoint.instanceId,16);
    memcpy(request.contentHash,link.checkpoint.contentHash,32);memcpy(request.reserved,&link,128);
    request.requestCrc=HelixHistoryRequestCrc(&request);gHelixDynamicHistoryMailbox=request;
    HelixHistoryPoll(&store,generation,++frame,1);assert(gHelixDynamicHistoryMailbox.result==HELIX_HISTORY_OK);
    before=store;gHelixDynamicHistoryMailbox=request;HelixHistoryPoll(&store,generation,++frame,1);
    assert(gHelixDynamicHistoryMailbox.result==HELIX_HISTORY_ALREADY && !memcmp(&before,&store,256));
    ++replays;++completed;
}
static void Step(void)
{
    struct HqpCursor cursor,before;u32 serial=store.slots[selected].serial,calls=commits;int result,input;
    Package(serial);assert(!memcmp(program.package,store.slots[selected].contentHash,32));
    assert(HqpStart(&program,&cursor,1022)==HQP_WAITING);cursor.node=store.slots[selected].checkpoint;
    if(!seen[serial]++) {
        before=cursor;assert(HqpStep(&program,&cursor,HQP_CANCEL,&handlers)==HQP_PAUSED);
        assert(cursor.node==before.node && commits==calls);++cancels;++interactions;
    }
    if(program.nodes[cursor.node].op==HQP_ACTION && !firstAction[serial]) {
        before=cursor;assert(HqpStep(&program,&cursor,HQP_CANCEL,&handlers)==HQP_PAUSED);
        assert(cursor.node==before.node && commits==calls);++cancels;++interactions;
    }
    if(program.nodes[cursor.node].op==HQP_ACTION || program.nodes[cursor.node].op==HQP_CHOICE) {
        before=cursor;assert(HqpStep(&program,&cursor,HQP_POLL,&handlers)==HQP_WAITING);
        assert(cursor.node==before.node && commits==calls);++polls;++interactions;
    }
    input=program.nodes[cursor.node].op==HQP_ACTION?0:program.nodes[cursor.node].op==HQP_CHOICE?
        ((serial-1)/6)%program.nodes[cursor.node].choiceCount:HQP_POLL;
    if(program.nodes[cursor.node].op==HQP_CHOICE)++choices;
    result=HqpStep(&program,&cursor,input,&handlers);++interactions;
    assert(result==HQP_ADVANCED || result==HQP_COMPLETE);
    if(result==HQP_ADVANCED) {
        ++advances;assert(!HelixContentStorage_SetCheckpoint(&store,selected,serial,cursor.node));
        if(commits!=calls && !firstAction[serial]++) {
            if(serial%8==0)ParkRestore();else SaveLoad();
        }
    } else {
        assert(!HelixContentStorage_Complete(&store,selected,serial,1));Retire();
    }
    assert(!HelixContentStorage_Validate(&store));
}
int main(int argc,char **argv)
{
    u32 pair,slot,serial,active;struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    const u8 zero[256]={0},id[16]={7};FILE *final;
    assert(argc==4);packages=fopen(argv[1],"rb");journal=fopen(argv[2],"wb");assert(packages && journal);
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(!HelixContentStorage_Migrate(&store,zero,256,&geometry,id,generation));HelixHistoryAfterLoad(&store,generation,frame);
    for(pair=0;pair<32;pair++) {
        for(selected=0;selected<2;selected++) {
            serial=pair*2+selected+1;Package(serial);
            assert(!HelixContentStorage_AdmitAt(&store,selected,serial,program.instance,program.package,program.revision,&slot));
            assert(slot==selected);
        }
        active=!!store.slots[0].status+!!store.slots[1].status;assert(active==2);maxActive=2;
        while(store.slots[0].status || store.slots[1].status)
            for(selected=0;selected<2;selected++)if(store.slots[selected].status)Step();
    }
    SaveLoad();assert(completed==64 && maxActive==2 && interactions>=512 && store.nextSerial==65);
    assert(store.archiveCount==completed+suspensions+restorations && suspensions==8 && restorations==8);
    Package(1);{struct HelixContentStorage before=store;
        assert(HelixContentStorage_AdmitAt(&store,0,1,program.instance,program.package,program.revision,&slot)==HELIX_STORAGE_STALE);
        assert(!memcmp(&before,&store,256));}
    final=fopen(argv[3],"wb");assert(final);assert(fwrite(&store,256,1,final)==1);assert(!fclose(final));
    assert(!fclose(packages) && !fclose(journal));
    printf("{\"interpreter_interactions\":%u,\"node_advances\":%u,\"waiting_polls\":%u,\"cancel_inputs\":%u,\"choices\":%u,\"effect_callbacks\":%u,\"duplicate_requests_refused_or_already\":%u,\"completed_instances\":%u,\"maximum_active_slots\":%u,\"resident_program_bytes\":%u,\"storage_bytes\":%u,\"suspensions\":%u,\"restorations\":%u,\"logical_save_loads\":%u,\"sample_cost_callbacks\":%u,\"action_counts\":[%u,%u,%u,%u,%u,%u]}\n",
        interactions,advances,polls,cancels,choices,commits,replays,completed,maxActive,(u32)sizeof(program),(u32)sizeof(store),suspensions,restorations,loads,sampleCosts,
        byCapability[4],byCapability[5],byCapability[6],byCapability[7],byCapability[8],byCapability[9]);return 0;
}
