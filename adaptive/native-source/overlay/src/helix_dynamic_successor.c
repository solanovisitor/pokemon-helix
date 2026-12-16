#include "global.h"
#include "helix_dynamic.h"
#include "helix_dynamic_successor.h"
#include "helix_dynamic_history.h"
#include "helix_preferences.h"
#include "event_data.h"
#include "script.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "main.h"
#include "save.h"
#include <stddef.h>
STATIC_ASSERT(sizeof(struct HelixSuccessorMailbox)==128,SuccessorMailboxSize);
STATIC_ASSERT(offsetof(struct HelixSuccessorMailbox,responseCrc)==112,SuccessorCrcOffset);
EWRAM_DATA volatile struct HelixSuccessorMailbox gHelixSuccessorMailbox={0};
static EWRAM_DATA struct HqsBinding sSuccessorBinding={0};
static EWRAM_DATA u32 sSuccessorGoal=0,sSuccessorSequence=0;
static EWRAM_DATA u8 sReviewHash[32]={0};
static EWRAM_DATA u32 sReviewReady=0,sRequestStarted=0;
/* Descriptor preserves HDY1v1 and identifies its shared, leased program scratch. */
const u32 gHelixSuccessorDescriptor[16]={2,128,2384,2912,24,12,15568,256,2,32,
    HQS_MAGIC,600,112,5,4,2};
static struct HelixContentStorage *Store(void)
{ return (struct HelixContentStorage *)gSaveBlock1Ptr->helixContentStorage; }
static struct HqpProgram *Proposal(void)
{ return (struct HqpProgram *)&gHelixDynamicMailbox.program; }
bool32 HelixSuccessorBusy(void)
{ return gHelixSuccessorMailbox.state==1 || gHelixSuccessorMailbox.state==2; }
void HelixSuccessorAfterLoad(void)
{ memset((void *)&gHelixSuccessorMailbox,0,sizeof(gHelixSuccessorMailbox));memset(&sSuccessorBinding,0,sizeof(sSuccessorBinding));sSuccessorGoal=sSuccessorSequence=sReviewReady=sRequestStarted=0;memset(sReviewHash,0,32); }
void GetHelixSuccessorAvailable(void)
{
    struct HqsBinding ignored;
    gSpecialVar_Result=!HelixSuccessorBusy() && gHelixDynamicMailbox.state==0
        && HqsBind(Store(),HelixDynamicResidentSlot(),HelixDynamicResident(),&ignored)==HQS_OK;
}
#define ENTRY(label) {.text=COMPOUND_STRING(label)}
static void Menu(const struct MenuAction *en,const struct MenuAction *pt,u32 count)
{
    u32 task;gSpecialVar_Result=127;
    for(task=0;task<NUM_TASKS && gTasks[task].isActive;task++) {}
    if(task==NUM_TASKS) return;
    DrawMultichoiceMenuInternal(0,0,MULTI_BRINEY_ON_DEWFORD,FALSE,0,
        HelixPreferences_LoadLanguage()==1?pt:en,count);gSpecialVar_Result=99;
}
void ShowHelixSuccessorMenu(void)
{
    static const struct MenuAction en[]={ENTRY("Continue project"),ENTRY("Another approach"),ENTRY("Later")};
    static const struct MenuAction pt[]={ENTRY("Continuar projeto"),ENTRY("Outra abordagem"),ENTRY("Depois")};
    Menu(en,pt,3);
}
void ShowHelixSuccessorGoals(void)
{
    static const struct MenuAction en[]={ENTRY("Another method"),ENTRY("Stable guide"),ENTRY("Change sensor"),ENTRY("Keep sample")};
    static const struct MenuAction pt[]={ENTRY("Outro método"),ENTRY("Guia estável"),ENTRY("Sensor de mudança"),ENTRY("Guardar amostra")};
    Menu(en,pt,4);
}
static u32 Check(void)
{
    u32 result;
    if(gHelixSuccessorMailbox.magic!=HQS_MAGIC || gHelixSuccessorMailbox.version!=2
        || gHelixSuccessorMailbox.bytes!=128 || gHelixSuccessorMailbox.sequence!=sSuccessorSequence
        || gHelixSuccessorMailbox.goal!=sSuccessorGoal || gHelixSuccessorMailbox.slot!=sSuccessorBinding.slot
        || gHelixSuccessorMailbox.checkpoint!=sSuccessorBinding.checkpoint
        || gHelixSuccessorMailbox.mutation!=sSuccessorBinding.mutation
        || gHelixSuccessorMailbox.receipt!=sSuccessorBinding.receipt
        || gHelixSuccessorMailbox.generation!=sSuccessorBinding.generation
        || gHelixSuccessorMailbox.revision!=sSuccessorBinding.revision
        || memcmp((const void *)gHelixSuccessorMailbox.storeId,sSuccessorBinding.storeId,16)
        || memcmp((const void *)gHelixSuccessorMailbox.oldPackage,sSuccessorBinding.oldPackage,32)
        || memcmp((const void *)gHelixSuccessorMailbox.instance,sSuccessorBinding.instance,16)
        || gHelixSuccessorMailbox.result || gHelixSuccessorMailbox.resultMutation!=(sSuccessorGoal==4?1u:0u)
        || gHelixSuccessorMailbox.reserved!=sSuccessorBinding.segment
        || gMain.inBattle || gSaveCounter!=sSuccessorBinding.generation || HelixHistoryBusy() || gHelixDynamicMailbox.state
        || HelixDynamicResidentSlot()!=sSuccessorBinding.slot
        || HelixDynamicResident()->locale!=HelixPreferences_LoadLanguage()
        || sSuccessorBinding.epoch!=gHelixDynamicEventRing.epoch
        || gMain.vblankCounter1-sRequestStarted>=1800)
        return HQS_STALE;
    result=sSuccessorGoal==4?HqtCheck(Store(),HelixDynamicResident(),Proposal(),&sSuccessorBinding)
        :HqsCheck(Store(),HelixDynamicResident(),Proposal(),&sSuccessorBinding);
    if(result!=HQS_OK) return result;
    if(Proposal()->crc!=gHelixSuccessorMailbox.responseCrc) return HQS_INVALID;
    return sSuccessorGoal==4?HQS_OK:HqsCheckGoal(HelixDynamicResident(),Proposal(),sSuccessorBinding.checkpoint,sSuccessorGoal);
}
void CancelHelixSuccessor(void)
{
    sReviewReady=0;memset(sReviewHash,0,32);
    gHelixSuccessorMailbox.state=5;gHelixSuccessorMailbox.result=HQS_NO_CONSENT;
    gSpecialVar_Result=0;
}
static void Finish(u8 task,u32 result)
{ DestroyTask(task);gSpecialVar_Result=result;ScriptContext_Enable(); }
static void Wait(u8 task)
{
    if(JOY_NEW(B_BUTTON) || ++gTasks[task].data[0]>600 || gHelixSuccessorMailbox.state==3) {
        CancelHelixSuccessor();Finish(task,0);return;
    }
    if(gHelixSuccessorMailbox.state==6) {
        CancelHelixSuccessor();Finish(task,2);return;
    }
    if(gHelixSuccessorMailbox.state!=2) return;
    if(Check()!=HQS_OK) {CancelHelixSuccessor();Finish(task,0);return;}
    Finish(task,1);
}
void BeginHelixSuccessor(void)
{
    u32 i;u8 task;
    gSpecialVar_Result=0;
    if(((const volatile u32 *)gHelixSuccessorDescriptor)[0]!=2 || gSpecialVar_0x8009>4 || HelixSuccessorBusy() || gHelixDynamicMailbox.state!=0
        || gHelixDynamicMailbox.sequence==0xffffffffu || gMain.inBattle
        || (gSpecialVar_0x8009==4?HqtBind(Store(),HelixDynamicResidentSlot(),HelixDynamicResident(),&sSuccessorBinding)
            :HqsBind(Store(),HelixDynamicResidentSlot(),HelixDynamicResident(),&sSuccessorBinding))!=HQS_OK) return;
    for(task=0;task<NUM_TASKS && gTasks[task].isActive;task++) {}
    if(task==NUM_TASKS) return;
    ++gHelixDynamicMailbox.sequence;
    if(!HelixDynamicCaptureForSuccessor(gHelixDynamicMailbox.sequence)) return;
    memcpy(Proposal(),HelixDynamicResident(),sizeof(struct HqpProgram));
    memset((void *)&gHelixSuccessorMailbox,0,sizeof(gHelixSuccessorMailbox));
    gHelixSuccessorMailbox.magic=HQS_MAGIC;gHelixSuccessorMailbox.version=2;gHelixSuccessorMailbox.bytes=128;
    sSuccessorSequence=gHelixDynamicMailbox.sequence;sSuccessorGoal=gSpecialVar_0x8009;
    sRequestStarted=gMain.vblankCounter1;sReviewReady=0;memset(sReviewHash,0,32);
    gHelixSuccessorMailbox.reserved=sSuccessorBinding.segment;
    gHelixSuccessorMailbox.sequence=sSuccessorSequence;
    gHelixSuccessorMailbox.slot=sSuccessorBinding.slot;gHelixSuccessorMailbox.goal=gSpecialVar_0x8009;
    gHelixSuccessorMailbox.checkpoint=sSuccessorBinding.checkpoint;
    gHelixSuccessorMailbox.mutation=sSuccessorBinding.mutation;gHelixSuccessorMailbox.receipt=sSuccessorBinding.receipt;
    gHelixSuccessorMailbox.generation=sSuccessorBinding.generation;gHelixSuccessorMailbox.revision=sSuccessorBinding.revision;
    for(i=0;i<16;i++) {gHelixSuccessorMailbox.storeId[i]=sSuccessorBinding.storeId[i];gHelixSuccessorMailbox.instance[i]=sSuccessorBinding.instance[i];}
    for(i=0;i<32;i++) gHelixSuccessorMailbox.oldPackage[i]=sSuccessorBinding.oldPackage[i];
    task=CreateTask(Wait,8);if(task==NUM_TASKS) return;
    gHelixSuccessorMailbox.state=1;gSpecialVar_Result=1;
}
#define PAIR(en,pt) {COMPOUND_STRING(en),COMPOUND_STRING(pt)}
void BufferHelixSuccessorReview(void)
{
    static const u8 *const review[2]=PAIR(
        "Past actions stay recorded.\nOnly the future route changes.\pFuture samples: up to {STR_VAR_1}.\nRoute: {STR_VAR_2}.\pUse this new approach?$",
        "Ações passadas continuam.\nSó o caminho futuro muda.\pAmostras futuras: até {STR_VAR_1}.\nRota: {STR_VAR_2}.\pUsar esta nova abordagem?$");
    static const u8 *const nextReview[2]=PAIR(
        "Finish this part's record?\nIts actions remain recorded.\pNext samples: up to {STR_VAR_1}.\nRoute: {STR_VAR_2}.\pBegin the next part?$",
        "Arquivar esta parte?\nSuas ações continuam salvas.\pPróximas amostras: {STR_VAR_1}.\nRota: {STR_VAR_2}.\pComeçar a próxima parte?$");
    static const u8 *const routes[9][2]={PAIR("field investigation","investigação"),PAIR("stable guide","guia estável"),
        PAIR("change sensor","sensor de mudança"),PAIR("HP care","cuidado de PV"),PAIR("PP care","cuidado de PP"),PAIR("branching options","opções de caminho"),PAIR("rhythm training","treino de ritmo"),
        PAIR("stable guide test","teste do guia"),PAIR("change sensor test","teste do sensor")};
    u32 mask,cost,kind=0,selected=0,locale=HelixPreferences_LoadLanguage()==1;
    gSpecialVar_Result=0;
    if(gHelixSuccessorMailbox.state!=2 || Check()!=HQS_OK
        || HqsFutureInfo(Proposal(),sSuccessorGoal==4?0:sSuccessorBinding.checkpoint,&mask,&cost)!=HQS_OK) return;
    if(mask&(1u<<5)) {kind=1;++selected;}if(mask&(1u<<6)) {kind=2;++selected;}
    if(mask&(1u<<7)) {kind=3;++selected;}if(mask&(1u<<8)) {kind=4;++selected;}
    if(mask&(1u<<9)) {kind=6;++selected;}
    if(!selected) {
        u32 method=HqsPreparationMethod(Proposal(),sSuccessorGoal==4?0:sSuccessorBinding.checkpoint);
        if(method) kind=6+method;
    }
    if(selected>1) kind=5;
    ConvertIntToDecimalStringN(gStringVar1,cost,STR_CONV_MODE_LEFT_ALIGN,2);
    StringCopy(gStringVar2,routes[kind][locale]);StringExpandPlaceholders(gStringVar4,sSuccessorGoal==4?nextReview[locale]:review[locale]);
    HelixContentStorage_Sha256((const u8 *)Proposal(),sizeof(struct HqpProgram),sReviewHash);sReviewReady=1;
    gSpecialVar_Result=1;
}
void AcceptHelixSuccessor(void)
{
    u32 result,consent=gSpecialVar_Result;u8 hash[32];struct HelixContentCheckpoint old;
    gSpecialVar_Result=0;
    if(consent!=1 || !sReviewReady || gHelixSuccessorMailbox.state!=2 || Check()!=HQS_OK) {CancelHelixSuccessor();return;}
    HelixContentStorage_Sha256((const u8 *)Proposal(),sizeof(struct HqpProgram),hash);
    if(memcmp(hash,sReviewHash,32)) {CancelHelixSuccessor();return;}
    if(sSuccessorGoal==4) old=Store()->slots[sSuccessorBinding.slot];
    result=sSuccessorGoal==4?HqtApply(Store(),HelixDynamicResident(),Proposal(),&sSuccessorBinding,1,1)
        :HqsApply(Store(),HelixDynamicResident(),Proposal(),&sSuccessorBinding,1);
    sReviewReady=0;
    gHelixSuccessorMailbox.result=result;gHelixSuccessorMailbox.resultMutation=Store()->mutationRevision;
    if(result!=HQS_OK) {CancelHelixSuccessor();return;}
    HelixDynamicSuccessorAccepted();gHelixSuccessorMailbox.state=4;gSpecialVar_Result=1;
    if(sSuccessorGoal==4) {
        HelixHistoryRecordSealed(Store(),gSaveCounter,gMain.vblankCounter1,sSuccessorBinding.slot,&old);
        HelixHistoryRecord(Store(),gSaveCounter,gMain.vblankCounter1,sSuccessorBinding.slot,0,
            HELIX_HISTORY_SEGMENT_ACCEPTED,0,HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE);
    } else HelixHistoryRecord(Store(),gSaveCounter,gMain.vblankCounter1,sSuccessorBinding.slot,sSuccessorBinding.checkpoint,
        HELIX_HISTORY_ACCEPTED,2,HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE);
}

void GetHelixSegmentBoundary(void)
{
    struct HqsBinding ignored;const struct HqpProgram *p=HelixDynamicResident();
    u32 slot=HelixDynamicResidentSlot();
    gSpecialVar_Result=0;
    if(!gSaveBlock1Ptr || HelixContentStorage_Validate(Store())!=HELIX_STORAGE_OK || slot>=2
        || !HqpValidate(p,HQS_CAPABILITIES) || Store()->slots[slot].checkpoint>=p->nodeCount
        || p->nodes[Store()->slots[slot].checkpoint].op!=HQP_NEXT_SEGMENT) return;
    gSpecialVar_Result=2;
    if(!HelixSuccessorBusy() && !HelixHistoryBusy() && !gHelixDynamicMailbox.state && !gMain.inBattle
        && HqtBind(Store(),slot,p,&ignored)==HQS_OK) gSpecialVar_Result=1;
}
void ShowHelixSegmentMenu(void)
{
    static const struct MenuAction en[]={ENTRY("Prepare next part"),ENTRY("Later")};
    static const struct MenuAction pt[]={ENTRY("Preparar outra parte"),ENTRY("Depois")};
    Menu(en,pt,2);
}
void BufferHelixSegmentNeedsSave(void)
{
    static const u8 *const text[2]=PAIR(
        "Save your game here first.\nThen open this project again.$",
        "Salve o jogo aqui primeiro.\nDepois, abra este projeto.$");
    StringCopy(gStringVar4,text[HelixPreferences_LoadLanguage()==1]);
}
