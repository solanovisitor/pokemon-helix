#include "global.h"
#include "battle.h"
#include "battle_setup.h"
#include "event_data.h"
#include "helix_genesis.h"
#include "helix_content_expansion.h"
#include "helix_practice.h"
#include "helix_preferences.h"
#include "helix_tactical_training.h"
#include "helix_training_data.h"
#include "pokemon.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "constants/trainers.h"

STATIC_ASSERT(sizeof(struct SaveBlock3) == 1624, TrainingSaveSizeUnchanged);
const u32 gHelixTrainingDescriptor[8] = {1, 6, 3, 0, 1624, 40, 182, 4};
static EWRAM_DATA bool8 sConstructing = FALSE;

static bool32 Owner(void)
{
    u32 i;
    u8 trial = 0, field = 0;
    if (!gSaveBlock1Ptr || !gSaveBlock2Ptr || !gSaveBlock3Ptr || !HelixGenesisCanContinue()) return FALSE;
    for (i = 0; i < 8; i++) {
        if (FlagGet(0x8F0 + i)) trial |= 1 << i;
        if (FlagGet(0x8F8 + i)) field |= 1 << i;
    }
    return (trial == 0 || trial == 0xA1 || trial == 0xA3 || trial == 0xA5 || trial == 0xA7)
        && (field == 0 || (field >= 0xB1 && field <= 0xB6));
}
bool32 HelixTrainingIsActive(void)
{
    return Owner() && HelixPractice_IsActive() && HelixPractice_ExpansionKit() == HELIX_TRAINING_PROFILE;
}
u16 HelixTrainingProfile(const struct Pokemon *mon)
{
    struct BoxPokemon copy;
    if (!mon || !Owner() || (!sConstructing && !HelixTrainingIsActive())) return 0;
    copy = mon->box;
    if (copy.personality != sHelixTrainingProfile.personality || copy.otId != sHelixTrainingProfile.otId
        || GetBoxMonData(&copy, MON_DATA_SPECIES) != sHelixTrainingProfile.species
        || GetBoxMonData(&copy, MON_DATA_IS_EGG) || GetBoxMonData(&copy, MON_DATA_SANITY_IS_BAD_EGG)) return 0;
    return HELIX_TRAINING_PROFILE;
}
u8 HelixTrainingBaseStat(const struct Pokemon *mon, u32 stat, u8 fallback)
{
    return stat < 6 && HelixTrainingProfile(mon) ? sHelixTrainingProfile.stats[stat] : fallback;
}
void HelixTrainingApplyTypes(const struct Pokemon *mon, struct BattlePokemon *battle)
{
    if (HelixTrainingProfile(mon)) {
        battle->types[0] = sHelixTrainingProfile.types[0];
        battle->types[1] = sHelixTrainingProfile.types[1];
    }
}
bool32 HelixTrainingCreateOpponent(struct Pokemon *party)
{
    u32 data, i;
    if (!HelixTrainingIsActive()) return FALSE;
    memset(party, 0, PARTY_SIZE * sizeof(*party));
    sConstructing = TRUE;
    CreateMonWithIVs(&party[0], sHelixTrainingProfile.species, 5, sHelixTrainingProfile.personality,
        OTID_STRUCT_PRESET(sHelixTrainingProfile.otId), 15);
    SetMonData(&party[0], MON_DATA_NICKNAME, sHelixTrainingProfile.name);
    SetMonData(&party[0], MON_DATA_OT_NAME, COMPOUND_STRING("NOA"));
    data = BLOCK_AI_DYNAMAX; SetMonData(&party[0], MON_DATA_DYNAMAX_LEVEL, &data);
    data = TYPE_MYSTERY; SetMonData(&party[0], MON_DATA_TERA_TYPE, &data);
    data = HelixGenesisRivalExperience(); SetMonData(&party[0], MON_DATA_EXP, &data);
    for (i = 0; i < 4; i++) SetMonMoveSlot(&party[0], sHelixTrainingProfile.moves[i], i);
    CalculateMonStats(&party[0]);
    sConstructing = FALSE;
    return TRUE;
}
u16 HelixTrainingOpponentIdentity(void)
{
    u32 i;
    struct Pokemon *mon = &gParties[B_TRAINER_OPPONENT_A][0];
    if (!HelixTrainingIsActive() || !HelixTrainingProfile(mon)) return 0;
    for (i = 0; i < 4; i++)
        if (GetMonData(mon, MON_DATA_MOVE1 + i) != sHelixTrainingProfile.moves[i]) return 0;
    return HELIX_TRAINING_PROFILE;
}
bool32 HelixTrainingInstallKit(void)
{
    struct BoxPokemon founder;
    u32 slot;
    // The practice owner has already captured the whole original party and bag.
    if (!Owner() || gPartiesCount[B_TRAINER_PLAYER] != 1
        || HelixGenesisInspect(&founder) != HELIX_INSPECT_PARTY) return FALSE;
    for (slot = 0; slot < gPartiesCount[B_TRAINER_PLAYER]; slot++)
        if (!memcmp(&founder, &gParties[B_TRAINER_PLAYER][slot].box, sizeof(founder))) break;
    if (slot != 0) return FALSE; // The authenticated companion must lead this singles exercise.
    SetMonMoveSlot(&gParties[B_TRAINER_PLAYER][0], MOVE_TACKLE, 0);
    SetMonMoveSlot(&gParties[B_TRAINER_PLAYER][0], MOVE_WATER_GUN, 1);
    SetMonMoveSlot(&gParties[B_TRAINER_PLAYER][0], MOVE_HARDEN, 2);
    SetMonMoveSlot(&gParties[B_TRAINER_PLAYER][0], MOVE_PROTECT, 3);
    return TRUE;
}

#define PAIR(en,pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sPages[][2] = {
    PAIR("NOA: Try BRISA's rhythm lesson?\nYour earlier trials stay available.$", "NOA: Quer treinar o ritmo de BRISA?\nSeus desafios anteriores continuam.$"),
    PAIR("BRISA protects first, then attacks.\nShe repeats while Protect has PP.\pAttack her shield, or use Harden\nto raise Defense for physical hits.\pAgainst an attack, Protect can help.\nRepeating it can fail. SELECT: tip.$", "BRISA usa Protect, depois ataca.\nRepete enquanto Protect tem PP.\pAtacar o escudo ou usar Harden?\nHarden aumenta a Defesa física.\pProtect pode bloquear um ataque.\nRepetir pode falhar. SELECT: dica.$"),
    PAIR("Use a temporary four-move kit?\nTackle, Water Gun, Harden, Protect.\pYour usual moves, team and bag\nreturn after the lesson. No rewards.$", "Usar quatro golpes só neste treino?\nTackle, Water Gun, Harden, Protect.\pGolpes, equipe e Bolsa voltam\nao sair. Não há recompensa.$"),
    PAIR("Begin the rhythm lesson now?\nYou choose every turn. RUN leaves.$", "Começar o treino de ritmo agora?\nVocê escolhe. FUGIR encerra.$"),
    PAIR("Lesson ended. Your team and bag\nare restored. Try another choice\lwhenever you want.$", "Treino encerrado. Equipe e Bolsa\nrestauradas. Volte quando quiser\lpara tentar outra escolha.$"),
    PAIR("No lesson started. Your team\nand saved projects stay as they were.$", "Nenhum treino começou. Sua equipe\ne seus projetos ficam como estavam.$"),
    PAIR("Bring only your healthy companion\nafter the first duel.$", "Traga só seu parceiro, com saúde,\napós o primeiro duelo.$"),
};
void BufferHelixTrainingText(void)
{
    u16 page = gSpecialVar_0x8005;
    if (page >= ARRAY_COUNT(sPages)) page = 6;
    StringCopy(gStringVar4, sPages[page][HelixPreferences_LoadLanguage() == 1]);
}
#define OPTION(t) {COMPOUND_STRING(t), {NULL}}
static const struct MenuAction sEn[] = {OPTION("Earlier trials"), OPTION("Rhythm lesson"), OPTION("Leave")};
static const struct MenuAction sPt[] = {OPTION("Desafios anteriores"), OPTION("Treino de ritmo"), OPTION("Sair")};
void ShowHelixTrainingMenu(void)
{
    u16 task;
    gSpecialVar_Result = 0;
    for (task = 0; task < NUM_TASKS && gTasks[task].isActive; task++);
    if (task == NUM_TASKS) return;
    DrawMultichoiceMenuInternal(0, 0, MULTI_BRINEY_ON_DEWFORD, FALSE, 0,
        HelixPreferences_LoadLanguage() == 1 ? sPt : sEn, 3);
    gSpecialVar_Result = 99;
}
