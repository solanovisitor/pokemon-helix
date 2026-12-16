"""Third dynamic consequence through the existing authenticated practice battle."""
from pathlib import Path


def replace(path,old,new):
    text=path.read_text()
    if text.count(old)!=1:raise ValueError('Training source anchor differs: '+str(path))
    path.write_text(text.replace(old,new))


def wire_training(game:Path):
    dynamic=game/'src/helix_dynamic.c'
    replace(dynamic,'#include "helix_dynamic.h"','#include "helix_dynamic.h"\n#include "helix_dynamic_training.h"\n#include "helix_practice.h"')
    if '#define DYNAMIC_CAPABILITIES 0x19FEu' in dynamic.read_text():
        replace(dynamic,'#define DYNAMIC_CAPABILITIES 0x19FEu','#define DYNAMIC_CAPABILITIES 0x1BFEu')
    else:
        replace(dynamic,'#define DYNAMIC_CAPABILITIES 0x01FEu','#define DYNAMIC_CAPABILITIES 0x03FEu')
    if '#define HQS_CAPABILITIES 0x01feu' in (game/'include/helix_quest_successor.h').read_text():
        replace(game/'include/helix_quest_successor.h','#define HQS_CAPABILITIES 0x01feu','#define HQS_CAPABILITIES 0x03feu')
    elif '#define HQS_CAPABILITIES 0x19feu' in (game/'include/helix_quest_successor.h').read_text():
        replace(game/'include/helix_quest_successor.h','#define HQS_CAPABILITIES 0x19feu','#define HQS_CAPABILITIES 0x1bfeu')
    replace(dynamic,'    if(capability==4) return argument==1 || argument==2;',
        '    if(capability==9) return argument==0 && HelixDynamicTrainingAvailable();\n    if(capability==4) return argument==1 || argument==2;')
    replace(dynamic,'    if(!Available(e->capability,e->argument,0,NULL)) return FALSE;',
        '    if(e->capability==9) return HelixDynamicTrainingCommit();\n    if(!Available(e->capability,e->argument,0,NULL)) return FALSE;')
    replace(dynamic,'    Record(HELIX_HISTORY_ATTEMPT,0,HELIX_HISTORY_NONE,node);',
        '    if(capability!=9) Record(HELIX_HISTORY_ATTEMPT,0,HELIX_HISTORY_NONE,node);')
    replace(dynamic,'void HelixDynamicAfterLoad(void)\n{',
        'void HelixDynamicAfterLoad(void)\n{\n    HelixDynamicTrainingReset();\n    HelixPractice_Reset();')
    replace(dynamic,'    sCursor.status=HQP_PAUSED;', '    HelixDynamicTrainingReset();\n    sCursor.status=HQP_PAUSED;')
    replace(dynamic,'static const u8 *const sActionText[9][2]={','static const u8 *const sActionText[10][2]={')
    replace(dynamic,'"Recuperar os PP do parceiro?\\nSem custo. PV sem mudança.$")',
        '"Recuperar os PP do parceiro?\\nSem custo. PV sem mudança.$"),\n'
        '    DYNAMIC_TEXT("Start the rhythm lesson?\\nTemporary four-move kit.\\pMoves, party and bag return.\\nNo XP, money or item reward.\\pA win completes this step.\\nYou choose each turn; RUN exits.$",'
        '"Começar o treino de ritmo?\\nQuatro golpes temporários.\\pGolpes, equipe e Bolsa voltam.\\nSem XP, dinheiro ou itens.\\pVencer conclui esta etapa.\\nVocê escolhe; FUGIR encerra.$")')
    replace(dynamic,'sActionText[n->capability<=8?n->capability:0][locale]', 'sActionText[n->capability<=9?n->capability:0][locale]')
    with dynamic.open('a') as stream:
        stream.write('\nu32 HelixDynamicResidentNode(void) { return sCursor.node; }\nbool32 HelixDynamicProgramBound(void) { return CurrentProgramBound(); }\n')
    event=game/'data/scripts/helix_dynamic.inc'
    replace(event,'\tgoto_if_eq VAR_RESULT, NO, HelixDynamic_UserCancel\n\tsetvar VAR_0x8006, 0',
        '\tgoto_if_eq VAR_RESULT, NO, HelixDynamic_UserCancel\n'
        '\tspecial GetHelixDynamicActionCapability\n'
        '\tgoto_if_eq VAR_RESULT, 9, HelixDynamic_TrainingStart\n\tsetvar VAR_0x8006, 0')
    with event.open('a') as stream:
        stream.write('''
HelixDynamic_TrainingStart:
\tspecial BeginHelixDynamicTraining
\tgoto_if_eq VAR_RESULT, 2, HelixDynamic_TrainingAdvance
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_Unavailable
\tcleartrainerflag TRAINER_HELIX_PRACTICE
\ttrainerbattle_earlyrival TRAINER_HELIX_PRACTICE, RIVAL_BATTLE_HEAL_AFTER, HelixGenesisLab_Text_RivalDefeat, HelixGenesisLab_Text_RivalVictory
\tspecial FinishHelixDynamicTraining
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_Cancel
HelixDynamic_TrainingAdvance:
\tsetvar VAR_0x8006, 0
\tgoto HelixDynamic_Advance
''')
    lab=game/'data/maps/HelixLaboratory/scripts.inc'
    replace(lab,'HelixGenesisLab_RivalDone:\n', 'HelixGenesisLab_RivalDone:\n\tcall HelixDynamic_OfferResume\n')
    with (game/'data/specials.inc').open('a') as stream:
        for name in ('GetHelixDynamicActionCapability','BeginHelixDynamicTraining','FinishHelixDynamicTraining'):
            stream.write('\n\tdef_special '+name+'\n')
