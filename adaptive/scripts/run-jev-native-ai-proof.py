"""Prepare/collect native-player-AI probes plus a complete conditional-turn corpus.

Never launches mGBA. Requires a move-menu state captured from the separate proof
ROM, then a second isolated emulator with no production/E2E bridges attached.
"""
from pathlib import Path
import argparse
import importlib.util
import json
import re
import shutil
import struct
import subprocess
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('native_ai_corpus',ROOT/'scripts/run-jev-engine-corpus.py')
corpus=importlib.util.module_from_spec(spec);spec.loader.exec_module(corpus)

AUDIT={'gAiThinkingStruct':'struct AiThinkingStruct','gAiLogicData':'struct AiLogicData',
       'gAiBattleData':'struct AiBattleData','gBattleHistory':'struct BattleHistory',
       'gAiPartyData':'struct AiPartyData','gBattleStruct':'struct BattleStruct'}


def decode_view(raw):
    if len(raw)!=124:raise ValueError('Native AI audit size differs')
    seq,magic=struct.unpack_from('<II',raw);version,size=struct.unpack_from('<HH',raw,8)
    request,state_hash,turn,status=struct.unpack_from('<IIHH',raw,12)
    legal,slot,target,action=raw[24:28]
    if (not seq or seq%2 or struct.unpack_from('<I',raw,120)[0]!=seq or magic!=0x3141504a
            or (version,size)!=(1,124) or not request or status!=1 or not 0<legal<16
            or slot>3 or not legal&(1<<slot) or target>1):raise ValueError('Invalid native AI audit')
    flags=struct.unpack_from('<QQ',raw,32)
    return {'request':request,'state_hash':state_hash,'turn':turn,'legal_mask':legal,'slot':slot,
            'target':target,'ai_action':action,'player_ai_flags':flags[0],'opponent_ai_flags':flags[1],
            'limitations':struct.unpack_from('<I',raw,28)[0],'move':struct.unpack_from('<H',raw,112)[0],
            'should_switch':raw[114],'scored_mask':raw[115],'knowledge_fnv32':struct.unpack_from('<I',raw,116)[0],
            'rng_before_hex':raw[48:80].hex(),'rng_after_hex':raw[80:112].hex()}


def prepare(args):
    manifest=json.loads((args.build_dir/'build.json').read_text())
    proof=manifest.get('engine_fixture',{})
    if manifest.get('test_only') is not True or proof.get('schema')!='helix-jev-native-player-ai-proof-v1':
        raise ValueError('Only an explicitly prepared native AI proof ROM is admitted')
    corpus.prepare(args)
    directory=args.output_dir.resolve();plan=json.loads((directory/'manifest.json').read_text())
    elf=Path(plan['elf'])
    expr={**{k:'&'+k for k in ('gHelixAiProbeView','gHelixAiProbeRequest','gHelixAiProbeDescriptor',*AUDIT)},
          **{k+'_size':'sizeof('+v+')' for k,v in AUDIT.items()},'gBattleMons_size':'sizeof(gBattleMons)'}
    command=[str(corpus.TOOLCHAIN/'bin/arm-none-eabi-gdb'),'-batch','-ex','file '+str(elf)]
    for name,value in expr.items():command+=['-ex',f'printf "{name}=%u\\n", (unsigned int)({value})']
    output=subprocess.check_output(command,text=True)
    values={n:int(v) for n,v in re.findall(r'^(\w+)=(\d+)$',output,re.M)}
    if values.keys()!=expr.keys():raise ValueError('Exact ELF audit layout unavailable')
    rom=Path(plan['rom']).read_bytes();at=values['gHelixAiProbeDescriptor']-0x08000000
    descriptor=list(struct.unpack_from('<16I',rom,at))
    expected=[0x3141504a,1,124,16,*[values[n+'_size'] for n in AUDIT],values['gBattleMons_size'],120,20,22,32,1]
    if descriptor!=expected:raise ValueError('Proof ABI/layout descriptor differs')
    audit=[{'name':n,'address':values[n],'size':values[n+'_size'],'pointer':True} for n in AUDIT]
    audit += [{'name':'gBattleMons','address':plan['config']['symbols']['gBattleMons'],'size':values['gBattleMons_size'],'pointer':False},
              {'name':'gChosenActionByBattler','address':plan['config']['symbols']['gChosenActionByBattler'],'size':4,'pointer':False},
              {'name':'gChosenMoveByBattler','address':plan['config']['symbols']['gChosenMoveByBattler'],'size':8,'pointer':False}]
    if sum(r['size'] for r in audit)+124>16384:raise ValueError('Per-frame proof audit exceeds 16KiB')
    cfg={**plan['config'],'view':values['gHelixAiProbeView'],'request':values['gHelixAiProbeRequest'],
         'descriptor_address':values['gHelixAiProbeDescriptor'],'descriptor':descriptor,'audit':audit,
         'seeds':list(dict.fromkeys(j['seed'] for j in plan['config']['jobs'])),
         'corpus_script':str(directory/'engine-clone.lua')}
    script=directory/'native-ai-probe.lua';shutil.copyfile(ROOT/'scripts/jev-native-ai-probe.lua',script)
    proof_plan={'schema':'jev-native-player-ai-plan-v1','config':cfg,'script_sha256':corpus.digest(script),
                'engine':plan['engine'],'snapshot_sha256':plan['context']['snapshot_sha256'],
                'knowledge':'Unmodified native AI flags and existing native AI/history/party buffers. May differ from public Jev knowledge; zero flags may choose randomly.',
                'comparison':'Same player actor/action set and proof-ROM state. Native AI choice is measured before each paired-seed corpus; full restore separates probe RNG/effects from outcomes.'}
    (directory/'native-ai-plan.json').write_text(json.dumps(proof_plan,indent=2)+'\n')
    (directory/'bootstrap-native-ai.lua').write_text('JEV_ENGINE_CLONE='+corpus.lua(plan['config'])+'\nJEV_NATIVE_AI_PROBE='+corpus.lua(cfg)+'\ndofile('+json.dumps(str(script))+')\n')
    print(directory/'bootstrap-native-ai.lua')


def collect(directory):
    directory=directory.resolve();p=json.loads((directory/'native-ai-plan.json').read_text())
    plan=json.loads((directory/'manifest.json').read_text());cfg=p['config']
    if corpus.digest(directory/'native-ai-probe.lua')!=p['script_sha256']:raise ValueError('Probe runner changed')
    if int((directory/'native-ai-complete.txt').read_text())!=len(cfg['seeds']):raise ValueError('Incomplete native AI probes')
    audits=[]
    for index,seed in enumerate(cfg['seeds'],1):
        path=directory/f'native-ai-{index:04d}.json';value=json.loads(path.read_text());audit=decode_view(bytes.fromhex(value['view_hex']))
        if (value['request']!=index or value['seed']!=seed or value['pristine_restored'] is not True
                or audit['request']!=index or audit['state_hash']!=cfg['native_state_hash']):raise ValueError('Probe binding/restoration differs')
        source=corpus.decode_snapshot(bytes.fromhex(plan['wire_hex']))
        if (audit['turn']!=source['turn'] or audit['legal_mask']!=source['legal_mask']
                or source['battlers'][0]['moves'][audit['slot']]!=audit['move']):raise ValueError('Native player choice differs from source legal set')
        before=bytes.fromhex((directory/f'native-ai-{index:04d}-before.hex').read_text().strip())
        after=bytes.fromhex((directory/f'native-ai-{index:04d}-after.hex').read_text().strip())
        if len(before)!=sum(r['size'] for r in cfg['audit']) or len(after)!=len(before):raise ValueError('Incomplete actual AI info audit')
        knowledge=2166136261
        for byte in before[:sum(r['size'] for r in cfg['audit'][:5])]:knowledge=((knowledge^byte)*16777619)&0xffffffff
        if knowledge!=audit['knowledge_fnv32']:raise ValueError('Native AI knowledge hash differs from captured pre-probe buffers')
        screenshot=directory/f'screenshots/native-ai-{index:04d}.png'
        audits.append({**audit,'seed':seed,'action_id':'move:'+str(audit['slot']),
                       'before_sha256':corpus.sha256(before).hexdigest(),'after_sha256':corpus.sha256(after).hexdigest(),
                       'evidence_sha256':corpus.sha256(path.read_bytes()+before+after+screenshot.read_bytes()).hexdigest(),
                       'pristine_restored':True})
    corpus.collect(SimpleNamespace(directory=directory))
    measured=json.loads((directory/'engine-corpus.json').read_text())
    for audit in audits:
        audit['conditional_samples']=[s for s in measured['samples'] if s['seed']==audit['seed'] and s['action_id']==audit['action_id']]
        if not audit['conditional_samples']:raise ValueError('Native player baseline has no matching completed native turns')
    report={'schema':'jev-native-player-ai-baseline-v1','engine':p['engine'],'context':plan['context'],
            'native_routine':'ComputeAiBattlerDecisions(B_BATTLER_0)','knowledge':p['knowledge'],
            'not_a_same_knowledge_comparison':True,'probes':audits,
            'scope':'Observed same-player native move policy; AI switch/flee/watch requests are recorded, but outcomes evaluate the move-only legal set. Zero flags are not a strong tactical baseline.'}
    with (directory/'native-player-ai-baseline.json').open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print(directory/'native-player-ai-baseline.json')


def main():
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='command',required=True)
    a=s.add_parser('prepare');a.add_argument('--test-only',action='store_true',required=True)
    for name in ('build-dir','snapshot','output-dir'):a.add_argument('--'+name,type=Path,required=True)
    for name in ('wire-hex','encounter','family'):a.add_argument('--'+name,required=True)
    a.add_argument('--split',choices=('development','evaluation'),default='development')
    a.add_argument('--samples-per-pair',type=int,choices=range(1,17),default=2);a.add_argument('--seed-base',type=int,default=20260921)
    a.add_argument('--emulator-version',default='mGBA 0.10.5')
    a=s.add_parser('collect');a.add_argument('directory',type=Path)
    args=p.parse_args();prepare(args) if args.command=='prepare' else collect(args.directory)
if __name__=='__main__':main()
