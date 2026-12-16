"""Publish the two finite reviewed fixture manifests; existing bytes are immutable."""
from pathlib import Path
import argparse
import json
import re
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from game_agents.expansion_pipeline import ExpansionManifest, Capabilities, BASE_ROM, BASE_ELF
from hack_common import digest

def pin(name):return {'path':name,'sha256':digest(ROOT/name)}
def publish(path,value):
 raw=(json.dumps(value,indent=2,sort_keys=True)+'\n').encode()
 if path.exists() and path.read_bytes()!=raw:raise ValueError('Immutable published input changed: '+str(path))
 path.parent.mkdir(parents=True,exist_ok=True)
 if not path.exists():path.write_bytes(raw)
def main():
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--attempt',default='',help='New immutable attempt suffix, e.g. r2; never rewrites an earlier catalog')
 args=parser.parse_args()
 if args.attempt and not re.fullmatch(r'[a-z][a-z0-9-]{0,15}',args.attempt):raise ValueError('Invalid bounded attempt ID')
 suffix='-'+args.attempt if args.attempt else ''
 audit='artifacts/helix-expansion/baseline-20260922/candidate08-budget-v3.json'
 budget=json.loads((ROOT/audit).read_bytes());layout=budget['save_layout_identity']['sha256']
 flag=[{'namespace':'flag','key':f'0x{n:x}'} for n in range(0x8f0,0x900)]
 first=flag+[{'namespace':'profile','key':n} for n in ('talo-v1','brisa-v1')]+[{'namespace':n,'key':'trial-kits-v1'} for n in ('quest','receipt')]
 second=[{'namespace':n,'key':'recovery-station-v1'} for n in ('quest','receipt')]+[{'namespace':'event','key':'helix-research-post:4'}]
 base={'rom_sha256':BASE_ROM,'elf_sha256':BASE_ELF}
 cap=Capabilities.model_validate({'schema_version':1,'base':base,'save_layout_sha256':layout,
  'capabilities':[{'capability_id':'compiled-expansion','version':1}],
  'handlers':[{'handler_id':h,'version':1,'source':pin('expansion/native/helix_content_expansion.c')} for h in ('practice-kits','recovery-station')],
  'resources':[{'name':('saveblock3_bytes' if n=='save_block_3_bytes' else n),'used':v['used'],'limit':v['limit']} for n,v in budget['resources'].items()],
  'occupied':[],'available':first+second,'audit':pin(audit)})
 publish(ROOT/f'data/expansions/capabilities{suffix}.json',cap.model_dump(mode='json'))
 names=['scripts/build-helix-expansion.py','scripts/build-hack.py','scripts/build-helix-science.py','scripts/hack_common.py','scripts/helix_generated_title_assets.py','scripts/helix_title_sprite_assets.py','game_agents/expansion_budget.py','game_agents/expansion_pipeline.py','data/expansions/battle-kits.json','data/expansions/field-equipment.json']
 for folder in ('jev/native','expansion/native'):
  names.extend(str(p.relative_to(ROOT)) for p in sorted((ROOT/folder).iterdir()) if p.suffix in ('.c','.h','.inc'))
 files=[pin(name) for name in names]
 common={'schema_version':1,'base':base,'save_layout_sha256':layout,'requires':[{'capability_id':'compiled-expansion','version':1}],'files':files}
 def resources(rom,ram):return [{'name':'rom_bytes','amount':rom},{'name':'ewram_bytes','amount':ram},{'name':'iwram_bytes','amount':0},{'name':'saveblock3_bytes','amount':0}]
 a=ExpansionManifest.model_validate({**common,'expansion_id':'helix:battle-01'+suffix,'kind':'battle_kits','title':{'en':'Two visiting partners','pt':'Dois parceiros visitantes'},'contents':[{'content_id':'helix:trial-kits:v1','handler_id':'practice-kits','handler_version':1,'definition':pin('data/expansions/battle-kits.json'),'title':{'en':'TALO and BRISA trials','pt':'Desafios TALO e BRISA'}}],'reservations':first,'resources':resources(50000,2000)})
 b=ExpansionManifest.model_validate({**common,'expansion_id':'helix:field-02'+suffix,'kind':'field_equipment','title':{'en':'Recovery at the post','pt':'Recuperação no posto'},'predecessor':{'expansion_id':a.expansion_id,'manifest_sha256':a.sha256},'contents':[{'content_id':'helix:recovery-station:v1','handler_id':'recovery-station','handler_version':1,'definition':pin('data/expansions/field-equipment.json'),'title':{'en':'Choose a field recovery station','pt':'Escolha um apoio de campo'},'references':['helix:trial-kits:v1']}],'reservations':second,'resources':resources(10000,256)})
 for name,item in [('battle-01',a),('field-02',b)]:
  value=item.model_dump(mode='json')
  publish(ROOT/f'data/expansions/catalog{suffix}/{name}.json',value)
  # Trusted adapter resolves exact predecessor IDs from the bounded global
  # catalog. Keep earlier immutable entries and append the new attempt index.
  if suffix:publish(ROOT/f'data/expansions/catalog/{name}{suffix}.json',value)
  print(name,item.sha256)
if __name__=='__main__':main()
