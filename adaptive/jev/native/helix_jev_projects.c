#include "global.h"
#include <stddef.h>
#include "helix_jev_projects.h"
#include "helix_expedition.h"
#include "helix_expansion.h"
#include "helix_genesis.h"
#include "helix_signal.h"
#include "helix_settings.h"
#include "pokemon.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "constants/species.h"

#define PROJECT_MAGIC 0x4A50
#define PROJECT_SCOUT 1
#define PROJECT_OFFER 2
#define PROJECT_DEFER 4
STATIC_ASSERT(sizeof(struct HelixJevProjectsSave) == 32, HelixJevProjectsSize);
STATIC_ASSERT(offsetof(struct HelixJevProjectsSave, crc) == 28, HelixJevProjectsCrc);
STATIC_ASSERT(sizeof(struct SaveBlock3) <= 1624, HelixJevProjectsBudget);
const volatile u32 gHelixJevProjectsSaveLayout[4] = {1,
    offsetof(struct SaveBlock3, helixJevProjects), 32, 28};
EWRAM_DATA struct HelixJevProjectsView gHelixJevProjectsView = {0};
static EWRAM_DATA struct {
    struct HelixJevProjectsSave record;
    struct HelixExpeditionSave expedition;
    struct BoxPokemon mon;
    u16 action, location, gardenRaw, recommended;
    u8 trainer[4], genesis[52], namespace[12];
} sProjectsPreview = {0};
static u32 ProjectCrc(const struct HelixJevProjectsSave *record)
{
    u32 crc = 0xFFFFFFFF, i, bit;
    for (i = 0; i < 28; i++) {
        crc ^= ((const u8 *)record)[i];
        for (bit = 0; bit < 8; bit++) crc = (crc >> 1) ^ ((crc & 1) ? 0xEDB88320 : 0);
    }
    return crc ^ 0xFFFFFFFF;
}
static bool32 ProjectRead(struct HelixJevProjectsSave *record)
{
    u32 i;
    bool32 nonzero = FALSE;
    if (gHelixJevProjectsSaveLayout[0] != 1 || gHelixJevProjectsSaveLayout[2] != 32) return FALSE;
    memcpy(record, &gSaveBlock3Ptr->helixJevProjects, 32);
    for (i = 0; i < 32; i++) if (((u8 *)record)[i]) nonzero = TRUE;
    if (!nonzero) return TRUE;
    if (record->magic != PROJECT_MAGIC || record->version != 1 || !record->flags || (record->flags & ~7)
        || record->scoutPair > 1 || record->scoutGoal > 2 || record->offer > 2 || record->definitionVersion != 1
        || record->reserved || !record->revision || record->crc != ProjectCrc(record)
        || memcmp(record->packagePin, gHelixGenesisPackageHash, 12)) return FALSE;
    if (!!(record->flags & PROJECT_SCOUT) != !!record->scoutPair || !!record->scoutPair != !!record->scoutGoal) return FALSE;
    if ((record->flags & PROJECT_OFFER) && (record->flags & PROJECT_DEFER)) return FALSE;
    if (!!(record->flags & (PROJECT_OFFER | PROJECT_DEFER)) != !!record->offer) return FALSE;
    if (!record->offer && (record->offerGardenRaw || record->offerExpeditionRevision)) return FALSE;
    return TRUE;
}
static u16 ProjectLocation(void)
{
    s16 x, y;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    // Prepared native lab terminal; old notes remain another menu entry.
    if (gSaveBlock1Ptr->location.mapGroup == 2 && gSaveBlock1Ptr->location.mapNum == 5
        && x == 18 && (y == 16 || y == 17)) return 1;
    if (gSaveBlock1Ptr->location.mapGroup == 75 && gSaveBlock1Ptr->location.mapNum == 2
        && x == 11 && y == 12) return 2;
    return 0;
}
static bool32 PreparedPair(void)
{
    struct BoxPokemon mon;
    u16 state;
    // This is a plan for the one registered native recipe, not a birth gate.
    // FERRO has no prepared crossing in this package. No inbreeding rule is
    // invented: native birth still returns the unchanged blocked status 9.
    if (!gHelixCrossDescriptor[0] || HelixGenesisStage() != 6) return FALSE;
    state = HelixGenesisInspectResident(0, &mon);
    return state == HELIX_INSPECT_PARTY || state == HELIX_INSPECT_BOXED;
}
void ClearHelixJevProjectsPreview(void)
{
    memset(&sProjectsPreview, 0, sizeof(sProjectsPreview));
    gHelixJevProjectsView.prepared = 0;
    gHelixJevProjectsView.action = 0;
}
void GetHelixJevProjectsState(void)
{
    struct HelixJevProjectsSave record;
    struct HelixExpeditionSave expedition;
    bool32 valid = ProjectRead(&record), installed;
    bool32 expValid = HelixExpeditionRead(&expedition);
    GetHelixExpansionState();
    // Registered handler revisions in the exact ROM, never a generated draft.
    installed = gHelixExpansionDescriptor[0] == 1
        && (gHelixExpeditionSaveLayout[0] == 1 || gHelixExpeditionSaveLayout[0] == 2);
    gHelixJevProjectsView.valid = valid && expValid && gHelixExpansionView.stage != 65535;
    gHelixJevProjectsView.scoutPair = valid ? record.scoutPair : 0;
    gHelixJevProjectsView.scoutGoal = valid ? record.scoutGoal : 0;
    gHelixJevProjectsView.eligiblePairs = valid && PreparedPair();
    gHelixJevProjectsView.cooldown = valid && expValid && record.offer
        && record.offerGardenRaw == gHelixExpansionView.raw && record.offerExpeditionRevision == expedition.revision;
    gHelixJevProjectsView.gardenEligible = gHelixJevProjectsView.valid && installed
        && !gHelixJevProjectsView.cooldown && gHelixExpansionView.stage < 3;
    gHelixJevProjectsView.expeditionEligible = gHelixJevProjectsView.valid && installed
        && !gHelixJevProjectsView.cooldown && !(expedition.flags & HELIX_EXPEDITION_FIELD_USED);
    gHelixJevProjectsView.recommended = gHelixJevProjectsView.expeditionEligible
        && (expedition.flags || !gHelixExpansionView.stage) ? 2
        : gHelixJevProjectsView.gardenEligible ? 1 : gHelixJevProjectsView.expeditionEligible ? 2 : 0;
    gHelixJevProjectsView.revision = valid ? record.revision : 0;
    gSpecialVar_0x8008 = gHelixJevProjectsView.recommended;
    gSpecialVar_0x8004 = gHelixJevProjectsView.scoutGoal;
    gSpecialVar_Result = gHelixJevProjectsView.valid ? gHelixJevProjectsView.eligiblePairs : 65535;
}
static bool32 ProjectAllowed(u16 action)
{
    if (action == 1 || action == 2) return ProjectLocation() == 1 && gHelixJevProjectsView.eligiblePairs;
    if (action == 3) return ProjectLocation() == 2 && gHelixJevProjectsView.gardenEligible;
    if (action == 4) return ProjectLocation() == 2 && gHelixJevProjectsView.expeditionEligible;
    if (action == 5) return ProjectLocation() == 2 && gHelixJevProjectsView.recommended;
    return FALSE;
}
void PrepareHelixJevProjectsAction(void)
{
    u16 action = gSpecialVar_0x8006;
    ClearHelixJevProjectsPreview();GetHelixJevProjectsState();gSpecialVar_Result = 0;
    if (!gHelixJevProjectsView.valid || !ProjectRead(&sProjectsPreview.record)
        || !HelixExpeditionRead(&sProjectsPreview.expedition) || sProjectsPreview.record.revision == 65535
        || !ProjectAllowed(action) || HelixSignalInspect(&sProjectsPreview.mon) != HELIX_SIGNAL_READY) goto refused;
    sProjectsPreview.action = action;sProjectsPreview.location = ProjectLocation();
    sProjectsPreview.gardenRaw = gHelixExpansionView.raw;
    sProjectsPreview.recommended = gHelixJevProjectsView.recommended;
    memcpy(sProjectsPreview.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    memcpy(sProjectsPreview.genesis, gSaveBlock1Ptr->filler1, 52);
    memcpy(sProjectsPreview.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    gHelixJevProjectsView.prepared = 1;gHelixJevProjectsView.action = action;
    gSpecialVar_Result = 1;return;
refused:
    ClearHelixJevProjectsPreview();
}
void CommitHelixJevProjectsAction(void)
{
    struct HelixJevProjectsSave record;
    struct HelixExpeditionSave expedition;
    struct BoxPokemon mon;
    u16 action = gSpecialVar_0x8006;
    bool32 accepted = FALSE;
    GetHelixJevProjectsState();gSpecialVar_Result = 0;
    if (!sProjectsPreview.action || action != sProjectsPreview.action || !ProjectAllowed(action)
        || !ProjectRead(&record) || !HelixExpeditionRead(&expedition)
        || ProjectLocation() != sProjectsPreview.location || HelixSignalInspect(&mon) != HELIX_SIGNAL_READY
        || memcmp(&record, &sProjectsPreview.record, sizeof(record))
        || memcmp(&expedition, &sProjectsPreview.expedition, sizeof(expedition))
        || memcmp(&mon, &sProjectsPreview.mon, sizeof(mon)) || sProjectsPreview.gardenRaw != gHelixExpansionView.raw
        || memcmp(sProjectsPreview.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        || memcmp(sProjectsPreview.genesis, gSaveBlock1Ptr->filler1, 52)
        || memcmp(sProjectsPreview.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12)) goto done;
    record.magic = PROJECT_MAGIC;record.version = 1;record.definitionVersion = 1;
    memcpy(record.packagePin, gHelixGenesisPackageHash, 12);
    if (action == 1 || action == 2) {
        record.flags |= PROJECT_SCOUT;record.scoutPair = 1;record.scoutGoal = action;
    } else {
        record.flags = (record.flags & PROJECT_SCOUT) | (action == 5 ? PROJECT_DEFER : PROJECT_OFFER);
        record.offer = action == 5 ? sProjectsPreview.recommended : action - 2;
        record.offerGardenRaw = gHelixExpansionView.raw;record.offerExpeditionRevision = expedition.revision;
    }
    if (memcmp(&record, &sProjectsPreview.record, sizeof(record))) {
        record.revision++;record.crc = ProjectCrc(&record);
        memcpy(&gSaveBlock3Ptr->helixJevProjects, &record, sizeof(record));
    }
    accepted = TRUE;
done:
    ClearHelixJevProjectsPreview();GetHelixJevProjectsState();gSpecialVar_Result = accepted;
}
#define PROJECT_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sProjectPages[][2] = {
    PROJECT_PAIR("One prepared pair: NAUTIL and REVA.\nREVA stays with NOA.\pThis terminal only keeps a plan.\nCORAL's birth journey stays closed.$", "Um par preparado: NAUTIL e REVA.\nREVA continua com NOA.\pO terminal guarda só um plano.\nA jornada de CORAL continua fechada.$"),
    PROJECT_PAIR("Night habits: NAUTIL 65, REVA 76.\nSocial habits: NAUTIL 67, REVA 37.\pSaved fictional traits of the parents.\nA child's traits remain unknown.$", "Hábitos noturnos: NAUTIL 65, REVA 76.\nSociabilidade: NAUTIL 67, REVA 37.\pTraços fictícios dos pais.\nOs traços do filhote são incertos.$"),
    PROJECT_PAIR("Save a night-exploration plan?\nBoth parents have night habits.\pTheir social habits differ.\nNo birth or reward is granted.$", "Guardar plano de expedição noturna?\nOs dois pais têm hábitos noturnos.\pA sociabilidade dos dois é diferente.\nNão há nascimento nem recompensa.$"),
    PROJECT_PAIR("Save a cooperation plan?\nThe parents' social habits differ.\pCompare this before breeding.\nNo child traits are guaranteed.$", "Guardar um plano de cooperação?\nA sociabilidade dos pais é diferente.\pCompare isso antes do cruzamento.\nNenhum traço do filhote é garantido.$"),
    PROJECT_PAIR("Your pair and goal are saved.\nReturn here to review or change them.\pNo Pokémon or XP was created.$", "Seu par e objetivo estão guardados.\nVolte para rever ou mudar o plano.\pNenhum Pokémon ou XP foi criado.$"),
    PROJECT_PAIR("No prepared pair for this companion.\nFERRO has no registered recipe here.\pThis does not mean it is infertile.\nThe terminal cannot invent parents.$", "Não há par preparado para o parceiro.\nFERRO não tem receita aqui.\pIsso não significa infertilidade.\nO terminal não pode inventar pais.$"),
    PROJECT_PAIR("MIRA: LIA's garden needs a screen.\nVisit her and choose where to put it.\pYour other project stays open.$", "MIRA: O jardim da LIA precisa de tela.\nVisite-a e escolha onde colocá-la.\pSeu outro projeto fica como estava.$"),
    PROJECT_PAIR("MIRA: We can prepare the trail\nfor a night expedition together.\pYour garden work stays as you left it.$", "MIRA: Podemos preparar a trilha\npara uma expedição noturna juntos.\pO jardim fica como você o deixou.$"),
    PROJECT_PAIR("Which project interests you?\nYou can accept either one or defer.$", "Qual projeto interessa a você?\nPode escolher um deles ou adiar.$"),
    PROJECT_PAIR("Your choice is saved.\nThe project's own steps come next.$", "Sua escolha está guardada.\nAgora vêm as etapas do projeto.$"),
    PROJECT_PAIR("Deferred. Your projects stay open.\nI suggest again after new progress.$", "Adiado. Seus projetos continuam.\nSugiro de novo após algum progresso.$"),
    PROJECT_PAIR("No new opportunity right now.\nContinue either project at its place.$", "Sem nova oportunidade agora.\nContinue cada projeto no seu local.$"),
    PROJECT_PAIR("No changes made.\nYour saved plans remain available.$", "Nada foi alterado.\nSeus planos continuam disponíveis.$"),
    PROJECT_PAIR("These project notes are unavailable.\nBring your healthy companion.$", "Estas notas estão indisponíveis.\nTraga seu parceiro com saúde.$"),
    PROJECT_PAIR("Saved goal: night exploration.\nNAUTIL and REVA; birth still blocked.$", "Objetivo salvo: expedição noturna.\nNAUTIL e REVA; nascimento bloqueado.$"),
    PROJECT_PAIR("Saved goal: cooperation.\nNAUTIL and REVA; birth still blocked.$", "Objetivo salvo: cooperação.\nNAUTIL e REVA; nascimento bloqueado.$"),
};
void BufferHelixJevProjectsText(void)
{
    u16 page = gSpecialVar_0x8005;
    GetHelixJevProjectsState();
    if (page == 20) page = gHelixJevProjectsView.recommended == 1 ? 6 : 7;
    if (page == 21) page = gHelixJevProjectsView.scoutGoal == 2 ? 15 : 14;
    if (!gHelixJevProjectsView.valid || page >= ARRAY_COUNT(sProjectPages)) page = 13;
    gHelixJevProjectsView.phase = page;
    StringCopy(gStringVar4, sProjectPages[page][gHelixSettingsView.language == 1]);
}
#define PROJECT_OPTION(s) {COMPOUND_STRING(s), {NULL}}
static const struct MenuAction sProjectTerminalEn[] = {PROJECT_OPTION("Companion notes"), PROJECT_OPTION("Breeding scout"), PROJECT_OPTION("Leave")};
static const struct MenuAction sProjectTerminalPt[] = {PROJECT_OPTION("Notas do parceiro"), PROJECT_OPTION("Plano de cruzamento"), PROJECT_OPTION("Sair")};
static const struct MenuAction sProjectGoalEn[] = {PROJECT_OPTION("Night exploration"), PROJECT_OPTION("Cooperation"), PROJECT_OPTION("Advice"), PROJECT_OPTION("Leave")};
static const struct MenuAction sProjectGoalPt[] = {PROJECT_OPTION("Expedição noturna"), PROJECT_OPTION("Cooperação"), PROJECT_OPTION("Conselho"), PROJECT_OPTION("Sair")};
static const struct MenuAction sProjectOffersEn[] = {PROJECT_OPTION("Quiet Garden"), PROJECT_OPTION("Night expedition"), PROJECT_OPTION("Defer"), PROJECT_OPTION("Advice")};
static const struct MenuAction sProjectOffersPt[] = {PROJECT_OPTION("Jardim da Vazante"), PROJECT_OPTION("Expedição noturna"), PROJECT_OPTION("Adiar"), PROJECT_OPTION("Conselho")};
void ShowHelixJevProjectsMenu(void)
{
    u16 menu = gSpecialVar_0x8007, task, pt = gHelixSettingsView.language == 1;
    const struct MenuAction *actions;
    ClearHelixJevProjectsPreview();gSpecialVar_Result = 0;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS || !ProjectLocation() || menu < 1 || menu > 3) return;
    actions = menu == 1 ? (pt ? sProjectTerminalPt : sProjectTerminalEn)
        : menu == 2 ? (pt ? sProjectGoalPt : sProjectGoalEn) : (pt ? sProjectOffersPt : sProjectOffersEn);
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0, actions, menu == 1 ? 3 : 4);
    gSpecialVar_Result = 99;
}
