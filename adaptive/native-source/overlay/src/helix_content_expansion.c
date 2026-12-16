#include "global.h"
#include "battle.h"
#include "battle_setup.h"
#include "event_data.h"
#include "field_player_avatar.h"
#include "helix_content_expansion.h"
#include "helix_expansion_data.h"
#include "helix_genesis.h"
#include "helix_expedition.h"
#include "helix_signal.h"
#include "helix_practice.h"
#include "helix_preferences.h"
#include "pokemon.h"
#include "script_menu.h"
#include "string_util.h"
#include "task.h"
#include "constants/trainers.h"

STATIC_ASSERT(sizeof(struct SaveBlock3) == 1624, ExpansionSaveSizeUnchanged);
const u32 gHelixContentExpansionDescriptor[8] = {1, HELIX_CONTENT_EXPANSION_FIRST_FLAG, 16, 1624, 40, HELIX_EXPANSION_FIELD_ENABLED, 4, 5};
EWRAM_DATA volatile u16 gHelixContentExpansionView[8] = {0};
static EWRAM_DATA bool8 sConstructing = FALSE;
static EWRAM_DATA struct { u8 valid, before, choice; u32 owner; u8 genesis[52], namespace[12]; struct HelixExpeditionSave expedition; } sPreview = {0};
static u8 ReadByte(u16 offset) {
    u16 i; u8 value = 0;
    for (i = 0; i < 8; i++) if (FlagGet(HELIX_CONTENT_EXPANSION_FIRST_FLAG + offset * 8 + i)) value |= 1 << i;
    return value;
}
static void WriteByte(u16 offset, u8 value) {
    u16 i;
    for (i = 0; i < 8; i++) {
        if (value & (1 << i)) FlagSet(HELIX_CONTENT_EXPANSION_FIRST_FLAG + offset * 8 + i);
        else FlagClear(HELIX_CONTENT_EXPANSION_FIRST_FLAG + offset * 8 + i);
    }
}
static bool32 ValidTrial(u8 v) { return v == 0 || v == 0xA1 || v == 0xA3 || v == 0xA5 || v == 0xA7; }
static bool32 ValidField(u8 v) { return v == 0 || (v >= 0xB1 && v <= 0xB6); }
static bool32 Owner(void) { return gSaveBlock1Ptr && gSaveBlock2Ptr && gSaveBlock3Ptr && HelixGenesisCanContinue(); }
static bool32 Place(u16 group,u16 map,u16 x,u16 y) {
    s16 fx,fy;
    if (!Owner() || gMain.inBattle) return FALSE;
    GetXYCoordsOneStepInFrontOfPlayer(&fx,&fy);
    return gSaveBlock1Ptr->location.mapGroup == group && gSaveBlock1Ptr->location.mapNum == map && fx == x+7 && fy == y+7;
}
u16 HelixExpansionProfile(const struct Pokemon *mon) {
    struct BoxPokemon copy = mon->box; u16 i;
    if (!Owner() || (!sConstructing && (!HelixPractice_IsActive() || HelixPractice_ExpansionKit()<4 || HelixPractice_ExpansionKit()>5))) return 0;
    for (i=0;i<2;i++) if (copy.personality == sExpansionProfiles[i].personality && copy.otId == sExpansionProfiles[i].otId
        && GetBoxMonData(&copy,MON_DATA_SPECIES) == sExpansionProfiles[i].species
        && !GetBoxMonData(&copy,MON_DATA_IS_EGG) && !GetBoxMonData(&copy,MON_DATA_SANITY_IS_BAD_EGG)) return i+4;
    return 0;
}
u8 HelixExpansionBaseStat(const struct Pokemon *mon,u32 stat,u8 fallback) {
    u16 id=HelixExpansionProfile(mon);
    return id && stat<6 ? sExpansionProfiles[id-4].stats[stat] : fallback;
}
void HelixExpansionApplyTypes(const struct Pokemon *mon,struct BattlePokemon *battle) {
    u16 id=HelixExpansionProfile(mon);
    if (id) {battle->types[0]=sExpansionProfiles[id-4].types[0];battle->types[1]=sExpansionProfiles[id-4].types[1];}
}
bool32 HelixExpansionCreateOpponent(struct Pokemon *party,u16 id) {
    u16 i; u32 data; const struct ExpansionProfile *p;
    if (id<4 || id>5 || !Owner() || !ValidTrial(ReadByte(0)) || !ValidField(ReadByte(1)) || !ReadByte(0)) return FALSE;
    p=&sExpansionProfiles[id-4];memset(party,0,PARTY_SIZE*sizeof(*party));
    sConstructing=TRUE;
    CreateMonWithIVs(&party[0],p->species,5,p->personality,OTID_STRUCT_PRESET(p->otId),15);
    SetMonData(&party[0],MON_DATA_NICKNAME,p->name);
    SetMonData(&party[0],MON_DATA_OT_NAME,COMPOUND_STRING("NOA"));
    data=BLOCK_AI_DYNAMAX;SetMonData(&party[0],MON_DATA_DYNAMAX_LEVEL,&data);
    data=TYPE_MYSTERY;SetMonData(&party[0],MON_DATA_TERA_TYPE,&data);
    data=HelixGenesisRivalExperience();SetMonData(&party[0],MON_DATA_EXP,&data);
    for(i=0;i<4;i++)SetMonMoveSlot(&party[0],p->moves[i],i);
    CalculateMonStats(&party[0]);sConstructing=FALSE;return TRUE;
}
u16 HelixExpansionOpponentIdentity(void) {
    u16 kit=HelixPractice_ExpansionKit(),i;struct Pokemon *mon=&gParties[B_TRAINER_OPPONENT_A][0];
    if (kit<4 || kit>5 || !HelixPractice_IsActive() || !Owner() || !ValidTrial(ReadByte(0)) || !ReadByte(0) || !ValidField(ReadByte(1)) || HelixExpansionProfile(mon)!=kit) return 0;
    for(i=0;i<4;i++) if(GetMonData(mon,MON_DATA_MOVE1+i)!=sExpansionProfiles[kit-4].moves[i])return 0;
    return kit;
}
bool32 HelixExpansionBattleIsActive(void) {return HelixExpansionOpponentIdentity()!=0;}
u16 HelixExpansionOpponentStyle(void) {u16 id=HelixExpansionOpponentIdentity();return id?sExpansionProfiles[id-4].style:0;}
void HelixExpansionRecordWin(u16 id) {
    u8 v=ReadByte(0);
    if ((id==4||id==5) && Owner() && ValidTrial(v) && ValidField(ReadByte(1)) && v) WriteByte(0,v|(id==4?2:4));
}
void GetHelixContentExpansionState(void) {
    u16 trial=ReadByte(0),field=ReadByte(1);
    gHelixContentExpansionView[0]=1;gHelixContentExpansionView[1]=trial;gHelixContentExpansionView[2]=field;
    gHelixContentExpansionView[3]=Owner()&&ValidTrial(trial)&&ValidField(field);
    gHelixContentExpansionView[4]=HELIX_EXPANSION_FIELD_ENABLED;
    gSpecialVar_Result=gHelixContentExpansionView[3]?field:65535;
}
void AcceptHelixExpansionTrial(void) {
    u8 v=ReadByte(0);gSpecialVar_Result=0;
    if (!Place(2,5,9,11) || !ValidTrial(v) || !ValidField(ReadByte(1)) || !HelixGenesisPracticeEligible())return;
    if (!v)WriteByte(0,0xA1);
    gSpecialVar_Result=1;GetHelixContentExpansionState();gSpecialVar_Result=1;
}
void ClearHelixContentExpansionPreview(void) {memset(&sPreview,0,sizeof(sPreview));}
void PrepareHelixExpansionField(void) {
    u8 v=ReadByte(1); u16 choice=gSpecialVar_0x8006; struct HelixExpeditionSave expedition;
    ClearHelixContentExpansionPreview();gSpecialVar_Result=0;
    if (!HELIX_EXPANSION_FIELD_ENABLED || !Owner() || !ValidTrial(ReadByte(0)) || !ValidField(v) || !HelixExpeditionRead(&expedition))return;
    if (choice==0) { // Existing, saved field observations are the source of the clue.
        if (!Place(2,5,7,1) || v>=0xB2 || (expedition.flags&6)!=6)return;
    } else if (choice==1 || choice==2) {
        if (!Place(2,5,7,1) || v!=0xB2)return;
    } else if (choice==3) {
        if (!Place(75,2,7,5) || v<0xB3 || !gPartiesCount[B_TRAINER_PLAYER] || gPartiesCount[B_TRAINER_PLAYER]>PARTY_SIZE)return;
    } else return;
    sPreview.valid=1;sPreview.before=v;sPreview.choice=choice;
    memcpy(&sPreview.owner,gSaveBlock2Ptr->playerTrainerId,4);
    memcpy(sPreview.genesis,gSaveBlock1Ptr->filler1,52);
    memcpy(sPreview.namespace,gSaveBlock3Ptr->helixUniversal.namespace,12);sPreview.expedition=expedition;gSpecialVar_Result=1;
}
void CommitHelixExpansionField(void) {
    struct BoxPokemon box;u16 i,slot;u32 data;u8 v=sPreview.before,choice=sPreview.choice;
    gSpecialVar_Result=0;
    if(!sPreview.valid || choice != gSpecialVar_0x8006 || !Owner() || ReadByte(1)!=v || memcmp(&sPreview.owner,gSaveBlock2Ptr->playerTrainerId,4)
       || memcmp(sPreview.genesis,gSaveBlock1Ptr->filler1,52)
       || memcmp(sPreview.namespace,gSaveBlock3Ptr->helixUniversal.namespace,12)
       || memcmp(&sPreview.expedition,&gSaveBlock3Ptr->helixExpedition,sizeof(sPreview.expedition))) {ClearHelixContentExpansionPreview();return;}
    // Revalidate place, observations and installed branch after the dialog yield.
    PrepareHelixExpansionField();if(!gSpecialVar_Result)return;
    if(choice==0)WriteByte(1,0xB2);
    else if(choice==1||choice==2)WriteByte(1,0xB2+choice);
    else {
        // Only the same owned Helix companion, never a new individual or reward.
        if(HelixGenesisInspect(&box)!=HELIX_INSPECT_PARTY){ClearHelixContentExpansionPreview();gSpecialVar_Result=0;return;}
        for(slot=0;slot<gPartiesCount[B_TRAINER_PLAYER];slot++)if(!memcmp(&gParties[B_TRAINER_PLAYER][slot].box,&box,sizeof(box)))break;
        if(slot==gPartiesCount[B_TRAINER_PLAYER]){ClearHelixContentExpansionPreview();gSpecialVar_Result=0;return;}
        if(v==0xB3||v==0xB5) {data=GetMonData(&gParties[B_TRAINER_PLAYER][slot],MON_DATA_MAX_HP);SetMonData(&gParties[B_TRAINER_PLAYER][slot],MON_DATA_HP,&data);WriteByte(1,0xB5);}
        else {for(i=0;i<4;i++){data=CalculatePPWithBonus(GetMonData(&gParties[B_TRAINER_PLAYER][slot],MON_DATA_MOVE1+i),GetMonData(&gParties[B_TRAINER_PLAYER][slot],MON_DATA_PP_BONUSES),i);SetMonData(&gParties[B_TRAINER_PLAYER][slot],MON_DATA_PP1+i,&data);}WriteByte(1,0xB6);}
    }
    ClearHelixContentExpansionPreview();GetHelixContentExpansionState();gSpecialVar_Result=1;
}
#define PAIR(en,pt) {COMPOUND_STRING(en),COMPOUND_STRING(pt)}
static const u8 *const sPages[][2]={
 PAIR("NOA: Two visiting partners have\ndifferent kits. Try either?\pTALO trades speed for cover.\nBRISA attacks quickly from range.$","NOA: Dois parceiros visitantes\ntêm novos golpes. Quer tentar?\pTALO troca velocidade por defesa.\nBRISA ataca rápido de longe.$"),
 PAIR("Register this optional trial?\nYou can leave and return later.\pNo XP, items or new Pokémon.\nYour party and bag are restored.$","Registrar este desafio opcional?\nVocê pode sair e voltar depois.\pSem XP, itens ou novos Pokémon.\nEquipe e Bolsa voltam como estavam.$"),
 PAIR("Trial retained. Start the battle?\nQuick Attack acts with priority.\lMud-Slap can reduce accuracy.$","Desafio guardado. Começar a luta?\nAtaque rápido tem prioridade.\lLama pode reduzir a precisão.$"),
 PAIR("Trial result retained.\nReturn to test the other kit.$","Resultado do desafio guardado.\nVolte para testar o outro conjunto.$"),
 PAIR("Cancelled. Saved choices remain.\nCome back whenever you want.$","Cancelado. Suas escolhas ficam.\nVolte quando quiser.$"),
 PAIR("This activity is unavailable.\nBring your companion and complete\lthe first duel or field observations.$","Atividade indisponível. Traga seu\nparceiro e conclua o primeiro duelo\lou as observações de campo.$"),
 PAIR("The sheltered water calms breathing.\nThe exposed signal gives a rhythm.\pCompare those saved observations\nto prepare a field recovery station?$","A água abrigada acalma a respiração.\nO sinal exposto dá um ritmo.\pComparar as observações guardadas\npara preparar um apoio de campo?$"),
 PAIR("Choose a response for the post.\nWarm rest restores companion HP.\lPaced practice restores move PP.\pOnly one station fits this project.$","Escolha um apoio para o posto.\nDescanso quente restaura PV.\lRitmo de treino restaura PP.\pEste projeto comporta um aparelho.$"),
 PAIR("Install this station at the post?\nNo item cost. The choice persists.\lThe other response stays uninstalled.$","Instalar este apoio no posto?\nSem custo. A escolha fica guardada.\lA outra opção não será instalada.$"),
 PAIR("The post station is ready.\nReturn to its beacon beside MIRA\lto use the selected response.$","O apoio do posto está pronto.\nVolte ao sinalizador perto de MIRA\lpara usar a resposta escolhida.$"),
 PAIR("Warm rest is installed.\nRestore your companion's HP?$","Descanso quente instalado.\nRestaurar os PV do seu parceiro?$"),
 PAIR("Paced practice is installed.\nRestore your companion's move PP?$","Ritmo de treino instalado.\nRestaurar os PP do seu parceiro?$"),
 PAIR("Your companion's HP recovered.\nIts moves and identity are unchanged.$","Os PV do seu parceiro voltaram.\nSeus golpes e identidade continuam.$"),
 PAIR("Your companion's move PP recovered.\nIts health and identity stay intact.$","Os PP do seu parceiro voltaram.\nSua saúde e identidade continuam.$"),
 PAIR("A vacant recovery station.\nObserve sheltered water and the\lexposed signal with your companion.\pThen compare them at the lab reader.$","Um apoio de recuperação vazio.\nObserve a água abrigada e o sinal\lexposto com seu parceiro.\pCompare no leitor do laboratório.$")
};
void BufferHelixContentExpansionText(void){u16 p=gSpecialVar_0x8005;if(p>=ARRAY_COUNT(sPages))p=5;StringCopy(gStringVar4,sPages[p][HelixPreferences_LoadLanguage()==1]);}
#define OPTION(t) {COMPOUND_STRING(t),{NULL}}
static const struct MenuAction sBattleEn[]={OPTION("Classic practice"),OPTION("TALO trial"),OPTION("BRISA trial"),OPTION("Leave")};
static const struct MenuAction sBattlePt[]={OPTION("Treino clássico"),OPTION("Desafio TALO"),OPTION("Desafio BRISA"),OPTION("Sair")};
static const struct MenuAction sStationEn[]={OPTION("Existing studies"),OPTION("Recovery station"),OPTION("Leave")};
static const struct MenuAction sStationPt[]={OPTION("Estudos anteriores"),OPTION("Apoio de campo"),OPTION("Sair")};
static const struct MenuAction sChoiceEn[]={OPTION("Warm rest"),OPTION("Paced practice"),OPTION("Leave")};
static const struct MenuAction sChoicePt[]={OPTION("Descanso quente"),OPTION("Ritmo de treino"),OPTION("Sair")};
void ShowHelixContentExpansionMenu(void){u16 t,mode=gSpecialVar_0x8007,pt=HelixPreferences_LoadLanguage()==1;gSpecialVar_Result=0;
for(t=0;t<NUM_TASKS&&gTasks[t].isActive;t++) {}
if(t==NUM_TASKS)return;
DrawMultichoiceMenuInternal(0,0,MULTI_BRINEY_ON_DEWFORD,FALSE,0,mode==0?(pt?sBattlePt:sBattleEn):mode==1?(pt?sStationPt:sStationEn):(pt?sChoicePt:sChoiceEn),mode==0?4:3);gSpecialVar_Result=99;}
