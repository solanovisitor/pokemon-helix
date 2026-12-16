#include "global.h"
#include <stddef.h>
#include "helix_dynamic.h"
#include "helix_npc_context.h"
#include "helix_dynamic_training.h"
#include "helix_practice.h"
#include "helix_dynamic_successor.h"
#include "helix_quest_choice_page.h"
#include "helix_content_storage.h"
#include "helix_dynamic_history.h"
#include "helix_expedition.h"
#include "helix_content_expansion.h"
#include "helix_genesis.h"
#include "helix_signal.h"
#include "helix_universal.h"
#include "helix_preferences.h"
#include "helix_trainer_extras.h"
#include "helix_replay.h"
#include "pokemon.h"
#include "item.h"
#include "money.h"
#include "event_data.h"
#include "script.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "main.h"
#include "save.h"
#include "constants/item.h"

#define DYNAMIC_MAGIC 0x31594448u
#define DYNAMIC_CAPABILITIES 0x1BFEu
extern volatile u16 gHelixContentExpansionView[8];
STATIC_ASSERT(offsetof(struct SaveBlock1, helixContentStorage) == 15568, DynamicStorageOffset);
STATIC_ASSERT(sizeof(struct SaveBlock1) == 15824, DynamicSaveSize);
STATIC_ASSERT(sizeof(struct SaveBlock3) == 1624, DynamicSave3Unchanged);
EWRAM_DATA volatile struct HelixDynamicMailbox gHelixDynamicMailbox = {0};
EWRAM_DATA struct HelixTrainerSnapshot gHelixTrainerSnapshot = {0};
static EWRAM_DATA struct HqpProgram sProgram = {0};
static EWRAM_DATA struct HqpCursor sCursor = {0};
static EWRAM_DATA u32 sSlot = 0;
static EWRAM_DATA struct MenuAction sChoices[4] = {0};
const u32 gHelixDynamicDescriptor[12] = {1, sizeof(gHelixDynamicMailbox), sizeof(gHelixTrainerSnapshot),
    offsetof(struct HelixDynamicMailbox, program), sizeof(struct HqpProgram), DYNAMIC_CAPABILITIES,
    15568, 256, 2, 32, 1536, 600};

const u32 gHelixPlanningDescriptor[8]={0x314e4c50,1,32,4,6,2,600,0};

static struct HelixContentStorage *Store(void)
{ return (struct HelixContentStorage *)gSaveBlock1Ptr->helixContentStorage; }

static bool32 AllZero(const void *value, u32 size)
{
    const u8 *bytes=value; u32 i;
    for(i=0;i<size;i++) if(bytes[i]) return FALSE;
    return TRUE;
}

bool32 HelixDynamicSectorValid(const u8 *extension, u32 generation)
{
    const struct HelixContentStorage *store=(const struct HelixContentStorage *)extension;
    /* Legacy padding was zeroed by HandleWriteSector before flash publication.
     * A nonzero unknown layout must never be interpreted as an empty project. */
    if(!extension) return FALSE;
    if(AllZero(extension,256)) return TRUE;
    return HelixContentStorage_ValidateReadable(store)==HELIX_STORAGE_OK && store->savedGeneration==generation;
}

void HelixDynamicAfterLoad(void)
{
    ClearHelixExpeditionPreview();
    HelixNpcContextReset();
    HelixDynamicTrainingReset();
    HelixPractice_Reset();
    HelixSuccessorAfterLoad();
    memset((void *)&gHelixDynamicMailbox,0,sizeof(gHelixDynamicMailbox));
    memset(&sProgram,0,sizeof(sProgram)); memset(&sCursor,0,sizeof(sCursor));
    if(HelixContentStorage_Validate(Store())==HELIX_STORAGE_OK)
        HelixContentStorage_CancelPending(Store());
    HelixHistoryAfterLoad(Store(),gSaveCounter,gMain.vblankCounter1);
    HelixReplayReset(); /* Volatile replay cannot cross ordinary-load ancestry. */
}

void HelixDynamicAfterSave(void)
{ HelixHistorySaved(Store(),gSaveCounter,gMain.vblankCounter1); }

void HelixDynamicPollHistory(void)
{
    HelixHistoryPoll(Store(),gSaveCounter,gMain.vblankCounter1,
        !gMain.inBattle && !ScriptContext_IsEnabled() && !ArePlayerFieldControlsLocked()
        && gHelixDynamicMailbox.state==0 && !HelixSuccessorBusy());
}

static void Record(u32 kind,u32 result,u32 choice,u32 effect)
{
    HelixHistoryRecord(Store(),gSaveCounter,gMain.vblankCounter1,sSlot,sCursor.node,
        kind,result,choice,1,effect);
}

void HelixDynamicBeforeSave(u32 generation)
{
    if(HelixContentStorage_ValidateReadable(Store())==HELIX_STORAGE_OK)
        HelixContentStorage_BindSave(Store(),generation);
}

bool32 HelixDynamicRequiresFullSave(void)
{
    /* A partial SB1/SB2 write cannot publish a dynamic receipt separately from
     * the expedition effect in the later SaveBlock3 sector tails. */
    return HelixContentStorage_ValidateReadable(Store())==HELIX_STORAGE_OK;
}

bool32 HelixDynamicSavedStateIsCurrent(u32 generation)
{
    return HelixDynamicRequiresFullSave() && Store()->savedGeneration==generation
        && Store()->savedMutationRevision==Store()->mutationRevision;
}

static bool32 EnsureStorage(void)
{
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    u8 id[16];
    if(!HelixGenesisCanContinue() || gMain.inBattle) return FALSE;
    if(HelixContentStorage_Validate(Store())==HELIX_STORAGE_OK) return TRUE;
    if(HelixContentStorage_ValidateReadable(Store())==HELIX_STORAGE_OK) {
        if(Store()->savedGeneration!=gSaveCounter
            || HelixContentStorage_UpgradeV2(Store())!=HELIX_STORAGE_OK) return FALSE;
        /* Loaded v2 consent must never authorize an effect in the new runtime. */
        HelixContentStorage_CancelPending(Store());
        return HelixHistoryBindUpgrade(Store(),gSaveCounter);
    }
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    memcpy(id,gSaveBlock3Ptr->helixUniversal.namespace,12);
    memcpy(id+12,gSaveBlock2Ptr->playerTrainerId,4);
    if(HelixContentStorage_Migrate(Store(),(const u8 *)Store(),256,&geometry,id,gSaveCounter)!=HELIX_STORAGE_OK)
        return FALSE;
    return HelixHistoryBindStorage(Store(),gSaveCounter);
}

bool32 HelixDynamicEnsureStorage(void)
{
    if(!gSaveBlock1Ptr || !gSaveBlock2Ptr || !gSaveBlock3Ptr) return FALSE;
    return EnsureStorage();
}

bool32 HelixDynamicCaptureInto(u32 sequence,struct HelixTrainerSnapshot *out)
{
    u32 i,j,index=0; struct BoxPokemon founder; struct HelixExpeditionSave expedition;
    if(!out || !gSaveBlock1Ptr || !gSaveBlock2Ptr || !gSaveBlock3Ptr
        || ((const volatile u32 *)gHelixDynamicDescriptor)[0]!=1 || gPartiesCount[B_TRAINER_PLAYER]>6) return FALSE;
    memset(out,0,sizeof(*out));
    out->header[0]=0x31584754;out->header[1]=2;out->header[2]=sizeof(*out);out->header[3]=sequence;
    out->header[4]=gSaveCounter;memcpy(&out->header[5],gSaveBlock2Ptr->playerTrainerId,4);
    out->header[6]=HelixPreferences_LoadLanguage();out->header[7]=gSaveBlock1Ptr->location.mapGroup;
    out->header[8]=gSaveBlock1Ptr->location.mapNum;out->header[9]=gSaveBlock1Ptr->pos.x;out->header[10]=gSaveBlock1Ptr->pos.y;
    out->header[11]=GetMoney(&gSaveBlock1Ptr->money);out->header[12]=gPartiesCount[B_TRAINER_PLAYER];
    out->header[14]=HelixSignalInspect(&founder);
    if(HelixExpeditionRead(&expedition)) {
        out->header[15]=expedition.flags;out->header[16]=expedition.condition;out->header[17]=expedition.sampleAvailable;
    } else out->header[15]=0xFFFFFFFF;
    GetHelixContentExpansionState();out->header[18]=gHelixContentExpansionView[1];out->header[19]=gHelixContentExpansionView[2];
    out->header[20]=Store()->nextSerial;out->header[21]=Store()->mutationRevision;
    memcpy(&out->header[24],gSaveBlock2Ptr->playerName,8);
    for(i=0;i<gPartiesCount[B_TRAINER_PLAYER];i++) {
        struct Pokemon copy=gParties[B_TRAINER_PLAYER][i]; struct HelixUniversalView individual;
        u32 *p=out->party[i]; u8 nickname[POKEMON_NAME_LENGTH+1];
        if(!out->header[22] && (out->header[14]==HELIX_SIGNAL_READY || out->header[14]==HELIX_SIGNAL_FAINTED)
            && !memcmp(&gParties[B_TRAINER_PLAYER][i].box,&founder,sizeof(founder)))
            out->header[22]=i+1;
        p[0]=GetMonData(&copy,MON_DATA_PERSONALITY);p[1]=GetMonData(&copy,MON_DATA_OT_ID);
        p[2]=GetMonData(&copy,MON_DATA_SPECIES);p[3]=GetMonData(&copy,MON_DATA_EXP);
        p[4]=GetMonData(&copy,MON_DATA_LEVEL);p[5]=GetMonData(&copy,MON_DATA_HP);p[6]=GetMonData(&copy,MON_DATA_MAX_HP);
        p[7]=GetMonData(&copy,MON_DATA_STATUS);p[8]=GetMonData(&copy,MON_DATA_HELD_ITEM);p[9]=GetMonAbility(&copy);
        for(j=0;j<4;j++) {
            u32 move=GetMonData(&copy,MON_DATA_MOVE1+j);
            p[10+j]=move | (GetMonData(&copy,MON_DATA_PP1+j)<<16);
            p[19]|=(u32)CalculatePPWithBonus(move,GetMonData(&copy,MON_DATA_PP_BONUSES),j)<<(j*8);
        }
        p[14]=GetMonData(&copy,MON_DATA_IS_EGG) | (GetMonData(&copy,MON_DATA_SANITY_IS_BAD_EGG)<<1);
        if(HelixUniversalInspect(&copy.box,&individual)==HELIX_UNIVERSAL_OK) {
            memcpy(p+15,individual.namespace,12);p[18]=individual.serial;
        }
        GetMonData(&copy,MON_DATA_NICKNAME,nickname); /* Name unavailable in v1 party wire; do not invent it. */
    }
    for(i=0;i<POCKETS_COUNT;i++) {
        if(index+gBagPockets[i].capacity>256) return FALSE;
        for(j=0;j<gBagPockets[i].capacity;j++) {
            struct ItemSlot item=BagPocket_GetSlotData(&gBagPockets[i],j);
            out->inventory[index][0]=i;out->inventory[index][1]=j;
            out->inventory[index][2]=item.itemId;out->inventory[index++][3]=item.quantity;
        }
    }
    out->header[13]=index;
    HelixFieldResearchCapture(out->header);
    memcpy(out->storage,Store(),256);
    return TRUE;
}

static bool32 Capture(u32 sequence)
{
    if(!HelixDynamicCaptureInto(sequence,&gHelixTrainerSnapshot)) return FALSE;
    HelixTrainerExtrasCapture(sequence,gHelixTrainerSnapshot.header[5],gHelixTrainerSnapshot.header[4],Store()->storeId);
    return TRUE;
}

static int Available(uint8_t capability,uint16_t argument,uint16_t condition,void *unused)
{
    struct BoxPokemon mon;
    (void)unused;
    if(HelixContentStorage_Validate(Store())!=HELIX_STORAGE_OK || !HelixGenesisCanContinue()
        || gMain.inBattle || HelixSignalInspect(&mon)!=HELIX_SIGNAL_READY || condition) return 0;
    if(capability==9) return argument==0 && HelixDynamicTrainingAvailable();
    if(capability==HELIX_FIELD_RESEARCH_COLLECT || capability==HELIX_FIELD_RESEARCH_PROCESS)
        return HelixFieldResearchAvailable(capability,argument);
    if(capability==4) return argument==1 || argument==2;
    return capability>=1 && capability<=8 && argument==0;
}

static int Observe(uint8_t capability,uint16_t argument,uint16_t condition,void *unused)
{
    struct HelixExpeditionSave r;
    (void)condition; (void)unused;
    if(!HelixExpeditionRead(&r)) return 0;
    if(capability==1) return !!(r.flags&HELIX_EXPEDITION_WATER);
    if(capability==2) return !!(r.flags&HELIX_EXPEDITION_SIGNAL);
    if(capability==3) return !!(r.flags&HELIX_EXPEDITION_INCONCLUSIVE);
    if(capability==4) return (r.flags&HELIX_EXPEDITION_CONTROLLED) && r.condition==argument;
    if(capability==5 || capability==6) return (r.flags&HELIX_EXPEDITION_INSTALLED) && r.condition==capability-4;
    return 0;
}

struct Effect { u16 capability,argument; };
static u32 Apply(void *context)
{
    struct Effect *e=context;struct HelixExpeditionSave record;
    u16 action,previousAction=gSpecialVar_0x8006;
    u32 accepted;
    if(e->capability==9) return HelixDynamicTrainingCommit();
    if(e->capability==HELIX_FIELD_RESEARCH_COLLECT || e->capability==HELIX_FIELD_RESEARCH_PROCESS)
        return HelixFieldResearchCommit(e->capability,e->argument);
    if(!Available(e->capability,e->argument,0,NULL)) return FALSE;
    if(e->capability<=6) {
        if(!HelixExpeditionRead(&record)) return FALSE;
        if(e->capability==5 || e->capability==6) {
            if(record.condition!=e->capability-4) return FALSE;
            action=7;
        } else action=e->capability<=2?e->capability+1:e->capability==3?4:e->argument+4;
        gSpecialVar_0x8006=action;
        PrepareHelixExpeditionAction();
        if(gSpecialVar_Result) CommitHelixExpeditionAction();
    } else {
        GetHelixContentExpansionState();
        if(e->capability==7 && gHelixContentExpansionView[2]!=0xB3 && gHelixContentExpansionView[2]!=0xB5) return FALSE;
        if(e->capability==8 && gHelixContentExpansionView[2]!=0xB4 && gHelixContentExpansionView[2]!=0xB6) return FALSE;
        gSpecialVar_0x8006=3;
        PrepareHelixExpansionField();
        if(gSpecialVar_Result) CommitHelixExpansionField();
    }
    accepted=gSpecialVar_Result==1;
    gSpecialVar_0x8006=previousAction;
    return accepted;
}

static int Execute(uint8_t node,uint8_t capability,uint16_t argument,void *unused)
{
    struct Effect effect={capability,argument};u32 result,token=gHelixDynamicMailbox.sequence;
    (void)unused;
    if(capability!=9) Record(HELIX_HISTORY_ATTEMPT,0,HELIX_HISTORY_NONE,node);
    result=HelixContentStorage_StageSegmentEffect(Store(),sSlot,sProgram.serial,HqpSegment(&sProgram),node,sProgram.crc,token);
    if(result==HELIX_STORAGE_ALREADY && (Store()->slots[sSlot].committedEffects[0]&(1u<<node))) return 1;
    if(result!=HELIX_STORAGE_OK && result!=HELIX_STORAGE_ALREADY) return 0;
    result=HelixContentStorage_CommitSegmentEffect(Store(),sSlot,sProgram.serial,HqpSegment(&sProgram),node,sProgram.crc,token,Apply,&effect);
    if(result==HELIX_STORAGE_OK) Record(HELIX_HISTORY_COMMITTED,1,HELIX_HISTORY_NONE,node);
    if(result!=HELIX_STORAGE_OK && result!=HELIX_STORAGE_ALREADY)
        HelixContentStorage_CancelPending(Store());
    return result==HELIX_STORAGE_OK || result==HELIX_STORAGE_ALREADY;
}

void CancelHelixDynamic(void)
{
    ClearHelixExpeditionPreview();
    gHelixDynamicMailbox.state=0;
    if(HelixContentStorage_Validate(Store())==HELIX_STORAGE_OK) HelixContentStorage_CancelPending(Store());
    HelixDynamicTrainingReset();
    sCursor.status=HQP_PAUSED;
}

static void Finish(u8 taskId,u16 result)
{
    DestroyTask(taskId);gSpecialVar_Result=result;ScriptContext_Enable();
}

static void WaitProgram(u8 taskId)
{
    u32 slot,result;
    if(JOY_NEW(B_BUTTON)) {
        HelixHistoryRecord(Store(),gSaveCounter,gMain.vblankCounter1,gHelixDynamicMailbox.selectedSlot,
            HELIX_HISTORY_NONE,HELIX_HISTORY_CANCEL,0,HELIX_HISTORY_NONE,1,HELIX_HISTORY_NONE);
        CancelHelixDynamic();Finish(taskId,0);return;
    }
    if(++gTasks[taskId].data[0]>600) {CancelHelixDynamic();Finish(taskId,0);return;}
    if(gHelixDynamicMailbox.state==4 && ((const volatile u32 *)gHelixPlanningDescriptor)[0]==0x314e4c50)
        {CancelHelixDynamic();Finish(taskId,2);return;}
    if(gHelixDynamicMailbox.state==3) {CancelHelixDynamic();Finish(taskId,0);return;}
    if(gHelixDynamicMailbox.state!=2) return;
    if(HelixContentStorage_Validate(Store())!=HELIX_STORAGE_OK
        || Store()->mutationRevision!=gHelixDynamicMailbox.storageRevision) {CancelHelixDynamic();Finish(taskId,0);return;}
    memcpy(&sProgram,(const void *)&gHelixDynamicMailbox.program,sizeof(sProgram));
    gHelixDynamicMailbox.state=0;
    if(!HqpValidate(&sProgram,DYNAMIC_CAPABILITIES) || sProgram.locale!=HelixPreferences_LoadLanguage()) {Finish(taskId,0);return;}
    result=HelixContentStorage_AdmitSegmentAt(Store(),gHelixDynamicMailbox.selectedSlot,
        sProgram.serial,sProgram.instance,sProgram.package,sProgram.revision,HqpSegment(&sProgram),&slot);
    if(result!=HELIX_STORAGE_OK && result!=HELIX_STORAGE_ALREADY) {Finish(taskId,0);return;}
    sSlot=slot;
    if(HqpStart(&sProgram,&sCursor,DYNAMIC_CAPABILITIES)==HQP_INVALID || Store()->slots[slot].checkpoint>=sProgram.nodeCount) {Finish(taskId,0);return;}
    sCursor.node=Store()->slots[slot].checkpoint;
    if(result==HELIX_STORAGE_OK) Record(HELIX_HISTORY_ACCEPTED,0,HELIX_HISTORY_NONE,HELIX_HISTORY_NONE);
    Finish(taskId,1);
}

static bool32 CurrentProgramBound(void)
{
    const struct HelixContentCheckpoint *checkpoint;
    if(HelixContentStorage_Validate(Store())!=HELIX_STORAGE_OK || sSlot>=HELIX_CONTENT_STORAGE_SLOTS
        || !HqpValidate(&sProgram,DYNAMIC_CAPABILITIES) || sCursor.node>=sProgram.nodeCount)
        return FALSE;
    checkpoint=&Store()->slots[sSlot];
    return checkpoint->status!=HELIX_CONTENT_SLOT_FREE && checkpoint->serial==sProgram.serial
        && checkpoint->programRevision==sProgram.revision && checkpoint->checkpoint==sCursor.node
        && checkpoint->segmentOrdinal==HqpSegment(&sProgram)
        && !memcmp(checkpoint->instanceId,sProgram.instance,16)
        && !memcmp(checkpoint->contentHash,sProgram.package,32);
}

/* Native confirmation owns every cost/effect statement. Generated action prose
 * never substitutes for these pages; generated CHOICE labels remain unchanged. */
#define DYNAMIC_TEXT(en,pt) {COMPOUND_STRING(en),COMPOUND_STRING(pt)}
static const u8 *const sActionText[10][2]={
    DYNAMIC_TEXT("This action is unavailable.$","Esta ação está indisponível.$"),
    DYNAMIC_TEXT("Observe the sheltered water?\nNo item or sample cost.$","Observar a água abrigada?\nSem gasto de item ou amostra.$"),
    DYNAMIC_TEXT("Observe the exposed signal?\nNo item or sample cost.$","Observar o sinal exposto?\nSem gasto de item ou amostra.$"),
    DYNAMIC_TEXT("Take one preliminary reading?\nYour sample remains available.\pOne reading is inconclusive.\nNo item cost.$","Fazer uma leitura preliminar?\nSua amostra fica disponível.\pUma leitura é inconclusiva.\nSem gasto de item.$"),
    DYNAMIC_TEXT("Record controlled readings?\nUses 1 prepared sample.\pThe sample cannot be reused.\nThis does not install devices.$","Registrar leituras do teste?\nUsa 1 amostra preparada.\pSem reutilizar a amostra.\nIsto não instala um aparelho.$"),
    DYNAMIC_TEXT("Install the stable marker?\nNo item or sample cost.\pThe upper trail signal can\nthen guide you to the post.$","Instalar o marcador estável?\nSem gasto de item ou amostra.\pO sinal superior da trilha\npoderá guiar a volta ao posto.$"),
    DYNAMIC_TEXT("Install the change sensor?\nNo item or sample cost.\pThe upper trail signal can\nthen guide you to shelter.$","Instalar o sensor de mudança?\nSem gasto de item ou amostra.\pO sinal superior da trilha\npoderá guiar até o abrigo.$"),
    DYNAMIC_TEXT("Recover your companion's HP?\nNo item cost. PP stays as is.$","Recuperar os PV do parceiro?\nSem custo. PP sem mudança.$"),
    DYNAMIC_TEXT("Recover companion move PP?\nNo item cost. HP stays as is.$","Recuperar os PP do parceiro?\nSem custo. PV sem mudança.$"),
    DYNAMIC_TEXT("Start the rhythm lesson?\nTemporary four-move kit.\pMoves, party and bag return.\nNo XP, money or item reward.\pA win completes this step.\nYou choose each turn; RUN exits.$","Começar o treino de ritmo?\nQuatro golpes temporários.\pGolpes, equipe e Bolsa voltam.\nSem XP, dinheiro ou itens.\pVencer conclui esta etapa.\nVocê escolhe; FUGIR encerra.$")
};
static const u8 *const sStableAssayText[2]=DYNAMIC_TEXT(
    "Test the stable marker?\nUses 1 prepared sample.\pRecords controlled readings.\nThe sample cannot be reused.$",
    "Testar o marcador estável?\nUsa 1 amostra preparada.\pRegistra leituras controladas.\nSem reutilizar a amostra.$");
static const u8 *const sChangeAssayText[2]=DYNAMIC_TEXT(
    "Test the change sensor?\nUses 1 prepared sample.\pRecords controlled readings.\nThe sample cannot be reused.$",
    "Testar o sensor de mudança?\nUsa 1 amostra preparada.\pRegistra leituras controladas.\nSem reutilizar a amostra.$");

void GetHelixDynamicActive(void)
{
    u32 i;
    gSpecialVar_Result=0;
    if(HelixContentStorage_Validate(Store())!=HELIX_STORAGE_OK) return;
    for(i=0;i<HELIX_CONTENT_STORAGE_SLOTS;i++)
        if(Store()->slots[i].status==HELIX_CONTENT_SLOT_ACTIVE || Store()->slots[i].status==HELIX_CONTENT_SLOT_COMPLETE)
            gSpecialVar_Result|=1u<<i;
}

void ShowHelixDynamicSlots(void)
{
    u32 task;
    static const struct MenuAction en[3]={
        {.text=COMPOUND_STRING("Project 1")}, {.text=COMPOUND_STRING("Project 2")}, {.text=COMPOUND_STRING("Later")}
    };
    static const struct MenuAction pt[3]={
        {.text=COMPOUND_STRING("Projeto 1")}, {.text=COMPOUND_STRING("Projeto 2")}, {.text=COMPOUND_STRING("Depois")}
    };
    gSpecialVar_Result=127;
    for(task=0;task<NUM_TASKS && gTasks[task].isActive;task++) {}
    if(task==NUM_TASKS) return;
    DrawMultichoiceMenuInternal(0,0,MULTI_BRINEY_ON_DEWFORD,FALSE,0,
        HelixPreferences_LoadLanguage()==1?pt:en,3);
    gSpecialVar_Result=99;
}

void BufferHelixDynamicResume(void)
{
    static const u8 *const resume[2]=DYNAMIC_TEXT("Resume a project here?$","Retomar um projeto aqui?$");
    static const u8 *const open[2]=DYNAMIC_TEXT("Open projects here?$","Abrir projetos aqui?$");
    GetHelixDynamicActive();
    StringCopy(gStringVar4,(gSpecialVar_Result?resume:open)[HelixPreferences_LoadLanguage()==1]);
}

void BufferHelixDynamicPlanning(void)
{
    static const u8 *const text[2]=DYNAMIC_TEXT(
        "Planning your project.\nCheck back here later.$",
        "Planejando seu projeto.\nVolte aqui mais tarde.$");
    StringCopy(gStringVar4,text[HelixPreferences_LoadLanguage()==1]);
}

void BufferHelixDynamicUnavailable(void)
{
    static const u8 *const text[2]=DYNAMIC_TEXT(
        "This project is paused.\nReturn when the companion is ready.$",
        "Este projeto está pausado.\nVolte com o parceiro pronto.$");
    if(CurrentProgramBound()) {
        u16 capability=sProgram.nodes[sCursor.node].capability;
        if(capability==HELIX_FIELD_RESEARCH_COLLECT || capability==HELIX_FIELD_RESEARCH_PROCESS) {
            HelixFieldResearchBufferUnavailable(capability,HelixPreferences_LoadLanguage());
            return;
        }
    }
    StringCopy(gStringVar4,text[HelixPreferences_LoadLanguage()==1]);
}

void RecordHelixDynamicCancel(void)
{ Record(HELIX_HISTORY_CANCEL,0,HELIX_HISTORY_NONE,HELIX_HISTORY_NONE); }

void BeginHelixDynamic(void)
{
    u8 task;
    gSpecialVar_Result=0;
    if(HelixHistoryBusy() || HelixSuccessorBusy() || gSpecialVar_0x8007>=HELIX_CONTENT_STORAGE_SLOTS
        || !EnsureStorage() || gHelixDynamicMailbox.sequence==0xFFFFFFFF) return;
    for(task=0;task<NUM_TASKS && gTasks[task].isActive;task++) {}
    if(task==NUM_TASKS) return;
    gHelixDynamicMailbox.sequence++;
    if(!Capture(gHelixDynamicMailbox.sequence)) return;
    gHelixDynamicMailbox.magic=DYNAMIC_MAGIC;gHelixDynamicMailbox.version=1;
    gHelixDynamicMailbox.selectedSlot=gSpecialVar_0x8007;
    gHelixDynamicMailbox.storageRevision=Store()->mutationRevision;
    gHelixDynamicMailbox.state=1;
    task=CreateTask(WaitProgram,8);
    if(task==NUM_TASKS) {gHelixDynamicMailbox.state=0;return;}
    /* The caller tests this result and executes waitstate. A special returning
     * FALSE cannot itself yield the event interpreter's current command loop. */
    gSpecialVar_Result=1;
}

/* VAR_0x800A belongs to this event's page cursor only. It never changes the
 * accepted checkpoint. Each page uses at most the original four menu rows. */
static bool32 DrawHelixDynamicChoicePage(const struct HqpNode *node, u32 locale)
{
    static const u8 *const previous[2]=DYNAMIC_TEXT("Previous$","Anterior$");
    static const u8 *const next[2]=DYNAMIC_TEXT("Next$","Próxima$");
    struct HqcPage page;
    u32 i;
    if(!HqcPage(node->choiceCount,gSpecialVar_0x800A,&page)) return FALSE;
    for(i=0;i<page.choices;i++)
        sChoices[i].text=sProgram.text+sProgram.choices[node->choiceStart+page.first+i].labelOffset;
    if(page.previous!=255) sChoices[page.previous].text=previous[locale];
    if(page.next!=255) sChoices[page.next].text=next[locale];
    DrawMultichoiceMenuInternal(0,0,MULTI_BRINEY_ON_DEWFORD,FALSE,0,sChoices,page.rows);
    return TRUE;
}

void ResolveHelixDynamicChoice(void)
{
    const struct HqpNode *node;
    u32 page=gSpecialVar_0x800A;
    int result;
    if(!CurrentProgramBound()) {gSpecialVar_Result=HQC_CANCEL;return;}
    node=&sProgram.nodes[sCursor.node];
    if(node->op!=HQP_CHOICE) {gSpecialVar_Result=HQC_CANCEL;return;}
    result=HqcSelect(node->choiceCount,page,gSpecialVar_Result,&page);
    if(result==HQC_PAGE_CHANGED) {gSpecialVar_0x800A=page;gSpecialVar_Result=99;}
    else gSpecialVar_Result=result<0 ? HQC_CANCEL : result;
}

void ShowHelixDynamicStep(void)
{
    const struct HqpNode *n;u32 locale;
    gSpecialVar_Result=0;
    if(!CurrentProgramBound()) return;
    n=&sProgram.nodes[sCursor.node];
    if(gSpecialVar_0x8007==0) {
        Record(HELIX_HISTORY_PRESENTED,n->op,HELIX_HISTORY_NONE,HELIX_HISTORY_NONE);
        if(n->op==HQP_CHOICE) gSpecialVar_0x800A=0;
    }
    locale=HelixPreferences_LoadLanguage()==1;
    if(n->op==HQP_ACTION) {
        if(n->capability==HELIX_FIELD_RESEARCH_COLLECT || n->capability==HELIX_FIELD_RESEARCH_PROCESS) {
            if(!HelixFieldResearchPrepare(n->capability,n->argument)) return;
            HelixFieldResearchBuffer(n->capability,locale);
            gSpecialVar_Result=n->op;
            return;
        }
        const u8 *text=sActionText[n->capability<=9?n->capability:0][locale];
        if(n->capability==4) text=n->argument==1?sStableAssayText[locale]:n->argument==2?sChangeAssayText[locale]:sActionText[0][locale];
        StringCopy(gStringVar4,text);
    } else StringCopy(gStringVar4,sProgram.text+n->textOffset);
    gSpecialVar_Result=n->op;
    if(n->op==HQP_CHOICE && gSpecialVar_0x8007==1) {
        if(!DrawHelixDynamicChoicePage(n,locale)) gSpecialVar_Result=0;
    }
}

void AdvanceHelixDynamicStep(void)
{
    const struct HqpHandlers h={DYNAMIC_CAPABILITIES,Available,Observe,Execute,NULL};
    struct HqpCursor before=sCursor;
    u32 stored=HELIX_STORAGE_OK;
    int input=gSpecialVar_0x8006==127?HQP_CANCEL:gSpecialVar_0x8006==65535?HQP_POLL:gSpecialVar_0x8006;
    int result;
    if(!CurrentProgramBound()) {CancelHelixDynamic();gSpecialVar_Result=HQP_INVALID;return;}
    result=HqpStep(&sProgram,&sCursor,input,&h);
    if(result==HQP_ADVANCED && sProgram.nodes[before.node].op==HQP_CHOICE)
        HelixHistoryRecord(Store(),gSaveCounter,gMain.vblankCounter1,sSlot,before.node,
            HELIX_HISTORY_CHOICE,0,input,1,HELIX_HISTORY_NONE);
    if(input==HQP_CANCEL) RecordHelixDynamicCancel();
    if(result==HQP_ADVANCED) stored=HelixContentStorage_SetCheckpoint(Store(),sSlot,sProgram.serial,sCursor.node);
    if(result==HQP_COMPLETE) stored=HelixContentStorage_Complete(Store(),sSlot,sProgram.serial,1);
    if(stored!=HELIX_STORAGE_OK && stored!=HELIX_STORAGE_ALREADY) {
        sCursor=before;result=HQP_PAUSED;
    }
    if(result==HQP_PAUSED) CancelHelixDynamic();
    gSpecialVar_Result=result;
}

struct HqpProgram *HelixDynamicResident(void) { return &sProgram; }
u32 HelixDynamicResidentSlot(void) { return sSlot; }
bool32 HelixDynamicCaptureForSuccessor(u32 sequence)
{ return CurrentProgramBound() && Capture(sequence); }
void HelixDynamicSuccessorAccepted(void)
{ sCursor.node=Store()->slots[sSlot].checkpoint;sCursor.status=HQP_WAITING;sCursor.transitions=0; }

u32 HelixDynamicResidentNode(void) { return sCursor.node; }
bool32 HelixDynamicProgramBound(void) { return CurrentProgramBound(); }
