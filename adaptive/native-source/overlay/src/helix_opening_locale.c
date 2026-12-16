#include "global.h"
#include "helix_opening_locale.h"
#include "helix_preferences.h"

// Whole authored messages, selected before placeholder expansion. No save writes.
extern const u8 HelixGenesisLab_Text_Welcome[];
extern const u8 HelixGenesisLab_Text_Stay[];
extern const u8 HelixGenesisLab_Text_Reception[];
extern const u8 HelixGenesisLab_Text_Soul[];
extern const u8 HelixGenesisLab_Text_Dna[];
extern const u8 HelixGenesisLab_Text_Synthetic[];
extern const u8 HelixGenesisLab_Text_Registered[];
extern const u8 HelixGenesisLab_Text_Geneticist[];
extern const u8 HelixGenesisLab_Text_Analysis[];
extern const u8 HelixGenesisLab_Text_RecipeOne[];
extern const u8 HelixGenesisLab_Text_RecipeTwo[];
extern const u8 HelixGenesisLab_Text_ConfirmRecipe[];
extern const u8 HelixGenesisLab_Text_RecipeSelected[];
extern const u8 HelixGenesisLab_Text_Depth[];
extern const u8 HelixGenesisLab_Text_LockedRecipe[];
extern const u8 HelixGenesisLab_Text_Prepare[];
extern const u8 HelixGenesisLab_Text_Prepared[];
extern const u8 HelixGenesisLab_Text_AlreadyPrepared[];
extern const u8 HelixGenesisLab_Text_Nursery[];
extern const u8 HelixGenesisLab_Text_Incubate[];
extern const u8 HelixGenesisLab_Text_Incubated[];
extern const u8 HelixGenesisLab_Text_Hatch[];
extern const u8 HelixGenesisLab_Text_Born[];
extern const u8 HelixGenesisLab_Text_BondCurious[];
extern const u8 HelixGenesisLab_Text_BondCare[];
extern const u8 HelixGenesisLab_Text_BondPatient[];
extern const u8 HelixGenesisLab_Text_Next[];
extern const u8 HelixGenesisLab_Text_AlreadyBorn[];
extern const u8 HelixGenesisLab_Text_Followup[];
extern const u8 HelixGenesisLab_Text_Healed[];
extern const u8 HelixGenesisLab_Text_NeedRegister[];
extern const u8 HelixGenesisLab_Text_NeedRecipe[];
extern const u8 HelixGenesisLab_Text_NeedPreparation[];
extern const u8 HelixGenesisLab_Text_NeedIncubator[];
extern const u8 HelixGenesisLab_Text_Cancel[];
extern const u8 HelixGenesisLab_Text_Full[];
extern const u8 HelixGenesisLab_Text_Invalid[];
extern const u8 HelixGenesisLab_Text_Rival[];
extern const u8 HelixGenesisLab_Text_RivalWait[];
extern const u8 HelixGenesisLab_Text_RivalDone[];
extern const u8 HelixGenesisLab_Text_RivalHeal[];
extern const u8 HelixGenesisLab_Text_RivalDefeat[];
extern const u8 HelixGenesisLab_Text_RivalVictory[];
extern const u8 HelixGenesisLab_Text_RivalAfter[];

static const u8 sOpeningPt_Welcome[] = _("Boas-vindas ao laboratório HELIX!\nVamos conhecer seu primeiro parceiro!\pFale com LIA na recepção.\nEla vai ajudar você a começar.$");
static const u8 sOpeningPt_Stay[] = _("Seu primeiro parceiro espera aqui!\nFale com LIA para começar.\pQuer uma pausa? Salve o jogo\ne volte quando quiser.$");
static const u8 sOpeningPt_Reception[] = _("Oi! Sou LIA.\nO que trouxe você a esta aventura?$");
static const u8 sOpeningPt_Soul[] = _("Você quer descobrir, cuidar\nou observar com calma? Você escolhe!\pÉ sua escolha, não vem do seu DNA.\nPode mudar de ideia depois.$");
static const u8 sOpeningPt_Dna[] = _("Quer ver um DNA de faz de conta?\nEle não usa dados reais de ninguém.\pPodemos mostrar um exemplo.$");
static const u8 sOpeningPt_Synthetic[] = _("O DNA real usa quatro letras:\nA, C, G e T.\pUma variante é uma diferença no DNA.\nAqui usamos valores virtuais simples.\pCada região tem duas versões.\nEsses códigos guiam nosso estudo.\pEles não preveem a aparência\nde um parceiro.\pEste exemplo usa dados inventados.\nNão prevê saúde nem talentos.$");
static const u8 sOpeningPt_Registered[] = _("Tudo pronto! Vamos escolher\nseu parceiro na bancada à direita.$");
static const u8 sOpeningPt_Geneticist[] = _("Oi! Sou ENZO.\nVamos encontrar seu parceiro!$");
static const u8 sOpeningPt_Analysis[] = _("Esta amostra antiga veio de um\nPOKéMON que viveu há muito tempo.\pEle não é um progenitor vivo.\nMisturamos com outra amostra.\pEla vem de outro POKéMON.\nHá dois parceiros para escolher!$");
static const u8 sOpeningPt_RecipeOne[] = _("Este é NAUTIL! Tem concha espiral\ne pequenos pés em forma de remo.\pEle vem de uma amostra antiga\ne de um POKéMON da costa.\pNenhum DNA pessoal foi usado.$");
static const u8 sOpeningPt_RecipeTwo[] = _("Este é FERRO! Veja as pernas longas\ne as placas nas costas!\pEle vem de uma amostra antiga\ne de um POKéMON dos juncos.\pEste projeto usa DNA inventado.\nNada veio de uma pessoa real.$");
static const u8 sOpeningPt_ConfirmRecipe[] = _("Escolher este parceiro?\nVocê ainda pode ver o outro.$");
static const u8 sOpeningPt_RecipeSelected[] = _("Boa escolha! Use o computador\nna parede esquerda para preparar.$");
static const u8 sOpeningPt_Depth[] = _("Genoma é o conjunto de DNA\nde um POKéMON.\pVariantes são diferenças nesse DNA.\nAs partes agem juntas e dão traços.\pNão é uma média das cores.\nNosso modelo aceita algumas misturas.\pCombinar não garante um futuro bebê.\nA amostra antiga não está viva.\pEla não recebe XP\nquando um parceiro nasce.$");
static const u8 sOpeningPt_LockedRecipe[] = _("O projeto de {STR_VAR_1} está pronto!\nVamos ao computador à esquerda.$");
static const u8 sOpeningPt_Prepare[] = _("Escolher {STR_VAR_1} de vez?\nDepois, não poderá trocar.$");
static const u8 sOpeningPt_Prepared[] = _("Pronto! INA ajudará seu parceiro\na nascer na bancada à direita.$");
static const u8 sOpeningPt_AlreadyPrepared[] = _("Tudo está pronto!\nFale com INA perto da incubadora.$");
static const u8 sOpeningPt_Nursery[] = _("Sou INA! Ajudo seu parceiro a nascer.\nDepois, ajudo você a cuidar dele.$");
static const u8 sOpeningPt_Incubate[] = _("Vamos aquecer o ovo?\nSeu parceiro logo estará pronto!$");
static const u8 sOpeningPt_Incubated[] = _("Tudo pronto! Seu parceiro vai nascer.\nVamos recebê-lo juntos!$");
static const u8 sOpeningPt_Hatch[] = _("Receber {STR_VAR_1}\ncomo seu primeiro parceiro?$");
static const u8 sOpeningPt_Born[] = _("{STR_VAR_1} se aproxima!\nSeu novo parceiro entrou na equipe!$");
static const u8 sOpeningPt_BondCurious[] = _("Uma aventura cheia de descobertas!\nO que vocês vão encontrar primeiro?$");
static const u8 sOpeningPt_BondCare[] = _("Cuidem bem um do outro!\nVocê vai conhecer os gostos dele.$");
static const u8 sOpeningPt_BondPatient[] = _("Observe com calma.\nSeu parceiro tem muito para mostrar!$");
static const u8 sOpeningPt_Next[] = _("Abra POKéMON, depois RESUMO,\npara conhecer seu novo parceiro!\pLembre de salvar o jogo.\nNOA está aqui se quiser batalhar.\pQuando quiser, visite IVO\nem LITTLEROOT.$");
static const u8 sOpeningPt_AlreadyBorn[] = _("Seu parceiro já nasceu!\nVeja sua equipe ou o PC.$");
static const u8 sOpeningPt_Followup[] = _("Como vão você e {STR_VAR_1}?\nSua equipe quer descansar?$");
static const u8 sOpeningPt_Healed[] = _("Sua equipe está bem!\nPronta para mais aventuras!$");
static const u8 sOpeningPt_NeedRegister[] = _("Fale com LIA na recepção primeiro.\nEla vai ajudar você a começar!$");
static const u8 sOpeningPt_NeedRecipe[] = _("Escolha um parceiro na bancada\nno canto superior direito.$");
static const u8 sOpeningPt_NeedPreparation[] = _("Agora use o computador\nna parede esquerda.$");
static const u8 sOpeningPt_NeedIncubator[] = _("Seu parceiro está pronto para nascer!\nVisite INA na bancada à direita.$");
static const u8 sOpeningPt_Cancel[] = _("Sem pressa! Seu progresso continua.\nVolte quando quiser.$");
static const u8 sOpeningPt_Full[] = _("Sua equipe está cheia! Abra espaço\nno PC e volte aqui.$");
static const u8 sOpeningPt_Invalid[] = _("Não consigo ler este registro agora.\nO registro do parceiro está seguro.$");
static const u8 sOpeningPt_Rival[] = _("NOA: Quer uma batalha de treino?\nDepois, vamos curar as duas equipes.\pNão há prêmio nem aposta.\nÉ só por diversão!$");
static const u8 sOpeningPt_RivalWait[] = _("NOA: Seu parceiro precisa nascer!\nEspero você aqui.$");
static const u8 sOpeningPt_RivalDone[] = _("NOA: Foi divertido!\nAinda não podemos batalhar de novo.\pVá explorar com seu parceiro!$");
static const u8 sOpeningPt_RivalHeal[] = _("NOA: Vamos descansar sua equipe.\nINA pode cuidar dela!$");
static const u8 sOpeningPt_RivalDefeat[] = _("Foi uma ótima batalha!\nVocês formam uma boa dupla!$");
static const u8 sOpeningPt_RivalVictory[] = _("Vamos ajudar todos a descansar.\nDepois, você pode tentar de novo!$");
static const u8 sOpeningPt_RivalAfter[] = _("NOA: Todos estão curados!\nAproveite sua aventura!$");

const u8 gHelixOpeningMenu_Editprofile[] = _("Edit profile");
static const u8 sOpeningMenuPt_Editprofile[] = _("Mudar perfil");
const u8 gHelixOpeningMenu_Talk[] = _("Talk");
static const u8 sOpeningMenuPt_Talk[] = _("Conversar");
const u8 gHelixOpeningMenu_Nextstep[] = _("Next step");
static const u8 sOpeningMenuPt_Nextstep[] = _("Próximo passo");
const u8 gHelixOpeningMenu_Projects[] = _("Projects");
static const u8 sOpeningMenuPt_Projects[] = _("Projetos");
const u8 gHelixOpeningMenu_Exit[] = _("Exit");
static const u8 sOpeningMenuPt_Exit[] = _("Sair");
const u8 gHelixOpeningMenu_Discover[] = _("Discover");
static const u8 sOpeningMenuPt_Discover[] = _("Descobrir");
const u8 gHelixOpeningMenu_Care[] = _("Care");
static const u8 sOpeningMenuPt_Care[] = _("Cuidar");
const u8 gHelixOpeningMenu_Observe[] = _("Observe");
static const u8 sOpeningMenuPt_Observe[] = _("Observar");
const u8 gHelixOpeningMenu_Cancel[] = _("Cancel");
static const u8 sOpeningMenuPt_Cancel[] = _("Cancelar");
const u8 gHelixOpeningMenu_Nopersonaldata[] = _("No personal data");
static const u8 sOpeningMenuPt_Nopersonaldata[] = _("Sem dados pessoais");
const u8 gHelixOpeningMenu_Seesyntheticsample[] = _("See synthetic sample");
static const u8 sOpeningMenuPt_Seesyntheticsample[] = _("Ver amostra fictícia");
const u8 gHelixOpeningMenu_Analyzeprojects[] = _("Analyze projects");
static const u8 sOpeningMenuPt_Analyzeprojects[] = _("Ver projetos");
const u8 gHelixOpeningMenu_Exploregenetics[] = _("Explore genetics");
static const u8 sOpeningMenuPt_Exploregenetics[] = _("Estudar genética");
const u8 gHelixOpeningMenu_CoastNAUTIL[] = _("Coast: NAUTIL");
static const u8 sOpeningMenuPt_CoastNAUTIL[] = _("Costa: NAUTIL");
const u8 gHelixOpeningMenu_ReedsFERRO[] = _("Reeds: FERRO");
static const u8 sOpeningMenuPt_ReedsFERRO[] = _("Juncos: FERRO");
const u8 gHelixOpeningMenu_Incubator[] = _("Incubator");
static const u8 sOpeningMenuPt_Incubator[] = _("Incubadora");
const u8 gHelixOpeningMenu_Followup[] = _("Follow-up");
static const u8 sOpeningMenuPt_Followup[] = _("Acompanhar");

static const struct {
    const u8 *en;
    const u8 *pt;
} sOpeningLocale[] = {
    {HelixGenesisLab_Text_Welcome, sOpeningPt_Welcome},
    {HelixGenesisLab_Text_Stay, sOpeningPt_Stay},
    {HelixGenesisLab_Text_Reception, sOpeningPt_Reception},
    {HelixGenesisLab_Text_Soul, sOpeningPt_Soul},
    {HelixGenesisLab_Text_Dna, sOpeningPt_Dna},
    {HelixGenesisLab_Text_Synthetic, sOpeningPt_Synthetic},
    {HelixGenesisLab_Text_Registered, sOpeningPt_Registered},
    {HelixGenesisLab_Text_Geneticist, sOpeningPt_Geneticist},
    {HelixGenesisLab_Text_Analysis, sOpeningPt_Analysis},
    {HelixGenesisLab_Text_RecipeOne, sOpeningPt_RecipeOne},
    {HelixGenesisLab_Text_RecipeTwo, sOpeningPt_RecipeTwo},
    {HelixGenesisLab_Text_ConfirmRecipe, sOpeningPt_ConfirmRecipe},
    {HelixGenesisLab_Text_RecipeSelected, sOpeningPt_RecipeSelected},
    {HelixGenesisLab_Text_Depth, sOpeningPt_Depth},
    {HelixGenesisLab_Text_LockedRecipe, sOpeningPt_LockedRecipe},
    {HelixGenesisLab_Text_Prepare, sOpeningPt_Prepare},
    {HelixGenesisLab_Text_Prepared, sOpeningPt_Prepared},
    {HelixGenesisLab_Text_AlreadyPrepared, sOpeningPt_AlreadyPrepared},
    {HelixGenesisLab_Text_Nursery, sOpeningPt_Nursery},
    {HelixGenesisLab_Text_Incubate, sOpeningPt_Incubate},
    {HelixGenesisLab_Text_Incubated, sOpeningPt_Incubated},
    {HelixGenesisLab_Text_Hatch, sOpeningPt_Hatch},
    {HelixGenesisLab_Text_Born, sOpeningPt_Born},
    {HelixGenesisLab_Text_BondCurious, sOpeningPt_BondCurious},
    {HelixGenesisLab_Text_BondCare, sOpeningPt_BondCare},
    {HelixGenesisLab_Text_BondPatient, sOpeningPt_BondPatient},
    {HelixGenesisLab_Text_Next, sOpeningPt_Next},
    {HelixGenesisLab_Text_AlreadyBorn, sOpeningPt_AlreadyBorn},
    {HelixGenesisLab_Text_Followup, sOpeningPt_Followup},
    {HelixGenesisLab_Text_Healed, sOpeningPt_Healed},
    {HelixGenesisLab_Text_NeedRegister, sOpeningPt_NeedRegister},
    {HelixGenesisLab_Text_NeedRecipe, sOpeningPt_NeedRecipe},
    {HelixGenesisLab_Text_NeedPreparation, sOpeningPt_NeedPreparation},
    {HelixGenesisLab_Text_NeedIncubator, sOpeningPt_NeedIncubator},
    {HelixGenesisLab_Text_Cancel, sOpeningPt_Cancel},
    {HelixGenesisLab_Text_Full, sOpeningPt_Full},
    {HelixGenesisLab_Text_Invalid, sOpeningPt_Invalid},
    {HelixGenesisLab_Text_Rival, sOpeningPt_Rival},
    {HelixGenesisLab_Text_RivalWait, sOpeningPt_RivalWait},
    {HelixGenesisLab_Text_RivalDone, sOpeningPt_RivalDone},
    {HelixGenesisLab_Text_RivalHeal, sOpeningPt_RivalHeal},
    {HelixGenesisLab_Text_RivalDefeat, sOpeningPt_RivalDefeat},
    {HelixGenesisLab_Text_RivalVictory, sOpeningPt_RivalVictory},
    {HelixGenesisLab_Text_RivalAfter, sOpeningPt_RivalAfter},
    {gHelixOpeningMenu_Editprofile, sOpeningMenuPt_Editprofile},
    {gHelixOpeningMenu_Talk, sOpeningMenuPt_Talk},
    {gHelixOpeningMenu_Nextstep, sOpeningMenuPt_Nextstep},
    {gHelixOpeningMenu_Projects, sOpeningMenuPt_Projects},
    {gHelixOpeningMenu_Exit, sOpeningMenuPt_Exit},
    {gHelixOpeningMenu_Discover, sOpeningMenuPt_Discover},
    {gHelixOpeningMenu_Care, sOpeningMenuPt_Care},
    {gHelixOpeningMenu_Observe, sOpeningMenuPt_Observe},
    {gHelixOpeningMenu_Cancel, sOpeningMenuPt_Cancel},
    {gHelixOpeningMenu_Nopersonaldata, sOpeningMenuPt_Nopersonaldata},
    {gHelixOpeningMenu_Seesyntheticsample, sOpeningMenuPt_Seesyntheticsample},
    {gHelixOpeningMenu_Analyzeprojects, sOpeningMenuPt_Analyzeprojects},
    {gHelixOpeningMenu_Exploregenetics, sOpeningMenuPt_Exploregenetics},
    {gHelixOpeningMenu_CoastNAUTIL, sOpeningMenuPt_CoastNAUTIL},
    {gHelixOpeningMenu_ReedsFERRO, sOpeningMenuPt_ReedsFERRO},
    {gHelixOpeningMenu_Incubator, sOpeningMenuPt_Incubator},
    {gHelixOpeningMenu_Followup, sOpeningMenuPt_Followup},
};

const u8 *HelixOpening_LocalizeText(const u8 *text)
{
    u32 i;
    if (text == NULL || gSaveBlock3Ptr == NULL || HelixPreferences_LoadLanguage() != 1)
        return text;
    for (i = 0; i < ARRAY_COUNT(sOpeningLocale); i++)
        if (text == sOpeningLocale[i].en)
            return sOpeningLocale[i].pt;
    return text;
}
