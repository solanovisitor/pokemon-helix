"""Prepare reviewed lab-item integration; only the root integrator uses --apply.

No build, emulator, dependency installation, save access or generative inference.
"""
from __future__ import annotations
import argparse
import difflib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EVENTS = r'''@ Two lab items, one atomic simulated assay. Native model only after explicit YES.
HelixLabItems_EventScript_Mira::
	lock
	faceplayer
	special ClearHelixLabItemsPreview
	special GetHelixLabItemsState
	goto_if_eq VAR_RESULT, 65535, HelixLabItems_Invalid
	goto_if_eq VAR_RESULT, 3, HelixLabItems_Result
	goto_if_eq VAR_RESULT, 1, HelixLabItems_NeedResident
	goto_if_eq VAR_RESULT, 2, HelixLabItems_Assay
	special GetHelixRegionState
	goto_if_ne VAR_RESULT, 15, HelixLabItems_NeedGuide
	setvar VAR_0x8005, 0
	special BufferHelixLabItemsText
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_ne VAR_RESULT, YES, HelixLabItems_Cancelled
	setvar VAR_0x8006, 1
	special CommitHelixLabItemsAction
	goto_if_ne VAR_RESULT, 1, HelixLabItems_BagFull
	setvar VAR_0x8005, 2
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_EventScript_Ada::
	lock
	faceplayer
	special GetHelixLabItemsState
	goto_if_eq VAR_RESULT, 65535, HelixLabItems_Invalid
	goto_if_eq VAR_RESULT, 3, HelixLabItems_AdaResult
	goto_if_eq VAR_RESULT, 0, HelixLabItems_AdaBefore
	setvar VAR_0x8006, 2
	special CommitHelixLabItemsAction
	setvar VAR_0x8005, 4
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_Assay:
	setvar VAR_0x8005, 6
	call HelixLabItems_Say
	closemessage
	setvar VAR_0x8007, 1
	special ShowHelixLabItemsMenu
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixLabItems_Shelter
	goto_if_eq VAR_RESULT, 1, HelixLabItems_Exposure
	goto HelixLabItems_Cancelled
HelixLabItems_Shelter:
	setvar VAR_0x8006, 3
	goto HelixLabItems_Condition
HelixLabItems_Exposure:
	setvar VAR_0x8006, 4
HelixLabItems_Condition:
	special CommitHelixLabItemsAction
	goto_if_ne VAR_RESULT, 1, HelixLabItems_Unavailable
	setvar VAR_0x8005, 22
	call HelixLabItems_Say
	closemessage
	setvar VAR_0x8007, 2
	special ShowHelixLabItemsMenu
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixLabItems_Steady
	goto_if_eq VAR_RESULT, 1, HelixLabItems_Responsive
	goto HelixLabItems_Cancelled
HelixLabItems_Steady:
	setvar VAR_0x8006, 5
	goto HelixLabItems_Prediction
HelixLabItems_Responsive:
	setvar VAR_0x8006, 6
HelixLabItems_Prediction:
	special CommitHelixLabItemsAction
	goto_if_ne VAR_RESULT, 1, HelixLabItems_Unavailable
	setvar VAR_0x8005, 9
	special BufferHelixLabItemsText
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_ne VAR_RESULT, YES, HelixLabItems_Cancelled
	setvar VAR_0x8005, 10
	special BufferHelixLabItemsText
	message gStringVar4
	waitmessage
	special StartHelixLabNativeSimulation
	goto_if_ne VAR_RESULT, 99, HelixLabItems_NoResult
	waitstate
	goto_if_ne VAR_RESULT, 1, HelixLabItems_NoResult
HelixLabItems_Result:
	setvar VAR_0x8005, 23
	call HelixLabItems_Say
	setvar VAR_0x8005, 24
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_AdaResult:
	setvar VAR_0x8005, 25
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_AdaBefore:
	setvar VAR_0x8005, 21
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_NeedGuide:
	setvar VAR_0x8005, 1
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_NeedResident:
	setvar VAR_0x8005, 5
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_BagFull:
	setvar VAR_0x8005, 3
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_Unavailable:
	setvar VAR_0x8005, 13
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_NoResult:
	setvar VAR_0x8005, 11
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_Invalid:
	setvar VAR_0x8005, 18
	call HelixLabItems_Say
	goto HelixLabItems_End
HelixLabItems_Cancelled:
	setvar VAR_0x8005, 12
	call HelixLabItems_Say
HelixLabItems_End:
	special ClearHelixLabItemsPreview
	closemessage
	releaseall
	end
HelixLabItems_Say:
	special BufferHelixLabItemsText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
'''

ITEMS = r'''
    // Helix candidate v17: appended IDs, no change to previously owned items.
    [ITEM_HELIX_READER] =
    {
        .name = ITEM_NAME("Culture Reader"),
        .price = 0,
        .description = COMPOUND_STRING("Reusable reader.\nUse with MIRA at\nthe research post."),
        .importance = 1,
        .pocket = POCKET_KEY_ITEMS,
        .type = ITEM_USE_BAG_MENU,
        .fieldUseFunc = ItemUseOutOfBattle_CannotUse,
        .iconPic = gItemIcon_DevonScope,
        .iconPalette = gItemIconPalette_DevonScope,
    },
    [ITEM_HELIX_MEDIUM] =
    {
        .name = ITEM_NAME("Nanomon Medium"),
        .price = 0,
        .description = COMPOUND_STRING("Fictional culture.\nMIRA uses one for\na lab assay."),
        .importance = 1,
        .pocket = POCKET_ITEMS,
        .type = ITEM_USE_BAG_MENU,
        .fieldUseFunc = ItemUseOutOfBattle_CannotUse,
        .iconPic = gItemIcon_Honey,
        .iconPalette = gItemIconPalette_Honey,
    },
'''

def replace_one(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f'integration anchor changed: {old[:90]!r}')
    return text.replace(old, new, 1)

def outputs(game: Path) -> dict[str, str]:
    def read(path): return (game/path).read_text()
    changes = {}
    changes['data/scripts/helix_lab_items.inc'] = EVENTS
    p = 'include/constants/items.h'
    changes[p] = replace_one(read(p), '    ITEMS_COUNT,',
        '    ITEM_HELIX_READER = 874,\n    ITEM_HELIX_MEDIUM = 875,\n\n    ITEMS_COUNT,')
    p = 'src/data/items.h'
    src = replace_one(read(p), '    [ITEM_NONE] =', ITEMS+'\n    [ITEM_NONE] =')
    src = replace_one(src, '.name = ITEM_NAME("Poké Ball"),\n        .price = 200,',
                     '.name = ITEM_NAME("Poké Ball"),\n        .price = 400,')
    changes[p] = src
    p = 'src/item.c'
    src = replace_one(read(p), '#include "item.h"', '#include "item.h"\n#include "helix_lab_items.h"')
    src = replace_one(src, '    const u8 *name = gItemsInfo[SanitizeItemId(itemId)].name;',
        '    const u8 *name = HelixLabItemsItemName(itemId);\n    if (name == NULL)\n        name = gItemsInfo[SanitizeItemId(itemId)].name;')
    src = replace_one(src, '    return gItemsInfo[SanitizeItemId(itemId)].description;',
        '    const u8 *description = HelixLabItemsItemDescription(itemId);\n    return description != NULL ? description : gItemsInfo[SanitizeItemId(itemId)].description;')
    changes[p] = src
    p = 'data/specials.inc'
    specials = ['GetHelixLabItemsState','CommitHelixLabItemsAction','BufferHelixLabItemsText',
                'ShowHelixLabItemsMenu','ClearHelixLabItemsPreview','StartHelixLabSimulation','StartHelixLabNativeSimulation']
    changes[p] = read(p).rstrip()+'\n'+''.join('\tdef_special '+s+'\n' for s in specials)
    p = 'data/event_scripts.s'
    changes[p] = read(p).rstrip()+'\n\t.include "data/scripts/helix_lab_items.inc"\n'
    for name, xy, gfx, script in [
        ('HelixResearchPost', (4,5), 'SCIENTIST_1', 'Mira'),
        ('HelixFieldVillage', (20,14), 'WOMAN_2', 'Ada'),
    ]:
        p = f'data/maps/{name}/map.json'
        data = json.loads(read(p))
        if any((o['x'],o['y']) == xy for o in data['object_events']):
            raise ValueError('new NPC position occupied')
        data['object_events'].append(dict(graphics_id='OBJ_EVENT_GFX_'+gfx,
            x=xy[0],y=xy[1],elevation=3,movement_type='MOVEMENT_TYPE_FACE_DOWN',
            movement_range_x=0,movement_range_y=0,trainer_type='TRAINER_TYPE_NONE',
            trainer_sight_or_berry_tree_id='0',script='HelixLabItems_EventScript_'+script,flag='0'))
        changes[p] = json.dumps(data, indent=2)+'\n'
    p = 'data/maps/OldaleTown_Mart/scripts.inc'
    changes[p] = replace_one(read(p),
        '\t.string "I\'m going to buy a bunch of POKé BALLS\\n"\n\t.string "and catch a bunch of POKéMON!$"',
        '\t.string "A POKE BALL is an investment.\\n"\n\t.string "I prepare before each capture.$"')
    return changes

def narrative_fixture():
    # Reuse the existing generator's strict bilingual primitive, not its garden
    # template: it has no handler for this assay and cannot be silently rewritten.
    from game_agents.npc_quest_generator import Copy
    return {
        'status':'authored_candidate', 'runtime_action':'reviewed_native_handlers',
        'provider_requests':0,
        'mira':Copy(en='Notice changing conditions.',pt='Notar condicoes que mudam.').model_dump(),
        'ada':Copy(en='Compare seedling water calmly.',pt='Comparar a agua das mudas.').model_dump(),
    }

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game',type=Path,default=ROOT/'game')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    changes=outputs(args.game)
    patch=''.join(''.join(difflib.unified_diff(
        (args.game/p).read_text().splitlines(True) if (args.game/p).exists() else [],
        content.splitlines(True),fromfile='a/'+p,tofile='b/'+p)) for p,content in changes.items())
    args.output.mkdir(parents=True,exist_ok=False)
    (args.output/'integration.diff').write_text(patch)
    (args.output/'narrative-fixture.json').write_text(json.dumps(narrative_fixture(),indent=2)+'\n')
    if args.apply:
        for path,content in changes.items():
            (args.game/path).parent.mkdir(parents=True,exist_ok=True)
            (args.game/path).write_text(content)
    print(json.dumps({'output':str(args.output),'files':list(changes),'applied':args.apply}))

if __name__=='__main__': main()
