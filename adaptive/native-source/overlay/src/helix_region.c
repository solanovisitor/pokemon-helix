#include "global.h"
#include <stddef.h>
#include "helix_region.h"
#include "helix_signal.h"
#include "helix_genesis.h"
#include "helix_settings.h"
#include "pokemon.h"
#include "event_data.h"
#include "string_util.h"
#include "text.h"
#include "constants/ai_bridge.h"
#include "constants/species.h"

// One previously unclaimed Emerald variable. All old identity/XP/quest records
// remain in place. Unknown nonzero values fail closed and are never rewritten.
#define FIELD_MAGIC 0x5200
#define FIELD_INVALID 0xFFFF
const u32 gHelixRegionSaveLayout[4] = {offsetof(struct SaveBlock1, vars), VAR_HELIX_FIELD_RESEARCH, 2, 1};
// Additive, explicitly recognized states; the original research low bits stay.
const u16 gHelixUtilityDescriptor[5] = {1, 0x521F, 0x523F, 0x525F, 6};
// Version 1 keeps the six-field utility view prefix; care is u16 at offset 12.
const u16 gHelixCareDescriptor[7] = {1, 0x527F, 0x529F, 0x52BF, 0x52DF, 8, 9};
EWRAM_DATA struct HelixRegionView gHelixRegionView = {0};

#define FIELD_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sFieldPages[][2] = {
    FIELD_PAIR("There's a village nearby.\nThe trail leads to a research post.\pWant to walk there with me?$", "Há uma vila aqui perto.\nA trilha leva ao posto de pesquisa.\pQuer ir comigo?$"),
    FIELD_PAIR("The path leads back to OLDALE.\nWalk back with me?$", "O caminho volta para OLDALE.\nVamos caminhar de volta?$"),
    FIELD_PAIR("Let's try a new question!\nWhere does water stay calmer?\pTry the pool behind the reeds\nand the clearing in the wind.\pReady to start?$", "Vamos fazer uma nova pergunta!\nOnde a água fica mais calma?\pCompare o lago entre os juncos\ncom a clareira ao vento.\pVamos começar?$"),
    FIELD_PAIR("Find both markers on the trail.\nUse the same tray at each one.\pTry the pool and the clearing.\nThen bring your notes here.$", "Ache os dois marcos na trilha.\nUse a mesma bandeja nos dois.\pTeste o lago e a clareira.\nDepois traga suas notas aqui.$"),
    FIELD_PAIR("Tall reeds shelter this pool.\nTry the water tray together?$", "Juncos altos abrigam este lago.\nTestar a bandeja de água juntos?$"),
    FIELD_PAIR("Wind crosses this open clearing.\nTry the water tray together?$", "O vento cruza esta clareira.\nTestar a bandeja de água juntos?$"),
    FIELD_PAIR("{STR_VAR_1} steps closer.\nYou both watch the water.$", "{STR_VAR_1} se aproxima.\nVocês observam a água juntos.$"),
    FIELD_PAIR("The reeds block the wind.\nThe water and tray stay still.\pWrite down what you saw?$", "Os juncos barram o vento.\nA água e a bandeja ficam paradas.\pAnotar o que você viu?$"),
    FIELD_PAIR("The wind makes ripples here.\nYour companion steadies the tray.\pWrite down what you saw?$", "O vento faz ondas na água.\nSeu parceiro firma a bandeja.\pAnotar o que você viu?$"),
    FIELD_PAIR("You wrote it in your notes!\nCome back whenever you like.$", "Você anotou o que viu!\nVolte quando quiser.$"),
    FIELD_PAIR("Same tray. Same companion.\nOnly the surroundings changed.\pWas the sheltered water calmer?$", "Mesma bandeja. Mesmo companheiro.\nSó o ambiente mudou.\pA água abrigada ficou mais calma?$"),
    FIELD_PAIR("Look at both notes again.\nThe wind made ripples.\pRipples alone don't show a current.\nThe sheltered tray stayed still.\pYou can compare both places again.$", "Vamos olhar as duas notas.\nO vento fez pequenas ondas.\pSó as ondas não provam correnteza.\nNo abrigo, a água ficou parada.\pPode comparar os dois lugares.$"),
    FIELD_PAIR("The sheltered tray stayed calm!\nYour companion's DNA stayed the same.\pKeep this finding in your guide?$", "A água da bandeja ficou calma!\nO DNA do seu parceiro não mudou.\pGuardar isso no guia de campo?$"),
    FIELD_PAIR("FIELD GUIDE: Calm by the reeds;\nripples in the clearing.\pRipples alone don't show a current.\nAsk MIRA about her model:\pStill water or flowing water.\nThe test won't change any DNA.$", "GUIA: Água calma perto dos juncos;\npequenas ondas na clareira.\pSó as ondas não provam correnteza.\nPeça a MIRA um teste no modelo:\pÁgua parada ou Água corrente.\nO teste não muda nenhum DNA.$"),
    FIELD_PAIR("Take your time. Your saved notes stay.\nReturn whenever you are ready.$", "Tudo bem. Suas notas salvas ficam.\nVolte quando quiser.$"),
    FIELD_PAIR("Bring your first companion\nso you can try this together.$", "Traga seu primeiro parceiro\npara fazerem isso juntos.$"),
    FIELD_PAIR("We study the trail with our friends.\nEven a small clue can help the village!\pThe research post is north of here.\nFollow the trail to get there.$", "Estudamos a trilha com os parceiros.\nUma pista pode ajudar a vila!\pO posto fica ao norte daqui.\nÉ só seguir a trilha.$"),
    FIELD_PAIR("FIELD VILLAGE - research trail north.\nOLDALE - speak to the southern guide.$", "VILA DE CAMPO - trilha ao norte.\nOLDALE - fale com o guia ao sul.$"),
    FIELD_PAIR("First, help IVO with the blue light\nin LITTLEROOT. Tell him what you find.\pThen come back for a new study!$", "Primeiro, ajude IVO com a luz azul\nem LITTLEROOT. Conte o que descobriu.\pDepois volte para um novo estudo!$"),
    FIELD_PAIR("These field notes cannot be read.\nNothing has been changed.$", "Não foi possível ler estas notas.\nNada foi alterado.$"),
    FIELD_PAIR("Talk to the researcher in the post.\nThey'll help you choose a question.$", "Fale com a pessoa no posto.\nEla ajuda a escolher uma pergunta.$"),
    FIELD_PAIR("You already wrote this down.\nCompare both notes at the post.$", "Você já anotou isso.\nCompare as duas notas no posto.$"),
    FIELD_PAIR("Let's find out where water stays calm!\nVisit both markers on the trail.\pOne is by the reeds.\nThe other is in the windy clearing.$", "Vamos ver onde a água fica calma!\nVisite os dois marcos da trilha.\pUm fica junto aos juncos.\nO outro fica na clareira ao vento.$"),
    FIELD_PAIR("Gusts tip my seedling water tray.\nYour shelter guide could help!\pHelp me choose a sheltered place\nfor our village's watering bench?$", "O vento vira a água das minhas mudas.\nSeu guia de abrigo pode ajudar!\pVamos escolher um lugar abrigado\npara a bancada de rega da vila?$"),
    FIELD_PAIR("The wind tips my seedling tray!\nCan you find a way to shelter it?\pStudy the water at the research post.\nThen bring your field guide here.$", "O vento vira a bandeja das mudas!\nComo podemos protegê-la?\pEstude a água no posto de pesquisa.\nDepois traga seu guia de campo.$"),
    FIELD_PAIR("Try the wall and the leafy hedge.\nBoth block the wind.\pChoose a spot with your companion.\nYou can move the bench later.$", "Teste a parede e a cerca viva.\nAs duas barram o vento.\pEscolha um lugar com seu parceiro.\nPode mover a bancada depois.$"),
    FIELD_PAIR("The house wall blocks the gusts.\nTest this work spot together?$", "A parede da casa barra as rajadas.\nTestar este lugar juntos?$"),
    FIELD_PAIR("The leafy hedge breaks the wind.\nTest this work spot together?$", "A cerca viva reduz o vento.\nTestar este lugar juntos?$"),
    FIELD_PAIR("{STR_VAR_1} steadies the tray.\nThe sheltered water stays calm.$", "{STR_VAR_1} firma a bandeja.\nA água abrigada fica calma.$"),
    FIELD_PAIR("The tray is steady in this shelter.\nSet up the watering bench here?$", "A bandeja fica firme neste abrigo.\nMontar a bancada de rega aqui?$"),
    FIELD_PAIR("This spot shelters the tray, too.\nMove the watering bench here?$", "Aqui também protege a bandeja.\nMover a bancada de rega para cá?$"),
    FIELD_PAIR("The watering bench is by the wall!\nI can tend the seedlings here.\pYour guide and companion helped.\nYou can review the other spot later.$", "A bancada fica junto à parede!\nPosso cuidar das mudas aqui.\pSeu guia e companheiro ajudaram.\nPode rever o outro lugar depois.$"),
    FIELD_PAIR("The watering bench is by the hedge!\nI can tend the seedlings here.\pYour guide and companion helped.\nYou can review the other spot later.$", "A bancada fica junto à cerca viva!\nPosso cuidar das mudas aqui.\pSeu guia e companheiro ajudaram.\nPode rever o outro lugar depois.$"),
    FIELD_PAIR("No change. Our notes and bench stay.\nReturn whenever you want to help.$", "Nada mudou. Notas e bancada ficam.\nVolte quando quiser ajudar.$"),
    FIELD_PAIR("The bench is already here!\nThis spot keeps the tray steady.\pTo move it, try the other marker.$", "A bancada já fica aqui!\nEste lugar mantém a bandeja firme.\pPara movê-la, use o outro marco.$"),
    FIELD_PAIR("Now our seedlings have some shelter!\nYou and your companion helped a lot.\pTry either marker if you want\nto check the bench's spot again.$", "Agora nossas mudas têm um abrigo!\nVocê e seu parceiro ajudaram muito.\pUse um dos marcos se quiser\nrever o lugar da bancada.$"),
    FIELD_PAIR("Talk to the villager by the house.\nThey need a sheltered watering bench.$", "Fale com o morador perto da casa.\nEle precisa de uma bancada abrigada.$"),
    FIELD_PAIR("The bench is ready!\nWant to water the seedlings with us?$", "A bancada está pronta!\nQuer ajudar na primeira rega?$"),
    FIELD_PAIR("Go to the watering bench.\nYour companion can steady the tray.\pWe'll wait until you're ready.$", "Vá até a bancada de rega.\nSeu parceiro pode firmar a bandeja.\pVamos esperar até você querer.$"),
    FIELD_PAIR("{STR_VAR_1} steadies the tray.\nThe water is ready for the seedlings.$", "{STR_VAR_1} firma a bandeja.\nA água está pronta para as mudas.$"),
    FIELD_PAIR("The tray is ready and steady.\nWater the seedlings together now?$", "A bandeja está pronta e firme.\nRegar as mudas juntos agora?$"),
    FIELD_PAIR("You water the seedlings together!\nYour companion holds the tray steady.\pOur first watering is done!\nThe villager is glad you helped.$", "Vocês regam as mudas juntos!\nSeu parceiro firma a bandeja.\pTerminamos a primeira rega!\nO morador agradece a ajuda.$"),
    FIELD_PAIR("No watering yet. The bench stays.\nReturn whenever you want to help.$", "Ainda não regamos. A bancada fica.\nVolte quando quiser ajudar.$"),
    FIELD_PAIR("You already watered these seedlings.\nYour companion helped with the tray.\pTry the other marker to move it.$", "Vocês já regaram estas mudas.\nSeu parceiro ajudou com a bandeja.\pUse outro marco para mover a bancada.$"),
    FIELD_PAIR("Thank you for watering our seedlings!\nI remember your companion's help.\pWe still use the same sheltered bench.\nYou can review it whenever you like.$", "Obrigado por regar nossas mudas!\nLembro da ajuda do seu companheiro.\pUsamos a mesma bancada abrigada.\nPode revê-la quando quiser.$"),
    FIELD_PAIR("This is our sheltered watering bench.\nPrepare the tray with your companion?$", "Esta bancada fica ao abrigo do vento.\nPreparar a bandeja juntos?$"),
    FIELD_PAIR("Our watering bench is already here.\nTalk to the villager about watering.\pThe other marker can move this bench.$", "Nossa bancada de rega já fica aqui.\nFale com o morador sobre a rega.\pO outro marco pode mover a bancada.$"),
};
static const u8 *const sCareNautil[2] = FIELD_PAIR(
    "{STR_VAR_1} steadies the tray.\nIts paddle feet help it keep balance.\pThe water is ready for the seedlings.\nThe tray is ready.$",
    "{STR_VAR_1} firma a bandeja.\nSeus pés de nadadeira dão apoio.\pA água está pronta para as mudas.\nA bandeja está pronta.$");
static const u8 *const sCareFerro[2] = FIELD_PAIR(
    "{STR_VAR_1} steadies the tray.\nIts long legs help it keep balance.\pThe water is ready for the seedlings.\nThe tray is ready.$",
    "{STR_VAR_1} firma a bandeja.\nSuas pernas longas dão apoio.\pA água está pronta para as mudas.\nA bandeja está pronta.$");
static const u8 *const sUtilityNautil[2] = FIELD_PAIR(
    "{STR_VAR_1} steadies the tray.\nIts paddle feet help it keep balance.\pYou try the sheltered spot together.\nThe water stays calm!$",
    "{STR_VAR_1} firma a bandeja.\nSeus pés de nadadeira dão apoio.\pVocês testam este abrigo juntos.\nA água fica calma!$");
static const u8 *const sUtilityFerro[2] = FIELD_PAIR(
    "{STR_VAR_1} steadies the tray.\nIts long legs help it keep balance.\pYou try the sheltered spot together.\nThe water stays calm!$",
    "{STR_VAR_1} firma a bandeja.\nSuas pernas longas dão apoio.\pVocês testam este abrigo juntos.\nA água fica calma!$");
static const u8 *const sFieldNautil[2] = FIELD_PAIR(
    "{STR_VAR_1} steps closer.\nIts paddle feet steady the tray.\pYou watch the water together.$",
    "{STR_VAR_1} se aproxima.\nSeus pés de nadadeira dão apoio.\pVocês observam a água juntos.$");
static const u8 *const sFieldFerro[2] = FIELD_PAIR(
    "{STR_VAR_1} steps closer.\nIts long legs steady the tray.\pYou watch the water together.$",
    "{STR_VAR_1} se aproxima.\nSuas pernas longas firmam a bandeja.\pVocês observam a água juntos.$");
static const u8 *const sFieldBoxed[2] = FIELD_PAIR("Your companion is resting in the PC.\nWithdraw it to study together.$", "Seu companheiro descansa no PC.\nRetire-o para estudarem juntos.$");
static const u8 *const sFieldFainted[2] = FIELD_PAIR("Your companion needs care first.\nRest at the lab or POKéMON CENTER.$", "Seu companheiro precisa de cuidados.\nDescanse no lab ou CENTRO POKéMON.$");
static const u8 *const sFieldMissing[2] = FIELD_PAIR("Your companion isn't in your party\nor PC. Please check at the lab.$", "Seu parceiro não está na equipe\nnem no PC. Confira no laboratório.$");

static u16 FieldState(void)
{
    u16 raw = VarGet(VAR_HELIX_FIELD_RESEARCH);
    switch (raw)
    {
    case 0: return 0;
    case FIELD_MAGIC | 1:
    case FIELD_MAGIC | 3:
    case FIELD_MAGIC | 5:
    case FIELD_MAGIC | 7:
    case FIELD_MAGIC | 15:
    case 0x521F:
    case 0x523F:
    case 0x525F:
    case 0x527F:
    case 0x529F:
    case 0x52BF:
    case 0x52DF: return raw & 15;
    default: return FIELD_INVALID;
    }
}
void GetHelixRegionState(void)
{
    gHelixRegionView.raw = VarGet(VAR_HELIX_FIELD_RESEARCH);
    gHelixRegionView.state = FieldState();
    switch (gHelixRegionView.raw)
    {
    case 0x521F: gHelixRegionView.utility = 1; break;
    case 0x523F:
    case 0x527F:
    case 0x52BF: gHelixRegionView.utility = 2; break;
    case 0x525F:
    case 0x529F:
    case 0x52DF: gHelixRegionView.utility = 3; break;
    default: gHelixRegionView.utility = gHelixRegionView.state == FIELD_INVALID ? FIELD_INVALID : 0; break;
    }
    switch (gHelixRegionView.raw)
    {
    case 0x527F:
    case 0x529F: gHelixRegionView.care = 1; break;
    case 0x52BF:
    case 0x52DF: gHelixRegionView.care = 2; break;
    default: gHelixRegionView.care = gHelixRegionView.state == FIELD_INVALID ? FIELD_INVALID : 0; break;
    }
    gSpecialVar_Result = gHelixRegionView.state;
}
void GetHelixUtilityState(void)
{
    GetHelixRegionState();
    gSpecialVar_Result = gHelixRegionView.utility;
}
void GetHelixCareState(void)
{
    GetHelixRegionState();
    gSpecialVar_Result = gHelixRegionView.care;
}
static u16 InstalledWord(u16 utility, u16 care)
{
    // Opaque allowlisted words, not flags: moving the bench retains its care.
    static const u16 words[3][2] = {{0x523F, 0x525F}, {0x527F, 0x529F}, {0x52BF, 0x52DF}};
    if (utility < 2 || utility > 3 || care > 2) return FIELD_INVALID;
    return words[care][utility - 2];
}
void CheckHelixRegionCompanion(void)
{
    struct BoxPokemon mon;
    u16 ready = HelixSignalInspect(&mon);
    GetHelixRegionState();
    gHelixRegionView.inspection = ready;
    gHelixRegionView.recipe = 0;
    gSpecialVar_0x8009 = 0;
    if (ready == HELIX_SIGNAL_READY || ready == HELIX_SIGNAL_BOXED || ready == HELIX_SIGNAL_FAINTED)
    {
        u16 species = GetBoxMonData(&mon, MON_DATA_SPECIES);
        gSpecialVar_0x8009 = species;
        gHelixRegionView.recipe = species == SPECIES_HELIX_FOUNDER_TWO ? 2 : 1;
    }
    if (gHelixRegionView.state == FIELD_INVALID) ready = 7;
    else if (VarGet(VAR_SIGNAL_QUEST_STATE) != SIGNAL_QUEST_REPORTED) ready = 6;
    gSpecialVar_Result = ready;
}
void CommitHelixRegionAction(void)
{
    u16 state, next, action = gSpecialVar_0x8006;
    CheckHelixRegionCompanion();
    if (gSpecialVar_Result != HELIX_SIGNAL_READY) { gSpecialVar_Result = 0; return; }
    state = FieldState();
    if (action >= 5 && action <= 9)
    {
        u16 utility = gHelixRegionView.utility;
        u16 care = gHelixRegionView.care;
        if (state != 15 || (action != 5 && utility == 0)) { gSpecialVar_Result = 0; return; }
        if (action >= 8)
        {
            if (utility < 2 || (action == 9 && care == 0)) { gSpecialVar_Result = 0; return; }
            if ((action == 8 && care != 0) || (action == 9 && care == 2))
            { gSpecialVar_Result = 2; return; }
            next = InstalledWord(utility, action == 8 ? 1 : 2);
        }
        else next = action == 5 ? 0x521F : InstalledWord(action == 6 ? 2 : 3, care);
        if ((action == 5 && utility != 0) || VarGet(VAR_HELIX_FIELD_RESEARCH) == next)
        { gSpecialVar_Result = 2; return; }
        VarSet(VAR_HELIX_FIELD_RESEARCH, next);
        GetHelixRegionState();
        gSpecialVar_Result = 1;
        return;
    }
    next = state;
    switch (action)
    {
    case 1: if (state == 0) next = 1; break;
    case 2: if (state & 1) next |= 2; break;
    case 3: if (state & 1) next |= 4; break;
    case 4: if (state == 7) next = 15; break;
    default: gSpecialVar_Result = 0; return;
    }
    if (next == state) { gSpecialVar_Result = state == 15 || (state && action == 1) || (state & (action == 2 ? 2 : action == 3 ? 4 : 0)) ? 2 : 0; return; }
    VarSet(VAR_HELIX_FIELD_RESEARCH, FIELD_MAGIC | next);
    GetHelixRegionState();
    gSpecialVar_Result = 1;
}
void BufferHelixRegionText(void)
{
    struct BoxPokemon mon;
    u16 page = gSpecialVar_0x8005;
    u16 language = gHelixSettingsView.language == 1;
    u16 ready;
    const u8 *text;
    CheckHelixRegionCompanion();
    ready = gSpecialVar_Result;
    gHelixRegionView.phase = page;
    text = sFieldPages[page < ARRAY_COUNT(sFieldPages) ? page : 19][language];
    gStringVar1[0] = EOS;
    if (HelixSignalInspect(&mon) == HELIX_SIGNAL_READY)
        GetBoxMonData(&mon, MON_DATA_NICKNAME, gStringVar1);
    if (page == 6) text = gHelixRegionView.recipe == 2 ? sFieldFerro[language] : sFieldNautil[language];
    if (page == 28) text = gHelixRegionView.recipe == 2 ? sUtilityFerro[language] : sUtilityNautil[language];
    if (page == 39) text = gHelixRegionView.recipe == 2 ? sCareFerro[language] : sCareNautil[language];
    if (page == 15)
    {
        if (ready == 7) text = sFieldPages[19][language];
        else if (ready == 6) text = sFieldPages[18][language];
        else if (ready == HELIX_SIGNAL_BOXED) text = sFieldBoxed[language];
        else if (ready == HELIX_SIGNAL_FAINTED) text = sFieldFainted[language];
        else if (ready == HELIX_SIGNAL_MISSING) text = sFieldMissing[language];
    }
    StringExpandPlaceholders(gStringVar4, text);
}
