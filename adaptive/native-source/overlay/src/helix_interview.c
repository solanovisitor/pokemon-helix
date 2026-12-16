#include "global.h"
#include <stddef.h>
#include "helix_interview.h"
#include "helix_lab_items.h"
#include "helix_region.h"
#include "helix_settings.h"
#include "helix_signal.h"
#include "pokemon.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"

STATIC_ASSERT(sizeof(gSaveBlock3Ptr->helixInterview) == 4, HelixInterviewRecordSize);
STATIC_ASSERT(sizeof(struct SaveBlock3) <= 1624, HelixInterviewSaveBudget);
const volatile u16 gHelixInterviewSaveLayout[4] = {
    1, offsetof(struct SaveBlock3, helixInterview), 4, sizeof(struct SaveBlock3)
};
EWRAM_DATA struct HelixInterviewView gHelixInterviewView = {0};
// A native menu owns one input at a time. This RAM snapshot is never a host
// effect packet and is discarded on exit/reset. Host instance IDs live off-ROM.
static EWRAM_DATA struct {
    u16 menu, raw, region, medium, reader;
    u8 record[4], trainer[4], namespace[12], genesis[52];
    struct BoxPokemon mon;
} sQuestion = {0};

static u16 Plan(void)
{
    const u8 *b = (const u8 *)&gSaveBlock3Ptr->helixInterview;
    if (gHelixInterviewSaveLayout[0] != 1) return 0xFFFF;
    if (!(b[0] | b[1] | b[2] | b[3])) return 0;
    if (gSaveBlock3Ptr->helixInterview.signature != HELIX_INTERVIEW_SIGNATURE
        || b[2] < 1 || b[2] > 2 || b[3] != (b[2] ^ 0xFF)) return 0xFFFF;
    return b[2];
}
static u16 Location(void)
{
    s16 x, y;
    if (gSaveBlock1Ptr->location.mapGroup != 75) return 0;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    if (gSaveBlock1Ptr->location.mapNum == 0 && x == 27 && y == 21) return 1;
    if (gSaveBlock1Ptr->location.mapNum == 2 && x == 11 && y == 12) return 2;
    return 0;
}
void GetHelixInterviewState(void)
{
    gHelixInterviewView.choice = Plan();
    gSpecialVar_Result = gHelixInterviewView.choice;
}
void ClearHelixInterviewQuestion(void)
{
    memset(&sQuestion, 0, sizeof(sQuestion));
    gHelixInterviewView.pending = 0;
}

#define INTERVIEW_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sInterviewPages[][2] = {
    INTERVIEW_PAIR("ADA: Which water should we test?\nYou can change your mind later!$", "ADA: Qual água vamos testar?\nPode mudar de ideia depois!$"),
    INTERVIEW_PAIR("MIRA: You chose still water.\nShall we try it?$", "MIRA: Você escolheu água parada.\nVamos testar?$"),
    INTERVIEW_PAIR("MIRA: You chose flowing water.\nShall we try it?$", "MIRA: Você escolheu água corrente.\nVamos testar?$"),
    INTERVIEW_PAIR("Got it! Tell MIRA when you're ready.\nYour test sample is still in your BAG.$", "Combinado! Fale com MIRA depois.\nA amostra ainda está na MOCHILA.$"),
    INTERVIEW_PAIR("I can't read these notes right now.\nYour items are safe.$", "Não consigo ler estas notas agora.\nSeus itens estão guardados.$"),
};
void BufferHelixInterviewText(void)
{
    u16 page = gSpecialVar_0x8005;
    GetHelixInterviewState();
    if (page == 1) page = Plan() == 2 ? 2 : 1;
    if (Plan() == 0xFFFF || page >= ARRAY_COUNT(sInterviewPages)) page = 4;
    gHelixInterviewView.phase = page;
    StringCopy(gStringVar4, sInterviewPages[page][gHelixSettingsView.language == 1]);
}
#define INTERVIEW_OPTION(s) {COMPOUND_STRING(s), {NULL}}
static const struct MenuAction sInterestEn[] = {INTERVIEW_OPTION("Still water"), INTERVIEW_OPTION("Flowing water"), INTERVIEW_OPTION("Maybe later")};
static const struct MenuAction sInterestPt[] = {INTERVIEW_OPTION("Água parada"), INTERVIEW_OPTION("Água corrente"), INTERVIEW_OPTION("Mais tarde")};
static const struct MenuAction sPlanEn[] = {INTERVIEW_OPTION("Use my plan"), INTERVIEW_OPTION("Compare again"), INTERVIEW_OPTION("Leave now")};
static const struct MenuAction sPlanPt[] = {INTERVIEW_OPTION("Usar meu plano"), INTERVIEW_OPTION("Comparar de novo"), INTERVIEW_OPTION("Sair agora")};

void AskHelixInterviewQuestion(void)
{
    u16 menu = gSpecialVar_0x8007, pt = gHelixSettingsView.language == 1, task;
    ClearHelixInterviewQuestion();
    GetHelixLabItemsState();
    GetHelixRegionState();
    gSpecialVar_Result = 0;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS) return;
    if ((menu != 1 && menu != 2) || Location() != menu || Plan() == 0xFFFF
        || (menu == 2 && !Plan()) || gHelixRegionView.state != 15
        || gHelixLabItemsView.stage < 1 || gHelixLabItemsView.stage > 2
        || (menu == 2 && gHelixLabItemsView.stage != 2)
        || !gHelixLabItemsView.reader || !gHelixLabItemsView.medium
        || HelixSignalInspect(&sQuestion.mon) != HELIX_SIGNAL_READY) return;
    sQuestion.menu = menu;
    sQuestion.raw = gHelixLabItemsView.raw;
    sQuestion.region = gHelixRegionView.raw;
    sQuestion.medium = gHelixLabItemsView.medium;
    sQuestion.reader = gHelixLabItemsView.reader;
    memcpy(sQuestion.record, &gSaveBlock3Ptr->helixInterview, 4);
    memcpy(sQuestion.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    memcpy(sQuestion.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    memcpy(sQuestion.genesis, gSaveBlock1Ptr->filler1, 52);
    gHelixInterviewView.menu = menu;
    gHelixInterviewView.pending = 1;
    gHelixInterviewView.result = 0;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0,
        menu == 1 ? (pt ? sInterestPt : sInterestEn) : (pt ? sPlanPt : sPlanEn), 3);
    gSpecialVar_Result = 99; // Caller may waitstate only when presentation exists.
}

void CommitHelixInterviewChoice(void)
{
    u16 choice = gSpecialVar_0x8006, menu = sQuestion.menu;
    struct BoxPokemon mon;
    GetHelixLabItemsState();
    GetHelixRegionState();
    gSpecialVar_Result = 0;
    gHelixInterviewView.result = 0;
    if (!gHelixInterviewView.pending || choice > 1 || Location() != menu
        || Plan() == 0xFFFF || sQuestion.raw != gHelixLabItemsView.raw
        || sQuestion.region != gHelixRegionView.raw || gHelixRegionView.state != 15
        || sQuestion.medium != gHelixLabItemsView.medium || !gHelixLabItemsView.medium
        || sQuestion.reader != gHelixLabItemsView.reader || !gHelixLabItemsView.reader
        || memcmp(sQuestion.record, &gSaveBlock3Ptr->helixInterview, 4)
        || memcmp(sQuestion.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        || memcmp(sQuestion.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12)
        || memcmp(sQuestion.genesis, gSaveBlock1Ptr->filler1, 52)
        || HelixSignalInspect(&mon) != HELIX_SIGNAL_READY
        || memcmp(&mon, &sQuestion.mon, sizeof(mon))) goto done;
    if (menu == 1)
    {
        // Reuse the consultation action; no yield between it and the intention.
        gSpecialVar_0x8006 = 2;
        CommitHelixLabItemsAction();
        if (gSpecialVar_Result != 1) goto done;
        gSaveBlock3Ptr->helixInterview.signature = HELIX_INTERVIEW_SIGNATURE;
        gSaveBlock3Ptr->helixInterview.choice = choice + 1;
        gSaveBlock3Ptr->helixInterview.complement = (choice + 1) ^ 0xFF;
        gSpecialVar_Result = 1;
    }
    else if (menu == 2 && choice == 0 && Plan() >= 1 && Plan() <= 2)
    {
        gSpecialVar_0x8006 = Plan() + 2;
        CommitHelixLabItemsAction(); // Existing validated condition preparation.
    }
    else if (menu == 2 && choice == 1) gSpecialVar_Result = 2;
done:
    gHelixInterviewView.result = gSpecialVar_Result;
    ClearHelixInterviewQuestion();
    gHelixInterviewView.choice = Plan();
}
