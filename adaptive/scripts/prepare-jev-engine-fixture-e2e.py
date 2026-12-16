"""Launch an isolated proof-ROM session with normal inputs and a read-only observer."""
from __future__ import annotations
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from hack_common import TOOLCHAIN


def prepare(build_dir:Path,seed:Path|None):
    build_dir=build_dir.resolve()
    if not build_dir.is_relative_to(ROOT/'artifacts/helix-jev-engine-fixtures'):
        raise ValueError('Only separately retained proof ROMs are accepted')
    manifest=json.loads((build_dir/'build.json').read_bytes())
    if manifest.get('test_only') is not True or manifest.get('exit_code')!=0:
        raise ValueError('Successful explicit test-only build required')
    for name in ('pokeemerald.gba','pokeemerald.elf'):
        entry=manifest['artifacts'][name];path=Path(entry['path'])
        if sha256(path.read_bytes()).hexdigest()!=entry['sha256']:
            raise ValueError('Exact proof ROM/ELF changed')
    symbols=manifest['symbols']
    required=('gHelixEngineFixtureView','gHelixEngineFixtureDescriptor','gBattleMons','gBattleResults',
              'gBattleOutcome','gChosenMoveByBattler','gCurrentMove','gBattlerAttacker','gParties','gPartiesCount',
              'gRngValue','gRng2Value')
    catalog = manifest.get('engine_fixture', {}).get('catalog') is True
    if catalog: required += ('gBattlerByTurnOrder', 'gLastMoves')
    resolved={name:symbols[name] for name in required}
    elf=manifest['artifacts']['pokeemerald.elf']['path']
    expressions={'viewSize':'sizeof(struct HelixEngineFixtureView)','monSize':'sizeof(struct BattlePokemon)',
                 'hp':'&((struct BattlePokemon*)0)->hp','maxHp':'&((struct BattlePokemon*)0)->maxHP',
                 'moves':'&((struct BattlePokemon*)0)->moves','species':'&((struct BattlePokemon*)0)->species',
                 'turn':'&((struct BattleResults*)0)->battleTurnCounter','partySize':'sizeof(gParties[0])'}
    if catalog:
        expressions.update(pp='&((struct BattlePokemon*)0)->pp', stages='&((struct BattlePokemon*)0)->statStages',
                           speed='&((struct BattlePokemon*)0)->speed', types='&((struct BattlePokemon*)0)->types')
    command=[str(TOOLCHAIN/'bin/arm-none-eabi-gdb'),'-batch','-ex','file '+elf]
    for name,expression in expressions.items():
        command+=['-ex',f'printf "{name}=%u\\n", (unsigned int)({expression})']
    result=subprocess.check_output(command,text=True)
    layout={name:int(value) for name,value in re.findall(r'^(\w+)=(\d+)$',result,re.M)}
    if layout.keys()!=expressions.keys() or layout['viewSize']!=52 or not 1<=layout['partySize']<=4096:
        raise ValueError('Proof ELF fixture layout differs')
    rom=Path(manifest['artifacts']['pokeemerald.gba']['path']).read_bytes()
    offset=resolved['gHelixEngineFixtureDescriptor']-0x08000000
    import struct
    if offset<0 or struct.unpack_from('<8I',rom,offset)!=(0x3154464A,1,52,857,12 if catalog else 4,1,2,3):
        raise ValueError('Proof descriptor differs')
    command=[sys.executable,str(ROOT/'scripts/prepare-e2e.py'),'--native-offline','--build-dir',str(build_dir)]
    command+=['--new-game'] if seed is None else ['--seed',str(seed.resolve())]
    result=subprocess.check_output(command,text=True);print(result,end='')
    directory=Path(re.search(r'^E2E_DIR=(.+)$',result,re.M)[1])
    config={'test_only':True,'directory':str(directory),'rom_crc32':manifest['rom_crc32'],
            'symbols':resolved,'layout':layout,'catalog':catalog,'case_count':12 if catalog else 4}
    def lua(value):
        if isinstance(value,dict):return '{'+','.join('['+json.dumps(k)+']='+lua(v) for k,v in value.items())+'}'
        if value is True:return 'true'
        return json.dumps(value)
    observer=directory/'fixture-observer.lua'
    import shutil
    shutil.copyfile(ROOT/'scripts/jev-engine-fixture-observer.lua',observer)
    with (directory/'bridge-bootstrap.lua').open('a') as stream:
        stream.write('JEV_ENGINE_FIXTURE_OBSERVER='+lua(config)+'\ndofile('+json.dumps(str(observer))+')\n')
    (directory/'fixture-observer.json').write_text(json.dumps({**config,'rom_sha256':manifest['rom_sha256'],
        'elf_sha256':manifest['elf_sha256'],'source_sha256':manifest['source_identity_sha256'],
        'script_sha256':sha256(observer.read_bytes()).hexdigest(),
        'instructions':('Catalogue menu indices 0..7; use normal moves and retain later-turn PP/accuracy traces. No memory writes or inference.' if catalog else 'Use normal NOA-location dialogue menu indices 0..3, then the single move. No memory writes or inference.')},indent=2)+'\n')
    print('Fixture state: '+str(directory/'fixture-state.json'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir',required=True,type=Path)
    choice=parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--seed',type=Path);choice.add_argument('--new-game',action='store_true')
    args=parser.parse_args();prepare(args.build_dir,args.seed)
