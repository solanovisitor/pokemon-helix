#include "constants/helix_public_fixture.h"
#include "global.h"
#include "helix_genesis.h"
#include "helix_settings.h"
#include "pokemon.h"
#include "event_data.h"
#include "string_util.h"
#include "text.h"
#include "constants/ai_bridge.h"
#include "constants/species.h"

// Authored notes for the two retained founders, not inferred from personal DNA.
// Inspect the current save on every page; the prepared recipe is never a party.
#define LAB_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
// Detail copy is reviewed against this immutable package. A later package may
// reuse the same native species slots but must supply its own accepted notes.
static const u8 sNotesPackageHash[32] = HELIX_PUBLIC_NOTES_PACKAGE_HASH;
static const u8 sCoralPackageHash[32] = HELIX_PUBLIC_CORAL_PACKAGE_HASH;
static const u8 *const sNotesUnavailable[2] = LAB_PAIR(
    "We can't read these origin notes now.\nPlease check with the lab.$",
    "Não podemos ler as notas de origem.\nConfira com a equipe do laboratório.$");
static const u8 *const sInvalid[2] = LAB_PAIR(
    "We couldn't read these notes.\nPlease check with the lab.$",
    "Não conseguimos ler estas notas.\nConfira com a equipe do laboratório.$");
static const u8 *const sMissing[2] = LAB_PAIR(
    "Your companion isn't in your party\nor PC. Check with the lab staff.$",
    "Seu companheiro não está na equipe\nnem no PC. Fale com a equipe do lab.$");
static const u8 *const sPending[5][2] = {
    LAB_PAIR("No companion has hatched yet.\nFirst, speak to LIA at reception.$", "Seu companheiro ainda não nasceu.\nPrimeiro, fale com LIA na recepção.$"),
    LAB_PAIR("Next, use the analysis bench\non the north side of the lab.$", "Agora, use a bancada de análise\nno lado norte do laboratório.$"),
    LAB_PAIR("Your choice is ready to prepare.\nUse the terminal on the left wall.$", "Sua escolha está pronta.\nUse o terminal na parede esquerda.$"),
    LAB_PAIR("Your companion is not born yet.\nUse the incubator beside INA.$", "Seu companheiro ainda não nasceu.\nUse a incubadora ao lado de INA.$"),
    LAB_PAIR("Your companion is ready to hatch!\nReturn to the incubator beside INA.$", "Seu companheiro já pode nascer!\nVolte à incubadora ao lado de INA.$"),
};
static const u8 *const sParty[2] = LAB_PAIR(
    "{STR_VAR_1}  Lv. {STR_VAR_2}\nTraveling with you.\pOpen POKéMON, then SUMMARY\nto see its moves and progress.$",
    "{STR_VAR_1}  Nv. {STR_VAR_2}\nNa sua equipe.\pAbra POKéMON e depois RESUMO\npara ver golpes e progresso.$");
static const u8 *const sBoxed[2] = LAB_PAIR(
    "{STR_VAR_1}  Lv. {STR_VAR_2}\nResting in your PC.\pWithdraw it at the POKéMON CENTER\nto explore together again.$",
    "{STR_VAR_1}  Nv. {STR_VAR_2}\nDescansando no PC.\pRetire-o no CENTRO POKéMON\npara explorarem juntos de novo.$");
static const u8 *const sOrigins[2][2] = {
    LAB_PAIR("We used an ancient sample\nand a donor from the coast.\pThe sample is not a living parent.\nIt's material used in this game.\pThe paddle feet look like the donor's.\nThe shell recalls the ancient armor.$", "Usamos uma amostra antiga\ne um doador do litoral.\pA amostra não é um pai vivo.\nÉ um material usado neste jogo.\pOs pés lembram os do doador.\nO casco lembra a armadura antiga.$"),
    LAB_PAIR("We used an ancient sample\nand a donor from the reedlands.\pThe sample is not a living parent.\nIt's made-up material for this game.\pThe long legs look like the donor's.\nThe plates recall the ancient armor.\pThis model does not describe\na real person's DNA.$", "Usamos uma amostra antiga\ne um doador da região dos juncos.\pA amostra não é um pai vivo.\nÉ um material fictício deste jogo.\pAs pernas lembram as do doador.\nAs placas lembram a armadura antiga.\pEste modelo não descreve\no DNA de uma pessoa real.$"),
};
static const u8 *const sTraits[2][2] = {
    LAB_PAIR("See the pale spiral shell\nand the little paddle feet?\pThe donor has long whiskers.\nYour friend has glowing cheeks!\pIn this game, inherited parts\ncan look different together.$", "Veja a espiral clara no casco\ne os pequenos pés de nadadeira.\pO doador tem bigodes longos.\nSeu amigo tem bochechas brilhantes!\pNeste jogo, partes herdadas\npodem ganhar um novo aspecto juntas.$"),
    LAB_PAIR("See the raised back plates\nand the split tail?\pThe donor has a tall back fin.\nYour friend has separate plates!\pIn this game, inherited parts\ncan look different together.$", "Veja as placas nas costas\ne a cauda dividida.\pO doador tem uma nadadeira alta.\nSeu amigo tem placas separadas!\pNeste jogo, partes herdadas\npodem ganhar um novo aspecto juntas.$"),
};
static const u8 *const sNext[4][2] = {
    LAB_PAIR("First, talk to IVO in LITTLEROOT.\nHe wants help with a blue light.\pLeave the lab and head south\non ROUTE 101 to find the town.$", "Ainda não há notas sobre a luz.\nFale com IVO em LITTLEROOT.\pSaia do lab e siga ao sul\npela ROTA 101 para chegar à vila.$"),
    LAB_PAIR("IVO needs help with the blue light.\nBring your companion to the pond\pto the east of LITTLEROOT.\nWatch the light's rhythm together.$", "IVO espera sua ajuda com a luz.\nLeve seu parceiro ao lago a leste.\pEle fica em LITTLEROOT.\nObservem o ritmo juntos.$"),
    LAB_PAIR("The light answered!\nWE ARE STILL HERE.\pYou kept the message in your notes.\nGo tell IVO in LITTLEROOT!$", "A luz respondeu!\nAINDA ESTAMOS AQUI.\pA mensagem está nas suas notas.\nVá contar a IVO em LITTLEROOT!$"),
    LAB_PAIR("IVO heard your report!\nYour notes are safe.\pGo back to the light if you want\nto meet the source of the reply.$", "IVO ouviu o que vocês descobriram!\nSuas notas estão guardadas.\pVolte à luz se quiser conhecer\nquem respondeu.$"),
};
static const u8 *const sCrossNext[2] = LAB_PAIR(
    "You kept your notes about the light.\nKeep exploring with your companion!\pCORAL is a future family project.\nIt can't be born yet.$",
    "Você guardou suas notas sobre a luz.\nContinue explorando com seu parceiro!\pCORAL é um futuro projeto de família.\nAinda não pode nascer.$");
static const u8 *const sRest[2] = LAB_PAIR(
    "Let your team rest and feel better?$", "Deixar a equipe descansar um pouco?$");
static const u8 *const sRested[2] = LAB_PAIR(
    "Your party feels better!\nReturn whenever you need a rest.$", "Sua equipe está melhor!\nVolte quando precisar descansar.$");

void GetHelixLabLanguage(void)
{
    gSpecialVar_Result = gHelixSettingsView.language == 1;
}

void BufferHelixLabPage(void)
{
    struct BoxPokemon mon;
    u16 state = HelixGenesisInspect(&mon);
    u16 language = gHelixSettingsView.language == 1;
    u16 page = gSpecialVar_0x8004;
    const u8 *text = sInvalid[language];
    gStringVar1[0] = EOS;
    gStringVar2[0] = EOS;
    gStringVar4[0] = EOS;
    gSpecialVar_0x8009 = 0;
    gSpecialVar_Result = state;
    if (state == HELIX_INSPECT_PENDING)
        text = sPending[HelixGenesisStage() - 1][language];
    else if (state == HELIX_INSPECT_MISSING)
        text = sMissing[language];
    else if (state == HELIX_INSPECT_PARTY || state == HELIX_INSPECT_BOXED)
    {
        u16 species = GetBoxMonData(&mon, MON_DATA_SPECIES);
        u16 recipe = species == SPECIES_HELIX_FOUNDER_ONE ? 0 : 1;
        GetBoxMonData(&mon, MON_DATA_NICKNAME, gStringVar1);
        ConvertIntToDecimalStringN(gStringVar2, GetLevelFromBoxMonExp(&mon), STR_CONV_MODE_LEFT_ALIGN, 3);
        if ((page == 1 || page == 2) && (memcmp(gHelixGenesisPackageHash, sNotesPackageHash, sizeof(sNotesPackageHash)) != 0
            && memcmp(gHelixGenesisPackageHash, sCoralPackageHash, 32) != 0))
            text = sNotesUnavailable[language];
        else if (page == 0)
        {
            text = state == HELIX_INSPECT_PARTY ? sParty[language] : sBoxed[language];
            gSpecialVar_0x8009 = species;
        }
        else if (page == 1) text = sOrigins[recipe][language];
        else if (page == 2)
        {
            text = sTraits[recipe][language];
            gSpecialVar_0x8009 = species;
        }
        else if (page == 3)
        {
            u16 quest = VarGet(VAR_SIGNAL_QUEST_STATE);
            if (quest <= SIGNAL_QUEST_REPORTED) text = sNext[quest][language];
            if (quest == SIGNAL_QUEST_REPORTED && recipe == 0) text = sCrossNext[language];
        }
        else if (page == 4) text = sRest[language];
        else if (page == 5) text = sRested[language];
    }
    StringExpandPlaceholders(gStringVar4, text);
}
