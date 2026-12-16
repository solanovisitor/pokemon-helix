"""Native approved successor integration in an isolated prepared checkout."""
from pathlib import Path


def replace(path,old,new):
    text=path.read_text()
    if text.count(old)!=1:raise ValueError('Successor source anchor differs: '+str(path))
    path.write_text(text.replace(old,new))


def wire_successors(game: Path):
    dynamic=game/'src/helix_dynamic.c'
    replace(dynamic,'#include "helix_dynamic.h"','#include "helix_dynamic.h"\n#include "helix_dynamic_successor.h"')
    replace(dynamic,'void HelixDynamicAfterLoad(void)\n{','void HelixDynamicAfterLoad(void)\n{\n    HelixSuccessorAfterLoad();')
    replace(dynamic,'        && gHelixDynamicMailbox.state==0);','        && gHelixDynamicMailbox.state==0 && !HelixSuccessorBusy());')
    replace(dynamic,'    if(gSpecialVar_0x8007>=HELIX_CONTENT_STORAGE_SLOTS','    if(HelixSuccessorBusy() || gSpecialVar_0x8007>=HELIX_CONTENT_STORAGE_SLOTS')
    with dynamic.open('a') as stream:
        stream.write('''
struct HqpProgram *HelixDynamicResident(void) { return &sProgram; }
u32 HelixDynamicResidentSlot(void) { return sSlot; }
bool32 HelixDynamicCaptureForSuccessor(u32 sequence)
{ return CurrentProgramBound() && Capture(sequence); }
void HelixDynamicSuccessorAccepted(void)
{ sCursor.node=Store()->slots[sSlot].checkpoint;sCursor.status=HQP_WAITING;sCursor.transitions=0; }
''')
    event=game/'data/scripts/helix_dynamic.inc'
    replace(event,'HelixDynamic_Loop:\n', '''HelixDynamic_Loop:
\tspecial GetHelixSuccessorAvailable
\tgoto_if_eq VAR_RESULT, 0, HelixDynamic_RenderStep
\tspecial ShowHelixSuccessorMenu
\tgoto_if_ne VAR_RESULT, 99, HelixDynamic_RenderStep
\twaitstate
\tgoto_if_eq VAR_RESULT, 0, HelixDynamic_RenderStep
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_UserCancel
\tspecial ShowHelixSuccessorGoals
\tgoto_if_ne VAR_RESULT, 99, HelixDynamic_RenderStep
\twaitstate
\tgoto_if_ge VAR_RESULT, 4, HelixDynamic_RenderStep
\tcopyvar VAR_0x8009, VAR_RESULT
\tspecial BeginHelixSuccessor
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_RenderStep
\twaitstate
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_RenderStep
\tspecial BufferHelixSuccessorReview
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_SuccessorKeep
\tmsgbox gStringVar4, MSGBOX_YESNO
\tgoto_if_eq VAR_RESULT, NO, HelixDynamic_SuccessorDecline
\tspecial AcceptHelixSuccessor
\tgoto HelixDynamic_RenderStep
HelixDynamic_SuccessorDecline:
\tspecial RecordHelixDynamicCancel
HelixDynamic_SuccessorKeep:
\tspecial CancelHelixSuccessor
HelixDynamic_RenderStep:
''')
    with (game/'data/specials.inc').open('a') as stream:
        for name in ('GetHelixSuccessorAvailable','ShowHelixSuccessorMenu','ShowHelixSuccessorGoals',
                     'BeginHelixSuccessor','BufferHelixSuccessorReview','AcceptHelixSuccessor','CancelHelixSuccessor'):
            stream.write('\n\tdef_special '+name+'\n')
