#include "global.h"
#include <stddef.h>
#include "helix_science.h"
#include "helix_exhibition.h"
#define HELIX_SCIENCE_EDITION HelixScienceEdition()
#include "helix_region.h"
#include "helix_signal.h"
#include "helix_settings.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"

// Map-local flags are projections, never an additional persistent authority.
#define EXHIBIT_HIDE_NORTH 0x1C
#define EXHIBIT_HIDE_WEST 0x1D
const u16 gHelixExhibitionDescriptor[9] = {1, 75, 0, 21, 9, 11, 19, 5, 6};
const u16 gHelixExhibitionObjectLayout[7] = {sizeof(struct ObjectEvent), OBJECT_EVENTS_COUNT,
    offsetof(struct ObjectEvent, localId), offsetof(struct ObjectEvent, graphicsId),
    offsetof(struct ObjectEvent, currentCoords), offsetof(struct ObjectEvent, mapGroup), offsetof(struct ObjectEvent, mapNum)};
EWRAM_DATA struct HelixExhibitionView gHelixExhibitionView = {0};
static EWRAM_DATA struct {
    struct HelixScienceProgress before, draft;
    u8 trainer[4];
    u16 region;
    u8 card, site;
    bool8 active;
} sExhibit = {0};
#define EX_PAIR(en,pt) {COMPOUND_STRING(en "$"),COMPOUND_STRING(pt "$")}
static const u8 *const sExhibitPages[][2] = {
    EX_PAIR("ADA: What shall we work on?", "ADA: Vamos cuidar de qual projeto?"),
    EX_PAIR("Let's share your notebook!\nYour partner can help set a panel.\pPick a completed case and a site.\nIt costs no items.", "Vamos mostrar seu caderno!\nSeu parceiro ajuda a pôr o painel.\pEscolha um caso concluído e local.\nNão custa itens."),
    EX_PAIR("Choose a completed case card.", "Escolha a ficha de um caso pronto."),
    EX_PAIR("North lawn or west path?\nBoth are clear of the watering bench.", "Gramado norte ou caminho oeste?\nAmbos ficam longe da banca de rega."),
    EX_PAIR("Set this card here with your partner?\nThis also updates older notes.", "Pôr a ficha aqui com seu parceiro?\nIsto também atualiza notas antigas."),
    EX_PAIR("Your partner helped set the panel!\nSave to keep its card and place.", "Seu parceiro ajudou com o painel!\nSalve para guardar ficha e local."),
    EX_PAIR("Nothing changed.\nYou can come back any time.", "Nada mudou.\nPode voltar quando quiser."),
    EX_PAIR("Finish that case in MIRA's notebook.\nAny recorded conclusion counts.", "Conclua esse caso com MIRA.\nToda conclusão registrada vale."),
    EX_PAIR("Bring your healthy partner along\nto help with the panel.\pYou can still read your notebook.\nCome back when you are ready.", "Traga seu parceiro recuperado\npara ajudar com o painel.\pVocê ainda pode ler o caderno.\nVolte quando estiver pronto."),
    EX_PAIR("There is no panel installed yet.\nWe can choose a card and a place.", "Ainda não montamos o painel.\nPodemos escolher uma ficha e local."),
    EX_PAIR("I can't change this record now.\nYour saved notes were kept.", "Não posso alterar este registro.\nSuas notas salvas foram mantidas."),
    EX_PAIR("This card is already in that place.\nNothing needs to change.", "Esta ficha já está nesse local.\nNão precisamos mudar nada."),
    EX_PAIR("The panel shows your selected note.\nA choice is not a verified finding.", "O painel mostra a nota escolhida.\nUm palpite não é um fato validado."),
};
#define EX_OPT(t) {COMPOUND_STRING(t), {NULL}}
static const struct MenuAction sAdaEn[] = {EX_OPT("Exhibition"),EX_OPT("Water plan"),EX_OPT("Leave")};
static const struct MenuAction sAdaPt[] = {EX_OPT("Exposição"),EX_OPT("Plano da água"),EX_OPT("Sair")};
static const struct MenuAction sExhibitEn[] = {EX_OPT("Read panel"),EX_OPT("Set up panel"),EX_OPT("Leave")};
static const struct MenuAction sExhibitPt[] = {EX_OPT("Ler painel"),EX_OPT("Montar painel"),EX_OPT("Sair")};
static const struct MenuAction sSiteEn[] = {EX_OPT("North lawn"),EX_OPT("West path"),EX_OPT("Back")};
static const struct MenuAction sSitePt[] = {EX_OPT("Gramado norte"),EX_OPT("Caminho oeste"),EX_OPT("Voltar")};

static bool32 AtAda(void)
{
    s16 x,y;
    GetXYCoordsOneStepInFrontOfPlayer(&x,&y);
    return gSaveBlock1Ptr->location.mapGroup == 75 && gSaveBlock1Ptr->location.mapNum == 0
        && x == 27 && y == 21;
}
static bool32 ExhibitionReady(void)
{
    u16 result = gSpecialVar_Result;
    bool32 ready;
    GetHelixRegionState();
    ready = AtAda() && gHelixRegionView.state == 15;
    gSpecialVar_Result = result;
    return ready;
}
static bool32 ExhibitionContext(void)
{
    return sExhibit.active && ExhibitionReady() && sExhibit.region == gHelixRegionView.raw
        && !memcmp(sExhibit.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        && !memcmp(&sExhibit.before, &gSaveBlock3Ptr->helixScience, sizeof(sExhibit.before));
}
void ClearHelixExhibition(void)
{
    memset(&sExhibit,0,sizeof(sExhibit));
    gHelixExhibitionView.pending = gHelixExhibitionView.menu = 0;
}
void GetHelixExhibitionState(void)
{
    struct HelixScienceProgress read;
    u8 status = HelixScienceRead(&read);
    gHelixExhibitionView.state = status;
    gHelixExhibitionView.location = status == HELIX_SCIENCE_OK ? read.exhibitionLocation : 0;
    gHelixExhibitionView.card = status == HELIX_SCIENCE_OK ? read.exhibitionCard : 0;
    gSpecialVar_Result = ExhibitionReady();
}
u8 HelixExhibitionGraphicsIndex(void)
{
    const struct HelixScienceProgress *p = &gSaveBlock3Ptr->helixScience;
    if (HelixScienceSaveInspect(p, HELIX_SCIENCE_EDITION) != HELIX_SCIENCE_OK || !p->exhibitionCard) return 0;
    return p->exhibitionCard - 1;
}
void ProjectHelixExhibition(void)
{
    // Called on map load before objects spawn and after a confirmed change.
    if (gSaveBlock1Ptr->location.mapGroup != 75 || gSaveBlock1Ptr->location.mapNum != 0) return;
    // Continue from V20 retains old object templates. Refresh only our new slots.
    if (gMapHeader.events->objectEventCount != 6) return;
    gSaveBlock1Ptr->objectEventTemplates[4] = gMapHeader.events->objectEvents[4];
    gSaveBlock1Ptr->objectEventTemplates[5] = gMapHeader.events->objectEvents[5];
    GetHelixExhibitionState();
    FlagSet(EXHIBIT_HIDE_NORTH); FlagSet(EXHIBIT_HIDE_WEST);
    if (gHelixExhibitionView.location == 1) FlagClear(EXHIBIT_HIDE_NORTH);
    if (gHelixExhibitionView.location == 2) FlagClear(EXHIBIT_HIDE_WEST);
    gSpecialVar_Result = gHelixExhibitionView.location;
}
void BeginHelixExhibition(void)
{
    ClearHelixExhibition();
    gSpecialVar_Result = 0;
    if (!ExhibitionReady() || HelixScienceRead(&sExhibit.draft) > HELIX_SCIENCE_OK) return;
    sExhibit.before = gSaveBlock3Ptr->helixScience;
    memcpy(sExhibit.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    sExhibit.region = gHelixRegionView.raw;
    sExhibit.active = TRUE;
    gHelixExhibitionView.pending = 1;
    gSpecialVar_Result = 1;
}
void ChooseHelixExhibition(void)
{
    u16 choice = gSpecialVar_0x8006;
    gSpecialVar_Result = 0;
    if (!ExhibitionContext()) { ClearHelixExhibition(); return; }
    if (gSpecialVar_0x8007 == 2 && choice < 6 && (sExhibit.draft.completedMask & (1 << choice)))
        sExhibit.card = choice + 1;
    else if (gSpecialVar_0x8007 == 3 && choice < 2 && sExhibit.card)
        sExhibit.site = choice + 1;
    else return;
    gSpecialVar_Result = 1;
}
void CommitHelixExhibition(void)
{
    bool32 identical;
    gSpecialVar_Result = gHelixExhibitionView.result = 0;
    if (!ExhibitionContext() || !sExhibit.card || !sExhibit.site) { ClearHelixExhibition(); return; }
    // Physical work rechecks the currently available founder at confirmation.
    CheckHelixRegionCompanion();
    gHelixExhibitionView.companion = gSpecialVar_Result;
    if (gSpecialVar_Result != HELIX_SIGNAL_READY)
    { ClearHelixExhibition(); gSpecialVar_Result = gHelixExhibitionView.result = 2; return; }
    identical = sExhibit.draft.exhibitionLocation == sExhibit.site && sExhibit.draft.exhibitionCard == sExhibit.card;
    if (!HelixScienceSaveApply(&sExhibit.draft, HELIX_SCIENCE_EDITION, HELIX_SCIENCE_EXHIBITION, sExhibit.card - 1, sExhibit.site))
    { ClearHelixExhibition(); gSpecialVar_Result = 0; return; }
    gSaveBlock3Ptr->helixScience = sExhibit.draft;
    ClearHelixExhibition();
    GetHelixExhibitionState();
    gSpecialVar_Result = gHelixExhibitionView.result = identical ? 3 : 1;
}
void ShowHelixExhibitionMenu(void)
{
    u16 menu = gSpecialVar_0x8007, pt = gHelixSettingsView.language == 1, task, i;
    const struct MenuAction *items;
    static struct MenuAction cards[7];
    gSpecialVar_Result = 0;
    if (!ExhibitionReady() || menu > 3 || (menu >= 2 && !ExhibitionContext())) return;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS) return;
    items = menu == 0 ? (pt ? sAdaPt : sAdaEn) : menu == 1 ? (pt ? sExhibitPt : sExhibitEn) : (pt ? sSitePt : sSiteEn);
    if (menu == 2)
    {
        for (i=0; i<6; i++) cards[i].text = HelixScienceCaseTitle(i, pt);
        cards[6].text = pt ? COMPOUND_STRING("Voltar") : COMPOUND_STRING("Back");
        items = cards;
    }
    gHelixExhibitionView.menu = menu;
    DrawMultichoiceMenuInternal(0,0,MULTI_BRINEY_ON_DEWFORD,FALSE,0,items,menu == 2 ? 7 : 3);
    gSpecialVar_Result = 99;
}
void BufferHelixExhibitionText(void)
{
    u16 page = gSpecialVar_0x8005, pt = gHelixSettingsView.language == 1;
    gHelixExhibitionView.phase = page;
    // Every authored page is bounded and explicitly terminated here.
    StringCopy(gStringVar4, sExhibitPages[page < ARRAY_COUNT(sExhibitPages) ? page : 10][pt]);
}
void ReadHelixExhibition(void)
{
    struct HelixScienceProgress read;
    s16 x,y;
    u8 status = HelixScienceRead(&read);
    GetXYCoordsOneStepInFrontOfPlayer(&x,&y);
    gSpecialVar_Result = 0;
    if (status != HELIX_SCIENCE_OK || !read.exhibitionCard || !read.exhibitionLocation) return;
    if (!AtAda() && !(gSaveBlock1Ptr->location.mapGroup == 75 && gSaveBlock1Ptr->location.mapNum == 0
        && ((read.exhibitionLocation == 1 && x == 28 && y == 16) || (read.exhibitionLocation == 2 && x == 18 && y == 26)))) return;
    gHelixScienceView.caseIndex = read.exhibitionCard - 1;
    gSpecialVar_Result = 1;
}
