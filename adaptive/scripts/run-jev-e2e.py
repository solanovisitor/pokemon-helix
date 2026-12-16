"""Jev candidate real-ROM routes: ordinary buttons, isolated saves, read-only state."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import importlib.util
import json
from pathlib import Path
import time
import struct
import zlib
import e2e_paths
from e2e_build_inputs import candidate_game_source
ROOT=Path(__file__).resolve().parents[1]

def module(name,filename):
 spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(filename));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
base=module('jev_genesis','run-genesis-e2e.py')
lab=module('jev_field_base','run-helix-lab-items-e2e.py')

def bind_paths(manifest):
 e2e_paths.GAME=candidate_game_source(manifest)

def founder_move_layout(state):
 recipe=state['helix']['recipe']
 expected={1:[33,55,93,45],2:[33,55,129,106]}.get(recipe)
 if expected is None:raise ValueError('Unsupported admitted founder')
 profile=bytes.fromhex(state['helix']['profiles'][recipe-1])
 if len(profile)!=16 or list(struct.unpack_from('<4H',profile,8))!=expected:
  raise ValueError('Founder compiled move profile differs')
 party=state['companion']['party'];slot=state['companion']['active_party_slot']
 mon=next((mon for mon in party if mon['slot']==slot),None)
 if mon is None or mon['species']!=1578+recipe or mon['moves']!=expected or not mon['checksum_valid']:
  raise ValueError('Active accepted founder move layout differs')
 return expected,mon

def choose_founder_move(run,lose=False,label=None):
 state=run.emu.state();controller=state['companion']['battle_input']&~1
 if controller==run.symbol('HandleInputChooseAction'):
  # Both action and move grids clamp at the top/left in the pinned source.
  run.press('UP',frames=3,settle=12);run.press('LEFT',frames=3,settle=12)
  run.require(run.emu.state()['companion']['battle_action_cursor']==0,'Fight action unavailable')
  run.press('A',frames=3,settle=60)
  run.emu.wait(lambda s:s['companion']['battle_input']&~1==run.symbol('HandleInputChooseMove'),description='founder move menu')
 elif controller!=run.symbol('HandleInputChooseMove'):
  raise AssertionError('Expected ordinary action or move menu')
 moves,mon=founder_move_layout(run.emu.state());slot=3 if lose else 2
 run.require(mon['pp'][slot]>0,'Requested fixture move has no PP')
 run.press('UP',frames=3,settle=12);run.press('LEFT',frames=3,settle=12)
 if slot&1:run.press('RIGHT',frames=3,settle=12)
 if slot&2:run.press('DOWN',frames=3,settle=12)
 if label:run.checkpoint(label+'-move-'+str(moves[slot]))
 run.press('A',frames=3,settle=180)
 return moves[slot]

class CoachRun(base.GenesisRun):
 def __init__(self,directory):
  super().__init__(directory);self.report_path=self.directory/'jev-coach-report.json'
  bind_paths(self.manifest)
  if self.report_path.exists():self.report=json.loads(self.report_path.read_text())
  else:self.report.update(suite='jev-noa',checkpoints=[],status='partial')
 def coach_snapshot(self):
  from companion.jev_snapshot import decode_snapshot
  p=self.directory/'jev-state.json'
  self.require(time.time()-p.stat().st_mtime<3,'Jev observer stale')
  return decode_snapshot(bytes.fromhex(json.loads(p.read_text())['hex']))
 def enter_moves(self):
  self.press('A',settle=60);self.emu.wait(lambda s:s['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'))
  s=self.coach_snapshot();self.require(s['status']==1,'Native coach unsupported: '+str(s));self.checkpoint('coach-moves-visible')
  self.report.setdefault('snapshots',[]).append(s);self.write_report()
  return s
 def capture_clone(self,label):
  sequence=int(time.time()*1000);(self.directory/'jev-command.txt').write_text(f'{sequence}|capture|{label}\n')
  deadline=time.monotonic()+4
  while time.monotonic()<deadline:
   if (self.directory/'jev-ack.txt').exists() and (self.directory/'jev-ack.txt').read_text()==str(sequence):break
   time.sleep(.05)
  else:raise TimeoutError('Clone capture timeout')
  s=json.loads((self.directory/'jev-state.json').read_text());(self.directory/f'{label}-wire.json').write_text(json.dumps(s,indent=2)+'\n')
 def start(self,founder):
  self.boot_new();self.finish_name();self.register();self.recipe(choice=founder);self.prepare();self.incubate();self.save_reload('jev-founder-admitted');self.duel();self.enter_moves();self.capture_clone('noa-initial')
 def continue_duel(self):
  self.boot_continue();self.duel();self.enter_moves();self.capture_clone('noa-initial')
 def decline_advice(self):
  self.press('B',settle=40);self.require(self.coach_snapshot()['status']!=1,'Advice not invalidated when move menu closed');self.checkpoint('coach-refused-action-menu');self.enter_moves()
 def battle_regression(self):
  self.lose();self.save_reload('jev-defeat');self.duel();self.win();self.save_reload('jev-victory')
  self.report.update(status='passed-state-assertions',visual_review='pending');self.write_report()
 def choose_duel_move(self,lose=False):
  # The initial coach capture already opened the move menu. Both that state
  # and a newly entered action menu are supported without an accidental A.
  choose_founder_move(self,lose,'intentional-defeat' if lose else 'founder-victory')

class FieldRun(lab.LabItemsRun):
 def __init__(self,directory,language='en',condition=1):
  super().__init__(directory,language,condition,1);self.report_path=self.directory/'jev-field-report.json'
  bind_paths(self.manifest)
  if self.report_path.exists():self.report=json.loads(self.report_path.read_text())
  else:self.report.update(suite='jev-expedition',checkpoints=[],ordinary_saves=[],status='partial')
  old=self.emu.state
  def state():
   s=old();s['jev_expedition']=self.exp(validate=False);return s
  self.emu.state=state
 def exp(self,validate=True):
  p=self.directory/'jev-state.json'
  if time.time()-p.stat().st_mtime>=3:raise AssertionError('Jev observer stale')
  s=json.loads(p.read_text());raw=bytes.fromhex(s['expedition'])
  if validate and any(raw) and (len(raw)!=64 or zlib.crc32(raw[:60])!=struct.unpack_from('<I',raw,60)[0]):raise AssertionError('Expedition CRC invalid: '+raw.hex())
  return {'raw':s['expedition'],'flags':raw[3],'condition':raw[5],'revision':struct.unpack_from('<H',raw,6)[0],'sample':raw[50],'view':s['view']}
 def reconnect_language(self):
  if self.emu.state()['settings']['language']==self.report['language']:
   self.close_menus()
   return
  return super().reconnect_language()
 def xmenu(self,label):
  self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'expedition menu')
  self.checkpoint(label)
 def new_mira(self):
  self.mira();self.xmenu('mira-activity-menu');self.select(1)
 def begin(self,cancel=False):
  before=self.exp()['raw'];self.new_mira();self.choice('night-rehearsal-plan')
  self.press('B' if cancel else 'A',frames=3,settle=180);self.feedback('night-plan-cancelled' if cancel else 'night-plan-active')
  self.require(self.exp()['raw']==before if cancel else self.exp()['flags']==1,'Plan transaction differs')
 def habit(self,place,cancel=False):
  self.trail();self.talk('HelixShelterTrail',(5,22) if place==2 else (17,8),'DOWN' if place==2 else 'UP');self.xmenu('field-activity-menu');self.select(1)
  before=self.exp()['raw'];self.choice('companion-habit-confirm');self.press('B' if cancel else 'A',frames=3,settle=180);self.feedback('companion-cancelled' if cancel else 'companion-water' if place==2 else 'companion-signal')
  self.require(self.exp()['raw']==before if cancel else self.exp()['flags']&(2 if place==2 else 4),'Habit effect differs')
 def assay(self,cancel=False):
  # MIRA supplies the next step; only the existing laboratory apparatus can
  # read the sample, compare conditions and prepare the functional device.
  if self.map_of(self.emu.state())!=(2,5):
   before=self.exp()['raw'];self.new_mira();self.feedback('mira-points-to-lab-equipment')
   self.require(self.exp()['raw']==before,'MIRA dialogue performed a station action')
   self.laboratory()
  self.talk('HelixLaboratory',(7,2),'UP');self.xmenu('analysis-equipment-gateway');self.select(1)
  if not self.exp()['flags']&64:
   self.choice('equipment-one-reading-preview');self.press('A',frames=3,settle=180)
  self.xmenu('equipment-inconclusive-next-control');self.require(self.exp()['flags']&64,'Missing actual inconclusive state')
  self.require(self.map_of(self.emu.state())==(2,5) and self.exp()['view'][6]==4,'Controlled comparison is outside laboratory equipment')
  self.select(self.report['condition']-1);self.choice('controlled-preparation-cost');before=self.exp()['raw']
  self.press('B' if cancel else 'A',frames=3,settle=180)
  if cancel:self.feedback('control-cancelled');self.require(self.exp()['raw']==before,'Cancelled control changed record');return
  self.choice('device-install-confirm');self.press('A',frames=3,settle=180);self.feedback('device-installed-at-equipment')
  self.require(self.exp()['flags']&16 and self.exp()['condition']==self.report['condition'],'Device not installed')
 def use(self,cancel=False):
  self.trail();self.talk('HelixShelterTrail',(17,8));self.xmenu('device-field-menu');self.select(1);self.choice('device-travel-confirm');before=self.exp()['raw']
  self.press('B' if cancel else 'A',frames=3,settle=180);self.feedback('device-travel-cancelled' if cancel else 'device-assisted-travel')
  if cancel:self.require(self.exp()['raw']==before,'Cancelled travel changed receipt')
  else:self.require(self.exp()['flags']&32,'Device has no field-use receipt');self.require((self.emu.state()['group'],self.emu.state()['map'])==((75,2) if self.report['condition']==1 else (75,1)),'Wrong assisted destination')
 def save_reload(self,label):
  if (self.directory/'save-checkpoints'/(label+'.sav')).exists():label+='-repeat-'+datetime.now(timezone.utc).strftime('%H%M%S')
  before=self.exp()['raw'];super().save_reload(label);self.require(self.exp()['raw']==before,'Expedition changed across ordinary Save/Continue')
 def complete(self):
  self.boot_continue();self.checkpoint('lab-seed-loaded')
  if not self.exp()['flags']&1:self.begin(True);self.begin()
  self.save_reload('jev-planned')
  if not self.exp()['flags']&2:self.habit(2,True);self.habit(2)
  if not self.exp()['flags']&4:self.habit(3)
  self.save_reload('jev-clues')
  if not self.exp()['flags']&16:self.assay(True);self.assay()
  self.save_reload('jev-installed')
  if not self.exp()['flags']&32:self.use(True);self.use()
  self.save_reload('jev-field-used')
  self.report.update(status='passed-state-assertions',visual_review='pending');self.write_report()

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);p.add_argument('stage',choices=('start','continue-duel','battle-regression','refuse','field','capture'));p.add_argument('--founder',type=int,choices=(1,2),default=1);p.add_argument('--language',choices=('en','pt'),default='en');p.add_argument('--condition',type=int,choices=(1,2),default=1);a=p.parse_args();r=FieldRun(a.directory,a.language,a.condition) if a.stage=='field' else CoachRun(a.directory)
 try:
  if a.stage=='start':r.start(a.founder)
  elif a.stage=='continue-duel':r.continue_duel()
  elif a.stage=='battle-regression':r.battle_regression()
  elif a.stage=='refuse':r.decline_advice()
  elif a.stage=='field':r.complete()
  else:r.capture_clone('noa-initial')
 finally:r.emu.command('release');r.write_report()
