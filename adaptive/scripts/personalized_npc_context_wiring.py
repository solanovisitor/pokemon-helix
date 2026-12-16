"""Give GBA1 dialogue a dedicated read-only snapshot in a fresh candidate."""
from pathlib import Path


def replace(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError("NPC context source anchor differs: " + str(path))
    path.write_text(source.replace(old, new))


def wire_npc_context(game: Path):
    dynamic = game / "src/helix_dynamic.c"
    replace(dynamic, '#include "helix_dynamic.h"', '#include "helix_dynamic.h"\n#include "helix_npc_context.h"')
    replace(dynamic, 'static bool32 Capture(u32 sequence)\n',
            'bool32 HelixDynamicCaptureInto(u32 sequence,struct HelixTrainerSnapshot *out)\n')
    replace(dynamic, '    struct HelixTrainerSnapshot *out=&gHelixTrainerSnapshot;\n', '')
    replace(dynamic, '    if(((const volatile u32 *)gHelixDynamicDescriptor)[0]!=1 || gPartiesCount[B_TRAINER_PLAYER]>6) return FALSE;',
            '    if(!out || !gSaveBlock1Ptr || !gSaveBlock2Ptr || !gSaveBlock3Ptr\n'
            '        || ((const volatile u32 *)gHelixDynamicDescriptor)[0]!=1 || gPartiesCount[B_TRAINER_PLAYER]>6) return FALSE;')
    replace(dynamic, '    HelixTrainerExtrasCapture(sequence,out->header[5],out->header[4],Store()->storeId);\n', '')
    replace(dynamic, 'static int Available(uint8_t capability,uint16_t argument,uint16_t condition,void *unused)\n',
            'static bool32 Capture(u32 sequence)\n{\n'
            '    if(!HelixDynamicCaptureInto(sequence,&gHelixTrainerSnapshot)) return FALSE;\n'
            '    HelixTrainerExtrasCapture(sequence,gHelixTrainerSnapshot.header[5],gHelixTrainerSnapshot.header[4],Store()->storeId);\n'
            '    return TRUE;\n}\n\n'
            'static int Available(uint8_t capability,uint16_t argument,uint16_t condition,void *unused)\n')
    replace(dynamic, 'void HelixDynamicAfterLoad(void)\n{\n',
            'void HelixDynamicAfterLoad(void)\n{\n    HelixNpcContextReset();\n')
    extras = game / "src/helix_trainer_extras.c"
    replace(extras, '#include "helix_trainer_extras.h"', '#include "helix_trainer_extras.h"\n#include "helix_npc_context.h"')
    source = extras.read_text()
    signature = 'void HelixTrainerExtrasCapture(u32 sequence,u32 trainerId,u32 generation,const u8 *storeId)\n'
    if source.count(signature) != 1:
        raise ValueError("NPC extras capture anchor differs")
    prefix, body = source.split(signature)
    body = body.replace('gHelixTrainerExtras.publication', 'out->publication').replace('gHelixTrainerExtras=next;', '*out=next;')
    source = prefix + 'void HelixTrainerExtrasCaptureInto(volatile struct HelixTrainerExtras *out,u32 sequence,u32 trainerId,u32 generation,const u8 *storeId)\n' + body
    source += '\nvoid HelixTrainerExtrasCapture(u32 sequence,u32 trainerId,u32 generation,const u8 *storeId)\n{ HelixTrainerExtrasCaptureInto(&gHelixTrainerExtras,sequence,trainerId,generation,storeId); }\n'
    extras.write_text(source)
    bridge = game / "src/ai_bridge.c"
    replace(bridge, '#include "ai_bridge.h"', '#include "ai_bridge.h"\n#include "helix_npc_context.h"')
    replace(bridge, '    gAiBridgeMailbox.status = AI_BRIDGE_REQUEST;\n',
            '    HelixNpcContextCapture();\n    gAiBridgeMailbox.status = AI_BRIDGE_REQUEST;\n')
