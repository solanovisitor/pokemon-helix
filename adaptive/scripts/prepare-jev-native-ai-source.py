"""Prepare an ordinary-input source capture on the separate native AI proof ROM.

When explicitly invoked, launches only prepare-e2e's isolated native-offline
session. No probe is armed and no production/network adapters are installed.
"""
from pathlib import Path
from hashlib import sha256
import argparse
import json
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from companion.jev_snapshot import verify_descriptor


def validate(build_dir,seed):
    build_dir=build_dir.resolve();seed=seed.resolve()
    manifest=json.loads((build_dir/'build.json').read_text())
    if (not build_dir.is_relative_to(ROOT/'artifacts/helix-jev-engine-fixtures')
            or manifest.get('test_only') is not True or manifest.get('exit_code')!=0
            or manifest.get('engine_fixture',{}).get('schema')!='helix-jev-native-player-ai-proof-v1'):
        raise ValueError('An explicit successful native-player-AI proof build is required')
    if not seed.is_file():raise ValueError('Explicit existing ordinary save seed required')
    for name,key in [('pokeemerald.gba','rom_sha256'),('pokeemerald.elf','elf_sha256')]:
        artifact=manifest['artifacts'][name]
        if sha256(Path(artifact['path']).read_bytes()).hexdigest()!=artifact['sha256'] or artifact['sha256']!=manifest[key]:
            raise ValueError('Proof ROM/ELF hash differs')
    source=Path(manifest['fixture_source_snapshot'])
    retained=json.loads((source/'manifest.json').read_text())
    if retained['source_identity_sha256']!=manifest['source_identity_sha256']:
        raise ValueError('Proof frozen source binding differs')
    if not (source.parent/'game/data/layouts/layouts.json').is_file():
        raise ValueError('Exact proof map sources missing')
    rom=Path(manifest['artifacts']['pokeemerald.gba']['path']).read_bytes()
    offset=manifest['symbols']['gHelixDecisionDescriptor']-0x08000000
    if offset<0:raise ValueError('Invalid snapshot descriptor address')
    verify_descriptor(rom[offset:offset+64])
    for name in ('gHelixAiProbeRequest','gHelixAiProbeView','gHelixDecisionSnapshot','gSaveBlock3Ptr',
                 'gHelixExpeditionSaveLayout','gHelixExpeditionView','gHelixPracticeView','gHelixOpponentView'):manifest['symbols'][name]
    return manifest


def prepare(build_dir,seed):
    manifest=validate(build_dir,seed)
    command=[sys.executable,str(ROOT/'scripts/prepare-e2e.py'),'--native-offline',
             '--build-dir',str(build_dir.resolve()),'--seed',str(seed.resolve())]
    output=subprocess.check_output(command,text=True);print(output,end='')
    found=re.search(r'^E2E_DIR=(.+)$',output,re.M)
    if not found:raise ValueError('Native offline launcher did not return its isolated directory')
    directory=Path(found[1]);s=manifest['symbols']
    config={'directory':str(directory),'address':s['gHelixDecisionSnapshot'],'save3':s['gSaveBlock3Ptr'],
            'expeditionLayout':s['gHelixExpeditionSaveLayout'],'expeditionView':s['gHelixExpeditionView']}
    observer=directory/'native-ai-source-observer.lua'
    shutil.copyfile(ROOT/'scripts/jev-e2e-observer.lua',observer)
    lua='JEV_OBSERVER={'+','.join(k+'='+json.dumps(v) for k,v in config.items())+'}\n'
    lua+='JEV_OBSERVER.extra={{name="native_ai_request",address='+str(s['gHelixAiProbeRequest'])+',size=16,words=false},{name="native_ai_view",address='+str(s['gHelixAiProbeView'])+',size=124,words=false},{name="practice_view",address='+str(s['gHelixPracticeView'])+',size=20,words=true},{name="opponent",address='+str(s['gHelixOpponentView'])+',size=24,words=true}}\n'
    lua+='dofile('+json.dumps(str(observer))+')\n'
    with (directory/'bridge-bootstrap.lua').open('a') as stream:stream.write(lua)
    receipt={'schema':'jev-native-ai-source-v1','rom_sha256':manifest['rom_sha256'],
             'elf_sha256':manifest['elf_sha256'],'source_sha256':manifest['source_identity_sha256'],
             'seed_sha256':sha256(seed.read_bytes()).hexdigest(),'observer_sha256':sha256(observer.read_bytes()).hexdigest(),
             'probe_armed':False,'network_adapters':False}
    (directory/'native-ai-source.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print('Source route: uv run python scripts/run-jev-native-ai-source.py '+str(directory)+' continue-duel --founder 1')
    return directory


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--build-dir',type=Path,required=True);p.add_argument('--seed',type=Path,required=True)
    a=p.parse_args();prepare(a.build_dir,a.seed)
