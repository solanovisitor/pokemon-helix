"""Prepare an isolated native Jev candidate and a strictly read-only coach bridge."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from companion.jev_snapshot import verify_descriptor
from hashlib import sha256

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--build-dir',required=True,type=Path);s=p.add_mutually_exclusive_group(required=True);s.add_argument('--new-game',action='store_true');s.add_argument('--seed',type=Path);p.add_argument('--coach-port',type=int,default=8791);p.add_argument('--field-port',type=int,default=8793);p.add_argument('--forecast-port',type=int,default=8794);p.add_argument('--exercise-port',type=int,default=8795);p.add_argument('--record-replay',action='store_true');p.add_argument('--emulation-speed',type=int,choices=(1,2),default=1);a=p.parse_args()
 manifest=json.loads((a.build_dir/'build.json').read_bytes());rom=Path(manifest['artifacts']['pokeemerald.gba']['path']).read_bytes();elf=Path(manifest['artifacts']['pokeemerald.elf']['path']).read_bytes()
 if sha256(rom).hexdigest()!=manifest['rom_sha256'] or sha256(elf).hexdigest()!=manifest['elf_sha256']:raise ValueError('ROM/ELF mismatch')
 symbols=manifest['symbols'];offset=symbols['gHelixDecisionDescriptor']-0x08000000;verify_descriptor(rom[offset:offset+64])
 command=[sys.executable,str(ROOT/'scripts/prepare-e2e.py'),'--native-offline','--build-dir',str(a.build_dir.resolve())]+(['--new-game'] if a.new_game else ['--seed',str(a.seed.resolve())])
 command += ['--emulation-speed', str(a.emulation_speed)]
 result=subprocess.check_output(command,text=True);print(result,end='');directory=Path(re.search(r'^E2E_DIR=(.+)$',result,re.M)[1]);session=uuid.uuid4().hex
 config={'build_id':manifest['rom_sha256'],'address':symbols['gHelixDecisionSnapshot'],'descriptor':symbols['gHelixDecisionDescriptor'],'session':session,'port':a.coach_port,'rom_crc32':manifest['rom_crc32']}
 lua='DECISIONS_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in config.items())+'}\n'
 lua+=f'dofile({json.dumps(str(ROOT/"bridge/decisions.lua"))})\n'
 if 'gHelixFieldDecisionDescriptor' in symbols:
  field={**{k:config[k] for k in ('build_id','session','rom_crc32')},'port':a.field_port}
  field.update({k:symbols[v] for k,v in {'snapshot':'gHelixFieldDecisionSnapshot','reply':'gHelixFieldDecisionReply','lease':'gHelixFieldDecisionLease','battle_tail':'gHelixFieldBattleTail','descriptor':'gHelixFieldDecisionDescriptor'}.items()})
  lua+='FIELD_DECISIONS_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in field.items())+'}\n'
  lua+=f'dofile({json.dumps(str(ROOT/"bridge/field_decisions.lua"))})\n'
  (directory/'jev-field-config.json').write_text(json.dumps({**field,'save_branch':session},indent=2)+'\n')
 if 'gHelixForecastDescriptor' in symbols:
  forecast={**{k:config[k] for k in ('build_id','session','rom_crc32')},'port':a.forecast_port}
  forecast.update({k:symbols[v] for k,v in {'request':'gHelixForecastRequest','reply':'gHelixForecastReply','lease':'gHelixForecastLease','descriptor':'gHelixForecastDescriptor'}.items()})
  lua+='FORECAST_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in forecast.items())+'}\n'
  lua+=f'dofile({json.dumps(str(ROOT/"bridge/forecast.lua"))})\n'
  (directory/'jev-forecast-config.json').write_text(json.dumps(forecast,indent=2)+'\n')
 if 'gHelixExerciseDescriptor' in symbols:
  exercise={**{k:config[k] for k in ('build_id','session','rom_crc32')},'port':a.exercise_port}
  exercise.update({k:symbols[v] for k,v in {'context':'gHelixExerciseContext','offer':'gHelixExerciseOffer','lease':'gHelixExerciseLease','descriptor':'gHelixExerciseDescriptor'}.items()})
  lua+='EXERCISE_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in exercise.items())+'}\n'
  lua+=f'dofile({json.dumps(str(ROOT/"bridge/exercise.lua"))})\n'
  (directory/'jev-exercise-config.json').write_text(json.dumps(exercise,indent=2)+'\n')
 # Dedicated observer writes a second file; the original harness stays untouched.
 lua+='JEV_OBSERVER={directory='+json.dumps(str(directory))+',address='+str(config['address'])+',save3='+str(symbols['gSaveBlock3Ptr'])+',expeditionLayout='+str(symbols['gHelixExpeditionSaveLayout'])+',expeditionView='+str(symbols['gHelixExpeditionView'])+'}\n'
 combat_size=int(re.search(r'E2E\.combatLayout=\{size=(\d+)',(directory/'bridge-bootstrap.lua').read_text())[1])
 audit=[('gRngValue',16),('gRng2Value',16),('gBattleMons',combat_size*4),('gChosenActionByBattler',4),('gChosenMoveByBattler',8),('gMoveSelectionCursor',4)]
 lua+='JEV_OBSERVER.audit={'+','.join('{name='+json.dumps(n)+',address='+str(symbols[n])+',size='+str(size)+'}' for n,size in audit)+'}\n'
 extras=[]
 for name,symbol,size,layout,words in [('projects','gHelixJevProjectsSaveLayout',32,True,False),('projects_view','gHelixJevProjectsView',24,False,True),('practice','gHelixPracticeSaveLayout',40,True,False),('practice_view','gHelixPracticeView',20,False,True),('tactics','gHelixTacticsView',40,False,False),('forecast','gHelixTacticsForecastView',104,False,False),('opponent','gHelixOpponentView',24,False,True)]:
  if symbol in symbols:extras.append('{name='+json.dumps(name)+','+('layout' if layout else 'address')+'='+str(symbols[symbol])+',size='+str(size)+',words='+str(words).lower()+'}')
 extras.append('{name="projects_advice_text",address='+str(symbols['gStringVar4'])+',size=256,words=false}')
 if 'gHelixExerciseDescriptor' in symbols:
  extras.append('{name="practice_exercise_stamp",layout='+str(symbols['gHelixPracticeSaveLayout'])+',offset=40,size=4,words=false}')
  extras.append('{name="exercise_context",address='+str(symbols['gHelixExerciseContext'])+',size=64,words=false}')
  extras.append('{name="exercise_offer",address='+str(symbols['gHelixExerciseOffer'])+',size=96,words=false}')
  extras.append('{name="exercise_lease",address='+str(symbols['gHelixExerciseLease'])+',size=16,words=false}')
 lua+='JEV_OBSERVER.extra={'+','.join(extras)+'}\n'
 lua+=f'dofile({json.dumps(str(ROOT/"scripts/jev-e2e-observer.lua"))})\n'
 if a.record_replay:
  replay_dir=directory/'replay';replay_dir.mkdir(mode=0o700);token=uuid.uuid4().hex
  (replay_dir/'REPLAY_LOCAL_ONLY').write_text(token+'\n')
  replay={'directory':str(replay_dir),'token':token,**{k:config[k] for k in ('build_id','session','rom_crc32')},'ring':symbols['gHelixReplayRing'],'snapshot':symbols['gHelixDecisionSnapshot'],'descriptor':symbols['gHelixReplayDescriptor']}
  lua+='REPLAY_CONFIG={'+','.join(k+'='+json.dumps(v) for k,v in replay.items())+',capture_snapshots=true}\n'
  lua+=f'dofile({json.dumps(str(ROOT/"bridge/replay.lua"))})\n'
  (directory/'jev-replay-config.json').write_text(json.dumps({**replay,'capture_snapshots':True},indent=2)+'\n')
 with (directory/'bridge-bootstrap.lua').open('a') as f:f.write(lua)
 (directory/'jev-config.json').write_text(json.dumps({**config,'save_branch':session},indent=2)+'\n')
 print(f'Coach: uv run --offline python -m companion.jev_coach --build-manifest {a.build_dir.resolve()}/build.json --save-branch {session} --output {directory}/coach')
 if 'gHelixFieldDecisionDescriptor' in symbols:print(f'Field: uv run --offline python -m companion.jev_field --build-manifest {a.build_dir.resolve()}/build.json --save-branch {session} --port {a.field_port} --output {directory}/field-service')
 if 'gHelixForecastDescriptor' in symbols:print(f'Forecast: uv run --offline python -m companion.jev_forecast --build-manifest {a.build_dir.resolve()}/build.json --port {a.forecast_port} (add --engine-corpus for an exact matching corpus)')
 if 'gHelixExerciseDescriptor' in symbols:print(f'Exercise coach options: --exercise-session {session} --exercise-port {a.exercise_port} (requires retained replay and exact engine corpus)')
if __name__=='__main__':main()
