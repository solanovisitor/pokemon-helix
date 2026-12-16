"""Optional ROM-pinned pending response, without new persistent or RAM state."""
from pathlib import Path


def one(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Planning response source anchor differs")
    return source.replace(old, new)


def dynamic_source(source):
    source = one(source, 'static struct HelixContentStorage *Store(void)',
        'const u32 gHelixPlanningDescriptor[8]={0x314e4c50,1,32,4,6,2,600,0};\n\n'
        'static struct HelixContentStorage *Store(void)')
    source = one(source, '    if(gHelixDynamicMailbox.state==3) {CancelHelixDynamic();Finish(taskId,0);return;}',
        '    if(gHelixDynamicMailbox.state==4 && ((const volatile u32 *)gHelixPlanningDescriptor)[0]==0x314e4c50)\n'
        '        {CancelHelixDynamic();Finish(taskId,2);return;}\n'
        '    if(gHelixDynamicMailbox.state==3) {CancelHelixDynamic();Finish(taskId,0);return;}')
    return one(source, 'void BufferHelixDynamicUnavailable(void)',
        'void BufferHelixDynamicPlanning(void)\n{\n'
        '    static const u8 *const text[2]=DYNAMIC_TEXT(\n'
        '        "Planning your project.\\nCheck back here later.$",\n'
        '        "Planejando seu projeto.\\nVolte aqui mais tarde.$");\n'
        '    StringCopy(gStringVar4,text[HelixPreferences_LoadLanguage()==1]);\n}\n\n'
        'void BufferHelixDynamicUnavailable(void)')


def successor_source(source):
    return one(source, '    if(gHelixSuccessorMailbox.state!=2) return;',
        '    if(gHelixSuccessorMailbox.state==6) {CancelHelixSuccessor();Finish(task,2);return;}\n'
        '    if(gHelixSuccessorMailbox.state!=2) return;')


def wire_planning(game: Path):
    for file, patch in (("helix_dynamic.c", dynamic_source), ("helix_dynamic_successor.c", successor_source)):
        path = game / "src" / file
        path.write_text(patch(path.read_text()))
    path = game / "data/scripts/helix_dynamic.inc"
    source = path.read_text()
    for target in ("HelixDynamic_Unavailable", "HelixDynamic_RenderStep"):
        anchor = '\twaitstate\n\tgoto_if_ne VAR_RESULT, 1, ' + target
        source = one(source, anchor, '\twaitstate\n\tgoto_if_eq VAR_RESULT, 2, HelixDynamic_Planning\n\tgoto_if_ne VAR_RESULT, 1, ' + target)
    source = one(source, 'HelixDynamic_Unavailable:\n',
        'HelixDynamic_Planning:\n\tspecial BufferHelixDynamicPlanning\n\tmsgbox gStringVar4, MSGBOX_DEFAULT\n\tgoto HelixDynamic_Cancel\n'
        'HelixDynamic_Unavailable:\n')
    path.write_text(source)
    with (game / "data/specials.inc").open("a") as stream:
        stream.write('\n\tdef_special BufferHelixDynamicPlanning\n')
