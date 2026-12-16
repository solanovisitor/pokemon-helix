#include "global.h"
#include <stddef.h>
#include "helix_science.h"
#include "helix_science_content.h"
#include "helix_region.h"
#include "helix_settings.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"

STATIC_ASSERT(sizeof(struct HelixScienceProgress) == 64, HelixScienceRecordSize);
STATIC_ASSERT(offsetof(struct SaveBlock3, helixScience) == 1484, HelixScienceAppendOnly);
STATIC_ASSERT(sizeof(struct SaveBlock3) == 1548, HelixScienceSaveBudget);
const u16 gHelixScienceSaveLayout[6] = {1, 1484, 64, 1548, HELIX_SCIENCE_EDITION, 1};
EWRAM_DATA struct HelixScienceView gHelixScienceView = {0};
static EWRAM_DATA struct {
    struct HelixScienceProgress before, draft;
    u8 trainer[4];
    u16 region;
    bool8 active;
    u8 caseIndex;
} sScience = {0};

#define SCIENCE_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sPages[][2] = {
    SCIENCE_PAIR("MIRA: A real DNA case arrived!\nShall we open our field notebook?$", "MIRA: Chegou um caso de DNA real!\nVamos abrir o caderno?$"),
    SCIENCE_PAIR("In HELIX, a genus can group forms\nin one POKéMON evolution line.\pHere we compare real species.\nThey are not stages of growing up.\pSix public cases fill our notebook.\nReading it uses no items.$", "Em HELIX, um gênero pode reunir\nevoluções de um mesmo POKéMON.\pAqui comparamos espécies reais.\nElas não são fases de crescimento.\pHá seis casos públicos no caderno.\nA leitura não gasta itens.$"),
    SCIENCE_PAIR("Before comparing, make a guess.\nYou can revise your final note.$", "Antes de comparar, dê um palpite.\nPode rever sua nota no final.$"),
    SCIENCE_PAIR("What can this catalog support?\nChoose a note from the evidence.$", "O que este catálogo sustenta?\nEscolha uma nota com as evidências.$"),
    SCIENCE_PAIR("Record this conclusion?\nYou can revisit and revise it.$", "Registrar esta conclusão?\nPode voltar e rever a nota.$"),
    SCIENCE_PAIR("Your note is in the notebook!\nSave the game to keep it.$", "Sua nota está no caderno!\nSalve o jogo para guardar.$"),
    SCIENCE_PAIR("No note was changed.\nCome back when you like!$", "Nenhuma nota foi alterada.\nVolte quando quiser!$"),
    SCIENCE_PAIR("These notes can't be opened.\nTheir saved record was kept.$", "Não consigo abrir estas notas.\nO registro salvo foi mantido.$"),
    SCIENCE_PAIR("No conclusion recorded yet.\nOpen the case to compare evidence.$", "Ainda não há conclusão registrada.\nAbra o caso para comparar os dados.$"),
    SCIENCE_PAIR("Your note: species match.\nLet's review what the data support.$", "Sua nota: espécie compatível.\nVamos rever o limite dos dados.$"),
    SCIENCE_PAIR("Your note: genus only.\nLet's review what the data support.$", "Sua nota: somente gênero.\nVamos rever o limite dos dados.$"),
    SCIENCE_PAIR("Your note: need more data.\nLeaving a question open is useful.$", "Sua nota: faltam dados.\nDeixar uma pergunta aberta ajuda.$"),
};
#define SCIENCE_OPTION(text) {COMPOUND_STRING(text), {NULL}}
static const struct MenuAction sMainEn[] = {SCIENCE_OPTION("Notebook"), SCIENCE_OPTION("Practice test"), SCIENCE_OPTION("Leave")};
static const struct MenuAction sMainPt[] = {SCIENCE_OPTION("Caderno"), SCIENCE_OPTION("Teste de treino"), SCIENCE_OPTION("Sair")};
static const struct MenuAction sBookEn[] = {SCIENCE_OPTION("Open DNA case"), SCIENCE_OPTION("My note"), SCIENCE_OPTION("Lab database"), SCIENCE_OPTION("Leave")};
static const struct MenuAction sBookPt[] = {SCIENCE_OPTION("Abrir caso DNA"), SCIENCE_OPTION("Minha nota"), SCIENCE_OPTION("Base do laboratório"), SCIENCE_OPTION("Sair")};
static const struct MenuAction sChoiceEn[] = {SCIENCE_OPTION("Species match"), SCIENCE_OPTION("Genus only"), SCIENCE_OPTION("Need more data")};
static const struct MenuAction sChoicePt[] = {SCIENCE_OPTION("Espécie compatível"), SCIENCE_OPTION("Somente gênero"), SCIENCE_OPTION("Faltam dados")};
static const u8 *const sHypotheses[3][2] = {
    SCIENCE_PAIR("First guess: species match.\nYour final note can be different.$", "Palpite inicial: espécie.\nA nota final pode ser diferente.$"),
    SCIENCE_PAIR("First guess: genus only.\nYour final note can be different.$", "Palpite inicial: somente gênero.\nA nota final pode ser diferente.$"),
    SCIENCE_PAIR("First guess: need more data.\nYour final note can be different.$", "Palpite inicial: faltam dados.\nA nota final pode ser diferente.$"),
};

u16 HelixScienceEdition(void) { return HELIX_SCIENCE_EDITION; }
const u8 *HelixScienceCaseTitle(u8 index, u8 pt)
{
    return sScienceTitles[index < 6 ? index : 0][pt == 1];
}
// Project compatible historical bytes into RAM; never repair a saved record.
u8 HelixScienceRead(struct HelixScienceProgress *out)
{
    u8 status;
    *out = gSaveBlock3Ptr->helixScience;
    status = HelixScienceSaveInspect(out, HELIX_SCIENCE_EDITION);
    if (HELIX_SCIENCE_EDITION == 2 && status == HELIX_SCIENCE_EDITION_MISMATCH
        && HelixScienceSaveUpgrade(out))
        return HELIX_SCIENCE_OK;
    return status;
}
void SelectHelixScienceCase(void)
{
    gSpecialVar_Result = 0;
    if (gSpecialVar_0x8006 >= HELIX_SCIENCE_CASE_COUNT) return;
    ClearHelixSciencePreview();
    gHelixScienceView.caseIndex = gSpecialVar_0x8006;
    gSpecialVar_Result = 1;
}
static bool32 AtMira(void)
{
    s16 x, y;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    return gSaveBlock1Ptr->location.mapGroup == 75 && gSaveBlock1Ptr->location.mapNum == 2
        && x == 11 && y == 12;
}
static bool32 Ready(void)
{
    u16 result = gSpecialVar_Result;
    bool32 ready;
    GetHelixRegionState();
    ready = AtMira() && gHelixRegionView.state == 15;
    gSpecialVar_Result = result;
    return ready;
}
static bool32 ContextMatches(void)
{
    return sScience.active && sScience.caseIndex == gHelixScienceView.caseIndex && Ready() && sScience.region == gHelixRegionView.raw
        && !memcmp(sScience.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        && !memcmp(&sScience.before, &gSaveBlock3Ptr->helixScience, sizeof(sScience.before));
}
void ClearHelixSciencePreview(void)
{
    memset(&sScience, 0, sizeof(sScience));
    gHelixScienceView.pending = 0;
    gHelixScienceView.menu = 0;
}
void GetHelixScienceState(void)
{
    struct HelixScienceProgress read;
    gHelixScienceView.state = HelixScienceRead(&read);
    gHelixScienceView.stage = HelixScienceSaveStage(&read, HELIX_SCIENCE_EDITION, gHelixScienceView.caseIndex);
    gSpecialVar_Result = Ready();
}
void BeginHelixScience(void)
{
    ClearHelixSciencePreview();
    gSpecialVar_Result = 0;
    if (!Ready()) return;
    sScience.before = gSaveBlock3Ptr->helixScience;
    if (HelixScienceRead(&sScience.draft) > HELIX_SCIENCE_OK) return;
    sScience.caseIndex = gHelixScienceView.caseIndex;
    if (!HelixScienceSaveApply(&sScience.draft, HELIX_SCIENCE_EDITION, HELIX_SCIENCE_VISIT, sScience.caseIndex, 0)) return;
    memcpy(sScience.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    sScience.region = gHelixRegionView.raw;
    sScience.active = TRUE;
    gHelixScienceView.pending = 1;
    // A recorded hypothesis is historical; revision changes only the conclusion.
    gSpecialVar_Result = sScience.draft.hypotheses[sScience.caseIndex] ? 2 : 1;
}
void BufferHelixScienceText(void)
{
    u16 page = gSpecialVar_0x8005, pt = gHelixSettingsView.language == 1;
    const u8 *text;
    struct HelixScienceProgress read;
    u8 index = gHelixScienceView.caseIndex < HELIX_SCIENCE_CASE_COUNT ? gHelixScienceView.caseIndex : 0;
    u8 status = HelixScienceRead(&read);
    u8 stage = status <= HELIX_SCIENCE_OK ? HelixScienceSaveStage(&read, HELIX_SCIENCE_EDITION, index) : HELIX_SCIENCE_STAGE_INVALID;
    gHelixScienceView.phase = page;
    if (page == 20) text = sScienceQuestions[index][pt];
    else if (page == 21) text = sScienceEvidenceCases[index][pt];
    else if (page == 22)
    {
        text = stage == HELIX_SCIENCE_STAGE_CONCLUDED
            ? sScienceFeedbackCases[index][read.conclusions[index] - 1][pt]
            : sScienceExplanationCases[index][pt];
    }
    else if (page == 23) text = sScienceOrigin[pt];
    else if (page == 24)
    {
        page = stage == HELIX_SCIENCE_STAGE_CONCLUDED ? 8 + read.conclusions[index]
            : stage == HELIX_SCIENCE_STAGE_INVALID ? 7 : 8;
        text = sPages[page][pt];
    }
    else if (page == 25)
    {
        text = stage == HELIX_SCIENCE_STAGE_CONCLUDED
            ? sHypotheses[read.hypotheses[index] - 1][pt]
            : sPages[stage == HELIX_SCIENCE_STAGE_INVALID ? 7 : 8][pt];
    }
    else if (page == 26) text = sScienceTitles[index][pt];
    else text = sPages[page < ARRAY_COUNT(sPages) ? page : 7][pt];
    StringCopy(gStringVar4, text);
}
void ShowHelixScienceMenu(void)
{
    u16 menu = gSpecialVar_0x8007, pt = gHelixSettingsView.language == 1, task;
    const struct MenuAction *items;
    static struct MenuAction cases[7];
    u16 i;
    gSpecialVar_Result = 0;
    if (!Ready() || menu > 4 || ((menu == 2 || menu == 3) && !ContextMatches())) return;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS) return;
    items = menu == 0 ? (pt ? sMainPt : sMainEn) : menu == 1 ? (pt ? sBookPt : sBookEn)
        : (pt ? sChoicePt : sChoiceEn);
    if (menu == 4)
    {
        for (i = 0; i < HELIX_SCIENCE_CASE_COUNT; i++) cases[i].text = sScienceTitles[i][pt];
        cases[6].text = pt ? COMPOUND_STRING("Voltar") : COMPOUND_STRING("Back");
        items = cases;
    }
    gHelixScienceView.menu = menu;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0, items, menu == 4 ? 7 : menu == 1 ? 4 : 3);
    gSpecialVar_Result = 99;
}
void CommitHelixScienceChoice(void)
{
    u16 action = gSpecialVar_0x8007, choice = gSpecialVar_0x8006;
    gSpecialVar_Result = gHelixScienceView.result = 0;
    if (!ContextMatches()) { ClearHelixSciencePreview(); return; }
    if (action == 2 && choice < 3)
    {
        if (!HelixScienceSaveApply(&sScience.draft, HELIX_SCIENCE_EDITION, HELIX_SCIENCE_HYPOTHESIS, sScience.caseIndex, choice + 1)) return;
        gHelixScienceView.hypothesis = choice + 1;
    }
    else if (action == 3)
    {
        if (!HelixScienceSaveApply(&sScience.draft, HELIX_SCIENCE_EDITION, HELIX_SCIENCE_EVIDENCE, sScience.caseIndex, 0)) return;
    }
    else if (action == 4 && choice < 3)
    {
        if (!HelixScienceSaveApply(&sScience.draft, HELIX_SCIENCE_EDITION, HELIX_SCIENCE_CONCLUDE, sScience.caseIndex, choice + 1)) return;
        // One synchronous native commit; no item, Pokémon or prior quest writes.
        gSaveBlock3Ptr->helixScience = sScience.draft;
        gHelixScienceView.conclusion = choice + 1;
        ClearHelixSciencePreview();
    }
    else return;
    gSpecialVar_Result = gHelixScienceView.result = 1;
}
