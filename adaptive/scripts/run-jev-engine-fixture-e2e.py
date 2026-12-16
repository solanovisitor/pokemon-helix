"""Play separately compiled synthetic cases through ordinary controls only."""
from pathlib import Path
import argparse
import importlib.util
import json
import time
import e2e_paths

spec=importlib.util.spec_from_file_location('fixture_genesis',Path(__file__).with_name('run-genesis-e2e.py'))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)

class FixtureRun(base.GenesisRun):
 def __init__(self,directory):
  super().__init__(directory)
  if self.manifest.get('test_only') is not True:raise ValueError('Explicit proof ROM required')
  e2e_paths.GAME=Path(self.manifest['fixture_source_snapshot']).parent/'game'
  self.report_path=self.directory/'fixture-route-report.json'
  self.report.update(suite='jev-synthetic-engine',cases=[],status='partial')
 def view(self):
  p=self.directory/'fixture-state.json'
  if time.time()-p.stat().st_mtime>3:raise AssertionError('Stale fixture observer')
  return json.loads(p.read_text())['view']
 def case(self,case):
  self.boot_continue();before=self.emu.state();old=self.record()['raw']
  self.equipment((9,10),'DOWN')
  self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'explicit test-only fixture menu')
  self.checkpoint('synthetic-warning-and-menu-'+str(case))
  for _ in range(case):self.press('DOWN',frames=3,settle=12)
  self.press('A',frames=3,settle=180)
  for _ in range(30):
   if self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'):break
   self.press('A',frames=3,settle=180)
  self.require(self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'),'Fixture battle not started')
  self.press('A',settle=60)
  self.require(self.view()['scenario']==case+1 and self.view()['phase']==3,'Fixture first-menu snapshot absent')
  self.checkpoint('synthetic-first-move-'+str(case));self.press('A',settle=180)
  for _ in range(100):
   if self.view()['completed']==1:break
   self.press('A',frames=3,settle=30)
  result=self.view();result['intended_faint_class']=case
  result['matched_intention']=result['completed']==1 and result['faint_class']==case
  # Preserve the actual engine result even when it differs from the intended
  # fixture class (for example a legitimate accuracy miss in an older build).
  self.report['cases'].append(result);self.checkpoint('synthetic-turn-result-'+str(case));self.write_report()
  self.require(result['matched_intention'],'Actual native turn class differs')
  if case==0:
   self.report['nonterminal_cleanup']='Owner stops isolated session after first completed turn; no save of temporary party.'
   return
  self.confirm_until(self.free,'restored overworld',limit=100)
  after=self.emu.state()
  self.require(after['companion']['party']==before['companion']['party'] and after['companion']['boxed']==before['companion']['boxed'],'Original individuals not restored')
  self.require(self.record()['raw']==old,'Synthetic fixture changed original duel receipt')
  self.checkpoint('synthetic-party-restored-'+str(case))

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);p.add_argument('--case',type=int,choices=range(4));a=p.parse_args();r=FixtureRun(a.directory)
 try:
  for case in [a.case] if a.case is not None else [1,2,3,0]:r.case(case)
  r.report.update(status='passed-state-assertions',visual_review='pending')
 finally:r.emu.command('release');r.write_report()
