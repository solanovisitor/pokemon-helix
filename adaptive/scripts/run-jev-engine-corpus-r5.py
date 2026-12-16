"""Prepare/collect bounded policy3 mechanics and paired exact-ROM clones.

No emulator is launched here. All writes occur in the explicitly isolated Lua
clone; source savestates and ordinary saves remain unchanged. No forecast corpus
is admitted by this evaluator.
"""
from __future__ import annotations
import argparse
import csv
from collections import defaultdict
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]
from companion.jev_r5_snapshot import decode_snapshot, public_projection, public_state_hash, legal_candidates
from companion.jev_r5_policy import opponent_slot, pressure_slot
from hack_common import TOOLCHAIN

_spec=importlib.util.spec_from_file_location('old_clone',ROOT/'scripts/run-jev-engine-corpus.py')
_old=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_old)
lua=_old.lua
CASES=('protect-priority','blocked-damage','self-setup-through-protect','consecutive-success-failure',
       'pp-consumption-and-exhaustion','unsupported-exceptions-refused')
SYMBOLS=(*_old.SYMBOLS,'gProtectStructs','gLastMoves','gLastResultingMoves','gBattlerByTurnOrder','gHelixTacticsView','gBattleMainFunc','RunTurnActionsFunctions')
LAYOUT={**_old.LAYOUT,'pp':'&((struct BattlePokemon *)0)->pp','stages':'&((struct BattlePokemon *)0)->statStages',
 'types':'&((struct BattlePokemon *)0)->types','ability':'&((struct BattlePokemon *)0)->ability',
 'tacticsAvailable':'&((struct HelixTacticsView *)0)->available',
 'volatiles':'&((struct BattlePokemon *)0)->volatiles','protectSize':'sizeof(struct ProtectStruct)'}


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def pin(path):return {'path':str(Path(path).resolve().relative_to(ROOT)),'sha256':digest(path)}
def write_once(path,value):
 data=json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+'\n'
 if path.exists():
  if path.read_text()!=data:raise ValueError('Immutable output already differs')
  return
 with path.open('x') as f:f.write(data)


def jobs_for(purpose,state,seeds):
 if len(seeds)!=4 or len(set(seeds))!=4:raise ValueError('Exactly four distinct paired seeds required')
 if purpose=='proof':
  actions={'protect-priority':[(3,1)],'blocked-damage':[(0,3)],'self-setup-through-protect':[(2,3)],
   'consecutive-success-failure':[(3,0),(3,0),(2,0),(3,0)],
   'pp-consumption-and-exhaustion':[(3,0),(0,0)],'unsupported-exceptions-refused':[]}
  jobs=[]
  for case in CASES:
   for seed in seeds:
    job={'case_id':case,'seed':seed,'actions':[{'self_slot':a,'opponent_slot':b} for a,b in actions[case]]}
    if case=='pp-consumption-and-exhaustion':job['self_protect_pp']=1
    if case=='unsupported-exceptions-refused':job['unsupported_move']=227
    jobs.append(job)
  return jobs
 if purpose=='value':
  # Two declared turns: first rival Protect, then a fixed legal response. This
  # measures the observed consequence of preparation; it is not a forecast.
  hypotheses=sorted({2,pressure_slot(state['battlers'][1],state['battlers'][0],state['opponent_legal_mask'])}-{None})
  return [{'case_id':'bounded-two-turn-value','seed':seed,'actions':[{'self_slot':c['slot'],'opponent_slot':3},
          {'self_slot':0,'opponent_slot':o}]} for o in hypotheses for c in legal_candidates(state) for seed in seeds]
 if purpose!='evaluation':raise ValueError('Unknown clone purpose')
 revised=opponent_slot(state)
 # Preserve an explicit old-Mud hypothesis beside public revised pressure.
 hypotheses=sorted({2,revised,pressure_slot(state['battlers'][1],state['battlers'][0],state['opponent_legal_mask'])}-{None})
 hypotheses=[slot for slot in hypotheses if state['opponent_legal_mask']&1<<slot]
 return [{'case_id':'paired-public-policy','seed':seed,'actions':[{'self_slot':c['slot'],'opponent_slot':o}]}
         for o in hypotheses for c in legal_candidates(state) for seed in seeds]


def resolve_layout(elf):
 expr={**{name:f'&{name}' for name in SYMBOLS},**LAYOUT}
 command=[str(TOOLCHAIN/'bin/arm-none-eabi-gdb'),'-batch','-ex',f'file {elf}']
 for name,value in expr.items():command+=['-ex',f'printf "{name}=%u\\n", (unsigned int)({value})']
 command+=['-ex','ptype /o struct Volatiles','-ex','ptype /o struct ProtectStruct']
 result=subprocess.check_output(command,text=True)
 resolved={name:int(value) for name,value in re.findall(r'^(\w+)=(\d+)$',result,re.M)}
 if resolved.keys()!=expr.keys():raise ValueError('Exact ELF layout unavailable')
 for field,name,width in [('consecutiveMoveUses','protectUses',8),('protected','protected',7)]:
  match=re.search(r'/\*\s*(\d+):\s*(\d+)\s*\|\s*\d+\s*\*/\s*\w+\s+'+field+r'\s*:\s*(\d+);',result)
  if not match or int(match[2])!=0 or int(match[3])!=width:raise ValueError('Unsupported exact Protect bitfield layout')
  resolved[name]=int(match[1])+(resolved['volatiles'] if field=='consecutiveMoveUses' else 0)
 return resolved


def prepare(args):
 destination=args.output_dir.resolve()
 if destination.exists() or not destination.is_relative_to(ROOT/'artifacts'):raise ValueError('New ignored clone directory required')
 if not args.snapshot.is_file() or args.snapshot.stat().st_size>16*1024*1024:raise ValueError('Source state missing or excessive')
 wire=bytes.fromhex(args.wire_hex);state=decode_snapshot(wire)
 if state['status']!=1 or state['knowledge_policy_id']!=3 or any(m['confused'] for m in state['battlers']):raise ValueError('Ready unconfused policy3 state required')
 if args.purpose in ('proof','value') and (state['turn']!=0 or any(m['protect_counter_raw'] or m['last_resulting_was_protect'] for m in state['battlers'])
   or any(m['pp'][3]<4 for m in state['battlers']) or state['battlers'][0]['stages'][2]>10):raise ValueError('Mechanics proof needs untouched initial training menu')
 buildpath=args.build_dir.resolve()/'build.json';build=json.loads(buildpath.read_bytes())
 rom=Path(build['artifacts']['pokeemerald.gba']['path']);elf=Path(build['artifacts']['pokeemerald.elf']['path'])
 for file,key in ((rom,'rom_sha256'),(elf,'elf_sha256')):
  if digest(file)!=build[key]:raise ValueError('Changed build bytes')
 resolved=resolve_layout(elf)
 seeds=random.Random(args.seed_base).sample(range(2**32),4);jobs=jobs_for(args.purpose,state,seeds)
 if len(jobs)>64 or any(len(j['actions'])>4 for j in jobs):raise ValueError('Clone budget exceeded')
 destination.mkdir(parents=True);(destination/'screenshots').mkdir()
 shutil.copyfile(args.snapshot,destination/'source.ss0');token=uuid.uuid4().hex
 (destination/'CLONE_ONLY').write_text(token+'\n')
 config={'clone':True,'purpose':args.purpose,'directory':str(destination),'snapshot':str(destination/'source.ss0'),'token':token,
  'rom_crc32':f'{zlib.crc32(rom.read_bytes())&0xffffffff:08x}','native_state_hash':state['state_hash'],
  'symbols':{n:resolved[n] for n in SYMBOLS},'layout':{n:resolved[n] for n in (*LAYOUT,'protectUses','protected')},
  'jobs':jobs,'frame_deadline':2400,'step_deadline':300,'start_turn':state['turn']}
 script=destination/'engine-clone-r5.lua';shutil.copyfile(ROOT/'scripts/jev-engine-clone-r5.lua',script)
 source=args.build_dir.resolve().parent/'game'
 source_names=('src/battle_util.c','src/battle_script_commands.c','src/battle_main.c','src/data/moves_info.h',
  'include/config/battle.h','include/constants/moves.h','src/battle_move_resolution.c','src/battle_stat_change.c',
  'src/data/types_info.h','include/config/general.h','include/constants/battle.h')
 manifest={'schema':'helix-r5-clone-plan-v1','purpose':args.purpose,'build':pin(buildpath),'rom_sha256':build['rom_sha256'],
  'elf_sha256':build['elf_sha256'],'source_identity_sha256':build['source_identity_sha256'],'rom':str(rom),'elf':str(elf),
  'source_inputs':{name:pin(source/name) for name in source_names},'config':config,'seeds':seeds,
  'source_state_original':str(args.snapshot.resolve()),'source_state_sha256':digest(args.snapshot),'wire_hex':wire.hex(),
  'public':public_projection(state),'public_state_sha256':public_state_hash(state),'candidates':legal_candidates(state),
  'scenario_family':args.family,'split':args.split,'script':pin(script),'prepare_script':pin(Path(__file__)),
  'horizon':'Explicit action sequences of one to four turns; no probability assigned to opponent assumptions. No forecast product.',
  'clone_writes':['pending opposing action and self cursor','paired RNG streams and precomputed speed tie',
    'Protect PP=1 for exhaustion only','Encore in slot0 for unsupported-advice refusal only'],
  'persistence_evidence':False}
 write_once(destination/'manifest.json',manifest)
 (destination/'bootstrap-clone.lua').write_text('JEV_ENGINE_CLONE_R5='+lua(config)+'\ndofile('+json.dumps(str(script))+')\n')
 print(json.dumps({'bootstrap':str(destination/'bootstrap-clone.lua'),'jobs':len(jobs),'seeds':seeds},indent=2))


def validate_sample(raw,job):
 if any(raw.get(k)!=job[k] for k in ('case_id','seed')):raise ValueError('Job binding mismatch')
 observations=raw.get('observations')
 if type(observations)is not list or len(observations)!=max(1,len(job['actions'])):raise ValueError('Incomplete bounded sequence')
 if not job['actions']:
  observation=observations[0]
  if (observation['status']!=2 or observation['legal_mask'] or observation['opponent_legal_mask']
    or observation['coach_available'] or observation['unsupported']&4==0):raise ValueError('Unsupported mechanics escaped guard')
  return
 previous=None
 for observation,action in zip(observations,job['actions']):
  if observation['action']!=action or observation['termination'] not in ('next_menu','outcome'):raise ValueError('Action or complete menu boundary mismatch')
  before,after=observation['before'],observation['after']
  if observation['termination']=='next_menu' and after['turn']!=before['turn']+1:raise ValueError('Skipped native turn')
  if observation['termination']=='outcome' and (after['native_outcome'] not in (1,2,3) or after['self']['hp'] and after['opponent']['hp']):raise ValueError('Outcome is not native knockout')
  if previous is not None and (before['turn']!=previous['turn'] or any(before[side]!=previous[side] for side in ('self','opponent'))):raise ValueError('Non-contiguous sequence')
  for side in ('self','opponent'):
   b,a=before[side],after[side]
   slot=action[side+'_slot']
   if not 0<=a['hp']<=b['max_hp'] or a['moves']!=b['moves'] or b['pp'][slot]-a['pp'][slot] not in ((0,1) if observation['termination']=='outcome' else (1,)):raise ValueError('HP/move/PP transition invalid')
   if any(a['pp'][i]!=b['pp'][i] for i in range(4) if i!=slot):raise ValueError('Unselected PP changed')
  previous=after


def case_passes(case,records):
 observations=[o for r in records for o in r['observations']]
 if case=='unsupported-exceptions-refused':return all(o['status']==2 and o['legal_mask']==0 and o['coach_available']==0 for o in observations)
 if case=='protect-priority':return all(o['first_battler']==0 and o['after']['self']['hp']==o['before']['self']['hp'] and o['after']['self']['protect_counter_raw']==1 for o in observations)
 if case=='blocked-damage':return all(o['after']['opponent']['hp']==o['before']['opponent']['hp'] and o['after']['opponent']['protect_counter_raw']==1 for o in observations)
 if case=='self-setup-through-protect':return all(o['after']['self']['stages'][2]==o['before']['self']['stages'][2]+1 and o['after']['opponent']['hp']==o['before']['opponent']['hp'] for o in observations)
 if case=='consecutive-success-failure':
  second=[r['observations'][1] for r in records]
  success=any(o['after']['self']['protect_counter_raw']==2 and o['after']['self']['hp']==o['before']['self']['hp'] for o in second)
  failure=any(o['after']['self']['protect_counter_raw']==0 and o['after']['self']['hp']<o['before']['self']['hp'] for o in second)
  reset=all(r['observations'][3]['after']['self']['protect_counter_raw']==1 and r['observations'][3]['after']['self']['hp']==r['observations'][3]['before']['self']['hp'] for r in records)
  return success and failure and reset
 if case=='pp-consumption-and-exhaustion':
  for record in records:
   first,second=record['observations']
   state=decode_snapshot(bytes.fromhex(first['native_snapshot_hex']))
   if (state['status']!=1 or state['legal_mask']&8 or state['battlers'][0]['pp'][3]!=0
      or first['after']['self']['pp'][3]!=0 or second['before']['self']['pp'][3]!=0 or second['action']['self_slot']==3):return False
  return True
 return True


def collect(args):
 directory=args.directory.resolve();manifest=json.loads((directory/'manifest.json').read_bytes());config=manifest['config']
 if (directory/'failure.txt').exists():raise ValueError('Retained clone failure: '+(directory/'failure.txt').read_text()[:300])
 if int((directory/'complete.txt').read_text())!=len(config['jobs']):raise ValueError('Incomplete clone jobs')
 for path,expected in ((directory/'source.ss0',manifest['source_state_sha256']),(Path(manifest['source_state_original']),manifest['source_state_sha256']),
  (directory/'engine-clone-r5.lua',manifest['script']['sha256']),(Path(manifest['rom']),manifest['rom_sha256']),(Path(manifest['elf']),manifest['elf_sha256'])):
  if digest(path)!=expected:raise ValueError('Engine/source/instrumentation bytes changed')
 records=[];groups=defaultdict(list)
 for index,job in enumerate(config['jobs'],1):
  path=directory/f'sample-{index:04d}.json';record=json.loads(path.read_bytes())
  if record.get('job')!=index:raise ValueError('Wrong sample index')
  validate_sample(record,job)
  initial=decode_snapshot(bytes.fromhex(record['initial_snapshot_hex']))
  if public_state_hash(initial)!=manifest['public_state_sha256']:raise ValueError('Restored public source differs')
  if job['actions']:
   for side,which in (('self',0),('opponent',1)):
    expected=dict(initial['battlers'][which]);expected['pp']=list(expected['pp'])
    if which==0 and 'self_protect_pp' in job:expected['pp'][3]=job['self_protect_pp']
    actual=record['observations'][0]['before'][side]
    if any(actual[k]!=expected[k] for k in ('hp','max_hp','moves','pp','stages','types','ability','protect_counter_raw')):
     raise ValueError('Clone initial state differs outside declared patch')
  trace_path=directory/f'sample-{index:04d}-trace.csv'
  with trace_path.open() as stream:rows=list(csv.DictReader(stream))
  if not rows or len(rows)>12000:raise ValueError('Missing/bounded engine trace')
  if job['actions']:
   for step,observation in enumerate(record['observations'],1):
    resolved=[r for r in rows if int(r['step'])==step and (int(r['main_func'])&~1)==(config['symbols']['RunTurnActionsFunctions']&~1)]
    if not resolved or int(resolved[0]['first_battler'])!=observation['first_battler']:
     raise ValueError('Turn order was not observed after engine resolution')
  endpoint=record['observations'][-1].get('after',record['observations'][-1].get('state'))
  for side in ('self','opponent'):
   if int(rows[-1][side+'_hp'])!=endpoint[side]['hp'] or int(rows[-1][side+'_protect_counter'])!=endpoint[side]['protect_counter_raw']:
    raise ValueError('Trace and endpoint differ')
  for step in range(1,len(record['observations'])+1):
   png=directory/'screenshots'/f'sample-{index:04d}-step-{step:02d}.png'
   if not png.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('Native screenshot missing PNG bytes')
  record['evidence']={'sample':pin(path),'trace':pin(directory/f'sample-{index:04d}-trace.csv'),
    'screenshots':[pin(directory/'screenshots'/f'sample-{index:04d}-step-{step:02d}.png') for step in range(1,len(record['observations'])+1)]}
  records.append(record);groups[job['case_id']].append(record)
 cases=[]
 for case,values in groups.items():
  passed=case_passes(case,values)
  trace={'rom_sha256':manifest['rom_sha256'],'elf_sha256':manifest['elf_sha256'],'case_id':case,
   'seeds':manifest['seeds'],'passed':passed,'observations':values,'persistence_evidence':False}
  path=directory/(case+'.json');write_once(path,trace)
  cases.append({'case_id':case,'seeds':manifest['seeds'],'passed':passed,'trace':pin(path)})
 result={'schema':'helix-r5-clone-observations-v1','rom_sha256':manifest['rom_sha256'],'elf_sha256':manifest['elf_sha256'],
  'manifest':pin(directory/'manifest.json'),'purpose':manifest['purpose'],'passed':all(c['passed'] for c in cases),
  'cases':cases,'records':len(records),'turns':sum(len(j['actions']) for j in config['jobs']),
  'persistence_evidence':False,'screenshot_review':'Required separately; no automatic visual approval.',
  'limitations':'Four paired seeds, bounded authored sequences. No win rate, future Protect value forecast or live inference.'}
 write_once(directory/'collection.json',result)
 print(json.dumps(result,indent=2))
 return result


def comparison(args):
 if not 8<=len(args.directories)<=64:raise ValueError('Eight or more distinct states required')
 states=[];style=[];effects=[];utilities=[];seeds=None;engine=None;seen=set();families={}
 destination=args.output.resolve()
 if destination.exists():raise ValueError('New immutable comparison output required')
 destination.parent.mkdir(parents=True,exist_ok=True)
 for number,directory in enumerate(args.directories,1):
  directory=directory.resolve();manifest=json.loads((directory/'manifest.json').read_bytes())
  collection=collect(argparse.Namespace(directory=directory))
  if manifest['purpose']!='evaluation' or not collection['passed']:raise ValueError('Comparison requires completed one-turn evaluation jobs')
  binding=(manifest['rom_sha256'],manifest['elf_sha256'])
  if engine not in (None,binding) or seeds not in (None,manifest['seeds']):raise ValueError('Engine or paired seeds differ')
  engine=binding;seeds=manifest['seeds']
  identity=(manifest['source_state_sha256'],manifest['public_state_sha256'])
  if identity in seen or any(identity[0]==a or identity[1]==b for a,b in seen):raise ValueError('Duplicate comparison source/public state')
  seen.add(identity)
  family=manifest['scenario_family'];split=manifest['split']
  if family in families and families[family]!=split:raise ValueError('Adjacent family leaks across splits')
  families[family]=split
  snapshot=decode_snapshot(bytes.fromhex(manifest['wire_hex']));player,opponent=snapshot['battlers']
  new=opponent_slot(snapshot)
  # Legacy tactical preference replayed on this same disclosed legal action set.
  # This is not a new independent execution of r4's committed opponent choice.
  old=2 if snapshot['opponent_legal_mask']&4 and player['stages'][6]>=6 and 3 not in player['types'] else pressure_slot(opponent,player,snapshot['opponent_legal_mask'])
  jobs=manifest['config']['jobs'];rows=[]
  assumptions=sorted({f"opponent-slot:{j['actions'][0]['opponent_slot']}" for j in jobs})
  expected={(c['slot'],int(o.rsplit(':',1)[1]),seed) for c in legal_candidates(snapshot) for o in assumptions for seed in seeds}
  actual={(j['actions'][0]['self_slot'],j['actions'][0]['opponent_slot'],j['seed']) for j in jobs}
  if len(jobs)!=len(expected) or actual!=expected or not {old,new}<={j['actions'][0]['opponent_slot'] for j in jobs}:raise ValueError('Incomplete all-action paired alternatives')
  native_slots=set()
  for index,job in enumerate(jobs,1):
   raw=json.loads((directory/f'sample-{index:04d}.json').read_bytes());o=raw['observations'][0]
   b,a=o['before'],o['after'];native_slots.add(b['native_opponent_slot'])
   own_loss=b['self']['hp']-a['self']['hp'];foe_loss=b['opponent']['hp']-a['opponent']['hp']
   utility=own_loss/b['self']['max_hp']-foe_loss/b['opponent']['max_hp']+int(a['self']['hp']==0)-int(a['opponent']['hp']==0)
   row={'seed':job['seed'],'player_slot':job['actions'][0]['self_slot'],'opponent_slot':job['actions'][0]['opponent_slot'],
    'self_hp_loss':own_loss,'opponent_hp_loss':foe_loss,'player_accuracy_delta':a['self']['stages'][6]-b['self']['stages'][6],
    'player_defense_delta':a['self']['stages'][2]-b['self']['stages'][2],
    'opponent_utility':utility,'opponent_protect_counter_after':a['opponent']['protect_counter_raw'],
    'sample':pin(directory/f'sample-{index:04d}.json'),'trace':pin(directory/f'sample-{index:04d}-trace.csv')}
   rows.append(row)
  state_id=f"r5-state-{number:02d}"
  observation={'state_id':state_id,'seeds':seeds,'opponent_assumptions':assumptions,'complete':True,'rows':rows,
   'rom_sha256':engine[0],'elf_sha256':engine[1],'manifest':pin(directory/'manifest.json')}
  output=destination.parent/(state_id+'-observations.json');write_once(output,observation)
  states.append({'state_id':state_id,'family':family,'split':split,'seeds':seeds,'opponent_assumptions':assumptions,
    'source':pin(directory/'source.ss0'),'observations':pin(output)})
  style.append({'state_id':state_id,'legacy_rule_slot':old,'revised_public_rule_slot':new,
    'source_native_slots':sorted(native_slots),'revised_matches_source':native_slots=={new},
    'scope':'One source opponent selection repeated across restores; not independent decisions.'})
  oldrows=[r for r in rows if r['opponent_slot']==old];newrows=[r for r in rows if r['opponent_slot']==new]
  effects.append({'state_id':state_id,'disclosed_player_ability':player['ability'],
    'legacy_mud_rows':len([r for r in oldrows if old==2]),
    'legacy_damaging_hits_without_accuracy_drop':sum(old==2 and r['self_hp_loss']>0 and r['player_accuracy_delta']==0 for r in oldrows),
    'revised_pressure_or_protection_rows':len(newrows),
    'revised_player_hp_loss_sum':sum(r['self_hp_loss'] for r in newrows),
    'revised_accuracy_drop_rows':sum(r['player_accuracy_delta']<0 for r in newrows)})
  comparisons=[]
  for own in range(4):
   left={r['seed']:r for r in oldrows if r['player_slot']==own};right={r['seed']:r for r in newrows if r['player_slot']==own}
   if left and right:comparisons.append({'player_slot':own,'seeds':seeds,
    'legacy_mean_opponent_utility':sum(left[s]['opponent_utility'] for s in seeds)/len(seeds),
    'revised_mean_opponent_utility':sum(right[s]['opponent_utility'] for s in seeds)/len(seeds),
    'paired_mean_delta':sum(right[s]['opponent_utility']-left[s]['opponent_utility'] for s in seeds)/len(seeds)})
  utilities.append({'state_id':state_id,'conditional_player_alternatives':comparisons})
 if len(families)<2 or set(families.values())!={'development','evaluation'}:raise ValueError('Separate held-out families required')
 visual=json.loads(args.visual_review.read_bytes())
 if visual.get('status')!='passed-complete-visual-coverage' or visual.get('missing_captures')!=[] or (visual.get('rom_sha256'),visual.get('elf_sha256'))!=engine:raise ValueError('Independent exact-ROM screenshot review missing')
 report={'schema_version':1,'mode':'paired_exact_native_clones','passed':True,'live_measured':False,'win_rate_claim':False,
  'rom_sha256':engine[0],'elf_sha256':engine[1],'seeds':seeds,'horizon_turns':1,
  'metrics':{'style_alignment':style,'effect_obtained':effects,'observed_utility':{
   'definition':'Opponent perspective: player HP fraction lost minus opponent HP fraction lost, +1 player KO, -1 opponent KO. Separate conditional player actions; no likelihood weighting.',
   'states':utilities,'limitation':'One turn does not establish future Protect/Harden value, general quality or win rate.'}},
  'retained_negative_r4':pin(ROOT/'artifacts/helix-expansion/evaluation-07/evaluation.json'),
  'visual_review':pin(args.visual_review),'states':states}
 from game_agents.expansion_pipeline_v2 import PolicyComparison
 PolicyComparison.model_validate_json(json.dumps(report))
 write_once(destination,report);print(destination)


def batch(args):
 if not 1<=len(args.directories)<=12:raise ValueError('Bounded batch directory count required')
 output=args.output.resolve()
 if output.exists() or not output.is_relative_to(ROOT/'artifacts'):raise ValueError('New ignored batch path required')
 entries=[];engine=None;seen=set()
 for directory in args.directories:
  directory=directory.resolve()
  if directory in seen:raise ValueError('Duplicate batch directory')
  seen.add(directory)
  manifest=json.loads((directory/'manifest.json').read_bytes())
  binding=(manifest['rom_sha256'],manifest['elf_sha256'])
  if engine not in (None,binding):raise ValueError('Batch engines differ')
  engine=binding
  if (directory/'complete.txt').exists() or (directory/'failure.txt').exists():raise ValueError('Batch cannot overwrite executed clone outputs')
  if digest(directory/'source.ss0')!=manifest['source_state_sha256'] or digest(directory/'engine-clone-r5.lua')!=manifest['script']['sha256']:
   raise ValueError('Batch source or instrumentation changed')
  entries.append({'directory':str(directory),'bootstrap':str(directory/'bootstrap-clone.lua'),'jobs':len(manifest['config']['jobs']),
    'manifest':pin(directory/'manifest.json'),'bootstrap_pin':pin(directory/'bootstrap-clone.lua')})
 output.parent.mkdir(parents=True,exist_ok=True)
 script="""-- Owned clone only. Sequential child runners; no shared player session.
local entries=ENTRIES
local idx,started=1,false
local callback
local function read(path)local f=io.open(path,'r');if not f then return nil end;local v=f:read('*a');f:close();return v end
local function save(path,text)local f=assert(io.open(path,'w'));f:write(text);f:close()end
callback=callbacks:add('frame',function()
 local ok,err=pcall(function()
  local entry=entries[idx]
  if not entry then emu:setKeys(0);save(COMPLETE,tostring(idx-1)..'\\n');callbacks:remove(callback);return end
  local failure=read(entry.directory..'/failure.txt')
  if failure then error('Child '..idx..': '..failure)end
  local complete=read(entry.directory..'/complete.txt')
  if started and complete then
   assert(tonumber(complete)==entry.jobs,'Incomplete child job count');idx=idx+1;started=false;return
  end
  if not started then assert(not complete,'Refusing an already completed child');dofile(entry.bootstrap);started=true end
 end)
 if not ok then emu:setKeys(0);save(FAILURE,tostring(err)..'\\n');callbacks:remove(callback);console:error(tostring(err))end
end)
""".replace('ENTRIES',lua(entries)).replace('COMPLETE',json.dumps(str(output.with_suffix('.complete')))).replace('FAILURE',json.dumps(str(output.with_suffix('.failure'))))
 with output.open('x') as stream:stream.write(script)
 write_once(output.with_suffix('.json'),{'schema':'helix-r5-sequential-clone-batch-v1','rom_sha256':engine[0],'elf_sha256':engine[1],
   'entries':entries,'script':pin(output),'isolated_clone_only':True,'persistence_evidence':False})
 print(output)


def main():
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
 prep=sub.add_parser('prepare');prep.add_argument('--build-dir',type=Path,required=True);prep.add_argument('--snapshot',type=Path,required=True)
 prep.add_argument('--wire-hex',required=True);prep.add_argument('--output-dir',type=Path,required=True)
 prep.add_argument('--purpose',choices=('proof','evaluation','value'),required=True);prep.add_argument('--seed-base',type=int,default=20260922)
 prep.add_argument('--family',required=True);prep.add_argument('--split',choices=('development','evaluation'),required=True)
 col=sub.add_parser('collect');col.add_argument('directory',type=Path)
 report=sub.add_parser('comparison');report.add_argument('--directories',nargs='+',type=Path,required=True);report.add_argument('--visual-review',type=Path,required=True);report.add_argument('--output',type=Path,required=True)
 bat=sub.add_parser('batch');bat.add_argument('--directories',nargs='+',type=Path,required=True);bat.add_argument('--output',type=Path,required=True)
 args=p.parse_args();{'prepare':prepare,'collect':collect,'comparison':comparison,'batch':batch}[args.command](args)
if __name__=='__main__':main()
