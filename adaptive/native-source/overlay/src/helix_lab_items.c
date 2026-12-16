#include "global.h"
#include <stddef.h>
#include "helix_lab_items.h"
#include "helix_signal.h"
#include "helix_region.h"
#include "helix_settings.h"
#include "helix_indicator_model.h"
#include "pokemon.h"
#include "main.h"
#include "task.h"
#include "script.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "item.h"
#include "script_menu.h"
#include "string_util.h"
#include "constants/items.h"
#include "constants/species.h"

const u32 gHelixLabItemsSaveLayout[4] = {offsetof(struct SaveBlock1, flags), 0x40, 2, 2};
const u16 gHelixLabItemsDescriptor[8] = {1, 0x7000, 0xFF00, 0x40, 16, 2, ITEM_HELIX_READER, ITEM_HELIX_MEDIUM};
EWRAM_DATA struct HelixLabItemsView gHelixLabItemsView = {0};
EWRAM_DATA u16 gHelixLabNativeLastResult = 0;
static EWRAM_DATA u16 sLabPreparedRaw = 0;
static EWRAM_DATA u16 sLabPreparedRecipe = 0;
static EWRAM_DATA struct BoxPokemon sLabPreparedMon = {0};
STATIC_ASSERT(sizeof(struct HelixLabItemsView) == 24, HelixLabItemsViewSize);
#define LAB_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sLabPages[][2] = {
    LAB_PAIR("MIRA: Want to try a little test?\nOur model compares two kinds of water.\pTake this reader and test sample?\nYou won't need a POKé BALL.$", "MIRA: Vamos fazer um teste?\nNosso modelo compara tipos de água.\pQuer um leitor e uma amostra?\nNão precisa de POKé BOLA.$"),
    LAB_PAIR("First, visit both trail markers\nwith your partner.\pThen come back and tell me\nwhere the water was calm.$", "Primeiro, visite as duas placas\nna trilha com seu parceiro.\pVolte e me conte onde a água\nficou calma.$"),
    LAB_PAIR("You got a reader and a test sample!\nThe sample is called Nanomon Medium.\pFind ADA on the village's east side.\nYou can use the reader again later.$", "Você ganhou um leitor e uma amostra!\nA amostra se chama Meio Nanomon.\pFale com ADA, no leste da vila.\nO leitor pode ser usado de novo.$"),
    LAB_PAIR("Your BAG needs a little more room.\pCheck ITEMS and KEY ITEMS,\nthen come back!$", "Sua MOCHILA precisa de espaço.\pVeja ITENS e ITENS CHAVE\ne volte aqui!$"),
    LAB_PAIR("ADA: I water the little plants here.\nCalm water makes the job easier!\pMIRA looks for changes in the water.\nWe can help each other.$", "ADA: Eu rego as plantinhas daqui.\nCom água calma, fica mais fácil!\pMIRA observa mudanças na água.\nUma pode ajudar a outra.$"),
    LAB_PAIR("ADA has an idea for our test.\pGo talk to her in the village,\nthen come back!$", "ADA tem uma ideia para o teste.\pFale com ela na vila\ne depois volte aqui!$"),
    LAB_PAIR("Let's try a test with our reader!\nIt works without the internet.\pChoose still or flowing water.$", "Vamos testar com o leitor!\nEle funciona sem internet.\pEscolha água parada ou corrente.$"),
    LAB_PAIR("Our model uses still water.\pWill the signal stay nearly the same\nor change a lot?$", "O modelo usa água parada.\pO sinal vai mudar pouco\nou vai mudar muito?$"),
    LAB_PAIR("Our model uses flowing water.\pWill the signal stay nearly the same\nor change a lot?$", "O modelo usa água corrente.\pO sinal vai mudar pouco\nou vai mudar muito?$"),
    LAB_PAIR("This uses one Nanomon Medium.\nYou keep your reader and partner.\pA wrong guess costs nothing extra.\nReady to try our practice test?$", "Vamos usar um Meio Nanomon.\nVocê fica com o leitor e o parceiro.\pErrar o palpite não custa mais.\nVamos fazer este teste de treino?$"),
    LAB_PAIR("Getting the test ready...\nPress B to stop and keep your sample.$", "Preparando o teste...\nAperte B para parar e guardar tudo.$"),
    LAB_PAIR("The test didn't finish.\nYou still have your sample.\pCheck your partner and kit,\nthen come back when you're ready.$", "O teste não terminou.\nSua amostra continua com você.\pConfira seu parceiro e o kit.\nDepois, vamos tentar de novo!$"),
    LAB_PAIR("That's okay! We haven't used\nyour sample. Come back anytime.$", "Tudo bem! Sua amostra não foi usada.\nVolte quando quiser!$"),
    LAB_PAIR("Bring your healthy partner,\nyour reader and one test sample.\pYou've already received this kit.$", "Traga seu parceiro com saúde,\no leitor e uma amostra.\pVocê já recebeu este kit.$"),
    LAB_PAIR("Still water: little changed!\nADA can use this for her plants.\pOur model tried three inputs:\n0, 50, 100 gave 10, 11, 13.\pWith no input, the reading is 10.\nThat's our control for comparison.\pMiddle: 11. Spread: 13 minus 10 = 3.\nA small spread means little change.$", "Água parada: pouca mudança!\nIsso ajuda ADA com as plantinhas.\pNosso modelo usou três entradas:\n0, 50, 100 deram 10, 11, 13.\pSem entrada, o valor é 10.\nÉ o controle para comparar.\pMeio: 11. Faixa: 13 menos 10 = 3.\nFaixa pequena, pouca mudança.$"),
    LAB_PAIR("Flowing water: more change!\nMIRA can use it to spot changes.\pOur model tried three inputs:\n450, 500, 550 gave 46, 50, 54.\pWith no input, the reading is 10.\nThat's our control for comparison.\pMiddle: 50. Spread: 54 minus 46 = 8.\nThe bigger spread shows more change.$", "Água corrente: mais mudança!\nMIRA pode notar as mudanças.\pNosso modelo usou três entradas:\n450, 500, 550 deram 46, 50, 54.\pSem entrada, o valor é 10.\nÉ o controle para comparar.\pMeio: 50. Faixa: 54 menos 46 = 8.\nA faixa maior mostra mais mudança.$"),
    LAB_PAIR("You guessed right!\nIt's our pretend model.\pNo DNA was tested or changed.$", "Você acertou!\nÉ nosso modelo fictício.\pNenhum DNA foi testado ou mudado.$"),
    LAB_PAIR("Surprise! The result was different.\nThat's how we learn new things!\pIt's our pretend model.\nNo DNA was tested or changed.$", "Opa! O resultado foi diferente.\nÉ assim que a gente aprende!\pÉ nosso modelo fictício.\nNenhum DNA foi testado ou mudado.$"),
    LAB_PAIR("I can't read these notes right now.\nYour items are safe.$", "Não consigo ler estas notas agora.\nSeus itens estão guardados.$"),
    LAB_PAIR("ADA: The signal hardly changed!\nThat will help me water my plants.\pThanks, you two! MIRA has\nthe results if you want another look.$", "ADA: O sinal mudou bem pouco!\nIsso vai ajudar minhas plantinhas.\pObrigada, vocês dois! MIRA guardou\no resultado para vermos depois.$"),
    LAB_PAIR("ADA: The signal changed a lot!\nMIRA wanted to see that.\pI'll keep using our calm-water guide.\nThanks for helping us both!$", "ADA: O sinal mudou bastante!\nMIRA queria ver isso.\pVou usar nosso guia de água calma.\nObrigada por ajudar nós duas!$"),
    LAB_PAIR("ADA: MIRA has a reader at the post.\pVisit both trail markers\nwith your partner first.$", "ADA: MIRA tem um leitor no posto.\pVisite as duas placas na trilha\ncom seu parceiro primeiro.$"),
};
static u16 LabRaw(void)
{
    const u8 *b = &gSaveBlock1Ptr->flags[HELIX_LAB_ITEMS_FIRST_FLAG / 8];
    return b[0] | (b[1] << 8);
}
static void LabWrite(u16 raw)
{
    gSaveBlock1Ptr->flags[HELIX_LAB_ITEMS_FIRST_FLAG / 8] = raw;
    gSaveBlock1Ptr->flags[HELIX_LAB_ITEMS_FIRST_FLAG / 8 + 1] = raw >> 8;
}
static u16 LabLocation(void)
{
    s16 x, y;
    if (gSaveBlock1Ptr->location.mapGroup != 75) return 0;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    x -= 7; y -= 7;
    if (gSaveBlock1Ptr->location.mapNum == 2 && x == 4 && y == 5) return 1;
    if (gSaveBlock1Ptr->location.mapNum == 0 && x == 20 && y == 14) return 2;
    return 0;
}
void ClearHelixLabItemsPreview(void)
{
    gHelixLabItemsView.prepared = 0;
    gHelixLabItemsView.condition = 0;
    gHelixLabItemsView.prediction = 0;
    gHelixLabItemsView.menu = 0;
    sLabPreparedRaw = 0;
    sLabPreparedRecipe = 0;
    memset(&sLabPreparedMon, 0, sizeof(sLabPreparedMon));
}
void GetHelixLabItemsState(void)
{
    struct BoxPokemon mon;
    u16 raw = LabRaw(), condition = (raw >> 2) & 3, prediction = (raw >> 4) & 3;
    u16 species = 0;
    gHelixLabItemsView.raw = raw;
    gHelixLabItemsView.stage = raw == 0 ? 0 : 1;
    if (raw && raw != 0x7001 && raw != 0x7003
        && !((raw & 0xFF43) == 0x7043 && condition >= 1 && condition <= 2
             && prediction >= 1 && prediction <= 2))
        gHelixLabItemsView.stage = 0xFFFF;
    else if (raw & 0x40) gHelixLabItemsView.stage = 3;
    else if (raw == 0x7003) gHelixLabItemsView.stage = 2;
    gHelixLabItemsView.resident = raw && (raw & 2);
    gHelixLabItemsView.inspection = HelixSignalInspect(&mon);
    gHelixLabItemsView.recipe = 0;
    if (gHelixLabItemsView.inspection == HELIX_SIGNAL_READY
        || gHelixLabItemsView.inspection == HELIX_SIGNAL_BOXED
        || gHelixLabItemsView.inspection == HELIX_SIGNAL_FAINTED)
    {
        species = GetBoxMonData(&mon, MON_DATA_SPECIES);
        if (species == SPECIES_HELIX_FOUNDER_ONE) gHelixLabItemsView.recipe = 1;
        if (species == SPECIES_HELIX_FOUNDER_TWO) gHelixLabItemsView.recipe = 2;
    }
    if (gHelixLabItemsView.stage == 3 && gHelixLabItemsView.recipe
        && ((raw >> 7) & 1) + 1 != gHelixLabItemsView.recipe)
        gHelixLabItemsView.stage = 0xFFFF;
    gHelixLabItemsView.reader = CheckBagHasItem(ITEM_HELIX_READER, 1);
    gHelixLabItemsView.medium = CountTotalItemQuantityInBag(ITEM_HELIX_MEDIUM);
    if (gHelixLabItemsView.prepared && (raw != sLabPreparedRaw || LabLocation() != 1
        || gHelixLabItemsView.recipe != sLabPreparedRecipe
        || gHelixLabItemsView.inspection != HELIX_SIGNAL_READY
        || memcmp(&mon, &sLabPreparedMon, sizeof(mon)))) ClearHelixLabItemsPreview();
    if (gHelixLabItemsView.stage == 3)
    {
        gHelixLabItemsView.condition = condition;
        gHelixLabItemsView.prediction = prediction;
    }
    gSpecialVar_Result = gHelixLabItemsView.stage;
}
static bool32 LabReady(void)
{
    GetHelixRegionState();
    return gHelixRegionView.state == 15 && gHelixLabItemsView.reader
        && gHelixLabItemsView.medium && gHelixLabItemsView.recipe
        && gHelixLabItemsView.inspection == HELIX_SIGNAL_READY;
}
bool32 HelixLabItemsValidateRequest(u16 raw, u16 condition, u16 prediction)
{
    GetHelixLabItemsState();
    return gHelixLabItemsView.stage == 2 && raw == 0x7003
        && raw == sLabPreparedRaw && raw == gHelixLabItemsView.raw
        && condition >= 1 && condition <= 2 && prediction >= 1 && prediction <= 2
        && gHelixLabItemsView.prepared == 2 && condition == gHelixLabItemsView.condition
        && prediction == gHelixLabItemsView.prediction && LabLocation() == 1 && LabReady();
}
bool32 HelixLabItemsApplyResult(u16 raw, u16 condition, u16 prediction, u16 result)
{
    u16 next;
    if (result != condition || !HelixLabItemsValidateRequest(raw, condition, prediction)) return FALSE;
    next = 0x7043 | (condition << 2) | (prediction << 4) | ((sLabPreparedRecipe - 1) << 7);
    // Single synchronous native operation: no script/frame/save yield in between.
    // RemoveBagItem is atomic on insufficient quantity; result is receipt-only.
    if (!RemoveBagItem(ITEM_HELIX_MEDIUM, 1)) return FALSE;
    LabWrite(next);
    ClearHelixLabItemsPreview();
    GetHelixLabItemsState();
    return TRUE;
}
// 1 kit, 2 resident, 3/4 condition, 5/6 prediction. Never grants another kit.
void CommitHelixLabItemsAction(void)
{
    u16 action = gSpecialVar_0x8006;
    GetHelixLabItemsState();
    gSpecialVar_Result = 0;
    if (gHelixLabItemsView.stage == 0xFFFF) return;
    if (action == 1)
    {
        struct ItemSlot items[BAG_ITEMS_COUNT], keys[BAG_KEYITEMS_COUNT];
        if (LabLocation() != 1 || gHelixLabItemsView.stage != 0) return;
        GetHelixRegionState();
        gSpecialVar_Result = 0;
        if (gHelixRegionView.state != 15 || !CheckBagHasSpace(ITEM_HELIX_READER, 1)
            || !CheckBagHasSpace(ITEM_HELIX_MEDIUM, 1)) return;
        // Save encrypted pocket bytes, preserving encryption key and order exactly.
        memcpy(items, gSaveBlock1Ptr->bag.items, sizeof(items));
        memcpy(keys, gSaveBlock1Ptr->bag.keyItems, sizeof(keys));
        if (!AddBagItem(ITEM_HELIX_READER, 1) || !AddBagItem(ITEM_HELIX_MEDIUM, 1))
        {
            memcpy(gSaveBlock1Ptr->bag.items, items, sizeof(items));
            memcpy(gSaveBlock1Ptr->bag.keyItems, keys, sizeof(keys));
            return;
        }
        LabWrite(0x7001);
    }
    else if (action == 2)
    {
        if (LabLocation() != 2 || !gHelixLabItemsView.stage) return;
        if (gHelixLabItemsView.stage == 1) LabWrite(0x7003);
    }
    else if (action == 3 || action == 4)
    {
        ClearHelixLabItemsPreview();
        if (LabLocation() != 1 || gHelixLabItemsView.stage != 2 || !LabReady()) goto refused;
        sLabPreparedRaw = LabRaw();
        sLabPreparedRecipe = gHelixLabItemsView.recipe;
        if (HelixSignalInspect(&sLabPreparedMon) != HELIX_SIGNAL_READY) goto refused;
        gHelixLabItemsView.condition = action - 2;
        gHelixLabItemsView.prepared = 1;
    }
    else if (action == 5 || action == 6)
    {
        if (LabLocation() != 1 || gHelixLabItemsView.prepared != 1 || !LabReady()) goto refused;
        gHelixLabItemsView.prediction = action - 4;
        gHelixLabItemsView.prepared = 2;
    }
    else return;
    GetHelixLabItemsState();
    gSpecialVar_Result = 1;
    return;
refused:
    ClearHelixLabItemsPreview();
    gSpecialVar_Result = 0;
}
void BufferHelixLabItemsText(void)
{
    u16 page = gSpecialVar_0x8005, pt = gHelixSettingsView.language == 1;
    GetHelixLabItemsState();
    gHelixLabItemsView.phase = page;
    if (gHelixLabItemsView.stage == 0xFFFF) page = 18;
    else if (page == 11 && gHelixLabNativeLastResult == 2) page = 12;
    else if (page == 22) page = gHelixLabItemsView.condition == 2 ? 8 : 7;
    else if (page == 23) page = gHelixLabItemsView.stage == 3 ? 13 + gHelixLabItemsView.condition : 18;
    else if (page == 24) page = gHelixLabItemsView.stage == 3
        ? (gHelixLabItemsView.prediction == gHelixLabItemsView.condition ? 16 : 17) : 18;
    else if (page == 25) page = gHelixLabItemsView.stage == 3 ? 18 + gHelixLabItemsView.condition : 21;
    if (page >= ARRAY_COUNT(sLabPages)) page = 18;
    StringCopy(gStringVar4, sLabPages[page][pt]);
}
#define LAB_OPTION(s) {COMPOUND_STRING(s), {NULL}}
static const struct MenuAction sLabConditionEn[] = {LAB_OPTION("Still water"), LAB_OPTION("Flowing water"), LAB_OPTION("Leave now")};
static const struct MenuAction sLabConditionPt[] = {LAB_OPTION("Água parada"), LAB_OPTION("Água corrente"), LAB_OPTION("Sair agora")};
static const struct MenuAction sLabPredictionEn[] = {LAB_OPTION("Little change"), LAB_OPTION("Big change"), LAB_OPTION("Leave now")};
static const struct MenuAction sLabPredictionPt[] = {LAB_OPTION("Muda pouco"), LAB_OPTION("Muda muito"), LAB_OPTION("Sair agora")};
void ShowHelixLabItemsMenu(void)
{
    u16 menu = gSpecialVar_0x8007, pt = gHelixSettingsView.language == 1;
    GetHelixLabItemsState();
    gHelixLabItemsView.menu = menu;
    gSpecialVar_Result = 0xFF;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0,
        menu == 2 ? (pt ? sLabPredictionPt : sLabPredictionEn) : (pt ? sLabConditionPt : sLabConditionEn), 3);
}
const u8 *HelixLabItemsItemName(u16 item)
{
    bool32 pt = gHelixSettingsView.language == 1;
    if (item == ITEM_HELIX_READER) return pt ? COMPOUND_STRING("Leitor Cultura") : COMPOUND_STRING("Culture Reader");
    if (item == ITEM_HELIX_MEDIUM) return pt ? COMPOUND_STRING("Meio Nanomon") : COMPOUND_STRING("Nanomon Medium");
    return NULL;
}
const u8 *HelixLabItemsItemDescription(u16 item)
{
    bool32 pt = gHelixSettingsView.language == 1;
    if (item == ITEM_HELIX_READER)
        return pt ? COMPOUND_STRING("Leitor reutilizável.\nUse com MIRA no\nposto de pesquisa.")
                  : COMPOUND_STRING("Reusable reader.\nUse with MIRA at\nthe research post.");
    if (item == ITEM_HELIX_MEDIUM)
        return pt ? COMPOUND_STRING("Amostra de treino.\nMIRA usa uma para\num teste no posto.")
                  : COMPOUND_STRING("Practice sample.\nMIRA uses one for\na test at the post.");
    return NULL;
}

// Native offline execution. The retained LAB1 host channel is not consulted.
// Ninety frames are an explicit preparation/cancellation window, not compute time.
#define HELIX_LAB_NATIVE_PREPARE_FRAMES 90
static EWRAM_DATA struct
{
    u16 raw, condition, prediction;
    u8 trainerId[4];
    u8 namespace[12];
    u8 genesis[52];
} sLabNativeContext = {0};

static bool32 NativeLabContextMatches(void)
{
    return memcmp(sLabNativeContext.trainerId, gSaveBlock2Ptr->playerTrainerId, 4) == 0
        && memcmp(sLabNativeContext.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12) == 0
        && memcmp(sLabNativeContext.genesis, gSaveBlock1Ptr->filler1, 52) == 0
        && HelixLabItemsValidateRequest(sLabNativeContext.raw,
                                       sLabNativeContext.condition,
                                       sLabNativeContext.prediction);
}

static void FinishNativeLab(u8 taskId, u16 code)
{
    gHelixLabNativeLastResult = code; // 1 applied, 2 cancelled, 3 stale, 4 model error, 5 no task.
    gSpecialVar_Result = code == 1;
    memset(&sLabNativeContext, 0, sizeof(sLabNativeContext));
    DestroyTask(taskId);
    ScriptContext_Enable();
}

static void Task_HelixLabNativeSimulation(u8 taskId)
{
    struct HelixIndicatorAssayResult result;
    // Cancellation wins even on the final preparation frame.
    if (JOY_NEW(B_BUTTON)) { FinishNativeLab(taskId, 2); return; }
    if (!NativeLabContextMatches()) { FinishNativeLab(taskId, 3); return; }
    if (++gTasks[taskId].data[0] < HELIX_LAB_NATIVE_PREPARE_FRAMES) return;
    if (!HelixIndicatorAssay(sLabNativeContext.condition, sLabNativeContext.prediction, &result)
        || result.result != sLabNativeContext.condition
        || result.signal != (result.result == 1 ? 11 : 50)
        || result.span != (result.result == 1 ? 3 : 8) || result.control != 10)
    { FinishNativeLab(taskId, 4); return; }
    // Pure bounded integer evaluation above performs no yielding, networking or RNG.
    // Consumption and the unchanged v17 receipt still share one synchronous handler.
    if (!NativeLabContextMatches()
        || !HelixLabItemsApplyResult(sLabNativeContext.raw, sLabNativeContext.condition,
                                    sLabNativeContext.prediction, result.result))
    { FinishNativeLab(taskId, 3); return; }
    FinishNativeLab(taskId, 1);
}

void StartHelixLabNativeSimulation(void)
{
    u8 taskId;
    gSpecialVar_Result = 0;
    if (FuncIsActiveTask(Task_HelixLabNativeSimulation)) return;
    gHelixLabNativeLastResult = 3;
    if (!HelixLabItemsValidateRequest(gHelixLabItemsView.raw,
                                     gHelixLabItemsView.condition,
                                     gHelixLabItemsView.prediction))
    { gSpecialVar_Result = 0; return; }
    for (taskId = 0; taskId < NUM_TASKS && gTasks[taskId].isActive; taskId++);
    if (taskId == NUM_TASKS)
    { gHelixLabNativeLastResult = 5; gSpecialVar_Result = 0; return; }
    sLabNativeContext.raw = gHelixLabItemsView.raw;
    sLabNativeContext.condition = gHelixLabItemsView.condition;
    sLabNativeContext.prediction = gHelixLabItemsView.prediction;
    memcpy(sLabNativeContext.trainerId, gSaveBlock2Ptr->playerTrainerId, 4);
    memcpy(sLabNativeContext.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    memcpy(sLabNativeContext.genesis, gSaveBlock1Ptr->filler1, 52);
    gHelixLabNativeLastResult = 0;
    CreateTask(Task_HelixLabNativeSimulation, 8);
    gSpecialVar_Result = 99; // Event script may now waitstate; refusal never waits.
}
