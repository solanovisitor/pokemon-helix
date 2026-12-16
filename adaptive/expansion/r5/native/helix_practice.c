#include "global.h"
#include <stddef.h>
#include "battle.h"
#include "battle_setup.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "helix_decisions.h"
#include "helix_exercise.h"
#include "helix_genesis.h"
#include "helix_opponent.h"
#include "helix_practice.h"
#include "helix_tactical_training.h"
#if HELIX_EXPANSION_CATALOG_ENABLED
#include "helix_content_expansion.h"
#endif
#include "helix_preferences.h"
#include "helix_signal.h"
#include "main.h"
#include "pokemon.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "constants/trainers.h"
#include "constants/flags.h"

STATIC_ASSERT(sizeof(struct HelixPracticeSave) == 40, HelixPracticeSize);
STATIC_ASSERT(offsetof(struct HelixPracticeSave, crc) == 36, HelixPracticeCrcOffset);
STATIC_ASSERT(sizeof(struct SaveBlock3) <= 1624, HelixPracticeSaveBudget);
const volatile u32 gHelixPracticeSaveLayout[4] = {1,
    offsetof(struct SaveBlock3, helixPractice), 40, 36};
EWRAM_DATA volatile struct HelixPracticeView gHelixPracticeView = {0};

enum { PRACTICE_IDLE, PRACTICE_ARMED, PRACTICE_STARTED, PRACTICE_CAPTURED };
static EWRAM_DATA struct HelixExerciseOffer sExercisePreview = {0};
static EWRAM_DATA bool8 sExercisePreviewValid = FALSE;
static EWRAM_DATA struct
{
    u16 phase, style, outcome, partyCount;
    u16 expansionKit;
    struct Pokemon party[PARTY_SIZE];
    struct Bag bag;
    struct HelixPracticeSave record;
    u32 money, encryptionKey, previousStamp, exerciseStamp;
    u16 goalSlot, observedSlot;
    bool8 exercise, observed, trainingTrainerFlag;
    u8 trainer[4], namespace[12], genesis[52];
} sPractice = {0};

static u32 PracticeCrcStamp(const struct HelixPracticeSave *record, u32 stamp)
{
    u32 crc = 0xFFFFFFFFu, i, bit;
    for (i = 0; i < (record->version == 2 ? 40 : 36); i++)
    {
        crc ^= i < 36 ? ((const u8 *)record)[i] : ((const u8 *)&stamp)[i - 36];
        for (bit = 0; bit < 8; bit++) crc = (crc >> 1) ^ ((crc & 1u) ? 0xEDB88320u : 0);
    }
    return crc ^ 0xFFFFFFFFu;
}

static u32 PracticeCrc(const struct HelixPracticeSave *record)
{ return PracticeCrcStamp(record, gSaveBlock3Ptr->helixPracticeExerciseStamp); }

static void OwnerTag(u32 tag[2])
{
    u32 i;
    const u8 *space = (const u8 *)gSaveBlock3Ptr->helixUniversal.namespace;
    // Two deterministic integrity tags; these are not cryptographic signatures.
    tag[0] = 2166136261u; tag[1] = 0x9E3779B9u;
    for (i = 0; i < 16; i++)
    {
        u8 byte = i < 4 ? gSaveBlock2Ptr->playerTrainerId[i] : space[i - 4];
        tag[0] = (tag[0] ^ byte) * 16777619u;
        tag[1] = (tag[1] ^ byte) * 2246822519u;
    }
}

static bool32 PracticeRead(struct HelixPracticeSave *record)
{
    u32 i, tag[2];
    bool32 nonzero = FALSE;
    if (gSaveBlock1Ptr == NULL || gSaveBlock2Ptr == NULL || gSaveBlock3Ptr == NULL
        || gHelixPracticeSaveLayout[0] != 1 || gHelixPracticeSaveLayout[2] != 40) return FALSE;
    memcpy(record, &gSaveBlock3Ptr->helixPractice, sizeof(*record));
    for (i = 0; i < sizeof(*record); i++) if (((const u8 *)record)[i]) nonzero = TRUE;
    if (!nonzero) return TRUE;
    OwnerTag(tag);
    return record->magic == HELIX_PRACTICE_MAGIC && (record->version == 1 || record->version == 2)
        && record->style <= 3 && record->completed
        && (u32)record->wins + record->losses + record->draws == record->completed
        && record->outcome >= B_OUTCOME_WON && record->outcome <= B_OUTCOME_DREW
        && (record->outcome != B_OUTCOME_WON || record->wins)
        && (record->outcome != B_OUTCOME_LOST || record->losses)
        && (record->outcome != B_OUTCOME_DREW || record->draws)
        && ((record->version == 1 && !record->reserved[0] && !record->reserved[1] && !record->reserved[2])
            || (record->version == 2 && gSaveBlock3Ptr->helixPracticeExerciseStamp
                && record->reserved[0] >= 1 && record->reserved[0] <= 3
                && record->reserved[1] >= 1 && record->reserved[1] <= 4
                && record->reserved[2] <= 4
                && ((record->reserved[0] == 3) == (record->reserved[2] == 0))
                && (record->reserved[0] != 1 || record->reserved[1] == record->reserved[2])
                && (record->reserved[0] != 2 || record->reserved[1] != record->reserved[2])))
        && !memcmp(record->packagePin, gHelixGenesisPackageHash, 12)
        && !memcmp(record->ownerTag, tag, sizeof(tag)) && record->crc == PracticeCrc(record);
}

static bool32 PracticePlace(void)
{
    s16 x, y;
    if (gMain.inBattle || gSaveBlock1Ptr == NULL) return FALSE;
    GetXYCoordsOneStepInFrontOfPlayer(&x, &y);
    return gSaveBlock1Ptr->location.mapGroup == 2 && gSaveBlock1Ptr->location.mapNum == 5
        && x == 16 && y == 18;
}

static bool32 SameOwner(void)
{
    // Normal battle initialization relocates SaveBlock1/2 and rotates the key.
    // Bind unchanged owner/progress data, never their temporary RAM addresses.
    return sPractice.phase && gSaveBlock1Ptr && gSaveBlock2Ptr && gSaveBlock3Ptr
        && !memcmp(sPractice.trainer, gSaveBlock2Ptr->playerTrainerId, 4)
        && !memcmp(sPractice.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12)
        && !memcmp(sPractice.genesis, gSaveBlock1Ptr->filler1, sizeof(sPractice.genesis))
        && !memcmp(&sPractice.record, &gSaveBlock3Ptr->helixPractice, sizeof(sPractice.record))
        && sPractice.previousStamp == gSaveBlock3Ptr->helixPracticeExerciseStamp;
}

static void RestorePocket(struct ItemSlot *slots, u32 count, u16 keyDelta)
{
    u32 i;
    for (i = 0; i < count; i++) slots[i].quantity ^= keyDelta;
}

static void RestoreResources(void)
{
    u32 keyDelta = sPractice.encryptionKey ^ gSaveBlock2Ptr->encryptionKey;
    // Only quantities are encrypted; item IDs and all other bag bytes stay exact.
    RestorePocket(sPractice.bag.items, ARRAY_COUNT(sPractice.bag.items), keyDelta);
    RestorePocket(sPractice.bag.keyItems, ARRAY_COUNT(sPractice.bag.keyItems), keyDelta);
    RestorePocket(sPractice.bag.pokeBalls, ARRAY_COUNT(sPractice.bag.pokeBalls), keyDelta);
    RestorePocket(sPractice.bag.TMsHMs, ARRAY_COUNT(sPractice.bag.TMsHMs), keyDelta);
    RestorePocket(sPractice.bag.berries, ARRAY_COUNT(sPractice.bag.berries), keyDelta);
    gSaveBlock1Ptr->bag = sPractice.bag;
    gSaveBlock1Ptr->money = sPractice.money ^ keyDelta;
}

bool32 HelixPractice_IsActive(void)
{
    return SameOwner() && TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_PRACTICE;
}
u16 HelixPractice_Style(void) { return HelixPractice_IsActive() ? sPractice.style : 0; }
u16 HelixPractice_ExpansionKit(void) { return HelixPractice_IsActive() ? sPractice.expansionKit : 0; }

void HelixPractice_Reset(void)
{
    memset(&sPractice, 0, sizeof(sPractice));
    memset(&sExercisePreview, 0, sizeof(sExercisePreview)); sExercisePreviewValid = FALSE;
    memset((void *)&gHelixPracticeView, 0, sizeof(gHelixPracticeView));
}

void GetHelixPracticeState(void)
{
    struct HelixPracticeSave record;
    struct BoxPokemon mon;
    bool32 valid = PracticeRead(&record);
    bool32 eligible = valid && !sPractice.phase && PracticePlace() && record.completed < 65535
        && gPartiesCount[B_TRAINER_PLAYER] >= 1 && gPartiesCount[B_TRAINER_PLAYER] <= PARTY_SIZE
        && HelixGenesisPracticeEligible() && HelixSignalInspect(&mon) == HELIX_SIGNAL_READY;
    gHelixPracticeView.version = 1;
    gHelixPracticeView.phase = sPractice.phase;
    gHelixPracticeView.style = sPractice.style;
    gHelixPracticeView.outcome = sPractice.outcome;
    gHelixPracticeView.valid = valid;
    gHelixPracticeView.eligible = eligible;
    gHelixPracticeView.completed = valid ? record.completed : 0;
    gHelixPracticeView.wins = valid ? record.wins : 0;
    gHelixPracticeView.losses = valid ? record.losses : 0;
    gHelixPracticeView.draws = valid ? record.draws : 0;
    gSpecialVar_Result = eligible;
}

void PrepareHelixPractice(void)
{
    u16 style = gSpecialVar_0x8004;
    struct HelixExerciseOffer offer;
    bool32 exercise = style == 4;
    u16 expansionKit = 0;
#if HELIX_EXPANSION_CATALOG_ENABLED
    if (style == 5 || style == 6) { expansionKit = style - 1; style = style == 5 ? 2 : 3; }
#endif
    if (style == HELIX_TRAINING_STYLE_REQUEST) { expansionKit = HELIX_TRAINING_PROFILE; style = 3; }
    if (exercise) {
        if (!HELIX_PRACTICE_STYLES_ENABLED || !HelixExercisePeek(&offer) || !sExercisePreviewValid
            || memcmp(&offer, &sExercisePreview, sizeof(offer))) { gSpecialVar_Result = 0; return; }
        style = offer.style;
    }
    GetHelixPracticeState();
    if (!gSpecialVar_Result || style > 3 || (!HELIX_PRACTICE_STYLES_ENABLED && style))
    { gSpecialVar_Result = 0; return; }
    if (!PracticeRead(&sPractice.record)) { gSpecialVar_Result = 0; return; }
    sExercisePreviewValid = FALSE;
    sPractice.expansionKit = expansionKit;
    sPractice.trainingTrainerFlag = FlagGet(TRAINER_FLAGS_START + TRAINER_HELIX_PRACTICE);
    sPractice.previousStamp = gSaveBlock3Ptr->helixPracticeExerciseStamp;
    sPractice.exercise = exercise;
    if (exercise) {
        sPractice.goalSlot = offer.goalSlot; sPractice.exerciseStamp = HelixExerciseStamp(&offer);
        HelixExerciseConsume();
    }
    sPractice.money = gSaveBlock1Ptr->money; sPractice.encryptionKey = gSaveBlock2Ptr->encryptionKey;
    sPractice.bag = gSaveBlock1Ptr->bag;
    memcpy(sPractice.party, gParties[B_TRAINER_PLAYER], sizeof(sPractice.party));
    sPractice.partyCount = gPartiesCount[B_TRAINER_PLAYER];
    memcpy(sPractice.trainer, gSaveBlock2Ptr->playerTrainerId, 4);
    memcpy(sPractice.namespace, gSaveBlock3Ptr->helixUniversal.namespace, 12);
    memcpy(sPractice.genesis, gSaveBlock1Ptr->filler1, sizeof(sPractice.genesis));
    sPractice.style = style; sPractice.outcome = 0; sPractice.phase = PRACTICE_ARMED;
    if (expansionKit == HELIX_TRAINING_PROFILE && !HelixTrainingInstallKit()) {
        memcpy(gParties[B_TRAINER_PLAYER], sPractice.party, sizeof(sPractice.party));
        HelixPractice_Reset(); gSpecialVar_Result = 0; return;
    }
    HelixOpponentReset();
    gHelixPracticeView.phase = PRACTICE_ARMED; gHelixPracticeView.style = style;
    gHelixPracticeView.eligible = 0;
    HelixDecisionsBeginBattle();
    gSpecialVar_Result = 1;
}

bool32 HelixPractice_CreateTrainerParty(struct Pokemon *party, u16 trainer)
{
    if (trainer != TRAINER_HELIX_PRACTICE || sPractice.phase != PRACTICE_ARMED || !SameOwner()) return FALSE;
#if HELIX_EXPANSION_CATALOG_ENABLED
    if (sPractice.expansionKit == HELIX_TRAINING_PROFILE) { if (!HelixTrainingCreateOpponent(party)) return FALSE; }
    else if (sPractice.expansionKit) { if (!HelixExpansionCreateOpponent(party, sPractice.expansionKit)) return FALSE; }
    else
#endif
    if (!HelixGenesisPreparePracticeParty(party)) return FALSE;
    sPractice.phase = PRACTICE_STARTED; gHelixPracticeView.phase = PRACTICE_STARTED;
    return TRUE;
}

void HelixPractice_CaptureOutcome(void)
{
    const struct Pokemon *opponent = &gParties[B_TRAINER_OPPONENT_A][0];
    if (!HelixPractice_IsActive() || sPractice.phase != PRACTICE_STARTED
        || !(gBattleTypeFlags & BATTLE_TYPE_TRAINER)
        || (sPractice.expansionKit ?
#if HELIX_EXPANSION_CATALOG_ENABLED
            (sPractice.expansionKit == HELIX_TRAINING_PROFILE ? !HelixTrainingOpponentIdentity() : !HelixExpansionBattleIsActive())
#else
            TRUE
#endif
            : (opponent->box.personality != gHelixGenesisPersonalities[2] || !HelixGenesisBaseStat(opponent, 0, 0)))
        || !((gBattleOutcome >= B_OUTCOME_WON && gBattleOutcome <= B_OUTCOME_DREW)
             || gBattleOutcome == B_OUTCOME_FORFEITED)) return;
    sPractice.outcome = gBattleOutcome == B_OUTCOME_FORFEITED ? B_OUTCOME_LOST : gBattleOutcome;
    sPractice.phase = PRACTICE_CAPTURED;
    gHelixPracticeView.phase = PRACTICE_CAPTURED; gHelixPracticeView.outcome = sPractice.outcome;
}

void FinishHelixPractice(void)
{
    struct HelixPracticeSave record;
    u16 outcome = sPractice.outcome;
    bool32 receipt;
    gSpecialVar_Result = 0;
    // Never replace a live battle party or a different loaded save.
    if (gMain.inBattle) return;
    if (!SameOwner()) { HelixOpponentReset(); HelixPractice_Reset(); return; }
    receipt = sPractice.phase == PRACTICE_CAPTURED && HelixPractice_IsActive()
        && HelixGenesisPracticeEligible() && PracticeRead(&record)
        && !memcmp(&record, &sPractice.record, sizeof(record)) && record.completed < 65535;
    memcpy(gParties[B_TRAINER_PLAYER], sPractice.party, sizeof(sPractice.party));
    gPartiesCount[B_TRAINER_PLAYER] = sPractice.partyCount;
    RestoreResources();
    if (sPractice.expansionKit == HELIX_TRAINING_PROFILE) {
        if (sPractice.trainingTrainerFlag) FlagSet(TRAINER_FLAGS_START + TRAINER_HELIX_PRACTICE);
        else FlagClear(TRAINER_FLAGS_START + TRAINER_HELIX_PRACTICE);
    }
    // Training has no persistent receipt. Restore the entire original party
    // and resources above, preserving earlier practice and expansion progress.
    if (receipt && sPractice.expansionKit != HELIX_TRAINING_PROFILE)
    {
        record.magic = HELIX_PRACTICE_MAGIC; record.version = sPractice.exercise ? 2 : 1; record.style = sPractice.style;
        memset(record.reserved, 0, sizeof(record.reserved));
        if (sPractice.exercise) {
            record.reserved[0] = !sPractice.observed ? 3 : sPractice.observedSlot == sPractice.goalSlot ? 1 : 2;
            record.reserved[1] = sPractice.goalSlot + 1;
            record.reserved[2] = sPractice.observed ? sPractice.observedSlot + 1 : 0;
        }
        record.completed++; record.outcome = outcome;
        if (outcome == B_OUTCOME_WON) record.wins++;
        else if (outcome == B_OUTCOME_LOST) record.losses++;
        else record.draws++;
        memcpy(record.packagePin, gHelixGenesisPackageHash, 12);
        OwnerTag(record.ownerTag);
        gSaveBlock3Ptr->helixPracticeExerciseStamp = sPractice.exercise ? sPractice.exerciseStamp : 0;
        record.crc = PracticeCrc(&record);
        memcpy(&gSaveBlock3Ptr->helixPractice, &record, sizeof(record));
#if HELIX_EXPANSION_CATALOG_ENABLED
        if (outcome == B_OUTCOME_WON && sPractice.expansionKit) HelixExpansionRecordWin(sPractice.expansionKit);
#endif
    }
    HelixOpponentReset();
    HelixPractice_Reset();
    GetHelixPracticeState();
    gHelixPracticeView.outcome = outcome;
    gSpecialVar_Result = receipt;
}

// Called only at the ordinary player A-commit boundary, after menu validation.
void HelixPracticeBeforeChoice(u32 battler, u32 slot)
{
    const volatile struct HelixDecisionSnapshot *snapshot = &gHelixDecisionSnapshot;
    if (battler || slot >= 4 || !sPractice.exercise || sPractice.observed
        || sPractice.phase != PRACTICE_STARTED || !HelixPractice_IsActive()
        || !gMain.inBattle || gBattleOutcome || snapshot->status != HELIX_DECISION_READY
        || snapshot->menu != 2 || snapshot->turn != 0 || snapshot->sequence & 1
        || snapshot->sequence != snapshot->sequenceEnd || !(snapshot->legalMask & (1u << slot))
        || !snapshot->battlers[0].pp[slot]) return;
    sPractice.observed = TRUE; sPractice.observedSlot = slot;
}

bool32 HelixPracticeExerciseContext(struct HelixExerciseContext *context)
{
    struct HelixPracticeSave record; struct BoxPokemon mon; u32 i;
    if (!PracticeRead(&record)) return FALSE;
    context->previousStamp = record.version == 2 ? gSaveBlock3Ptr->helixPracticeExerciseStamp : 0;
    OwnerTag(context->ownerTag); context->completed = record.completed; context->practiceCrc = record.crc;
    context->namespaceHash = 2166136261u;
    for (i = 0; i < 12; i++) context->namespaceHash = (context->namespaceHash ^ ((u8 *)gSaveBlock3Ptr->helixUniversal.namespace)[i]) * 16777619u;
    context->receiptVersion = record.version;
    if (record.version == 2) { context->result = record.reserved[0]; context->goal = record.reserved[1]; context->observed = record.reserved[2]; }
    context->status = !sPractice.phase && PracticePlace() && record.completed < 65535
        && gPartiesCount[B_TRAINER_PLAYER] >= 1 && gPartiesCount[B_TRAINER_PLAYER] <= PARTY_SIZE
        && HelixGenesisPracticeEligible() && HelixSignalInspect(&mon) == HELIX_SIGNAL_READY;
    return TRUE;
}

#define PRACTICE_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sPracticePages[][2] = {
    PRACTICE_PAIR("NOA: Want a separate practice?\nYour first victory stays recorded.\pNo XP or money. Your team and bag\nreturn exactly as they were.$", "NOA: Quer um treino separado?\nSua primeira vitória fica registrada.\pSem XP ou dinheiro. Equipe e Bolsa\nvoltam como estavam.$"),
    PRACTICE_PAIR("Choose a local opponent style.\nEach acts within this battle's rules.\pSELECT at the move menu opens\na local tip. A/B returns to moves.$", "Escolha um estilo local da oponente.\nCada um segue as regras da batalha.\pSELECT nos golpes abre uma dica\nlocal. A/B volta aos golpes.$"),
    PRACTICE_PAIR("Start this practice now?\nThe choice is yours on every turn.$", "Começar este treino agora?\nVocê escolhe a ação em cada turno.$"),
    PRACTICE_PAIR("Practice recorded separately.\nYour team and bag are restored.\pYour first duel's result, attempts\nand rewards stay as they were.$", "Treino registrado à parte.\nSua equipe e Bolsa foram restauradas.\pResultado, tentativas e recompensas\ndo primeiro duelo ficam como estavam.$"),
    PRACTICE_PAIR("Practice is unavailable now.\nBring your healthy companion after\ncompleting our first duel.$", "O treino está indisponível agora.\nTraga seu parceiro com saúde após\nconcluir nosso primeiro duelo.$"),
    PRACTICE_PAIR("No practice started.\nWe can try another time.$", "Nenhum treino começou.\nPodemos tentar outra hora.$"),
    PRACTICE_PAIR("This practice could not be recorded.\nNo separate result was added.$", "Este treino não pôde ser registrado.\nNenhum resultado separado foi salvo.$"),
    PRACTICE_PAIR("Local practice uses the usual rules.\nSELECT at the move menu opens\na local tip. A/B returns to moves.$", "O treino local usa as regras usuais.\nSELECT nos golpes abre uma dica\nlocal. A/B volta aos golpes.$"),
};
void BufferHelixPracticeText(void)
{
    u16 page = gSpecialVar_0x8005;
    if (page >= ARRAY_COUNT(sPracticePages)) page = 4;
    if (page == 4 || page == 5 || page == 6) sExercisePreviewValid = FALSE;
    if (page == 1 && !HELIX_PRACTICE_STYLES_ENABLED) page = 7;
    if (page == 2 && gSpecialVar_0x8004 == 4) {
        struct HelixExerciseOffer offer;
        static const u16 moveIds[] = {33, 45, 55, 93, 106, 129};
        static const u8 *const names[][2] = {
            PRACTICE_PAIR("Tackle$", "Investida$"), PRACTICE_PAIR("Growl$", "Rosnar$"),
            PRACTICE_PAIR("Water Gun$", "Jato d'água$"), PRACTICE_PAIR("Confusion$", "Confusão$"),
            PRACTICE_PAIR("Harden$", "Endurecer$"), PRACTICE_PAIR("Swift$", "Estrelas$")};
        static const u8 *const styles[][2] = {PRACTICE_PAIR("Tutor$", "Tutora$"), PRACTICE_PAIR("Cautious$", "Cautelosa$"),
            PRACTICE_PAIR("Aggressive$", "Agressiva$"), PRACTICE_PAIR("Tactical$", "Tática$")};
        u16 pt = HelixPreferences_LoadLanguage() == 1, i, move;
        sExercisePreviewValid = FALSE;
        if (HelixExercisePeek(&offer)) {
            move = GetMonData(&gParties[B_TRAINER_PLAYER][0], MON_DATA_MOVE1 + offer.goalSlot);
            for (i = 0; i < ARRAY_COUNT(moveIds); i++) if (moveIds[i] == move) break;
            if (i < ARRAY_COUNT(moveIds)) {
                sExercisePreview = offer; sExercisePreviewValid = TRUE;
                StringCopy(gStringVar4, pt ? COMPOUND_STRING("Meta: $") : COMPOUND_STRING("Goal: $"));
                StringAppend(gStringVar4, names[i][pt]);
                StringAppend(gStringVar4, pt ? COMPOUND_STRING("\nPrimeiro turno.\nOponente: $") : COMPOUND_STRING("\nFirst turn.\nOpponent: $"));
                StringAppend(gStringVar4, styles[offer.style][pt]);
                StringAppend(gStringVar4, pt ? COMPOUND_STRING("\pNova batalha, não o estado antigo.\nResultado melhor não é garantido.\pComeçar este exercício?$") : COMPOUND_STRING("\pNew battle, not the recorded state.\nA better outcome is not guaranteed.\pStart this exercise?$"));
                return;
            }
        }
        page = 4;
    }
    if (page == 3 && gSaveBlock3Ptr->helixPractice.version == 2) {
        static const u8 *const results[][2] = {
            PRACTICE_PAIR("Exercise recorded: no first-turn\nmove was observed. Team restored.$", "Exercício salvo: nenhum golpe do\nprimeiro turno observado. Equipe salva.$"),
            PRACTICE_PAIR("Exercise recorded: you chose the\nrequested move. Team restored.\pThis checks your choice, not a\nguaranteed battle outcome.$", "Exercício salvo: você escolheu\no golpe pedido. Equipe restaurada.\pIsso verifica a escolha, não uma\ngarantia de resultado na batalha.$"),
            PRACTICE_PAIR("Exercise recorded: you chose a\ndifferent move. Team restored.\pYou can compare the decision with\nthe recorded replay lesson.$", "Exercício salvo: você escolheu\noutro golpe. Equipe restaurada.\pCompare sua decisão com a lição\nregistrada do replay.$")
        };
        u16 result = gSaveBlock3Ptr->helixPractice.reserved[0];
        StringCopy(gStringVar4, results[result < 3 ? result : 0][HelixPreferences_LoadLanguage() == 1]); return;
    }
    StringCopy(gStringVar4, sPracticePages[page][HelixPreferences_LoadLanguage() == 1]);
}
#define PRACTICE_OPTION(text) {COMPOUND_STRING(text), {NULL}}
static const struct MenuAction sPracticeEn[] = {PRACTICE_OPTION("Tutor"), PRACTICE_OPTION("Cautious"), PRACTICE_OPTION("Aggressive"), PRACTICE_OPTION("Tactical"), PRACTICE_OPTION("Leave")};
static const struct MenuAction sPracticePt[] = {PRACTICE_OPTION("Tutora"), PRACTICE_OPTION("Cautelosa"), PRACTICE_OPTION("Agressiva"), PRACTICE_OPTION("Tática"), PRACTICE_OPTION("Sair")};
static const struct MenuAction sExerciseEn[] = {PRACTICE_OPTION("Tutor"), PRACTICE_OPTION("Cautious"), PRACTICE_OPTION("Aggressive"), PRACTICE_OPTION("Tactical"), PRACTICE_OPTION("Replay exercise"), PRACTICE_OPTION("Leave")};
static const struct MenuAction sExercisePt[] = {PRACTICE_OPTION("Tutora"), PRACTICE_OPTION("Cautelosa"), PRACTICE_OPTION("Agressiva"), PRACTICE_OPTION("Tática"), PRACTICE_OPTION("Exercício replay"), PRACTICE_OPTION("Sair")};
static const struct MenuAction sPracticeBaseEn[] = {PRACTICE_OPTION("Local practice"), PRACTICE_OPTION("Leave")};
static const struct MenuAction sPracticeBasePt[] = {PRACTICE_OPTION("Treino local"), PRACTICE_OPTION("Sair")};
void ShowHelixPracticeMenu(void)
{
    u16 task, pt = HelixPreferences_LoadLanguage() == 1;
    struct HelixExerciseOffer offer;
    bool32 exercise = HELIX_PRACTICE_STYLES_ENABLED && HelixExercisePeek(&offer);
    sExercisePreviewValid = FALSE;
    GetHelixPracticeState();
    if (!gSpecialVar_Result) return;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    gSpecialVar_Result = 0;
    if (task == NUM_TASKS) return;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0,
        exercise ? (pt ? sExercisePt : sExerciseEn) : HELIX_PRACTICE_STYLES_ENABLED ? (pt ? sPracticePt : sPracticeEn) : (pt ? sPracticeBasePt : sPracticeBaseEn),
        exercise ? 6 : HELIX_PRACTICE_STYLES_ENABLED ? 5 : 2);
    gSpecialVar_0x8009 = exercise ? 5 : HELIX_PRACTICE_STYLES_ENABLED ? 4 : 1;
    gSpecialVar_Result = 99;
}
