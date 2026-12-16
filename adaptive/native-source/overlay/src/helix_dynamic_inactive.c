#include "global.h"
#include "helix_dynamic_inactive.h"
#include "helix_dynamic.h"
#include "helix_dynamic_history.h"
#include "helix_dynamic_successor.h"
#include "helix_preferences.h"
#include "event_data.h"
#include "script.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "main.h"
#include "save.h"

static struct HelixContentStorage *Store(void)
{ return (struct HelixContentStorage *)gSaveBlock1Ptr->helixContentStorage; }
#define ENTRY(label) {.text=COMPOUND_STRING(label)}
#define PAIR(en,pt) {COMPOUND_STRING(en),COMPOUND_STRING(pt)}
static void Menu(const struct MenuAction *en,const struct MenuAction *pt,u32 count)
{
    u32 task;gSpecialVar_Result=127;
    for(task=0;task<NUM_TASKS && gTasks[task].isActive;task++) {}
    if(task==NUM_TASKS) return;
    DrawMultichoiceMenuInternal(0,0,MULTI_BRINEY_ON_DEWFORD,FALSE,0,
        HelixPreferences_LoadLanguage()==1?pt:en,count);gSpecialVar_Result=99;
}
void ShowHelixInactiveMenu(void)
{
    static const struct MenuAction en[]={ENTRY("Open project"),ENTRY("Store project"),ENTRY("Restore project"),ENTRY("Later")};
    static const struct MenuAction pt[]={ENTRY("Abrir projeto"),ENTRY("Guardar projeto"),ENTRY("Retomar guardado"),ENTRY("Depois")};
    Menu(en,pt,4);
}
void ShowHelixInactiveReviewMenu(void)
{
    static const struct MenuAction en[]={ENTRY("Resume this one"),ENTRY("Next project"),ENTRY("Later")};
    static const struct MenuAction pt[]={ENTRY("Retomar este"),ENTRY("Próximo projeto"),ENTRY("Depois")};
    Menu(en,pt,3);
}
void CancelHelixInactive(void)
{ HelixHistoryCancel();gSpecialVar_Result=0; }
static void Finish(u8 task,u32 result)
{ DestroyTask(task);gSpecialVar_Result=result;ScriptContext_Enable(); }
static void Wait(u8 task)
{
    if(JOY_NEW(B_BUTTON) || gHelixDynamicHistoryMailbox.state==5) {
        CancelHelixInactive();Finish(task,0);return;
    }
    HelixHistoryPoll(Store(),gSaveCounter,gMain.vblankCounter1,1);
    if(!HelixHistoryBusy()) {Finish(task,0);return;}
    if(gHelixDynamicHistoryMailbox.state==4) Finish(task,1);
}
static void Begin(u32 afterSerial)
{
    u32 result;u8 task;
    gSpecialVar_Result=0;
    if(gMain.inBattle || HelixSuccessorBusy() || gHelixDynamicMailbox.state!=0
        || gSpecialVar_0x8007>=2 || (gSpecialVar_0x800A!=1 && gSpecialVar_0x800A!=2)
        || !HelixDynamicEnsureStorage()) return;
    for(task=0;task<NUM_TASKS && gTasks[task].isActive;task++) {}
    if(task==NUM_TASKS) return;
    result=HelixHistoryBegin(Store(),gSaveCounter,gMain.vblankCounter1,gSpecialVar_0x8007,
        gSpecialVar_0x800A+1,afterSerial);
    if(result!=HELIX_HISTORY_OK) return;
    task=CreateTask(Wait,8);
    if(task==NUM_TASKS) {HelixHistoryCancel();return;}
    gSpecialVar_Result=1;
}
void BeginHelixInactive(void) {Begin(0);}
void BeginHelixInactiveNext(void)
{
    u32 serial=HelixHistoryCandidate();
    if(serial && gSpecialVar_0x800A==2) Begin(serial);
    else {HelixHistoryCancel();gSpecialVar_Result=0;}
}
void BufferHelixInactiveReview(void)
{
    static const u8 *const park[2]=PAIR(
        "Store project {STR_VAR_1}?\nProgress and used resources stay.\pIts active slot becomes free.\nSave afterward to keep this.$",
        "Guardar projeto {STR_VAR_1}?\nProgresso e gastos continuam.\pA vaga ativa ficará livre.\nSalve depois para manter.$");
    static const u8 *const resume[2]=PAIR(
        "Resume project {STR_VAR_1}?\nKeep its saved progress.\pUsed resources stay spent.\nSave afterward to keep this.$",
        "Retomar projeto {STR_VAR_1}?\nMantém o progresso salvo.\pRecursos gastos não retornam.\nSalve depois para manter.$");
    u32 serial=HelixHistoryCandidate();
    gSpecialVar_Result=0;
    if(!serial) return;
    ConvertIntToDecimalStringN(gStringVar1,serial,STR_CONV_MODE_LEFT_ALIGN,10);
    StringExpandPlaceholders(gStringVar4,(gSpecialVar_0x800A==1?park:resume)[HelixPreferences_LoadLanguage()==1]);
    gSpecialVar_Result=1;
}
void ConfirmHelixInactive(void)
{
    if(gSpecialVar_Result!=1) {HelixHistoryCancel();gSpecialVar_Result=0;return;}
    gSpecialVar_Result=HelixHistoryConfirm(Store(),gSaveCounter,gMain.vblankCounter1)==HELIX_HISTORY_OK;
}
void BufferHelixInactiveResult(void)
{
    static const u8 *const done[2]=PAIR("Project updated.\nSave your game to keep it.$","Projeto atualizado.\nSalve o jogo para manter.$");
    static const u8 *const unavailable[2]=PAIR(
        "No project changed.\nSave first, then try again.\pTo restore, choose an empty\nslot. The companion is needed.$",
        "Nenhum projeto mudou.\nSalve antes de tentar de novo.\pPara retomar, escolha vaga\nlivre. O agente deve estar pronto.$");
    StringCopy(gStringVar4,(gSpecialVar_Result==1?done:unavailable)[HelixPreferences_LoadLanguage()==1]);
}
