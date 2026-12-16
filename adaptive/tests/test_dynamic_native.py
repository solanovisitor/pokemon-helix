"""Dynamic ROM adapter with real interpreter/storage and explicit engine stubs.

These tests cover dispatch, consent and checkpoint binding, not actual mechanics,
pixel layout, flash I/O, encrypted inventory decoding or emulator acceptance.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

SCAFFOLD = r'''
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <assert.h>
#include "helix_content_storage.h"
#include "helix_quest_program.h"
#include "helix_dynamic_history.h"
#include "helix_quest_choice_page.h"
typedef int16_t s16; typedef uint32_t bool32;
#define TRUE 1
#define FALSE 0
#define STATIC_ASSERT(c,n) _Static_assert(c,#n)
#define EWRAM_DATA
#define COMPOUND_STRING(s) ((const u8 *)(s))
#define B_TRAINER_PLAYER 0
#define POKEMON_NAME_LENGTH 10
#define HELIX_SIGNAL_READY 1
#define HELIX_SIGNAL_FAINTED 2
#define HELIX_SIGNAL_BOXED 3
#define HELIX_UNIVERSAL_OK 0
#define HELIX_EXPEDITION_WATER 2
#define HELIX_EXPEDITION_SIGNAL 4
#define HELIX_EXPEDITION_CONTROLLED 8
#define HELIX_EXPEDITION_INSTALLED 16
#define HELIX_EXPEDITION_INCONCLUSIVE 64
#define HELIX_FIELD_RESEARCH_COLLECT 11
#define HELIX_FIELD_RESEARCH_PROCESS 12
#define POCKETS_COUNT 5
#define NUM_TASKS 16
#define B_BUTTON 2
#define JOY_NEW(key) (joyNew & (key))
#define MULTI_BRINEY_ON_DEWFORD 7
enum { MON_DATA_PERSONALITY=0,MON_DATA_OT_ID,MON_DATA_SPECIES,MON_DATA_EXP,
 MON_DATA_LEVEL,MON_DATA_HP,MON_DATA_MAX_HP,MON_DATA_STATUS,MON_DATA_HELD_ITEM,
 MON_DATA_IS_EGG,MON_DATA_SANITY_IS_BAD_EGG,MON_DATA_NICKNAME,MON_DATA_PP_BONUSES,
 MON_DATA_MOVE1=16,MON_DATA_PP1=20 };
struct BoxPokemon { u32 fields[24]; };
struct Pokemon { struct BoxPokemon box; };
struct SaveBlock1 {
 struct {u8 mapGroup,mapNum;} location;
 struct {s16 x,y;} pos;
 u32 money;
 u8 existing[15556];
 u8 helixContentStorage[256];
};
struct SaveBlock2 {u8 playerTrainerId[4],playerName[8];};
struct SaveBlock3 {struct {u32 namespace[3];} helixUniversal; u8 rest[1612];};
struct HelixExpeditionSave {u8 flags,condition,sampleAvailable;};
struct HelixUniversalView {u32 namespace[3],serial;};
struct ItemSlot {u16 itemId,quantity;};
struct BagPocket {struct ItemSlot *items;u16 capacity;};
struct MenuAction {const u8 *text;void *function;};
static struct SaveBlock1 save1;
static struct SaveBlock2 save2;
static struct SaveBlock3 save3;
static struct SaveBlock1 *gSaveBlock1Ptr=&save1;
static struct SaveBlock2 *gSaveBlock2Ptr=&save2;
static struct SaveBlock3 *gSaveBlock3Ptr=&save3;
static struct Pokemon gParties[1][6];
static u8 gPartiesCount[1];
static struct BagPocket gBagPockets[5];
static struct {bool32 inBattle;u32 vblankCounter1;} gMain;
static struct {bool32 isActive;s16 data[16];void (*func)(u8);} gTasks[16];
static u16 gSpecialVar_Result,gSpecialVar_0x8006,gSpecialVar_0x8007,gSpecialVar_0x800A;
static u32 gSaveCounter=7,joyNew=0,locale=0,owner=1,ready=1,nativeAvailable=1,nativeCommits=0;
static u32 scriptStopped=0,menus=0;
static u32 founderSlot=0;
static u8 gStringVar4[1024];
static struct HelixExpeditionSave expedition;
volatile u16 gHelixContentExpansionView[8];
static bool32 HelixGenesisCanContinue(void) {return owner;}
static u32 HelixPreferences_LoadLanguage(void) {return locale;}
static u32 HelixSignalInspect(struct BoxPokemon *mon) {*mon=gParties[0][founderSlot].box;return ready;}
static bool32 HelixExpeditionRead(struct HelixExpeditionSave *record) {*record=expedition;return TRUE;}
static void GetHelixContentExpansionState(void) {}
static u32 GetMoney(u32 *money) {return *money;}
static u32 GetMonData(struct Pokemon *p,u32 field,...) {return p->box.fields[field];}
static u32 GetMonAbility(struct Pokemon *p) {(void)p;return 42;}
static u32 CalculatePPWithBonus(u32 move,u32 bonus,u32 slot) {return 10+move%10+((bonus>>(slot*2))&3);}
static u32 HelixUniversalInspect(struct BoxPokemon *p,struct HelixUniversalView *out)
{ (void)p;memset(out,0,sizeof(*out));out->namespace[0]=9;out->serial=8;return HELIX_UNIVERSAL_OK; }
static struct ItemSlot BagPocket_GetSlotData(struct BagPocket *p,u32 slot) {return p->items[slot];}
static void PrepareHelixExpeditionAction(void) {gSpecialVar_Result=nativeAvailable;}
static void CommitHelixExpeditionAction(void) {++nativeCommits;gSpecialVar_Result=nativeAvailable;}
/* Real expedition resource guards/effects are exercised in the dedicated
 * production-C research harness. These stubs isolate dynamic dispatch. */
static void ClearHelixExpeditionPreview(void) {}
static void HelixFieldResearchCapture(u32 *header) {header[23]=0x31524648u;}
static bool32 HelixFieldResearchAvailable(u16 capability,u16 argument) {(void)capability;return !argument&&nativeAvailable;}
static bool32 HelixFieldResearchPrepare(u16 capability,u16 argument) {return HelixFieldResearchAvailable(capability,argument);}
static bool32 HelixFieldResearchCommit(u16 capability,u16 argument) {(void)capability;if(argument||!nativeAvailable)return FALSE;++nativeCommits;return TRUE;}
static void HelixFieldResearchBuffer(u16 capability,u16 language) {(void)capability;(void)language;}
static void HelixFieldResearchBufferUnavailable(u16 capability,u16 language) {(void)capability;(void)language;}
static void PrepareHelixExpansionField(void) {gSpecialVar_Result=nativeAvailable;}
static void CommitHelixExpansionField(void) {++nativeCommits;gSpecialVar_Result=nativeAvailable;}
static bool32 ArePlayerFieldControlsLocked(void) {return scriptStopped;}
static bool32 ScriptContext_IsEnabled(void) {return scriptStopped;}
static void ScriptContext_Enable(void) {scriptStopped=0;}
static void DestroyTask(u8 id) {gTasks[id].isActive=0;}
static u8 CreateTask(void (*fn)(u8),u8 priority)
{u8 i;(void)priority;for(i=0;i<NUM_TASKS;i++)if(!gTasks[i].isActive){gTasks[i].isActive=1;gTasks[i].func=fn;return i;}return NUM_TASKS;}
static void StringCopy(u8 *out,const u8 *in)
{u32 i=0;while(in[i] && in[i]!=0xFF && in[i]!='$'){assert(i<1023);out[i]=in[i];i++;}out[i]=0;}
static void DrawMultichoiceMenuInternal(u32 x,u32 y,u32 id,u32 ignore,u32 initial,const struct MenuAction *items,u32 count)
{(void)x;(void)y;(void)id;(void)ignore;(void)initial;(void)items;assert(count<=4);++menus;}
'''

CASES = r'''
static void Setup(void)
{
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    const u8 branch[16]={3};
    memset(&save1,0,sizeof(save1));memset(&save2,0,sizeof(save2));memset(&save3,0,sizeof(save3));
    memset(&sProgram,0,sizeof(sProgram));memset(&sCursor,0,sizeof(sCursor));
    memset((void *)&gHelixDynamicMailbox,0,sizeof(gHelixDynamicMailbox));memset(gTasks,0,sizeof(gTasks));
    memset(gBagPockets,0,sizeof(gBagPockets));memset(gParties,0,sizeof(gParties));gPartiesCount[0]=1;
    save3.helixUniversal.namespace[0]=3;save2.playerTrainerId[0]=1;
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(HelixContentStorage_Migrate(Store(),save1.helixContentStorage,256,&geometry,branch,7)==HELIX_STORAGE_OK);
    sProgram.magic=HQP_MAGIC;sProgram.version=1;sProgram.size=sizeof(sProgram);
    sProgram.nodeCount=2;sProgram.serial=1;sProgram.revision=1;sProgram.instance[0]=1;sProgram.package[0]=2;
    sProgram.textSize=2;sProgram.text[0]=0xBB;sProgram.text[1]=0xFF;
    sProgram.nodes[0]=(struct HqpNode){HQP_ACTION,4,1,HQP_EXIT,0,2,1,0,0,0,0};
    sProgram.nodes[1]=(struct HqpNode){HQP_END,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,0,0};
    sProgram.crc=HqpChecksum(&sProgram);
    assert(HelixContentStorage_Admit(Store(),1,sProgram.instance,sProgram.package,1,&sSlot)==HELIX_STORAGE_OK);
    assert(HqpStart(&sProgram,&sCursor,DYNAMIC_CAPABILITIES)==HQP_WAITING);
    gHelixDynamicMailbox.sequence=11;gSpecialVar_0x8006=0;gSpecialVar_0x8007=0;
    locale=0;owner=ready=nativeAvailable=1;gMain.inBattle=0;nativeCommits=menus=founderSlot=0;
    memset(&expedition,0,sizeof(expedition));
}
static void ReadOnly(void)
{
    struct SaveBlock1 before;
    Setup();memset(save1.helixContentStorage,0,256);before=save1;
    assert(!Available(4,1,0,NULL));assert(!memcmp(&before,&save1,sizeof(save1)));
    Setup();before=save1;assert(Available(4,1,0,NULL));assert(!memcmp(&before,&save1,sizeof(save1)));
    assert(!Available(4,1,1,NULL));assert(!Available(4,3,0,NULL));
    ready=0;assert(!Available(4,1,0,NULL));
}
static void PendingRetry(void)
{
    Setup();
    assert(HelixContentStorage_StageEffect(Store(),sSlot,1,0,sProgram.crc,11)==HELIX_STORAGE_OK);
    assert(Execute(0,4,1,NULL));assert(nativeCommits==1);
    assert(Store()->slots[sSlot].committedEffects[0]==1);
    assert(Execute(0,4,1,NULL));assert(nativeCommits==1);
}
static void Alternate(void)
{
    Setup();sProgram.nodeCount=3;sProgram.nodes[0].alternate=2;sProgram.nodes[2]=sProgram.nodes[1];sProgram.crc=HqpChecksum(&sProgram);
    nativeAvailable=0;AdvanceHelixDynamicStep();
    assert(gSpecialVar_Result==HQP_ADVANCED && sCursor.node==2);
    assert(Store()->slots[sSlot].checkpoint==2);
    assert(Store()->slots[sSlot].pendingEffect==HELIX_CONTENT_STORAGE_NO_EFFECT && nativeCommits==0);
    AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_COMPLETE);
    assert(Store()->slots[sSlot].status==HELIX_CONTENT_SLOT_COMPLETE);
}
static void Input(void)
{
    Setup();gSpecialVar_0x8006=65535;AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_WAITING && !nativeCommits);
    gSpecialVar_0x8006=127;AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_PAUSED && !nativeCommits);
    gSpecialVar_0x8006=0;AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_ADVANCED && nativeCommits==1);
    assert(Store()->slots[sSlot].checkpoint==1);
    AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_COMPLETE && nativeCommits==1);
}
static void Binding(void)
{
    Setup();sProgram.package[0]^=1;sProgram.crc=HqpChecksum(&sProgram);
    AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_INVALID && !nativeCommits);
    Setup();sCursor.node=1;ShowHelixDynamicStep();assert(gSpecialVar_Result==0);
    AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_INVALID && !nativeCommits);
    Setup();Store()->mutationRevision=0xffffffffu;Store()->crc=HelixContentStorage_Crc(Store());
    AdvanceHelixDynamicStep();assert(gSpecialVar_Result==HQP_PAUSED && !nativeCommits && sCursor.node==0);
}
static void CriticalText(void)
{
    Setup();ShowHelixDynamicStep();assert(gSpecialVar_Result==HQP_ACTION);
    assert(strstr((const char *)gStringVar4,"1 prepared sample"));
    assert(strstr((const char *)gStringVar4,"stable marker"));
    locale=1;ShowHelixDynamicStep();assert(strstr((const char *)gStringVar4,"1 amostra preparada"));
    assert(strstr((const char *)gStringVar4,"marcador"));
    sProgram.nodes[0].argument=2;sProgram.crc=HqpChecksum(&sProgram);
    ShowHelixDynamicStep();assert(strstr((const char *)gStringVar4,"sensor"));
    sProgram.nodes[0]=(struct HqpNode){HQP_CHOICE,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,1,0};
    sProgram.choiceCount=1;sProgram.choices[0]=(struct HqpChoice){1,0,0,2,0};sProgram.crc=HqpChecksum(&sProgram);
    gSpecialVar_0x8007=1;ShowHelixDynamicStep();assert(gSpecialVar_Result==HQP_CHOICE && menus==1);
    assert(gStringVar4[0]==0xBB && sChoices[0].text==sProgram.text);
}
static void LoadSave(void)
{
    struct HelixContentStorage saved;
    Setup();assert(Execute(0,4,1,NULL));
    assert(HelixContentStorage_StageEffect(Store(),sSlot,1,1,sProgram.crc,11)==HELIX_STORAGE_OK);
    HelixDynamicBeforeSave(9);saved=*Store();
    assert(HelixDynamicSectorValid((const u8 *)&saved,9));assert(!HelixDynamicSectorValid((const u8 *)&saved,8));
    saved.crc^=1;assert(!HelixDynamicSectorValid((const u8 *)&saved,9));assert(!HelixDynamicSectorValid(NULL,9));
    HelixDynamicAfterLoad();assert(Store()->slots[sSlot].pendingEffect==HELIX_CONTENT_STORAGE_NO_EFFECT);
    assert(Store()->slots[sSlot].committedEffects[0]==1 && gHelixDynamicMailbox.state==0 && !sProgram.magic);
}
static void CaptureAndWait(void)
{
    struct HqpProgram response;
    struct ItemSlot items[2]={{42,0},{43,65535}};
    Setup();response=sProgram;save1.money=987;save1.location.mapGroup=75;save1.location.mapNum=1;
    gBagPockets[2].capacity=2;gBagPockets[2].items=items;
    gParties[0][0].box.fields[MON_DATA_HP]=0;gParties[0][0].box.fields[MON_DATA_SPECIES]=1580;
    gSpecialVar_0x8007=sSlot;
    BeginHelixDynamic();assert(gHelixDynamicMailbox.state==1 && gSpecialVar_Result==1 && !scriptStopped);
    scriptStopped=1; /* The actual event caller executes waitstate after success. */
    assert(gHelixTrainerSnapshot.header[11]==987 && gHelixTrainerSnapshot.header[13]==2);
    assert(gHelixTrainerSnapshot.party[0][5]==0 && gHelixTrainerSnapshot.party[0][2]==1580);
    assert(gHelixTrainerSnapshot.inventory[1][2]==43 && gHelixTrainerSnapshot.inventory[1][3]==65535);
    memcpy((void *)&gHelixDynamicMailbox.program,&response,sizeof(response));gHelixDynamicMailbox.state=2;
    gTasks[0].func(0);assert(!scriptStopped && gSpecialVar_Result==1 && !gTasks[0].isActive);
    Setup();BeginHelixDynamic();scriptStopped=1;gHelixDynamicMailbox.storageRevision++;
    memcpy((void *)&gHelixDynamicMailbox.program,&response,sizeof(response));gHelixDynamicMailbox.state=2;
    gTasks[0].func(0);assert(!scriptStopped && !gSpecialVar_Result && !nativeCommits);
}
static void FounderAndPp(void)
{
    const u32 moves[4]={33,55,98,129};
    u32 i;
    Setup();gPartiesCount[0]=3;founderSlot=2;
    for(i=0;i<3;i++) gParties[0][i].box.fields[MON_DATA_PERSONALITY]=100+i;
    gParties[0][1].box.fields[MON_DATA_PERSONALITY]=102; /* Same personality is insufficient. */
    gParties[0][1].box.fields[MON_DATA_OT_ID]=45;
    for(i=0;i<4;i++) gParties[0][2].box.fields[MON_DATA_MOVE1+i]=moves[i];
    gParties[0][2].box.fields[MON_DATA_PP_BONUSES]=0xE4;
    assert(Capture(8));assert(gHelixTrainerSnapshot.header[22]==3);
    for(i=0;i<4;i++)
        assert(((gHelixTrainerSnapshot.party[2][19]>>(i*8))&255)==CalculatePPWithBonus(moves[i],0xE4,i));
    ready=HELIX_SIGNAL_FAINTED;assert(Capture(9));assert(gHelixTrainerSnapshot.header[22]==3);
    ready=HELIX_SIGNAL_BOXED;assert(Capture(10));assert(gHelixTrainerSnapshot.header[22]==0);
}
static void ResumeSpecials(void)
{
    struct SaveBlock1 before;
    Setup();GetHelixDynamicActive();assert(gSpecialVar_Result==(1u<<sSlot));
    assert(HelixContentStorage_Complete(Store(),sSlot,1,1)==HELIX_STORAGE_OK);
    GetHelixDynamicActive();assert(gSpecialVar_Result==(1u<<sSlot));
    before=save1;ShowHelixDynamicSlots();assert(menus==1 && gSpecialVar_Result==99 && !memcmp(&save1,&before,sizeof(save1)));
    BufferHelixDynamicResume();assert(strstr((char *)gStringVar4,"Resume"));
    locale=1;BufferHelixDynamicResume();assert(strstr((char *)gStringVar4,"Retomar"));
    gSpecialVar_0x8007=2;BeginHelixDynamic();assert(gSpecialVar_Result==0 && gHelixDynamicMailbox.state==0);
    memset(save1.helixContentStorage,0,256);before=save1;GetHelixDynamicActive();
    assert(!gSpecialVar_Result && !memcmp(&before,&save1,sizeof(save1)));
}
static void EventSemantics(void)
{
    u32 sequence;
    Setup();HelixHistoryAfterLoad(Store(),7,1);
    ShowHelixDynamicStep();assert(gHelixDynamicEventRing.events[1].kind==HELIX_HISTORY_PRESENTED);
    sequence=gHelixDynamicEventRing.lastSequence;
    gSpecialVar_0x8006=65535;AdvanceHelixDynamicStep();assert(gHelixDynamicEventRing.lastSequence==sequence);
    gSpecialVar_0x8006=0;AdvanceHelixDynamicStep();
    assert(gHelixDynamicEventRing.events[2].kind==HELIX_HISTORY_ATTEMPT);
    assert(gHelixDynamicEventRing.events[3].kind==HELIX_HISTORY_COMMITTED);
    assert(gHelixDynamicEventRing.events[3].effectIndex==0 && nativeCommits==1);
    Setup();HelixHistoryAfterLoad(Store(),7,1);
    sProgram.nodes[0]=(struct HqpNode){HQP_CHOICE,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,1,0};
    sProgram.choiceCount=1;sProgram.choices[0]=(struct HqpChoice){1,0,0,2,0};sProgram.crc=HqpChecksum(&sProgram);
    ShowHelixDynamicStep();gSpecialVar_0x8006=0;AdvanceHelixDynamicStep();
    assert(gHelixDynamicEventRing.events[2].kind==HELIX_HISTORY_CHOICE);
    assert(gHelixDynamicEventRing.events[2].choice==0 && !nativeCommits);
    memset(save1.helixContentStorage,0,256);locale=0;BufferHelixDynamicResume();
    assert(strstr((char *)gStringVar4,"Open projects"));locale=1;BufferHelixDynamicResume();
    assert(strstr((char *)gStringVar4,"Abrir projetos"));BufferHelixDynamicUnavailable();
    assert(strstr((char *)gStringVar4,"pausado"));
}
static void LegacyMigrationRequest(void)
{
    struct HqpProgram response;
    struct HelixHistoryRing ring;
    struct ItemSlot empty={0};u32 i,epoch;
    Setup();response=sProgram;memset(save1.helixContentStorage,0,256);
    HelixDynamicAfterLoad();epoch=gHelixDynamicEventRing.epoch;
    for(i=0;i<5;i++) {gBagPockets[i].items=&empty;gBagPockets[i].capacity=1;}
    gParties[0][0].box.fields[MON_DATA_SPECIES]=1580;
    gParties[0][0].box.fields[MON_DATA_LEVEL]=5;
    gParties[0][0].box.fields[MON_DATA_HP]=18;
    gParties[0][0].box.fields[MON_DATA_MAX_HP]=22;
    for(i=0;i<4;i++) {gParties[0][0].box.fields[MON_DATA_MOVE1+i]=i+1;gParties[0][0].box.fields[MON_DATA_PP1+i]=10;}
    BeginHelixDynamic();assert(gSpecialVar_Result==1 && gHelixDynamicMailbox.state==1);
    assert(HelixContentStorage_Validate(Store())==HELIX_STORAGE_OK && Store()->mutationRevision==1);
    assert(Store()->savedGeneration==7 && Store()->savedMutationRevision==0 && !nativeCommits);
    assert(!memcmp((const void *)gHelixDynamicEventRing.storeId,Store()->storeId,16));
    assert(gHelixDynamicEventRing.epoch==epoch+1 && gHelixDynamicEventRing.savedGeneration==7);
    assert(gHelixDynamicEventRing.publishBegin==gHelixDynamicEventRing.publishEnd);
    assert(!gHelixDynamicEventRing.count && !gHelixDynamicEventRing.lastSequence);
    ring=gHelixDynamicEventRing;assert(EnsureStorage());assert(!memcmp(&ring,(const void *)&gHelixDynamicEventRing,sizeof(ring)));
    printf("snapshot=");for(i=0;i<sizeof(gHelixTrainerSnapshot);i++)printf("%02x",((u8 *)&gHelixTrainerSnapshot)[i]);puts("");
    printf("ring=");for(i=0;i<sizeof(gHelixDynamicEventRing);i++)printf("%02x",((volatile u8 *)&gHelixDynamicEventRing)[i]);puts("");
    memcpy((void *)&gHelixDynamicMailbox.program,&response,sizeof(response));gHelixDynamicMailbox.state=2;
    gTasks[0].func(0);assert(gSpecialVar_Result==1 && !gTasks[0].isActive && !nativeCommits);
    assert(Store()->slots[0].status==HELIX_CONTENT_SLOT_ACTIVE && !Store()->slots[0].committedEffects[0]);
    assert(gHelixDynamicEventRing.count==1 && gHelixDynamicEventRing.events[0].kind==HELIX_HISTORY_ACCEPTED);
}
static void MigrationRefusals(void)
{
    struct SaveBlock1 before;struct HelixHistoryRing ring;u32 scenario;
    for(scenario=0;scenario<5;scenario++) {
        Setup();HelixHistoryAfterLoad(Store(),7,1);
        if(scenario<3) memset(save1.helixContentStorage,0,256);
        if(scenario==0) owner=0;
        if(scenario==1) gMain.inBattle=1;
        if(scenario==2) save1.helixContentStorage[255]=1;
        if(scenario==3) Store()->crc^=1;
        if(scenario==4) gSpecialVar_0x8007=2;
        before=save1;ring=gHelixDynamicEventRing;BeginHelixDynamic();
        assert(!gSpecialVar_Result && !gHelixDynamicMailbox.state && !nativeCommits);
        assert(!memcmp(&before,&save1,sizeof(before)) && !memcmp(&ring,(const void *)&gHelixDynamicEventRing,sizeof(ring)));
    }
}
static u32 UpgradeForbiddenEffect(void *unused) {(void)unused;abort();return 0;}

static void V2ResumeBoundary(void)
{
    struct HelixContentStorage before;u32 epoch,slot;
    Setup();slot=sSlot;
    Store()->slots[slot].committedEffects[0]=2;Store()->crc=HelixContentStorage_Crc(Store());
    assert(!HelixContentStorage_StageEffect(Store(),slot,1,0,11,22));
    assert(!HelixContentStorage_BindSave(Store(),7));Store()->version=2;Store()->crc=HelixContentStorage_Crc(Store());before=*Store();
    assert(HelixDynamicSectorValid((const u8 *)Store(),7) && !HelixDynamicSectorValid((const u8 *)Store(),8));
    assert(HelixDynamicRequiresFullSave());HelixDynamicAfterLoad();epoch=gHelixDynamicEventRing.epoch;
    assert(!memcmp(&before,Store(),sizeof(before)) && !nativeCommits);
    assert(HelixDynamicEnsureStorage());assert(Store()->version==5 && Store()->mutationRevision==before.mutationRevision+2);
    assert(Store()->savedMutationRevision==before.savedMutationRevision && Store()->savedGeneration==7);
    assert(Store()->slots[slot].committedEffects[0]==2 && Store()->slots[slot].pendingEffect==255);
    assert(!Store()->slots[slot].pendingBinding && !Store()->slots[slot].pendingToken);
    assert(!memcmp(Store()->slots[slot].contentHash,before.slots[slot].contentHash,32));
    assert(gHelixDynamicEventRing.epoch==epoch+1 && !gHelixDynamicEventRing.count);
    assert(HelixContentStorage_CommitEffect(Store(),slot,1,0,11,22,UpgradeForbiddenEffect,NULL)==HELIX_STORAGE_STALE);
    assert(!nativeCommits);
    *Store()=before;Store()->mutationRevision=0xfffffffeu;Store()->crc=HelixContentStorage_Crc(Store());before=*Store();
    assert(!HelixDynamicEnsureStorage() && !memcmp(&before,Store(),sizeof(before)));
}
int main(int argc,char **argv)
{
    static void (*cases[])(void)={ReadOnly,PendingRetry,Alternate,Input,Binding,CriticalText,LoadSave,CaptureAndWait,FounderAndPp,ResumeSpecials,EventSemantics,LegacyMigrationRequest,MigrationRefusals,V2ResumeBoundary};
    assert(argc==2);cases[atoi(argv[1])]();puts("dynamic adapter case passed");return 0;
}
'''


class NativeDynamicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("C compiler unavailable")
        cls.directory = tempfile.TemporaryDirectory(prefix="helix-dynamic-native-")
        folder = Path(cls.directory.name)
        cls.binary = folder / "dynamic"
        header = (ROOT / "gameplay/native/helix_dynamic.h").read_text()
        header = "\n".join(line for line in header.splitlines() if not line.startswith("#include"))
        actual = (ROOT / "gameplay/native/helix_dynamic.c").read_text()
        actual = "\n".join(line for line in actual.splitlines() if not line.startswith("#include"))
        actual = actual.replace(r"\p", r"\f").replace(r"\l", r"\n")
        source = folder / "dynamic.c"
        source.write_text(SCAFFOLD + header + actual + CASES)
        result = subprocess.run(
            [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
             "-fno-sanitize-recover=all", "-DHELIX_CONTENT_STORAGE_HOST",
             "-I", str(ROOT / "gameplay/native"), str(source),
             str(ROOT / "gameplay/native/helix_content_storage.c"),
             str(ROOT / "gameplay/native/helix_quest_program.c"),
             str(ROOT / "gameplay/native/helix_quest_choice_page.c"),
             str(ROOT / "gameplay/native/helix_dynamic_history.c"), "-o", str(cls.binary)],
            capture_output=True, text=True,
        )
        if result.returncode:
            raise AssertionError(result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_case(self, number):
        result = subprocess.run([str(self.binary), str(number)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_availability_cannot_initialize_or_mutate_save(self): self.run_case(0)
    def test_identical_pending_authorization_still_commits_once(self): self.run_case(1)
    def test_failed_native_preflight_clears_consent_before_alternate_checkpoint(self): self.run_case(2)
    def test_poll_and_cancel_never_execute_effect(self): self.run_case(3)
    def test_program_identity_cursor_and_exhaustion_guards(self): self.run_case(4)
    def test_native_bilingual_cost_templates_preserve_generated_choices(self): self.run_case(5)
    def test_generation_integrity_and_load_clears_only_pending_consent(self): self.run_case(6)
    def test_snapshot_values_and_coherent_mailbox_wait(self): self.run_case(7)
    def test_exact_founder_slot_and_native_max_pp_for_multiple_party(self): self.run_case(8)
    def test_resume_specials_are_localized_and_read_only(self): self.run_case(9)
    def test_explicit_events_distinguish_presentation_choice_and_committed_effect(self): self.run_case(10)
    def test_first_legacy_request_publishes_coherent_empty_history_before_admission(self):
        from companion.dynamic_history import decode_ring
        from companion.native_trainer_context import NativeContextAdapter, NativeContextScope
        from companion.quest_program_service import decode_snapshot
        result = subprocess.run([str(self.binary), "11"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        packets = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        snapshot = decode_snapshot(bytes.fromhex(packets["snapshot"]), "a" * 64, "migration-test")
        ring = decode_ring(bytes.fromhex(packets["ring"]))
        self.assertEqual(ring.store_id, snapshot.storage.store_id)
        self.assertEqual(ring.saved_generation, snapshot.save_counter)
        self.assertEqual(snapshot.storage.saved_mutation_revision, 0)
        self.assertEqual(ring.events, ())
        self.assertEqual(ring.last_sequence, 0)
        with tempfile.TemporaryDirectory() as directory:
            adapter = NativeContextAdapter(Path(directory) / "contexts.sqlite",
                scope=NativeContextScope(world_id="fixture", session_id="migration-test"))
            try:
                context = adapter.observe(snapshot, ring=ring)
                self.assertEqual(context.provenance.native_epoch, ring.epoch)
                self.assertEqual(context.recent_events, ())
            finally:
                adapter.close()

    def test_failed_migration_cannot_rebind_history_or_change_save(self): self.run_case(12)
    def test_v2_saved_consent_cannot_resume_after_upgrade_and_effects_survive(self): self.run_case(13)


if __name__ == "__main__":
    unittest.main()
