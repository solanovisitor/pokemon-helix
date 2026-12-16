"""Explicit native inactive-project management in an isolated candidate tree."""
from pathlib import Path

def replace(path,old,new):
    text=path.read_text()
    if text.count(old)!=1:raise ValueError('Inactive source anchor differs: '+str(path))
    path.write_text(text.replace(old,new))

def wire_inactive(game: Path):
    event=game/'data/scripts/helix_dynamic.inc'
    replace(event,'HelixDynamic_Start::\n', '''HelixDynamic_Start::
\tspecial ShowHelixInactiveMenu
\tgoto_if_ne VAR_RESULT, 99, HelixDynamic_Cancel
\twaitstate
\tgoto_if_ge VAR_RESULT, 3, HelixDynamic_Cancel
\tcopyvar VAR_0x800A, VAR_RESULT
''')
    replace(event,'\tcopyvar VAR_0x8007, VAR_RESULT\n\tspecial BeginHelixDynamic',
        '\tcopyvar VAR_0x8007, VAR_RESULT\n\tgoto_if_ne VAR_0x800A, 0, HelixInactive_Begin\n\tspecial BeginHelixDynamic')
    with event.open('a') as stream:stream.write('''
HelixInactive_Begin:
\tspecial BeginHelixInactive
\tgoto_if_ne VAR_RESULT, 1, HelixInactive_Result
\twaitstate
\tgoto_if_ne VAR_RESULT, 1, HelixInactive_Result
HelixInactive_Review:
\tspecial BufferHelixInactiveReview
\tgoto_if_ne VAR_RESULT, 1, HelixInactive_Cancel
\tgoto_if_eq VAR_0x800A, 1, HelixInactive_Park
\tmsgbox gStringVar4, MSGBOX_DEFAULT
\tclosemessage
\tspecial ShowHelixInactiveReviewMenu
\tgoto_if_ne VAR_RESULT, 99, HelixInactive_Cancel
\twaitstate
\tgoto_if_eq VAR_RESULT, 0, HelixInactive_Confirm
\tgoto_if_ne VAR_RESULT, 1, HelixInactive_Cancel
\tspecial BeginHelixInactiveNext
\tgoto_if_ne VAR_RESULT, 1, HelixInactive_Result
\twaitstate
\tgoto_if_eq VAR_RESULT, 1, HelixInactive_Review
\tgoto HelixInactive_Result
HelixInactive_Park:
\tmsgbox gStringVar4, MSGBOX_YESNO
\tgoto_if_eq VAR_RESULT, NO, HelixInactive_Cancel
HelixInactive_Confirm:
\tsetvar VAR_RESULT, 1
\tspecial ConfirmHelixInactive
\tgoto HelixInactive_Result
HelixInactive_Cancel:
\tspecial CancelHelixInactive
HelixInactive_Result:
\tspecial BufferHelixInactiveResult
\tmsgbox gStringVar4, MSGBOX_DEFAULT
\tspecial CancelHelixInactive
\tgoto HelixDynamic_Finish
''')
    dynamic=game/'src/helix_dynamic.c'
    replace(dynamic,'    if(HelixSuccessorBusy() || gSpecialVar_0x8007>=HELIX_CONTENT_STORAGE_SLOTS',
        '    if(HelixHistoryBusy() || HelixSuccessorBusy() || gSpecialVar_0x8007>=HELIX_CONTENT_STORAGE_SLOTS')
    successor=game/'src/helix_dynamic_successor.c'
    replace(successor,'    gSpecialVar_Result=!HelixSuccessorBusy()',
        '    gSpecialVar_Result=!HelixHistoryBusy() && !HelixSuccessorBusy()')
    replace(successor,' || HelixSuccessorBusy() || gHelixDynamicMailbox.state!=0',
        ' || HelixHistoryBusy() || HelixSuccessorBusy() || gHelixDynamicMailbox.state!=0')
    with (game/'data/specials.inc').open('a') as stream:
        for name in ('ShowHelixInactiveMenu','BeginHelixInactive','BeginHelixInactiveNext',
                     'BufferHelixInactiveReview','ShowHelixInactiveReviewMenu','ConfirmHelixInactive',
                     'CancelHelixInactive','BufferHelixInactiveResult'):
            stream.write('\n\tdef_special '+name+'\n')
