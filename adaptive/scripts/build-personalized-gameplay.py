"""Build an isolated Plan004 candidate; never change the accepted/default ROM."""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import hack_common


def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    return value


def replace(path,old,new):
    text=path.read_text()
    if text.count(old)!=1: raise ValueError('Source anchor differs: '+str(path))
    path.write_text(text.replace(old,new))


def integrate_partial_saves(save):
    """Keep receipts and late SB3 tails in one complete native generation.

    The three legacy two-stage callers ignore WriteSaveBlock2's return value.
    They may finish WriteSaveBlock1Sector only after a successful complete save;
    changed state or an unmatched call falls back to another complete save.
    """
    replace(save, 'COMMON_DATA u16 gSaveAttemptStatus = 0;',
        'COMMON_DATA u16 gSaveAttemptStatus = 0;\n'
        'static EWRAM_DATA bool8 sDynamicPartialFullSaved = FALSE;')
    replace(save, '    UpdateSaveAddresses();\n    switch (saveType)\n    {\n    case SAVE_HALL_OF_FAME_ERASE_BEFORE:',
        '    UpdateSaveAddresses();\n'
        '    if ((saveType == SAVE_LINK || saveType == SAVE_EREADER) && HelixDynamicRequiresFullSave())\n'
        '        saveType = SAVE_NORMAL;\n'
        '    switch (saveType)\n    {\n    case SAVE_HALL_OF_FAME_ERASE_BEFORE:')
    replace(save, 'bool8 WriteSaveBlock2(void)\n{\n',
        'bool8 WriteSaveBlock2(void)\n{\n'
        '    sDynamicPartialFullSaved = FALSE;\n'
        '    if (HelixDynamicRequiresFullSave())\n    {\n'
        '        sDynamicPartialFullSaved = TrySavingData(SAVE_NORMAL) == SAVE_STATUS_OK;\n'
        '        return TRUE;\n    }\n')
    replace(save, '    u16 sectorId = ++gIncrementalSectorId; // Because WriteSaveBlock2 will have been called prior, this will be SECTOR_ID_SAVEBLOCK1_START',
        '    u16 sectorId;\n'
        '    if (HelixDynamicRequiresFullSave())\n    {\n'
        '        bool8 completed = sDynamicPartialFullSaved && HelixDynamicSavedStateIsCurrent(gSaveCounter);\n'
        '        sDynamicPartialFullSaved = FALSE;\n'
        '        if (!completed)\n'
        '            completed = TrySavingData(SAVE_NORMAL) == SAVE_STATUS_OK;\n'
        '        return completed;\n    }\n'
        '    sDynamicPartialFullSaved = FALSE;\n'
        '    sectorId = ++gIncrementalSectorId; // Legacy sequence retains its original sector ordering.')


def install_native_overlays(game):
    """Install the complete dependency set before applying predecessor wiring."""
    for source in sorted((ROOT/'gameplay/native').iterdir()):
        if source.suffix in ('.c','.h'):
            shutil.copyfile(source,game/('src' if source.suffix=='.c' else 'include')/source.name)
    for name in ('helix_expedition.c', 'helix_expedition.h', 'helix_jev_projects.c'):
        source=ROOT/'jev/native'/name
        shutil.copyfile(source,game/('src' if source.suffix=='.c' else 'include')/name)


def integrate(game):
    install_native_overlays(game)
    replace(game/'include/global.h','    // sizeof: 0x3???\n};',
            '    u32 helixContentStorage[64]; // v2: explicit 256-byte append; old fields retain offsets.\n    // sizeof: 0x3???\n};')
    save=game/'src/save.c'
    replace(save,'#include "helix_settings.h"','#include "helix_settings.h"\n#include "helix_dynamic.h"')
    # Zero-padded legacy sectors have the same checksum with the new length.
    # Nonzero tails must independently pass v2 schema, CRC and generation checks.
    replace(save,'static u16 CalculateChecksum(void *, u16);',
        'static u16 CalculateChecksum(void *, u16);\nstatic bool8 DynamicSectorValid(const struct SaveSector *sector)\n{\n'
        '    if (sector->id >= NUM_SECTORS_PER_SLOT) return FALSE;\n'
        '    if (sector->id != SECTOR_ID_SAVEBLOCK1_END) return TRUE;\n'
        '    return HelixDynamicSectorValid(sector->data + 3664, sector->counter);\n}\n')
    original=save.read_text()
    old='    // Get current save data\n    data = locations[sectorId].data;'
    if original.count(old)!=2: raise ValueError('Save writer anchors differ')
    original=original.replace(old,'    if (sectorId == SECTOR_ID_SAVEBLOCK1_END) HelixDynamicBeforeSave(gSaveCounter);\n'+old)
    original=original.replace('        id = gReadWriteSector->id;\n',
        '        if (!DynamicSectorValid(gReadWriteSector) || gReadWriteSector->counter != gSaveCounter) continue;\n        id = gReadWriteSector->id;\n')
    old='        if (gReadWriteSector->signature == SECTOR_SIGNATURE)\n'
    if original.count(old)!=2: raise ValueError('Save scanner anchors differ')
    original=original.replace('            signatureValid = TRUE;\n',
        '            signatureValid = TRUE;\n            if (!DynamicSectorValid(gReadWriteSector)) continue;\n')
    # Native ordinary slots must contain one coherent generation and no duplicate IDs.
    for slot in (1,2):
        old=f'                saveSlot{slot}Counter = gReadWriteSector->counter;\n                validSectorFlags |= 1 << gReadWriteSector->id;'
        new=f'                if ((gReadWriteSector->counter & 1) != {slot-1}\n'
        new+='                    || (validSectorFlags & (1 << gReadWriteSector->id))\n'
        new+=f'                    || (validSectorFlags && saveSlot{slot}Counter != gReadWriteSector->counter))\n'
        new+='                { validSectorFlags = 0; break; }\n'+old
        if original.count(old)!=1: raise ValueError('Save generation anchor differs')
        original=original.replace(old,new)
    save.write_text(original)
    replace(save,'        CopySaveSlotData(FULL_SAVE_SLOT, locations);',
        '        if (status == SAVE_STATUS_OK || status == SAVE_STATUS_ERROR)\n            CopySaveSlotData(FULL_SAVE_SLOT, locations);')
    replace(save,'        CopyPartyAndObjectsFromSave();',
        '        HelixDynamicAfterLoad();\n        CopyPartyAndObjectsFromSave();')
    integrate_partial_saves(save)
    replace(game/'src/data/script_menu.h',
        '    {gHelixOpeningMenu_Nextstep},\n    {gHelixOpeningMenu_Exit},',
        '    {gHelixOpeningMenu_Nextstep},\n    {gHelixOpeningMenu_Exit},\n    {COMPOUND_STRING("Projects")},')
    lab=game/'data/maps/HelixLaboratory/scripts.inc'
    replace(lab,'\tcase 2, HelixGenesisLab_Progress\n',
        '\tcase 2, HelixGenesisLab_Progress\n\tcase 4, HelixDynamic_Start\n')
    with (game/'data/specials.inc').open('a') as stream:
        for name in ('BeginHelixDynamic','ShowHelixDynamicStep','ResolveHelixDynamicChoice','AdvanceHelixDynamicStep','CancelHelixDynamic'):
            stream.write('\n\tdef_special '+name+'\n')
    with (game/'data/event_scripts.s').open('a') as stream:
        stream.write('\n\t.include "data/scripts/helix_dynamic.inc"\n')
    shutil.copyfile(ROOT/'gameplay/native/helix_dynamic.inc',game/'data/scripts/helix_dynamic.inc')
    from personalized_gameplay_wiring import wire_resume_sites
    wire_resume_sites(game)
    from personalized_gameplay_history import wire_history
    wire_history(game)
    from personalized_context_wiring import wire_trainer_extras
    wire_trainer_extras(game)
    from personalized_successor_wiring import wire_successors
    wire_successors(game)
    from personalized_inactive_wiring import wire_inactive
    wire_inactive(game)
    from personalized_training_wiring import wire_training
    wire_training(game)
    from personalized_npc_context_wiring import wire_npc_context
    wire_npc_context(game)
    from personalized_planning_wiring import wire_planning
    wire_planning(game)
    from personalized_npc_sites_wiring import wire_npc_sites
    wire_npc_sites(game)
    from personalized_segmentation_wiring import wire_segments
    wire_segments(game)


def build(output,cache_from=None):
    prepare=module('prepare_personalized',ROOT/'scripts/prepare-personalized-gameplay.py')
    if not output.exists(): prepare.prepare(output)
    if (output/'build').exists(): raise ValueError('Immutable build already exists; use a new candidate')
    if json.loads((output/'predecessor.json').read_text())['predecessor_source_sha256']!=prepare.SOURCE:
        raise ValueError('Unknown candidate predecessor')
    hack_common.GAME=output/'game'
    if hack_common.source_identity()['source_identity_sha256']!=prepare.SOURCE:
        raise ValueError('Candidate is not the exact reconstructed predecessor')
    integrate(output/'game')
    legacy=module('personalized_compile_support',ROOT/'scripts/build-helix-expansion.py')
    prior=json.loads((prepare.BASE/'build/build.json').read_bytes())
    result=legacy.compile_build(output,prior,cache_from or prepare.BASE)
    required=('gHelixDynamicDescriptor','gHelixDynamicMailbox','gHelixTrainerSnapshot',
        'gHelixDynamicHistoryDescriptor','gHelixDynamicHistoryMailbox','gHelixDynamicEventRing',
        'gHelixSuccessorDescriptor','gHelixSuccessorMailbox','gHelixTrainerExtrasDescriptor',
        'gHelixTrainerExtras','gSaveBlock1Ptr','gHelixNpcContextDescriptor','gHelixNpcContext','gHelixPlanningDescriptor')
    missing=[name for name in required if name not in result['symbols']]
    if missing: raise ValueError('Required native transport symbol missing: '+', '.join(missing))
    adopt=module('personalized_native_metadata',ROOT/'scripts/adopt-personalized-build.py')
    metadata=adopt.native_metadata((output/'build/pokeemerald.gba').read_bytes(),result['symbols'])
    result['helix_dynamic_capabilities']=metadata['helix_dynamic_capabilities']
    result['personalized_gameplay']={'version':1,'predecessor_rom_sha256':prepare.ROM,
        'save_storage_version':5,'saveblock1_bytes':15824,'runtime_program_bytes':2384,
        'fixture_candidate':True,'gameplay_verified':False,'live_qualified':False}
    hack_common.write_json(output/'build/build.json',result)
    usage=re.findall(r'EWRAM:\s+(\d+) B', (output/'build/build.log').read_text())
    if not usage: raise ValueError('Linker memory measurement missing')
    return {'rom_sha256':result['rom_sha256'],'elf_sha256':result['elf_sha256'],
        'source_identity_sha256':result['source_identity_sha256'],'candidate':str(output),
        'ewram_bytes':int(usage[-1]),
        'rom_bytes':result['symbols']['__rom_end']-0x08000000,'default_changed':False}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cache-from',type=Path)
    args=parser.parse_args()
    print(json.dumps(build(args.output.resolve(),args.cache_from.resolve() if args.cache_from else None),indent=2))
