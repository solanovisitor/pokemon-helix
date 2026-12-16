#include "global.h"
#include <stddef.h>
#include "helix_expansion.h"
#include "helix_signal.h"
#include "helix_settings.h"
#include "pokemon.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "script_menu.h"
#include "string_util.h"
#include "constants/species.h"

// Emerald permanent unused flags, outside temporary/daily reset ranges.
// V1 receipt is append-only and independent of the older sign/care quests.
const u32 gHelixExpansionSaveLayout[4] = {offsetof(struct SaveBlock1, flags), 0x30, 2, 2};
const u16 gHelixExpansionDescriptor[6] = {1, 0x6000, 0xFFC0, 0x30, 16, 2};
EWRAM_DATA struct HelixExpansionView gHelixExpansionView = {0};
static EWRAM_DATA u16 sExpansionPreparedRaw = 0;
STATIC_ASSERT(offsetof(struct HelixExpansionView, recipe) == 18, HelixExpansionRecipeOffset);
#define EXP_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sExpansionPages[][2] = {
    EXP_PAIR("Guide: Quiet Garden is just east.\nWant to walk there with me?$", "Guia: O Jardim da Vazante fica a leste.\nQuer ir comigo?$"),
    EXP_PAIR("Guide: Head back to Shelter Trail?$", "Guia: Voltar à Trilha Abrigo?$"),
    EXP_PAIR("LIA: Leaves reach my seedlings!\nTOM likes to watch the water here.\pWhere should we put a screen\nto catch the leaves?$", "LIA: Folhas chegam às minhas mudas!\nTOM gosta de ver a água daqui.\pOnde colocamos uma tela\npara segurar as folhas?$"),
    EXP_PAIR("LIA: Come back when you wish.\nThe whole garden stays open.$", "LIA: Volte quando quiser.\nO jardim inteiro fica aberto.$"),
    EXP_PAIR("Check the seedling bed to the west\nand the channel entrance to the east.\pYou can start at either one.$", "Veja o canteiro a oeste\ne a entrada do canal a leste.\pPode começar por qualquer um.$"),
    EXP_PAIR("Wet leaves lie beside the seedlings.\nDid the wind or water bring them?\pThese marks don't tell us yet.$", "Há folhas molhadas perto das mudas.\nVieram pelo vento ou pela água?\pSó as marcas não dão a resposta.$"),
    EXP_PAIR("This shallow channel reaches the bed.\nBut is water flowing through it now?\pWe'll need to check.$", "Este canal raso chega ao canteiro.\nMas será que a água corre nele agora?\pPrecisamos conferir.$"),
    EXP_PAIR("TOM: I like watching leaves float here.\nA screen by the bed would hide them.\pAt the entrance, it would leave\nless room to walk through.$", "TOM: Gosto de ver as folhas boiando.\nUma tela no canteiro tapa a vista.\pNa entrada, ela deixa menos\nespaço para passar.$"),
    EXP_PAIR("NAUTIL braces the low tray\nwith its paddle feet.\pFloat one fallen leaf to test?$", "NAUTIL firma a bandeja baixa\ncom seus pés de nadadeira.\pSoltar uma folha para testar?$"),
    EXP_PAIR("FERRO supports the raised tray\nwith its long legs.\pLower one fallen leaf to test?$", "FERRO apoia a bandeja alta\ncom suas pernas longas.\pBaixar uma folha para testar?$"),
    EXP_PAIR("The leaf floats along the channel\nfrom the entrance to the bed!\pNow we know the water carries leaves.$", "A folha segue pela água do canal\nda entrada até o canteiro!\pAgora sabemos: a água leva folhas.$"),
    EXP_PAIR("A screen by the bed catches leaves\nbefore they reach the seedlings.\pIt's easy to walk past, but TOM\ncan't watch the water from here.$", "Uma tela no canteiro segura as folhas\nantes que cheguem às mudas.\pÉ fácil passar, mas TOM não consegue\nmais ver a água daqui.$"),
    EXP_PAIR("The entrance screen catches leaves.\nYou can still see the bed.\pBut everyone must walk around it.$", "Uma tela na entrada segura as folhas\ne deixa a vista do canteiro livre.\pMas todos precisam dar a volta nela.$"),
    EXP_PAIR("The screen is beside the bed!\nLIA: We can still walk right through.\pTOM: I can't watch the leaves here.$", "A tela fica junto ao canteiro!\nLIA: Ainda dá para passar direto.\pTOM: Não consigo ver as folhas daqui.$"),
    EXP_PAIR("The screen is at the entrance!\nTOM: I can still watch the water.\pLIA: We'll walk around the screen.$", "A tela fica na entrada!\nTOM: Ainda consigo ver a água.\pLIA: Vamos dar a volta na tela.$"),
    EXP_PAIR("We'll stop here. Your notes are safe.\nWe haven't put up a screen.$", "Vamos parar. Suas notas ficam.\nAinda não colocamos uma tela.$"),
    EXP_PAIR("Bring your companion here\nand make sure it feels well.\pThen you can try the test together.$", "Traga seu parceiro até aqui\ne veja se ele está bem.\pDepois vocês podem testar juntos.$"),
    EXP_PAIR("Check both clues by the water.\nThen come back to the test board.$", "Veja as duas pistas perto da água.\nDepois volte ao quadro de teste.$"),
    EXP_PAIR("Test the channel together\nbefore placing a screen.$", "Testem o canal juntos\nantes de colocar uma tela.$"),
    EXP_PAIR("These notes cannot be read.\nNothing has been changed.$", "Não foi possível ler as notas.\nNada foi alterado.$"),
    EXP_PAIR("Talk to LIA to hear what's wrong.\nYou can explore the garden anytime.$", "Fale com LIA para saber o que houve.\nPode explorar o jardim quando quiser.$"),
    EXP_PAIR("You checked both clues!\nBring your friend to the test board.$", "Você conferiu as duas pistas!\nLeve seu parceiro ao quadro de teste.$"),
};
static u16 ExpansionRaw(void)
{
    const u8 *b = &gSaveBlock1Ptr->flags[6];
    return b[0] | (b[1] << 8);
}
static u16 ExpansionLocation(void)
{
    s16 x, y;
    if (gSaveBlock1Ptr->location.mapGroup != 75 || gSaveBlock1Ptr->location.mapNum != 3) return 0;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    x -= 7; y -= 7;
    if (x == 7 && y == 14) return 1; // LIA
    if (x == 5 && y == 11) return 2; // bed clue
    if (x == 15 && y == 5) return 3; // mouth clue
    if (x == 10 && y == 10) return 4; // test board
    if (x == 15 && y == 8) return 5; // TOM
    return 0;
}
void ClearHelixExpansionPreview(void)
{
    gHelixExpansionView.prepared = 0;
    gHelixExpansionView.menu = 0;
    sExpansionPreparedRaw = 0;
}
void GetHelixExpansionState(void)
{
    struct BoxPokemon copy;
    u16 raw = ExpansionRaw(), species = 0;
    gHelixExpansionView.raw = raw;
    gHelixExpansionView.clues = raw & 3;
    gHelixExpansionView.method = (raw >> 2) & 3;
    gHelixExpansionView.resolution = (raw >> 4) & 3;
    gHelixExpansionView.stage = raw ? 1 : 0;
    if (raw && ((raw & 0xFFC0) != 0x6000
        || gHelixExpansionView.method == 3 || gHelixExpansionView.resolution == 3
        || (gHelixExpansionView.method && gHelixExpansionView.clues != 3)
        || (gHelixExpansionView.resolution && !gHelixExpansionView.method)))
        gHelixExpansionView.stage = 0xFFFF;
    else if (gHelixExpansionView.resolution) gHelixExpansionView.stage = 3;
    else if (gHelixExpansionView.method) gHelixExpansionView.stage = 2;
    gHelixExpansionView.inspection = HelixSignalInspect(&copy);
    gHelixExpansionView.recipe = 0;
    if (gHelixExpansionView.inspection == HELIX_SIGNAL_READY
        || gHelixExpansionView.inspection == HELIX_SIGNAL_BOXED
        || gHelixExpansionView.inspection == HELIX_SIGNAL_FAINTED)
    {
        species = GetBoxMonData(&copy, MON_DATA_SPECIES);
        if (species == SPECIES_HELIX_FOUNDER_ONE) gHelixExpansionView.recipe = 1;
        else if (species == SPECIES_HELIX_FOUNDER_TWO) gHelixExpansionView.recipe = 2;
        else gHelixExpansionView.inspection = HELIX_SIGNAL_INVALID;
    }
    if (gHelixExpansionView.method && gHelixExpansionView.recipe
        && gHelixExpansionView.method != gHelixExpansionView.recipe)
        gHelixExpansionView.stage = 0xFFFF;
    if (gHelixExpansionView.prepared && (ExpansionLocation() != 4
        || gHelixExpansionView.stage != 1 || raw != sExpansionPreparedRaw
        || gHelixExpansionView.prepared != gHelixExpansionView.recipe
        || gHelixExpansionView.inspection != HELIX_SIGNAL_READY)) ClearHelixExpansionPreview();
    gSpecialVar_0x8008 = gHelixExpansionView.clues;
    gSpecialVar_0x8009 = species;
    gSpecialVar_0x800A = gHelixExpansionView.inspection;
    gSpecialVar_Result = gHelixExpansionView.stage;
}
void GetHelixExpansionLayout(void)
{
    GetHelixExpansionState();
    gSpecialVar_Result = gHelixExpansionView.stage == 3 ? gHelixExpansionView.resolution : 0;
}
// Action 1 accept; 2/3 clues; 4 prepare; 5 observe; 6 bed; 7 mouth.
void CommitHelixExpansionAction(void)
{
    u16 action = gSpecialVar_0x8006, location = ExpansionLocation(), next;
    GetHelixExpansionState();
    gSpecialVar_Result = 0;
    next = gHelixExpansionView.raw;
    if (gHelixExpansionView.stage == 0xFFFF) goto refused;
    if (action == 1)
    {
        if (location != 1) goto refused;
        if (!next) next = 0x6000;
    }
    else if (action == 2 || action == 3)
    {
        if (location != action) goto refused;
        if (gHelixExpansionView.stage == 1) next |= 1 << (action - 2);
    }
    else if (action >= 4 && action <= 7)
    {
        if (location != 4 || !gHelixExpansionView.stage) goto refused;
        if (action >= 6 && gHelixExpansionView.resolution == action - 5)
        { ClearHelixExpansionPreview(); gSpecialVar_Result = 2; return; }
        if (gHelixExpansionView.inspection != HELIX_SIGNAL_READY || !gHelixExpansionView.recipe) goto refused;
        if (action <= 5)
        {
            if (gHelixExpansionView.stage != 1 || gHelixExpansionView.clues != 3) goto refused;
            if (action == 4)
            {
                sExpansionPreparedRaw = next;
                gHelixExpansionView.prepared = gHelixExpansionView.recipe;
                gSpecialVar_Result = 1;
                return;
            }
            if (gHelixExpansionView.prepared != gHelixExpansionView.recipe || sExpansionPreparedRaw != next) goto refused;
            next |= gHelixExpansionView.recipe << 2;
        }
        else
        {
            if (gHelixExpansionView.stage != 2) goto refused;
            next |= (action - 5) << 4;
        }
    }
    else goto refused;
    ClearHelixExpansionPreview();
    if (next == gHelixExpansionView.raw) { gSpecialVar_Result = 2; return; }
    gSaveBlock1Ptr->flags[6] = next;
    gSaveBlock1Ptr->flags[7] = next >> 8;
    GetHelixExpansionState();
    gSpecialVar_Result = 1;
    return;
refused:
    ClearHelixExpansionPreview();
}
static void ExpansionAppend(const u8 *text)
{
    StringAppend(gStringVar4, COMPOUND_STRING("\p"));
    StringAppend(gStringVar4, text);
}
// 22 notes; 23 preparation; 24 retained result; all other pages table above.
void BufferHelixExpansionText(void)
{
    u16 page = gSpecialVar_0x8005, pt = gHelixSettingsView.language == 1;
    GetHelixExpansionState();
    gHelixExpansionView.phase = page;
    if (gHelixExpansionView.stage == 0xFFFF) page = 19;
    if (page == 22)
    {
        ClearHelixExpansionPreview();
        StringCopy(gStringVar4, pt ? COMPOUND_STRING("JARDIM DA VAZANTE$") : COMPOUND_STRING("QUIET GARDEN$"));
        if (!gHelixExpansionView.stage) { ExpansionAppend(sExpansionPages[20][pt]); return; }
        if (gHelixExpansionView.clues & 1) ExpansionAppend(sExpansionPages[5][pt]);
        if (gHelixExpansionView.clues & 2) ExpansionAppend(sExpansionPages[6][pt]);
        if (gHelixExpansionView.method) ExpansionAppend(sExpansionPages[10][pt]);
        if (gHelixExpansionView.resolution) ExpansionAppend(sExpansionPages[12 + gHelixExpansionView.resolution][pt]);
        else if (gHelixExpansionView.method)
        { ExpansionAppend(sExpansionPages[11][pt]); ExpansionAppend(sExpansionPages[12][pt]); }
        else ExpansionAppend(sExpansionPages[gHelixExpansionView.clues == 3 ? 21 : 17][pt]);
        return;
    }
    if (page == 23) page = gHelixExpansionView.prepared ? 7 + gHelixExpansionView.recipe : 16;
    if (page == 24) page = gHelixExpansionView.resolution ? 12 + gHelixExpansionView.resolution : 18;
    if (page == 10 && !gHelixExpansionView.method) page = 18;
    if (page >= ARRAY_COUNT(sExpansionPages)) page = 19;
    StringCopy(gStringVar4, sExpansionPages[page][pt]);
}
#define EXP_OPTION(s) {COMPOUND_STRING(s), {NULL}}
static const struct MenuAction sExpansionBoardEn[] = {EXP_OPTION("Test together"), EXP_OPTION("Place screen"), EXP_OPTION("Notes"), EXP_OPTION("Leave")};
static const struct MenuAction sExpansionBoardPt[] = {EXP_OPTION("Testar juntos"), EXP_OPTION("Colocar tela"), EXP_OPTION("Notas"), EXP_OPTION("Sair")};
static const struct MenuAction sExpansionTestEn[] = {EXP_OPTION("Float the leaf"), EXP_OPTION("Stop")};
static const struct MenuAction sExpansionTestPt[] = {EXP_OPTION("Soltar a folha"), EXP_OPTION("Parar")};
static const struct MenuAction sExpansionRaisedEn[] = {EXP_OPTION("Lower the leaf"), EXP_OPTION("Stop")};
static const struct MenuAction sExpansionRaisedPt[] = {EXP_OPTION("Baixar a folha"), EXP_OPTION("Parar")};
static const struct MenuAction sExpansionChoiceEn[] = {EXP_OPTION("Beside the bed"), EXP_OPTION("At the mouth"), EXP_OPTION("Leave")};
static const struct MenuAction sExpansionChoicePt[] = {EXP_OPTION("Junto ao canteiro"), EXP_OPTION("Na entrada"), EXP_OPTION("Sair")};
void ShowHelixExpansionMenu(void)
{
    u16 menu = gSpecialVar_0x8007, pt = gHelixSettingsView.language == 1, count = 4;
    const struct MenuAction *options = pt ? sExpansionBoardPt : sExpansionBoardEn;
    GetHelixExpansionState();
    gHelixExpansionView.menu = menu;
    if (menu == 2)
    {
        count = 2;
        options = gHelixExpansionView.recipe == 2 ? (pt ? sExpansionRaisedPt : sExpansionRaisedEn) : (pt ? sExpansionTestPt : sExpansionTestEn);
    }
    else if (menu == 3) { count = 3; options = pt ? sExpansionChoicePt : sExpansionChoiceEn; }
    else if (menu != 1) { count = 1; options += 3; }
    gSpecialVar_Result = 0xFF;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0, options, count);
}
