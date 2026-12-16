"""V18 native-only lab and saved-language proof, ordinary buttons/observation."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import time

spec=importlib.util.spec_from_file_location('offline_lab_base',Path(__file__).with_name('run-helix-lab-items-e2e.py'))
lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)

class OfflineRun(lab.LabItemsRun):
    def __init__(self,directory,language='en',condition=1,prediction=1):
        super().__init__(directory,language,condition,prediction)
        self.report_path=self.directory/'offline-report.json'
        if self.report_path.exists():
            self.report=json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256']==self.manifest['rom_sha256'] and self.report['seed']==self.seed
                         and self.report['language']==int(language=='pt') and self.report['condition']==condition
                         and self.report['prediction']==prediction,'Offline run selection changed')
        else:
            self.report.update(suite='helix-offline-v18',checkpoints=[],ordinary_saves=[],status='partial',
                               host_bridge_loaded=False,language=int(language=='pt'),condition=condition,prediction=prediction)
        self.prefix='offline-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')

    def language(self,language):
        self.boot_continue();before=self.invariant()
        self.press('START',settle=60)
        for _ in range(16):
            s=self.emu.state()
            if s['start_menu_actions'][s['start_menu_cursor']]==6:break
            self.press('DOWN',settle=12)
        else:raise AssertionError('Options absent')
        self.press('A',settle=180);self.press('R',settle=30)
        self.require(self.emu.state()['settings']['page']==1,'Helix page absent')
        for _ in range(4):self.press('DOWN',frames=3,settle=16)
        self.require(self.emu.state()['settings']['selection']==4,'Wrong language row')
        self.press('RIGHT' if language=='pt' else 'LEFT',frames=3,settle=20)
        self.require(self.emu.state()['settings']['language']==int(language=='pt'),'Local language failed')
        self.require(not self.emu.state()['settings']['available'],'Unexpected host acknowledgement')
        self.checkpoint('offline-language-'+language)
        self.press('B',settle=120);self.close_menus()
        self.require(self.invariant()==before,'Language changed gameplay')

    def reconnect_language(self):self.language('pt' if self.report['language'] else 'en')

    def save_reload(self,label):
        language=self.emu.state()['settings']['language']
        super().save_reload(label)
        self.require(self.emu.state()['settings']['language']==language,'Offline reset lost saved language')
        self.report['ordinary_saves'][-1]['language']=language;self.write_report()

    def assay(self,cancel=None):
        before=self.lab()['raw'];self.mira();self.labmenu(1,'offline-condition')
        self.select(None if cancel=='condition' else self.report['condition']-1)
        if cancel!='condition':
            self.labmenu(2,'offline-prediction')
            self.select(None if cancel=='prediction' else self.report['prediction']-1)
            if cancel!='prediction':
                self.choice('offline-cost-before-confirmation')
                self.press('B' if cancel=='confirm' else 'A',frames=3,settle=1)
                if cancel!='confirm':
                    self.emu.wait(lambda s:self.task(s,'Task_HelixLabNativeSimulation'),description='native preparation')
                    started=self.emu.state();stamp=time.monotonic()
                    if cancel=='pending':
                        # Bounded preparation is shorter than SignalRun's 180-frame text wait.
                        # Capture immediately through the ordinary SceneRun observer.
                        next(cls for cls in type(self).__mro__ if cls.__name__=='SceneRun').checkpoint(self,'offline-preparing-cancellable')
                        self.require(self.task(self.emu.state(),'Task_HelixLabNativeSimulation'),'Preparation finished before cancellation input')
                        self.press('B',frames=3,settle=20)
                        self.require(self.lab()['native_result']==2,'Pending B did not cancel')
                    else:
                        self.emu.wait(lambda s:s['helixLab']['native_result']==1,description='native local result')
                        self.report.setdefault('pacing',[]).append({'start_frame':started['frame'],
                            'end_frame':self.emu.state()['frame'],'elapsed_observer_seconds':time.monotonic()-stamp,
                            'note':'Observed remaining preparation after wait; not exact model duration or hardware timing.'})
        self.feedback('offline-'+('cancel-'+cancel if cancel else 'result'))
        if cancel:
            self.require(self.lab()['raw']==before and self.lab()['medium']==1,'Cancellation consumed medium')
        else:
            expected=0x7043|(self.report['condition']<<2)|(self.report['prediction']<<4)|((self.record()['recipe']-1)<<7)
            self.require(self.lab()['raw']==expected and self.lab()['medium']==0 and self.lab()['reader']==1,'Local transaction mismatch')
            self.require(self.lab()['native_result']==1,'Local model did not commit')
            self.require(self.lab()['bridge_result']==0,'Host bridge applied unexpectedly')
        self.write_report()


def stage(run,name):
    if name=='boot':
        run.boot_continue();run.checkpoint('lab-seed-loaded')
        run.require(run.emu.state()['settings']['language']==0,'Legacy offline seed must default English')
        run.language('pt' if run.report['language'] else 'en')
        run.save_reload('offline-language-migrated')
        run.locked_preview('offline-before');run.ada('offline-ada-before-kit');run.kit(cancel=True)
    elif name=='kit':
        run.kit();run.bag('offline-new-items');run.save_reload('offline-kit')
        run.mira();run.feedback('offline-still-needs-ada');run.ada('offline-ada-purpose');run.save_reload('offline-ready')
    elif name in ('cancel','cancel-menus','cancel-pending'):
        points=('condition','prediction','confirm','pending') if name=='cancel' else ('pending',) if name=='cancel-pending' else ('condition','prediction','confirm')
        for point in points:run.assay(cancel=point)
        if name!='cancel-menus':run.save_reload('offline-cancelled')
    elif name=='complete':
        run.assay();run.save_reload('offline-completed');before=run.lab()['raw']
        run.mira();run.feedback('offline-replay');run.ada('offline-ada-remembers')
        run.require(run.lab()['raw']==before,'Replay changed receipt')
    elif name=='language-roundtrip':
        original=run.report['language'];run.language('en' if original else 'pt')
        run.save_reload('offline-language-opposite');run.language('pt' if original else 'en')
        run.save_reload('offline-language-restored')
    elif name=='main-menu':
        saved_language=run.emu.state()['settings']['language']
        run.emu.command('reset');run.emu.advance(180);run.press('START',settle=180)
        run.emu.wait(lambda s:run.task(s,'Task_HandleMainMenuInput'),description='native title menu')
        run.require(run.emu.state()['settings']['language']==saved_language,'Language not loaded before title Options')
        next(cls for cls in type(run).__mro__ if cls.__name__=='SceneRun').checkpoint(run,'offline-main-menu-loaded-language')
        for _ in range(8):run.press('DOWN',frames=3,settle=12)
        run.press('A',settle=180);run.press('R',settle=40)
        run.require(run.emu.state()['settings']['page']==1,'Title Options missing')
        for _ in range(4):run.press('DOWN',frames=3,settle=12)
        next(cls for cls in type(run).__mro__ if cls.__name__=='SceneRun').checkpoint(run,'offline-title-options-language')
        run.press('LEFT' if saved_language else 'RIGHT',frames=3,settle=30)
        run.require(run.emu.state()['settings']['language']==1-saved_language,'Title local choice failed')
        next(cls for cls in type(run).__mro__ if cls.__name__=='SceneRun').checkpoint(run,'offline-title-unsaved-language')
        run.press('B',settle=180);run.emu.command('reset');run.emu.advance(180);run.boot_continue()
        run.require(run.emu.state()['settings']['language']==saved_language,'Unsaved title choice persisted without Save')
        run.checkpoint('offline-title-unsaved-choice-discarded')
    elif name in ('legacy-completed','cold-continue'):
        run.boot_continue();run.checkpoint('lab-seed-loaded')
        # The view populates on interaction; the durable raw receipt is already observable.
        run.require(run.lab()['raw'] & 0x40,'Legacy completed receipt missing')
        if name=='cold-continue':
            run.require(run.emu.state()['settings']['language']==run.report['language'],'Cold process lost saved language')
            run.checkpoint('offline-cold-language-retained')
        else:run.language('pt' if run.report['language'] else 'en')
        run.mira();run.feedback('offline-v17-receipt');run.ada('offline-v17-ada')
        run.save_reload('offline-v17-receipt-retained')
        run.report.update(status='passed-state-assertions',final_state=run.emu.state());run.write_report()
    elif name=='finish':
        run.bag('offline-reader-retained');run.original_interactions();run.notes('sign','offline-previous-quest')
        run.laboratory();run.locked_preview('offline-after');run.sheet('offline-after');run.summary()
        run.save_reload('offline-final')
        run.report.update(status='passed-state-assertions',visual_review='pending',final_state=run.emu.state());run.write_report()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path);p.add_argument('stage',choices=['boot','kit','cancel','cancel-menus','cancel-pending','complete','language-roundtrip','main-menu','legacy-completed','cold-continue','finish'])
    p.add_argument('--language',choices=['en','pt'],default='en');p.add_argument('--condition',type=int,choices=[1,2],default=1)
    p.add_argument('--prediction',type=int,choices=[1,2],default=1)
    a=p.parse_args();run=OfflineRun(a.directory,a.language,a.condition,a.prediction)
    try:stage(run,a.stage)
    except BaseException as e:
        run.report.setdefault('diagnostics',[]).append(str(e));run.write_report();raise
    finally:run.emu.command('release')

if __name__=='__main__':main()
