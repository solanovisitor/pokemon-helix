"""Prepare/compile a separate native-player-AI probe ROM; never launch mGBA."""
from pathlib import Path
import argparse
import importlib.util
import json
import shutil

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('ai_proof_base',ROOT/'scripts/prepare-jev-engine-fixture.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)


def integrate(game):
    for suffix,folder in (('h','include'),('c','src')):
        target=game/folder/('helix_ai_probe.'+suffix)
        if target.exists():raise ValueError('AI probe already installed')
        shutil.copyfile(ROOT/'jev/fixtures'/target.name,target)
    (game/'include/constants/helix_ai_probe_config.h').write_text('#define HELIX_AI_PROBE_BUILD 1\n')
    path=game/'src/battle_controller_player.c'
    base.replace(path,'#include "global.h"','#include "global.h"\n#include "helix_ai_probe.h"')
    base.replace(path,'    HelixDecisionsPublish(battler, 2);',
                 '    HelixDecisionsPublish(battler, 2);\n    if (HelixAiProbeTick(battler)) return;')


def prepare(candidate,destination,copy_cache=False):
    base.integrate=integrate
    base.prepare(candidate,destination,copy_cache)
    path=destination/'fixture.json';value=json.loads(path.read_text())
    for key in ('trainer_id','cases','original_individuals'):value.pop(key,None)
    value.update(schema='helix-jev-native-player-ai-proof-v1',source_generator_sha256=base.hack_common.digest(Path(__file__)),
        claim='Proof source only. Native player AI is executed only by an explicitly armed isolated clone.',
        policy='ComputeAiBattlerDecisions(0), existing native flags and knowledge; no flag override.',
        restoration='Probe mutations require full pristine savestate restore before any conditional turn.')
    path.write_text(json.dumps(value,indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--test-only',action='store_true',required=True)
    p.add_argument('--base-candidate',type=Path);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--copy-cache',action='store_true');p.add_argument('--compile-prepared',action='store_true')
    a=p.parse_args()
    if a.compile_prepared:
        fixture=json.loads((a.output_dir/'fixture.json').read_text())
        if fixture.get('schema')!='helix-jev-native-player-ai-proof-v1':raise ValueError('Wrong proof schema')
        if a.base_candidate or a.copy_cache:p.error('Compile uses the already sealed proof directory')
        base.compile_prepared(a.output_dir)
    else:
        if not a.base_candidate:p.error('--base-candidate is required')
        prepare(a.base_candidate,a.output_dir,a.copy_cache)
if __name__=='__main__':main()
