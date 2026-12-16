#include "global.h"
#include "helix_signal.h"
#include "helix_genesis.h"
#include "helix_settings.h"
#include "pokemon.h"
#include "event_data.h"
#include "string_util.h"
#include "text.h"
#include "constants/ai_bridge.h"

// This field task is ordinary cooperation, not a new genome-derived ability.
// The existing signal quest owns progress. These helpers only inspect copies.
#define SIGNAL_PAIR(en, pt) {COMPOUND_STRING(en), COMPOUND_STRING(pt)}
static const u8 *const sPages[][2] = {
    SIGNAL_PAIR("IVO: A blue light keeps blinking\nby the pond to the east.\pCome with {STR_VAR_1}!\nWhy do you want to take a look?$", "IVO: Uma luz azul fica piscando\nperto do lago a leste.\pVenha com {STR_VAR_1}!\nPor que quer dar uma olhada?$"),
    SIGNAL_PAIR("IVO: Look by the pond to the east,\njust above the sign.\pWatch the blue light's rhythm.\nThen tell me what you find!$", "IVO: Vá ao lago a leste,\nlogo acima da placa.\pVeja o ritmo da luz azul.\nDepois conte o que descobriu!$"),
    SIGNAL_PAIR("IVO: The blue light is by the pond\nto the east, just above the sign.\pTake your companion and look closely.\nI'll keep listening from here.$", "IVO: A luz azul fica no lago a leste,\nlogo acima da placa.\pLeve seu parceiro e olhe com calma.\nVou ficar escutando daqui.$"),
    SIGNAL_PAIR("The blue light keeps blinking.\nThere's a low plate beside it.\pIVO is listening south of the lab.$", "A luz azul fica piscando.\nHá uma placa baixa ao lado dela.\pIVO escuta ao sul do laboratório.$"),
    SIGNAL_PAIR("Two flashes, then a pause.\nA low plate rests beside the base.\pThe upper button is within reach.\nThe plate must stay pressed, too.$", "Duas piscadas, depois uma pausa.\nHá uma placa baixa junto à base.\pVocê alcança o botão de cima.\nA placa precisa ficar pressionada.$"),
    SIGNAL_PAIR("{STR_VAR_1} steps closer.\nIt holds down the low plate.\pThe upper button lights up!\nTap the rhythm you observed.$", "{STR_VAR_1} se aproxima.\nSeu companheiro pressiona a placa.\pO botão de cima acende!\nToque no ritmo que você observou.$"),
    SIGNAL_PAIR("One tap. The light fades again.\nYour companion releases the plate.\pThe light repeats its own rhythm.\nYou can watch and try again.$", "Um toque. A luz se apaga de novo.\nSeu companheiro solta a placa.\pA luz repete seu próprio ritmo.\nVocê pode observar e tentar de novo.$"),
    SIGNAL_PAIR("Two taps! A small panel opens.\nBeneath it, a message appears:\pWE ARE STILL HERE.\nThe light answers both of you!\pTell IVO what you found?$", "Dois toques! Um painel se abre.\nUma mensagem aparece embaixo:\pAINDA ESTAMOS AQUI.\nA luz responde a vocês dois!\pContar a IVO o que encontraram?$"),
    SIGNAL_PAIR("You kept the message in your notes!\nTell IVO, south of the lab.$", "A mensagem está nas suas notas!\nConte a IVO, ao sul do laboratório.$"),
    SIGNAL_PAIR("IVO: The light answered you!\nWE ARE STILL HERE...\pWho could have sent that?\nLet's keep this in our notes.$", "IVO: A luz respondeu a vocês!\nAINDA ESTAMOS AQUI...\pQuem será que mandou isso?\nVamos guardar nas nossas notas.$"),
    SIGNAL_PAIR("IVO: Your curiosity found a message!\nOur notes will be here when you return.\pKeep exploring at your own pace.$", "IVO: Sua curiosidade ajudou!\nAs notas ficam aqui para você.\pContinue explorando no seu ritmo.$"),
    SIGNAL_PAIR("WE ARE STILL HERE.\nThe message is still here.\pTwo flashes, then a pause.$", "AINDA ESTAMOS AQUI.\nA mensagem continua aqui.\pDuas piscadas, depois uma pausa.$"),
    SIGNAL_PAIR("We can't read your companion's notes.\nPlease check them at the lab.\pThe light will wait.$", "Não conseguimos ler essas notas.\nConfira no laboratório.\pA luz vai esperar.$"),
    SIGNAL_PAIR("IVO: I will keep listening here.\nCome back whenever you feel ready.$", "IVO: Vou continuar escutando aqui.\nVolte quando você quiser.$"),
};
static const u8 *const sHelpMemory[2] = SIGNAL_PAIR(
    "IVO: You wanted to help our town.\nAnd you found this message with us!\pYour notes are here when you return.$",
    "IVO: Você quis ajudar a vila.\nE achou uma mensagem com a gente!\pAs notas ficam aqui quando voltar.$");
static const u8 *const sBoxed[2] = SIGNAL_PAIR(
    "Your companion is resting in the PC.\nBring it back to work together.\pThe light will wait.$",
    "Seu parceiro descansa no PC.\nRetire-o para vocês agirem juntos.\pA luz vai esperar.$");
static const u8 *const sFainted[2] = SIGNAL_PAIR(
    "Your companion needs a rest.\nVisit INA or a POKéMON CENTER.\pCome back together when it feels well.$",
    "Seu parceiro precisa descansar.\nVisite INA ou um CENTRO POKéMON.\pVoltem juntos quando ele estiver bem.$");
static const u8 *const sMissing[2] = SIGNAL_PAIR(
    "Your first companion isn't in\nyour party or PC.\pPlease check at the HELIX lab.$",
    "Seu primeiro parceiro não está\nna equipe nem no PC.\pConfira no laboratório HELIX.$");
static const u8 *const sPending[2] = SIGNAL_PAIR(
    "First, help your companion hatch\nat the HELIX laboratory.\pThen you can investigate together.$",
    "Primeiro, ajude seu companheiro\na nascer no laboratório HELIX.\pDepois vocês podem investigar juntos.$");

u16 HelixSignalInspect(struct BoxPokemon *out)
{
    u16 state = HelixGenesisInspect(out);
    u32 slot;
    if (state == HELIX_INSPECT_BOXED) return HELIX_SIGNAL_BOXED;
    if (state == HELIX_INSPECT_MISSING) return HELIX_SIGNAL_MISSING;
    if (state == HELIX_INSPECT_PENDING) return HELIX_SIGNAL_PENDING;
    if (state != HELIX_INSPECT_PARTY) return HELIX_SIGNAL_INVALID;
    // Inspection already verified recipe, OT, checksum and global uniqueness.
    // Match that exact inspected individual, not any healthy party member.
    for (slot = 0; slot < PARTY_SIZE; slot++)
    {
        struct Pokemon copy = gParties[B_TRAINER_PLAYER][slot];
        if (memcmp(&copy.box, out, sizeof(*out)) == 0)
            return GetMonData(&copy, MON_DATA_HP) ? HELIX_SIGNAL_READY : HELIX_SIGNAL_FAINTED;
    }
    memset(out, 0, sizeof(*out));
    return HELIX_SIGNAL_INVALID;
}

void GetHelixSignalRoute(void)
{
    u16 stage = HelixGenesisStage();
    // Empty legacy records retain the original scripts. Damaged nonzero records
    // must not fall through to the less restrictive historical signal route.
    // A pending Helix save at an unusual location still needs its own founder.
    gSpecialVar_Result = !HelixGenesisCanContinue() || (stage > 0 && stage < 6) ? 2 : stage == 6;
}

void GetHelixSignalReady(void)
{
    struct BoxPokemon mon;
    u16 state = HelixSignalInspect(&mon);
    gSpecialVar_Result = state;
    gSpecialVar_0x8009 = 0;
    if (state == HELIX_SIGNAL_READY || state == HELIX_SIGNAL_BOXED || state == HELIX_SIGNAL_FAINTED)
        gSpecialVar_0x8009 = GetBoxMonData(&mon, MON_DATA_SPECIES);
}

void BufferHelixSignalPage(void)
{
    struct BoxPokemon mon;
    u16 state = HelixSignalInspect(&mon);
    u16 page = gSpecialVar_0x8004;
    u16 language = gHelixSettingsView.language == 1;
    const u8 *text = sPages[12][language];
    gStringVar1[0] = EOS;
    gStringVar4[0] = EOS;
    gSpecialVar_0x8009 = 0;
    gSpecialVar_Result = state;
    if (state == HELIX_SIGNAL_READY || state == HELIX_SIGNAL_BOXED || state == HELIX_SIGNAL_FAINTED)
    {
        GetBoxMonData(&mon, MON_DATA_NICKNAME, gStringVar1);
        gSpecialVar_0x8009 = GetBoxMonData(&mon, MON_DATA_SPECIES);
    }
    if (page < ARRAY_COUNT(sPages)) text = sPages[page][language];
    if (page == 10 && VarGet(VAR_SIGNAL_MOTIVATION) == SIGNAL_MOTIVATION_VILLAGE)
        text = sHelpMemory[language];
    if (page == 12 || (page == 0 && !gSpecialVar_0x8009))
    {
        if (state == HELIX_SIGNAL_BOXED) text = sBoxed[language];
        else if (state == HELIX_SIGNAL_FAINTED) text = sFainted[language];
        else if (state == HELIX_SIGNAL_MISSING) text = sMissing[language];
        else if (state == HELIX_SIGNAL_PENDING) text = sPending[language];
        else text = sPages[12][language];
    }
    StringExpandPlaceholders(gStringVar4, text);
}
