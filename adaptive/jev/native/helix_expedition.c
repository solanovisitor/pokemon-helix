#include "global.h"
#include <stddef.h>
#include "helix_expedition.h"
#include "helix_signal.h"
#include "helix_genesis.h"
#include "helix_settings.h"
#include "helix_indicator_model.h"
#include "pokemon.h"
#include "item.h"
#include "move.h"
#include "main.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "constants/species.h"

#define EXP_MAGIC 0x4A45
#define EXP_VERSION 2
STATIC_ASSERT(sizeof(struct HelixExpeditionSave) == 64, HelixExpeditionSize);
STATIC_ASSERT(offsetof(struct HelixExpeditionSave, crc) == 60, HelixExpeditionCrc);
STATIC_ASSERT(sizeof(struct SaveBlock3) <= 1624, HelixExpeditionSaveBudget);
const volatile u32 gHelixExpeditionSaveLayout[4] = {EXP_VERSION,
    offsetof(struct SaveBlock3, helixExpedition), sizeof(struct HelixExpeditionSave), 60};
STATIC_ASSERT(offsetof(struct HelixExpeditionSave, reserved) == 52, FieldResearchExtensionOffset);
const u32 gHelixFieldResearchDescriptor[12] = {HELIX_FIELD_RESEARCH_MAGIC, 1, 2,
    HELIX_FIELD_RESEARCH_COLLECT, HELIX_FIELD_RESEARCH_PROCESS, 2, 1,
    ITEM_ORAN_BERRY, 64, 52, 0, 255};
EWRAM_DATA struct HelixExpeditionView gHelixExpeditionView = {0};
static EWRAM_DATA struct {
    u16 action, location;
    struct HelixExpeditionSave record;
    struct BoxPokemon mon;
    u8 trainer[4], genesis[52], namespace[12];
} sExpPreview = {0};

static u32 RecordCrc(const struct HelixExpeditionSave *record)
{
    const u8 *data = (const u8 *)record;
    u32 crc = 0xFFFFFFFF, i, bit;
    for (i = 0; i < 60; i++) {
        crc ^= data[i];
        for (bit = 0; bit < 8; bit++) crc = (crc >> 1) ^ ((crc & 1) ? 0xEDB88320 : 0);
    }
    return crc ^ 0xFFFFFFFF;
}
static u16 ResearchCount(const struct HelixExpeditionSave *record, u16 offset)
{ return record->reserved[offset] | (record->reserved[offset + 1] << 8); }

static bool32 ResearchRecordValid(const struct HelixExpeditionSave *record)
{
    u16 i, collected, processed;
    if (record->version == 1) {
        for (i = 0; i < sizeof(record->reserved); i++) if (record->reserved[i]) return FALSE;
        return TRUE;
    }
    collected = ResearchCount(record, 2);
    processed = ResearchCount(record, 4);
    return record->version == 2 && (record->flags & HELIX_EXPEDITION_INSTALLED)
        && record->reserved[0] <= 1 && collected && processed <= collected
        && collected - processed == record->reserved[0]
        && record->reserved[1] == (record->reserved[0] ? record->condition : 0)
        && !record->reserved[6] && !record->reserved[7];
}
bool32 HelixExpeditionRead(struct HelixExpeditionSave *record)
{
    u32 i;
    bool32 nonzero = FALSE;
    if (!record || gHelixExpeditionSaveLayout[0] != EXP_VERSION
        || gHelixExpeditionSaveLayout[2] != sizeof(*record)) return FALSE;
    memcpy(record, &gSaveBlock3Ptr->helixExpedition, sizeof(*record));
    for (i = 0; i < sizeof(*record); i++) if (((u8 *)record)[i]) nonzero = TRUE;
    if (!nonzero) return TRUE;
    if (record->magic != EXP_MAGIC || !ResearchRecordValid(record)
        || !(record->flags & HELIX_EXPEDITION_PLANNED) || (record->flags & 128)
        || record->recipe < 1 || record->recipe > 2 || record->condition > 2
        || record->cooldownPlace > 3 || record->lastHabit > 4 || record->sampleAvailable > 1
        || !record->revision || record->crc != RecordCrc(record)
        || record->personality != gHelixGenesisPersonalities[record->recipe - 1]
        || memcmp(record->profileHash, gHelixGenesisProfileHashes[record->recipe - 1], 32)) return FALSE;
    if ((record->flags & HELIX_EXPEDITION_INCONCLUSIVE) && (record->flags & 6) != 6) return FALSE;
    if ((record->flags & HELIX_EXPEDITION_CONTROLLED) && !(record->flags & HELIX_EXPEDITION_INCONCLUSIVE)) return FALSE;
    if ((record->flags & HELIX_EXPEDITION_INSTALLED) && !(record->flags & HELIX_EXPEDITION_CONTROLLED)) return FALSE;
    if ((record->flags & HELIX_EXPEDITION_FIELD_USED) && !(record->flags & HELIX_EXPEDITION_INSTALLED)) return FALSE;
    if (record->singleReading != ((record->flags & HELIX_EXPEDITION_INCONCLUSIVE) ? 50 : 0)) return FALSE;
    if (record->flags & HELIX_EXPEDITION_CONTROLLED) {
        if (!record->condition || record->control != 10 || record->sampleAvailable
            || record->span != (record->condition == 1 ? 3 : 8)) return FALSE;
    } else if (record->condition || record->span || record->control || !record->sampleAvailable) return FALSE;
    return TRUE;
}
static u16 Location(void)
{
    s16 x, y;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    // Existing analysis apparatus, accessed from its two original BG cells.
    if (gSaveBlock1Ptr->location.mapGroup == 2 && gSaveBlock1Ptr->location.mapNum == 5
        && (x == 14 || x == 15) && y == 8) return HELIX_EXPEDITION_STATION_LOCATION;
    if (gSaveBlock1Ptr->location.mapGroup != 75) return 0;
    if (gSaveBlock1Ptr->location.mapNum == 2 && x == 11 && y == 12) return 1;
    if (gSaveBlock1Ptr->location.mapNum == 1 && x == 12 && y == 30) return 2;
    if (gSaveBlock1Ptr->location.mapNum == 1 && x == 24 && y == 14) return 3;
    return 0;
}
static u16 Recipe(const struct BoxPokemon *mon)
{
    struct BoxPokemon copy = *mon;
    u16 species = GetBoxMonData(&copy, MON_DATA_SPECIES);
    return species == SPECIES_HELIX_FOUNDER_ONE ? 1 : species == SPECIES_HELIX_FOUNDER_TWO ? 2 : 0;
}
static bool32 Ready(const struct HelixExpeditionSave *record, struct BoxPokemon *mon)
{
    u16 recipe;
    if (HelixSignalInspect(mon) != HELIX_SIGNAL_READY) return FALSE;
    recipe = Recipe(mon);
    return recipe && (!record->flags || record->recipe == recipe)
        && GetBoxMonData(mon, MON_DATA_PERSONALITY) == gHelixGenesisPersonalities[recipe - 1];
}

static u16 ResearchPartySlot(const struct BoxPokemon *mon)
{
    u16 slot;
    if (!gPartiesCount[B_TRAINER_PLAYER] || gPartiesCount[B_TRAINER_PLAYER] > PARTY_SIZE) return PARTY_SIZE;
    for (slot = 0; slot < gPartiesCount[B_TRAINER_PLAYER]; slot++)
        if (!memcmp(&gParties[B_TRAINER_PLAYER][slot].box, mon, sizeof(*mon))) return slot;
    return PARTY_SIZE;
}

static bool32 ResearchAllowed(const struct HelixExpeditionSave *record,
    const struct BoxPokemon *mon, u16 action, u16 location)
{
    u16 slot = ResearchPartySlot(mon);
    if (gMain.inBattle || !HelixGenesisCanContinue() || slot == PARTY_SIZE
        || !(record->flags & HELIX_EXPEDITION_INSTALLED) || record->revision == 65535) return FALSE;
    if (action == HELIX_FIELD_RESEARCH_COLLECT)
        // Reserve the second revision for processing this culture. A last
        // collection must never spend PP on cargo that cannot be consumed.
        return !record->reserved[0] && record->revision < 65534 && ResearchCount(record, 2) < 65535
            && location == record->condition + 1
            && GetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_MOVE1)
            && GetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_PP1) >= 2;
    if (action == HELIX_FIELD_RESEARCH_PROCESS)
        return record->reserved[0] == 1 && location == HELIX_EXPEDITION_STATION_LOCATION
            && !CheckBagHasItem(ITEM_ORAN_BERRY, 1) && CheckBagHasSpace(ITEM_ORAN_BERRY, 1);
    return FALSE;
}

/* The optional TGX2 extension contains observations only. Zero flags means the
 * saved record is unavailable; zero-filled legacy records are known, unstarted.
 * A copied/fainted founder cannot contribute an eligible PP value. */
void HelixFieldResearchCapture(u32 header[32])
{
    struct HelixExpeditionSave record;
    struct BoxPokemon mon;
    u16 slot, location = Location();
    header[23] = HELIX_FIELD_RESEARCH_MAGIC;
    if (!HelixExpeditionRead(&record)) return;
    header[26] = record.reserved[0];
    header[27] = ResearchCount(&record, 2);
    header[28] = ResearchCount(&record, 4);
    header[29] = 1;
    if (record.revision == 65535 || (!record.reserved[0]
        && (record.revision >= 65534 || ResearchCount(&record, 2) == 65535))) header[29] |= 128;
    if (record.flags & HELIX_EXPEDITION_INSTALLED) header[29] |= 4;
    if (!CheckBagHasItem(ITEM_ORAN_BERRY, 1) && CheckBagHasSpace(ITEM_ORAN_BERRY, 1)) header[29] |= 16;
    if ((record.flags & HELIX_EXPEDITION_INSTALLED) && location == record.condition + 1) header[29] |= 32;
    if (location == HELIX_EXPEDITION_STATION_LOCATION) header[29] |= 64;
    if (!Ready(&record, &mon) || (slot = ResearchPartySlot(&mon)) == PARTY_SIZE) return;
    header[29] |= 2;
    header[30] = GetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_MOVE1);
    header[31] = GetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_PP1);
    if (header[30] && header[31] >= 2) header[29] |= 8;
}

bool32 HelixFieldResearchAvailable(u16 capability, u16 argument)
{
    struct HelixExpeditionSave record;
    struct BoxPokemon mon;
    return !argument && HelixExpeditionRead(&record) && Ready(&record, &mon)
        && ResearchAllowed(&record, &mon, capability, Location());
}

bool32 HelixFieldResearchPrepare(u16 capability, u16 argument)
{
    u16 previous = gSpecialVar_0x8006;
    bool32 accepted;
    if (argument || (capability != HELIX_FIELD_RESEARCH_COLLECT && capability != HELIX_FIELD_RESEARCH_PROCESS)) {
        ClearHelixExpeditionPreview();
        return FALSE;
    }
    gSpecialVar_0x8006 = capability;
    PrepareHelixExpeditionAction();
    accepted = gSpecialVar_Result == 1;
    gSpecialVar_0x8006 = previous;
    return accepted;
}

bool32 HelixFieldResearchCommit(u16 capability, u16 argument)
{
    u16 previous = gSpecialVar_0x8006;
    bool32 accepted;
    if (argument || (capability != HELIX_FIELD_RESEARCH_COLLECT && capability != HELIX_FIELD_RESEARCH_PROCESS)) return FALSE;
    gSpecialVar_0x8006 = capability;
    CommitHelixExpeditionAction();
    accepted = gSpecialVar_Result == 1;
    gSpecialVar_0x8006 = previous;
    return accepted;
}
void ClearHelixExpeditionPreview(void)
{
    memset(&sExpPreview, 0, sizeof(sExpPreview));
    gHelixExpeditionView.prepared = 0;
    gHelixExpeditionView.action = 0;
}
void GetHelixExpeditionState(void)
{
    struct HelixExpeditionSave record;
    struct BoxPokemon mon;
    bool32 valid = HelixExpeditionRead(&record);
    gHelixExpeditionView.flags = valid ? record.flags : 0xFFFF;
    gHelixExpeditionView.condition = valid ? record.condition : 0;
    gHelixExpeditionView.span = valid ? record.span : 0;
    gHelixExpeditionView.control = valid ? record.control : 0;
    gHelixExpeditionView.revision = valid ? record.revision : 0;
    gHelixExpeditionView.lastHabit = valid ? record.lastHabit : 0;
    gHelixExpeditionView.cooldownPlace = valid ? record.cooldownPlace : 0;
    gHelixExpeditionView.sampleAvailable = valid ? record.sampleAvailable : 0;
    gHelixExpeditionView.inspection = HelixSignalInspect(&mon);
    gHelixExpeditionView.recipe = 0;
    gSpecialVar_0x8009 = 0;
    if (gHelixExpeditionView.inspection == HELIX_SIGNAL_READY
        || gHelixExpeditionView.inspection == HELIX_SIGNAL_FAINTED
        || gHelixExpeditionView.inspection == HELIX_SIGNAL_BOXED) {
        gHelixExpeditionView.recipe = Recipe(&mon);
        gSpecialVar_0x8009 = GetBoxMonData(&mon, MON_DATA_SPECIES);
    }
    gHelixExpeditionView.location = Location();
    gSpecialVar_0x8004 = !valid ? 65535 : (record.flags & HELIX_EXPEDITION_INSTALLED) ? 4
        : (record.flags & HELIX_EXPEDITION_CONTROLLED) ? 3
        : (record.flags & HELIX_EXPEDITION_INCONCLUSIVE) ? 2 : ((record.flags & 6) == 6) ? 1 : 0;
    gSpecialVar_0x8008 = valid ? record.condition : 0;
    gSpecialVar_Result = gHelixExpeditionView.flags;
}
static bool32 Allowed(const struct HelixExpeditionSave *record, u16 action, u16 location)
{
    u8 flags = record->flags;
    // Pending cargo owns the last revision: legacy observations and field
    // applications must not consume its reserved processing transition.
    if (record->revision == 65535 || (record->reserved[0] && record->revision == 65534)) return FALSE;
    if (action == 1) return location == 1 && !flags;
    if (!flags) return FALSE;
    if (action == 2 || action == 3)
        return location == action && record->cooldownPlace != location;
    if (action == 9 || action == 10) return location >= 2 && location <= 3 && record->cooldownPlace != location;
    if (action == 4) return location == HELIX_EXPEDITION_STATION_LOCATION && (flags & 6) == 6 && !(flags & HELIX_EXPEDITION_INCONCLUSIVE);
    if (action == 5 || action == 6) return location == HELIX_EXPEDITION_STATION_LOCATION && (flags & HELIX_EXPEDITION_INCONCLUSIVE)
        && !(flags & HELIX_EXPEDITION_CONTROLLED) && record->sampleAvailable == 1;
    if (action == 7) return location == HELIX_EXPEDITION_STATION_LOCATION && (flags & HELIX_EXPEDITION_CONTROLLED) && !(flags & HELIX_EXPEDITION_INSTALLED);
    if (action == 8) return location == 3 && (flags & HELIX_EXPEDITION_INSTALLED);
    return FALSE;
}
void PrepareHelixExpeditionAction(void)
{
    u16 action = gSpecialVar_0x8006;
    ClearHelixExpeditionPreview();
    gSpecialVar_Result = 0;
    if (!HelixExpeditionRead(&sExpPreview.record) || !Ready(&sExpPreview.record, &sExpPreview.mon)
        || (action >= HELIX_FIELD_RESEARCH_COLLECT
            ? !ResearchAllowed(&sExpPreview.record, &sExpPreview.mon, action, Location())
            : !Allowed(&sExpPreview.record, action, Location()))) {
        ClearHelixExpeditionPreview();
        return;
    }
    sExpPreview.action = action;
    sExpPreview.location = Location();
    memcpy(sExpPreview.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    memcpy(sExpPreview.genesis, gSaveBlock1Ptr->filler1, 52);
    memcpy(sExpPreview.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    gHelixExpeditionView.prepared = 1;
    gHelixExpeditionView.action = action;
    gSpecialVar_Result = 1;
}
void CommitHelixExpeditionAction(void)
{
    struct HelixExpeditionSave record;
    struct BoxPokemon mon;
    struct HelixIndicatorAssayResult assay;
    u16 action = gSpecialVar_0x8006;
    bool32 accepted = FALSE;
    gSpecialVar_Result = 0;
    if (!sExpPreview.action || action != sExpPreview.action || !HelixExpeditionRead(&record)
        || !Ready(&record, &mon) || Location() != sExpPreview.location
        || (action >= HELIX_FIELD_RESEARCH_COLLECT
            ? !ResearchAllowed(&record, &mon, action, Location()) : !Allowed(&record, action, Location()))
        || memcmp(&record, &sExpPreview.record, sizeof(record))
        || memcmp(&mon, &sExpPreview.mon, sizeof(mon))
        || memcmp(sExpPreview.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        || memcmp(sExpPreview.genesis, gSaveBlock1Ptr->filler1, 52)
        || memcmp(sExpPreview.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12)) goto done;
    if (action == 1) {
        // New games retain the original v1 record until a real collection.
        record.magic = EXP_MAGIC; record.version = 1;
        record.flags = HELIX_EXPEDITION_PLANNED;
        record.recipe = Recipe(&mon); record.sampleAvailable = 1;
        record.personality = GetBoxMonData(&mon, MON_DATA_PERSONALITY);
        memcpy(record.profileHash, gHelixGenesisProfileHashes[record.recipe - 1], 32);
    } else if (action == 2 || action == 3) {
        record.flags |= action == 2 ? HELIX_EXPEDITION_WATER : HELIX_EXPEDITION_SIGNAL;
        record.cooldownPlace = action;
        // Frozen admitted profiles: aquatic 82/76, signal 81/57, social 67/42.
        // At these authored unobstructed sites water/signal outrank staying close.
        // This is expression preference, not a new DNA-derived field ability.
        record.lastHabit = action - 1;
    } else if (action == 9 || action == 10) {
        record.cooldownPlace = Location();record.lastHabit = action - 6;
    } else if (action == 4) {
        u16 signal;
        if (!HelixIndicatorSignal(500, &signal) || signal != 50) goto done;
        record.singleReading = signal;
        record.flags |= HELIX_EXPEDITION_INCONCLUSIVE;
    } else if (action == 5 || action == 6) {
        if (!HelixIndicatorAssay(action - 4, action - 4, &assay)) goto done;
        record.condition = action - 4;
        record.control = assay.control; record.span = assay.span;
        record.sampleAvailable = 0;
        record.flags |= HELIX_EXPEDITION_CONTROLLED;
    } else if (action == 7) record.flags |= HELIX_EXPEDITION_INSTALLED;
    else if (action == 8) record.flags |= HELIX_EXPEDITION_FIELD_USED;
    else if (action == HELIX_FIELD_RESEARCH_COLLECT) {
        u16 slot = ResearchPartySlot(&mon), count = ResearchCount(&record, 2) + 1;
        u32 pp = GetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_PP1) - 2;
        // Every guard and stale preview check has passed before any mutation.
        SetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_PP1, &pp);
        record.version = 2;
        record.reserved[0] = 1; record.reserved[1] = record.condition;
        record.reserved[2] = count; record.reserved[3] = count >> 8;
    } else if (action == HELIX_FIELD_RESEARCH_PROCESS) {
        u16 count = ResearchCount(&record, 4) + 1;
        // AddBagItem is atomic on failure; cargo stays intact on a full bag.
        if (!AddBagItem(ITEM_ORAN_BERRY, 1)) goto done;
        record.reserved[0] = 0; record.reserved[1] = 0;
        record.reserved[4] = count; record.reserved[5] = count >> 8;
    }
    // Reuse travel is allowed without issuing another receipt/revision.
    if (memcmp(&record, &sExpPreview.record, sizeof(record))) {
        record.revision++;
        record.crc = RecordCrc(&record);
        memcpy(&gSaveBlock3Ptr->helixExpedition, &record, sizeof(record));
    }
    accepted = TRUE;
done:
    ClearHelixExpeditionPreview();
    GetHelixExpeditionState();
    gSpecialVar_Result = accepted;
}

#define EXP_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
void HelixFieldResearchBuffer(u16 capability, u16 locale)
{
    static const u8 *const collect[2][2] = {
        EXP_PAIR(
            "Collect from sheltered water?\nYour partner uses its first move.\p{STR_VAR_1}\nThis spends 2 PP of this move.\pCarry one culture to the lab.\nEarlier research stays unchanged.$",
            "Coletar na água abrigada?\nO parceiro usa o primeiro golpe.\p{STR_VAR_1}\nIsto gasta 2 PP deste golpe.\pLeve uma cultura ao laboratório.\nA pesquisa anterior fica intacta.$"),
        EXP_PAIR(
            "Collect at the exposed signal?\nYour partner uses its first move.\p{STR_VAR_1}\nThis spends 2 PP of this move.\pCarry one culture to the lab.\nEarlier research stays unchanged.$",
            "Coletar no sinal exposto?\nO parceiro usa o primeiro golpe.\p{STR_VAR_1}\nIsto gasta 2 PP deste golpe.\pLeve uma cultura ao laboratório.\nA pesquisa anterior fica intacta.$")
    };
    static const u8 *const process[2] = EXP_PAIR(
        "Process this field culture?\nConsumes 1 culture for 1 ORAN BERRY.\pThe berry restores 10 HP when used.\nUse it before making another.\pNeeds bag room; no XP or money.\nCancel keeps your culture.$",
        "Processar a cultura de campo?\nUsa 1 cultura para 1 ORAN BERRY.\pEla recupera 10 PV quando usada.\nUse-a antes de produzir outra.\pRequer espaço na Bolsa.\nSem XP ou dinheiro.\pCancelar conserva sua cultura.$");
    u16 slot = ResearchPartySlot(&sExpPreview.mon);
    if (capability == HELIX_FIELD_RESEARCH_COLLECT && slot < PARTY_SIZE)
        StringCopy(gStringVar1, GetMoveName(GetMonData(&gParties[B_TRAINER_PLAYER][slot], MON_DATA_MOVE1)));
    StringExpandPlaceholders(gStringVar4,
        (capability == HELIX_FIELD_RESEARCH_COLLECT
            ? collect[sExpPreview.record.condition == 2] : process)[locale == 1]);
}

void HelixFieldResearchBufferUnavailable(u16 capability, u16 locale)
{
    static const u8 *const collection[2] = EXP_PAIR(
        "Bring your living partner to the\nsite matched to your installed device.\pIts first move needs 2 PP.\nCarry only one field culture.$",
        "Leve seu parceiro vivo ao local\nindicado pelo aparelho instalado.\pO primeiro golpe precisa de 2 PP.\nLeve só uma cultura de campo.$");
    static const u8 *const processing[2] = EXP_PAIR(
        "Bring one culture to the lab reader.\nKeep your living partner with you.\pUse your ORAN BERRY first.\nLeave room in the berry pocket.\pYour culture remains safe.$",
        "Leve uma cultura ao leitor do lab.\nTraga seu parceiro vivo com você.\pUse sua ORAN BERRY primeiro.\nDeixe espaço no bolso de frutas.\pSua cultura fica guardada.$");
    StringCopy(gStringVar4,
        (capability == HELIX_FIELD_RESEARCH_COLLECT ? collection : processing)[locale == 1]);
}
static const u8 *const sExpPages[][2] = {
    EXP_PAIR("MIRA: Prepare a night expedition?\nWe can rehearse night conditions.\pNo need to wait for the clock.\nOne practice sample is ready.$", "MIRA: Vamos preparar a expedição?\nPodemos testar condições noturnas.\pNão precisa esperar o relógio.\nHá uma amostra de treino pronta.$"),
    EXP_PAIR("Visit both trail signs together.\nObserve water at the lower sign,\pthen the signal at the upper sign.\nCompare at the main lab terminal.$", "Visitem as duas placas na trilha.\nObservem a água na placa de baixo,\pe o sinal na placa de cima.\nComparem no terminal do laboratório.$"),
    EXP_PAIR("Watch the water with your partner?\nIts saved habits favour water.$", "Observar a água com seu parceiro?\nSeus hábitos favorecem a água.$"),
    EXP_PAIR("Approach the signal together?\nYour partner notices these signals.$", "Aproximar-se do sinal juntos?\nSeu parceiro percebe esses sinais.$"),
    EXP_PAIR("Your partner watches the water.\nThe sheltered surface stays calm.\pThat is a clue, not a finished test.$", "Seu parceiro observa a água.\nA parte abrigada continua calma.\pÉ uma pista, não um teste completo.$"),
    EXP_PAIR("Your partner turns toward the signal.\nThe exposed light keeps changing.\pCompare it with a control.$", "Seu parceiro se volta para o sinal.\nA luz exposta continua mudando.\pCompare sob condições controladas.$"),
    EXP_PAIR("MIRA: One reading: 50.\nThis result is inconclusive.\pOne reading cannot show variation.\nKeep a control and compare a range.$", "MIRA: Uma leitura: 50.\nO resultado é inconclusivo.\pUma leitura não mostra a variação.\nUse controle e compare uma faixa.$"),
    EXP_PAIR("Choose the job the trail needs.\nShelter tests a stable marker;\pexposure tests a change sensor.\nBoth use the same culture.$", "Escolha uma função para a trilha.\nO abrigo testa um marcador estável;\pa exposição, um sensor de mudança.\nAmbos usam a mesma cultura.$"),
    EXP_PAIR("Use the one prepared practice sample?\nReader and partner stay unchanged.\pThis test cannot be rerolled.\nYou may leave before confirming.$", "Usar a única amostra de treino?\nLeitor e parceiro ficam iguais.\pEste teste tem resultado fixo.\nVocê pode sair antes de confirmar.$"),
    EXP_PAIR("Control: 10. Readings: 10, 11, 13.\nSpan: 3. A stable marker works here.\pPrepare it for the upper trail sign?\nIt guides a return to the post.$", "Controle: 10. Leituras: 10, 11, 13.\nFaixa: 3. Serve de marcador estável.\pPreparar para a placa superior?\nEle guia a volta ao posto.$"),
    EXP_PAIR("Control: 10. Readings: 46, 50, 54.\nSpan: 8. A change sensor works here.\pPrepare it for the upper trail sign?\nIt guides a return to the shelter.$", "Controle: 10. Leituras: 46, 50, 54.\nFaixa: 8. Serve de sensor de mudança.\pPreparar para a placa superior?\nEle guia a volta ao abrigo.$"),
    EXP_PAIR("Your field device is ready!\nUse it at the upper trail sign.\pYou choose whether to follow it.\nYour earlier studies stay open.$", "Seu aparelho de campo está pronto!\nUse na placa superior da trilha.\pVocê escolhe se quer segui-lo.\nAs pesquisas anteriores continuam.$"),
    EXP_PAIR("The stable marker shows the way.\nFollow it back to MIRA's post?$", "O marcador estável mostra o caminho.\nSegui-lo até o posto da MIRA?$"),
    EXP_PAIR("The sensor shows a quiet interval.\nCross back to the lower shelter?$", "O sensor mostra um intervalo calmo.\nVoltar até o abrigo de baixo?$"),
    EXP_PAIR("No changes made. Your project\nwill wait for your next visit.$", "Nada foi alterado. Seu projeto\nfica para a próxima visita.$"),
    EXP_PAIR("This action is unavailable now.\nCheck your plan and try again.$", "Esta ação está indisponível agora.\nConfira seu plano e tente de novo.$"),
    EXP_PAIR("These notes are unavailable.\nYour earlier progress is safe.$", "Estas notas estão indisponíveis.\nSeu progresso anterior está guardado.$"),
    EXP_PAIR("Observe another site first.\nYour partner will wait here for now.$", "Observe o outro local primeiro.\nSeu parceiro aguarda por enquanto.$"),
    EXP_PAIR("Take one reading of the culture?\nThis check keeps your sample.$", "Fazer uma leitura da cultura?\nEsta etapa não gasta a amostra.$"),
    EXP_PAIR("Stay close to your partner?\nThe water and signal can wait.$", "Ficar perto do seu parceiro?\nA água e o sinal podem esperar.$"),
    EXP_PAIR("Your partner stays beside you.\nThe observations remain open.$", "Seu parceiro fica ao seu lado.\nAs observações continuam abertas.$"),
    EXP_PAIR("Wait together at this site?\nThe observations can wait.$", "Aguardar juntos neste local?\nAs observações podem esperar.$"),
    EXP_PAIR("You wait together.\nThe observations remain open.$", "Vocês aguardam juntos.\nAs observações continuam abertas.$"),
    EXP_PAIR("MIRA: Use the analysis terminal\nat the main laboratory.\pChoose Night sample there.\nYour prepared sample will wait.$", "MIRA: Use o terminal de análise\nno laboratório principal.\pEscolha Amostra noturna.\nSua amostra fica preparada.$"),
    EXP_PAIR("Analysis apparatus: night sample.\nThe same culture is ready.\pKeep the reference unchanged.\nChoose which condition to compare.$", "Aparelho: amostra noturna.\nA mesma cultura está preparada.\pMantenha a referência sem alteração.\nEscolha a condição a comparar.$"),
    EXP_PAIR("Your first companion is in the PC.\nBring it back into your party.$", "Seu primeiro parceiro está no PC.\nTraga-o de volta para a equipe.$"),
    EXP_PAIR("Your first companion has fainted.\nHelp it recover before continuing.$", "Seu primeiro parceiro desmaiou.\nCuide dele antes de continuar.$"),
    EXP_PAIR("Your first companion was not found.\nCheck your party and the PC.$", "Seu primeiro parceiro não foi achado.\nConfira sua equipe e o PC.$"),
    EXP_PAIR("Meet your first companion at the lab\nbefore preparing this expedition.$", "Encontre seu parceiro no laboratório\nantes de preparar esta expedição.$"),
    EXP_PAIR("This expedition is not prepared yet.\nAsk MIRA at the research post.$", "A expedição ainda não foi preparada.\nFale com MIRA no posto de pesquisa.$"),
};
static u16 UnavailablePage(void)
{
    u16 inspection = gHelixExpeditionView.inspection;
    u16 location = gHelixExpeditionView.location, action = gSpecialVar_0x8006;
    if (inspection == HELIX_SIGNAL_BOXED) return 25;
    if (inspection == HELIX_SIGNAL_FAINTED) return 26;
    if (inspection == HELIX_SIGNAL_MISSING) return 27;
    if (inspection == HELIX_SIGNAL_PENDING) return 28;
    if (inspection != HELIX_SIGNAL_READY) return 16;
    if (!gHelixExpeditionView.flags) return 29;
    if ((action == 2 || action == 3 || action == 9 || action == 10)
        && location >= 2 && location <= 3
        && gHelixExpeditionView.cooldownPlace == location) return 17;
    if (location == HELIX_EXPEDITION_STATION_LOCATION
        && (gHelixExpeditionView.flags & 6) != 6) return 1;
    return 15;
}
void BufferHelixExpeditionText(void)
{
    u16 page = gSpecialVar_0x8005;
    GetHelixExpeditionState();
    if (page >= 30 && page <= 33) page -= 11;
    else if (page == 20) page = gHelixExpeditionView.condition == 2 ? 10 : 9;
    else if (page == 21) page = gHelixExpeditionView.condition == 2 ? 13 : 12;
    else if (page == 15) page = UnavailablePage();
    if (gHelixExpeditionView.flags == 0xFFFF || page >= ARRAY_COUNT(sExpPages)) page = 16;
    gHelixExpeditionView.phase = page;
    StringCopy(gStringVar4, sExpPages[page][gHelixSettingsView.language == 1]);
}
#define EXP_OPTION(s) {COMPOUND_STRING(s), {NULL}}
static const struct MenuAction sExpMiraEn[] = {EXP_OPTION("Earlier study"), EXP_OPTION("Night expedition"), EXP_OPTION("Regional projects"), EXP_OPTION("Leave")};
static const struct MenuAction sExpMiraPt[] = {EXP_OPTION("Pesquisa anterior"), EXP_OPTION("Expedição noturna"), EXP_OPTION("Projetos regionais"), EXP_OPTION("Sair")};
static const struct MenuAction sExpFieldEn[] = {EXP_OPTION("Earlier observation"), EXP_OPTION("Night expedition"), EXP_OPTION("Advice"), EXP_OPTION("Stay close"), EXP_OPTION("Wait"), EXP_OPTION("Leave")};
static const struct MenuAction sExpFieldPt[] = {EXP_OPTION("Observação anterior"), EXP_OPTION("Expedição noturna"), EXP_OPTION("Conselho"), EXP_OPTION("Ficar perto"), EXP_OPTION("Aguardar"), EXP_OPTION("Sair")};
static const struct MenuAction sExpConditionsEn[] = {EXP_OPTION("Stable marker"), EXP_OPTION("Change sensor"), EXP_OPTION("Advice"), EXP_OPTION("Leave")};
static const struct MenuAction sExpConditionsPt[] = {EXP_OPTION("Marcador estável"), EXP_OPTION("Sensor de mudança"), EXP_OPTION("Conselho"), EXP_OPTION("Sair")};
static const struct MenuAction sExpStationEn[] = {EXP_OPTION("Companion analysis"), EXP_OPTION("Night sample"), EXP_OPTION("Leave")};
static const struct MenuAction sExpStationPt[] = {EXP_OPTION("Análise do parceiro"), EXP_OPTION("Amostra noturna"), EXP_OPTION("Sair")};
void ShowHelixExpeditionMenu(void)
{
    u16 menu = gSpecialVar_0x8007, task, location = Location(), pt = gHelixSettingsView.language == 1;
    const struct MenuAction *actions;
    ClearHelixExpeditionPreview();
    gSpecialVar_Result = 0;
    // Opening recipe/analysis keeps its original flow before a founder exists.
    if (menu == 4 && location == HELIX_EXPEDITION_STATION_LOCATION && HelixGenesisStage() < 6)
    { gSpecialVar_Result = 98; return; }
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS || menu < 1 || menu > 4
        || (menu == 1 && location != 1) || (menu == 2 && location != 2 && location != 3)
        || (menu >= 3 && location != HELIX_EXPEDITION_STATION_LOCATION)) return;
    actions = menu == 1 ? (pt ? sExpMiraPt : sExpMiraEn)
        : menu == 2 ? (pt ? sExpFieldPt : sExpFieldEn)
        : menu == 3 ? (pt ? sExpConditionsPt : sExpConditionsEn) : (pt ? sExpStationPt : sExpStationEn);
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0, actions, menu == 2 ? 6 : menu == 4 ? 3 : 4);
    gSpecialVar_Result = 99;
}
