"""Add optional shared dialogue before authored IVO, MIRA and ADA routes."""
from pathlib import Path


def replace(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError("Native NPC site anchor differs: " + str(path))
    path.write_text(source.replace(old, new))


def wire_npc_sites(game: Path):
    replace(game / 'include/constants/ai_bridge.h', '#define AI_NPC_NURSERY 4',
            '#define AI_NPC_NURSERY 4\n#define AI_NPC_MIRA 5\n#define AI_NPC_ADA 6')
    replace(game / 'src/ai_bridge.c', 'npc > AI_NPC_NURSERY', 'npc > AI_NPC_ADA')
    for file, entry, npc in (('data/scripts/helix_expedition.inc', 'HelixExpedition_EventScript_Mira', 5),
                              ('data/scripts/helix_interview.inc', 'HelixInterview_EventScript_Ada', 6),
                              ('data/maps/LittlerootTown/scripts.inc', 'LittlerootTown_EventScript_Boy', 1)):
        request = ('\tspecial RequestIvoDialogue' if npc == 1 else
                   f'\tsetvar VAR_0x8004, {npc}\n\tspecial RequestLabDialogue')
        replace(game / file, entry + '::\n', f'''{entry}::
\tlock
\tfaceplayer
\tspecial BufferHelixNpcConversation
\tmsgbox gStringVar4, MSGBOX_YESNO
\tclosemessage
\tgoto_if_ne VAR_RESULT, YES, {entry}_UseAuthored
{request}
\twaitstate
\tgoto_if_eq VAR_RESULT, 3, {entry}_SharedEnd
\tgoto_if_eq VAR_RESULT, 1, {entry}_SharedText
\tspecial BufferHelixNpcUnavailable
{entry}_SharedText:
\tmsgbox gStringVar4, MSGBOX_DEFAULT
{entry}_SharedEnd:
\tspecial EndAiDialogue
\tclosemessage
\treleaseall
\tend
{entry}_UseAuthored:
\treleaseall
{entry}_Authored:
''')
    with (game / 'data/specials.inc').open('a') as stream:
        for name in ('BufferHelixNpcConversation', 'BufferHelixNpcUnavailable'):
            stream.write('\n\tdef_special ' + name + '\n')
