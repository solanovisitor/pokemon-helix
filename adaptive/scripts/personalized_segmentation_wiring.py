"""Additive event flow after successors/inactive/training/planning integration."""
from pathlib import Path


def wire_segments(game: Path):
    path = game / 'data/scripts/helix_dynamic.inc'
    source = path.read_text()
    anchor = 'HelixDynamic_Loop:\n'
    if source.count(anchor) != 1 or 'HelixDynamic_Planning:' not in source:
        raise ValueError('Segmentation requires the exact integrated planning/successor script')
    block = '''HelixDynamic_Loop:
\tspecial GetHelixSegmentBoundary
\tgoto_if_eq VAR_RESULT, 0, HelixDynamic_NonSegmentLoop
\tgoto_if_eq VAR_RESULT, 2, HelixDynamic_SegmentNeedsSave
\tspecial ShowHelixSegmentMenu
\tgoto_if_ne VAR_RESULT, 99, HelixDynamic_Cancel
\twaitstate
\tgoto_if_ne VAR_RESULT, 0, HelixDynamic_UserCancel
\tsetvar VAR_0x8009, 4
\tspecial BeginHelixSuccessor
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_Cancel
\twaitstate
\tgoto_if_eq VAR_RESULT, 2, HelixDynamic_Planning
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_Cancel
\tspecial BufferHelixSuccessorReview
\tgoto_if_ne VAR_RESULT, 1, HelixDynamic_SegmentKeep
\tmsgbox gStringVar4, MSGBOX_YESNO
\tgoto_if_eq VAR_RESULT, NO, HelixDynamic_SegmentDecline
\tspecial AcceptHelixSuccessor
\tgoto_if_eq VAR_RESULT, 1, HelixDynamic_Loop
\tgoto HelixDynamic_Cancel
HelixDynamic_SegmentDecline:
\tspecial RecordHelixDynamicCancel
HelixDynamic_SegmentKeep:
\tspecial CancelHelixSuccessor
\tgoto HelixDynamic_Cancel
HelixDynamic_SegmentNeedsSave:
\tspecial BufferHelixSegmentNeedsSave
\tmsgbox gStringVar4, MSGBOX_DEFAULT
\tgoto HelixDynamic_Cancel
HelixDynamic_NonSegmentLoop:
'''
    path.write_text(source.replace(anchor, block))
    with (game / 'data/specials.inc').open('a') as stream:
        for name in ('GetHelixSegmentBoundary', 'ShowHelixSegmentMenu', 'BufferHelixSegmentNeedsSave'):
            stream.write('\n\tdef_special '+name+'\n')
