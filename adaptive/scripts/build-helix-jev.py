"""Reconstruct frozen V19j and build a separate Jev candidate; never touch game/."""
from __future__ import annotations
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import hack_common
spec=importlib.util.spec_from_file_location('retained_build',ROOT/'scripts/build-helix-science.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)


def prepare(destination):
    if destination.exists(): raise ValueError('New candidate directory required')
    if not destination.is_relative_to(ROOT/'artifacts/helix-jev'): raise ValueError('Use artifacts/helix-jev/<candidate>')
    raw=(base.BASE/'manifest.json').read_bytes()
    if sha256(raw).hexdigest()!=base.BASE_MANIFEST_SHA: raise ValueError('Base manifest changed')
    manifest=json.loads(raw);patch=(base.BASE/'game.patch').read_bytes()
    if sha256(patch).hexdigest()!=manifest['tracked_patch_sha256']: raise ValueError('Base patch changed')
    destination.mkdir(parents=True);game=destination/'game'
    subprocess.run(['git','worktree','add','--detach',str(game),base.UPSTREAM],cwd=ROOT/'game',check=True)
    subprocess.run(['git','apply','--binary','-'],input=patch,cwd=game,check=True)
    for name,record in manifest['untracked_files'].items():
        source=base.BASE/'untracked'/name
        if hack_common.digest(source)!=record['sha256']:raise ValueError('Base bytes changed: '+name)
        target=game/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
    hack_common.GAME=game
    if hack_common.source_identity()['source_identity_sha256']!=manifest['source_identity_sha256']:raise ValueError('Base reconstruction differs')
    base.restore_generated_assets(destination)
    (destination/'assets').symlink_to(ROOT/'assets',target_is_directory=True)
    hack_common.write_json(destination/'base.json',{'upstream':base.UPSTREAM,'base':'V19j','source_manifest_sha256':base.BASE_MANIFEST_SHA,'source_identity_sha256':manifest['source_identity_sha256']})


def copy_build_cache(destination, previous):
    """Copy ignored build outputs; never share writable inodes with the old build."""
    report=json.loads((previous/'build/build.json').read_bytes())
    if report.get('exit_code')!=0:raise ValueError('Cache needs a completed build')
    if hack_common.digest(previous/'build/pokeemerald.gba')!=report['rom_sha256']:raise ValueError('Old ROM changed')
    old=previous/'game';game=destination/'game'
    if (game/'build').exists():raise ValueError('Destination cache already exists')
    subprocess.run(['cp','-cR',str(old/'build'),str(game/'build')],check=True)
    # Only byte-identical source inputs inherit timestamps for correct make reuse.
    count=0
    import os
    for source in old.rglob('*'):
        if not source.is_file() or source.is_symlink() or 'build' in source.relative_to(old).parts:continue
        target=game/source.relative_to(old)
        if target.is_file() and source.stat().st_size==target.stat().st_size and hack_common.digest(source)==hack_common.digest(target):
            os.utime(target,ns=(source.stat().st_atime_ns,source.stat().st_mtime_ns));count+=1
    hack_common.write_json(destination/'cache.json',{'from':str(previous),'source_identity':report['source_identity_sha256'],'identical_inputs':count,'method':'filesystem clone, separate inodes'})


def integrate(game, practice_styles=False):
    for p in sorted((ROOT/'jev/native').glob('*')):
        folder={'.h':'include','.c':'src','.inc':'data/scripts'}.get(p.suffix)
        if folder:shutil.copyfile(p,game/folder/p.name)
    # Anchors are tied to the frozen base. No opportunistic integration of science/native.
    startup=game/'src/main.c'
    base.replace_once(startup,'#include "global.h"','#include "global.h"\n#include "helix_decisions.h"\n#include "helix_tactics.h"\n#include "helix_practice.h"\n#include "helix_opponent.h"\n#include "helix_replay.h"\n#include "helix_exercise.h"')
    base.replace_once(startup,'    InitKeys();','    InitKeys();\n    HelixDecisionsInvalidate();\n    HelixTacticsReset();\n    HelixPractice_Reset();\n    HelixOpponentReset();\n    HelixReplayReset();\n    HelixExerciseReset();')
    base.replace_once(startup,'        ReadKeys();','        ReadKeys();\n        HelixExerciseTick();')
    genesis=game/'src/helix_genesis.c'
    base.replace_once(genesis,'#include "global.h"','#include "global.h"\n#include "helix_decisions.h"')
    base.replace_once(genesis,'    sRivalArmed = TRUE;','    sRivalArmed = TRUE;\n    HelixDecisionsBeginBattle();')
    controller=game/'src/battle_controller_player.c'
    base.replace_once(controller,'#include "global.h"','#include "global.h"\n#include "helix_decisions.h"\n#include "helix_tactics.h"\n#include "helix_replay.h"\n#include "helix_practice.h"')
    base.replace_once(controller,'static void HandleInputChooseAction(enum BattlerId battler)\n{','static void HandleInputChooseAction(enum BattlerId battler)\n{\n    HelixDecisionsPublish(battler, 1);')
    base.replace_once(controller,'void HandleInputChooseMove(enum BattlerId battler)\n{','void HandleInputChooseMove(enum BattlerId battler)\n{\n    HelixDecisionsPublish(battler, 2);\n    if (HelixTacticsHandleInput(battler)) return;')
    base.replace_once(controller,'    if (JOY_NEW(A_BUTTON) && !gBattleStruct->descriptionSubmenu)\n    {','    if (JOY_NEW(A_BUTTON) && !gBattleStruct->descriptionSubmenu)\n    {\n        HelixPracticeBeforeChoice(battler, gMoveSelectionCursor[battler]);\n        HelixReplayBeforeChoice(battler, gMoveSelectionCursor[battler]);')
    # Invalidate before leaving the menu. The next menu publishes a fresh request.
    main=game/'src/battle_main.c'
    base.replace_once(main,'#include "global.h"','#include "global.h"\n#include "helix_decisions.h"\n#include "helix_tactics.h"\n#include "helix_practice.h"\n#include "helix_replay.h"')
    base.replace_once(main,'void BattleMainCB2(void)\n{','void BattleMainCB2(void)\n{\n    HelixDecisionsTick();')
    base.replace_once(main,'    if (gBattleResults.battleTurnCounter < 0xFF)','    HelixReplayFinishTurn();\n    HelixDecisionsInvalidate();\n    if (gBattleResults.battleTurnCounter < 0xFF)')
    base.replace_once(main,'        HelixCaptureRivalOutcome();','        HelixReplayEndBattle();\n        HelixTacticsReset();\n        HelixDecisionsInvalidate();\n        HelixPractice_CaptureOutcome();\n        HelixCaptureRivalOutcome();')


    base.replace_once(game/'include/global.h', '#include "helix_universal_types.h"', '#include "helix_universal_types.h"\n#include "helix_expedition.h"\n#include "helix_jev_projects.h"\n#include "helix_practice.h"')
    base.replace_once(game/'include/global.h', '    } helixInterview;', '    } helixInterview;\n    struct HelixExpeditionSave helixExpedition;\n    struct HelixJevProjectsSave helixJevProjects;\n    struct HelixPracticeSave helixPractice;\n    u32 helixPracticeExerciseStamp;')
    specials=('GetHelixExpeditionState','ClearHelixExpeditionPreview','PrepareHelixExpeditionAction','CommitHelixExpeditionAction','ShowHelixExpeditionMenu','BufferHelixExpeditionText','GetHelixJevProjectsState','ClearHelixJevProjectsPreview','PrepareHelixJevProjectsAction','CommitHelixJevProjectsAction','ShowHelixJevProjectsMenu','BufferHelixJevProjectsText','StartHelixFieldAdvice','BufferHelixFieldAdvice','ClearHelixFieldAdvice','GetHelixPracticeState','PrepareHelixPractice','FinishHelixPractice','ShowHelixPracticeMenu','BufferHelixPracticeText')
    with (game/'data/specials.inc').open('a') as f:f.write('\n'+''.join('\tdef_special '+n+'\n' for n in specials))
    with (game/'data/event_scripts.s').open('a') as f:f.write('\n\t.include "data/scripts/helix_expedition.inc"\n\t.include "data/scripts/helix_jev_projects.inc"\n\t.include "data/scripts/helix_practice.inc"\n')
    # Separate practice trainer, encounter and receipt; original duel remains intact.
    helper = "\nbool32 HelixGenesisPracticeEligible(void)\n{\n    struct HelixGenesisRecord r;\n    return Current(&r) && r.issued && r.duelWins;\n}\nbool32 HelixGenesisPreparePracticeParty(struct Pokemon *party)\n{\n    if (!HelixGenesisPracticeEligible()) return FALSE;\n    memset(party, 0, PARTY_SIZE * sizeof(*party));\n    CreateIndividual(&party[0], 2);\n    return TRUE;\n}\n"
    base.replace_once(genesis, 'void PrepareHelixRival(void)\n{', helper+'\nvoid PrepareHelixRival(void)\n{')
    base.replace_once(genesis, 'void PrepareHelixRival(void) { gSpecialVar_Result = 0; }', 'bool32 HelixGenesisPracticeEligible(void) { return FALSE; }\nbool32 HelixGenesisPreparePracticeParty(struct Pokemon *party) { return FALSE; }\nvoid PrepareHelixRival(void) { gSpecialVar_Result = 0; }')
    base.replace_once(game/'include/helix_genesis.h', 'void PrepareHelixRival(void);', 'bool32 HelixGenesisPracticeEligible(void);\nbool32 HelixGenesisPreparePracticeParty(struct Pokemon *party);\nvoid PrepareHelixRival(void);')
    base.replace_once(game/'include/constants/opponents.h','#define TRAINERS_COUNT_EMERALD     856','#define TRAINER_HELIX_PRACTICE      856\n#define TRAINERS_COUNT_EMERALD     857')
    trainers=game/'src/data/trainers.party';original=trainers.read_text();entry=original[original.index('=== TRAINER_HELIX_NOA ==='):]
    trainers.write_text(original+'\n'+entry.replace('TRAINER_HELIX_NOA','TRAINER_HELIX_PRACTICE'))
    setup=game/'src/battle_setup.c'
    base.replace_once(setup,'#include "global.h"','#include "global.h"\n#include "helix_practice.h"')
    base.replace_once(setup,'    if (HelixCreateTrainerParty(party, trainerNum)) return;', '    if (HelixPractice_CreateTrainerParty(party, trainerNum)) return;\n    if (HelixCreateTrainerParty(party, trainerNum)) return;')
    base.replace_once(setup,'&& !(HELIX_GENESIS_ENABLED && TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA))','&& !(HELIX_GENESIS_ENABLED && (TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA || TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_PRACTICE)))')
    commands=game/'src/battle_script_commands.c'
    base.replace_once(commands,'#include "global.h"','#include "global.h"\n#include "helix_practice.h"')
    base.replace_once(commands,'static bool32 BattleTypeAllowsExp(void)\n{','static bool32 BattleTypeAllowsExp(void)\n{\n    if (HelixPractice_IsActive()) return FALSE;')
    base.replace_once(commands,'    if (HELIX_GENESIS_ENABLED && TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA)','    if (HelixPractice_IsActive() || (HELIX_GENESIS_ENABLED && TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA))')
    base.replace_once(game/'data/maps/HelixLaboratory/scripts.inc','HelixGenesisLab_RivalDone:\n\tmsgbox HelixGenesisLab_Text_RivalDone, MSGBOX_DEFAULT\n\tgoto HelixGenesisLab_Finish','HelixGenesisLab_RivalDone:\n\tgoto HelixPractice_EventScript_Offer')
    opponent=game/'src/battle_controller_opponent.c'
    base.replace_once(opponent,'#include "global.h"','#include "global.h"\n#include "helix_opponent.h"')
    base.replace_once(opponent,'static void OpponentHandleChooseMove(enum BattlerId battler)\n{','static void OpponentHandleChooseMove(enum BattlerId battler)\n{\n    u32 helixChoice = HelixOpponentChooseMove(battler);\n    if (helixChoice == HELIX_OPPONENT_WAITING) return;\n    if (helixChoice == HELIX_OPPONENT_EMITTED) { BtlController_Complete(battler); return; }')
    if practice_styles:
        base.replace_once(game/'include/helix_practice.h','#define HELIX_PRACTICE_STYLES_ENABLED 0','#define HELIX_PRACTICE_STYLES_ENABLED 1')
    for map_name,replacements in {'HelixResearchPost':{'HelixInterview_EventScript_Mira':'HelixExpedition_EventScript_Mira'},'HelixShelterTrail':{'HelixRegion_EventScript_Shelter':'HelixExpedition_EventScript_Shelter','HelixRegion_EventScript_Exposure':'HelixExpedition_EventScript_Exposure'}}.items():
        for old,new in replacements.items():base.replace_once(game/'data/maps'/map_name/'map.json','"script": "'+old+'"','"script": "'+new+'"')

    path=game/'data/maps/HelixLaboratory/map.json'
    m=json.loads(path.read_bytes())
    for event in m['bg_events']:
        if (event['x'],event['y']) in ((11,9),(11,10)):
            if event['script']!='HelixGenesisLab_Followup':raise ValueError('Terminal anchor differs')
            event['script']='HelixJevProjects_EventScript_Terminal'
        elif (event['x'],event['y']) in ((7,1),(8,1)):
            if event['script']!='HelixGenesisLab_Analysis':raise ValueError('Analysis equipment anchor differs')
            event['script']='HelixExpedition_EventScript_Station'
    path.write_text(json.dumps(m,indent=2)+'\n')


def compile_candidate(destination, practice_styles=False):
    game=destination/'game'
    if (destination/'source').exists():raise ValueError('Candidate already sealed; use a new directory')
    integrate(game, practice_styles)
    # Integration creates candidate headers after cache preparation. Preserve
    # timestamps again only for byte-identical inputs, so those new copies do
    # not force unrelated engine objects to rebuild. Contents and source pins
    # remain the authority; prior candidates are read-only here.
    if (destination/'cache.json').is_file():
        import os
        cached=json.loads((destination/'cache.json').read_bytes())
        previous=Path(cached['from'])
        prior=json.loads((previous/'build/build.json').read_bytes())
        if prior['source_identity_sha256']!=cached['source_identity']:raise ValueError('Cache source identity changed')
        for source in (previous/'game').rglob('*'):
            relative=source.relative_to(previous/'game')
            if not source.is_file() or source.is_symlink() or 'build' in relative.parts:continue
            target=game/relative
            if target.is_file() and source.stat().st_size==target.stat().st_size and hack_common.digest(source)==hack_common.digest(target):
                os.utime(target,ns=(source.stat().st_atime_ns,source.stat().st_mtime_ns))
    hack_common.GAME=game;identity=hack_common.source_identity();snapshot=destination/'source';snapshot.mkdir()
    (snapshot/'game.patch').write_bytes(subprocess.check_output(['git','diff','--binary','HEAD'],cwd=game))
    for name in identity['untracked_files']:
        target=snapshot/'untracked'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(game/name,target)
    hack_common.write_json(snapshot/'manifest.json',identity)
    make=base.resolve_make();hack_common.write_json(destination/'build/make-toolchain.json',make)
    spec=importlib.util.spec_from_file_location('jev_build',ROOT/'scripts/build-hack.py');builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    sys.argv=[str(ROOT/'scripts/build-hack.py'),'--output-dir',str(destination/'build')]
    original=subprocess.run
    def pinned(command,*args,**kwargs):
        if isinstance(command,list) and command and command[0]=='make' and kwargs.get('cwd')==game:
            command[0]=make['path'];command.extend('--assume-old='+name for name in ('src/data/pokemon/teachable_learnsets.h','tools/learnset_helpers/build/all_tutors.json,','tools/learnset_helpers/build/all_teaching_types.json,'))
        return original(command,*args,**kwargs)
    subprocess.run=pinned
    try:builder.main()
    finally:subprocess.run=original
    path=destination/'build/build.json';report=json.loads(path.read_bytes())
    previous=json.loads((ROOT/'artifacts/helix-quest-v19/build-v19j/build.json').read_bytes())
    for key in ('helix_package_sha256','helix_package','helix_native_mapping','adventure_package_sha256','adventure_id','adventure_package','native_mapping','compiled_variant'):report[key]=previous[key]
    report.update(jev={'protocol':'JEV1','policy':'noa-tutor-v1','base':'V19j','live_measured':False,'practice_styles':practice_styles},base_rom_sha256=previous['rom_sha256'],jev_source_snapshot=str(snapshot),make_toolchain=make)
    if (game/'src/helix_forecast.c').is_file():
        import struct
        address=report['symbols']['gHelixForecastDescriptor']
        rom=(destination/'build/pokeemerald.gba').read_bytes()
        descriptor=struct.unpack_from('<16I',rom,address-0x08000000)
        if descriptor!=(0x3143464A,1,256,96,16,56,252,92,48,50,52,0,0,0,0,0):raise ValueError('Forecast ROM descriptor differs')
        report['jev']['forecast_descriptor_verified']=True
    hack_common.write_json(path,report)
    if (game/'src/helix_exercise.c').is_file():
        import struct
        address=report['symbols']['gHelixExerciseDescriptor']
        descriptor=struct.unpack_from('<16I',(destination/'build/pokeemerald.gba').read_bytes(),address-0x08000000)
        if descriptor!=(0x3158454A,1,64,96,16,60,92,56,44,60,68,0,0,0,0,0):raise ValueError('Exercise ROM descriptor differs')
        report['jev']['exercise_descriptor_verified']=True
        hack_common.write_json(path,report)
    if practice_styles:
        import struct
        address=report['symbols']['gHelixOpponentDescriptor'];rom=(destination/'build/pokeemerald.gba').read_bytes()
        descriptor=struct.unpack_from('<8I',rom,address-0x08000000)
        if descriptor!=(1,24,856,4,1,2,65535,1):raise ValueError('Installed practice descriptor differs')
        hack_common.write_json(destination/'build/installed-practice.json',{'schema_version':'helix-jev-installed-practice-v1','rom_sha256':report['rom_sha256'],'descriptor_address':address,'exercise_ids':['practice:tutor','practice:cautious','practice:aggressive','practice:tactical']})
    print(path)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('destination',type=Path);p.add_argument('--prepare-only',action='store_true');p.add_argument('--compile-prepared',action='store_true');p.add_argument('--cache-from',type=Path);p.add_argument('--practice-styles',action='store_true');a=p.parse_args();destination=a.destination.resolve()
    if not a.compile_prepared:prepare(destination)
    if a.cache_from:copy_build_cache(destination,a.cache_from.resolve())
    if not a.prepare_only:compile_candidate(destination,a.practice_styles)
