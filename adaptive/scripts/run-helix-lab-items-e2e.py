"""Exact-ROM laboratory item quest: ordinary buttons and read-only observations."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path

spec=importlib.util.spec_from_file_location('lab_quest_base',Path(__file__).with_name('run-helix-quest-e2e.py'))
quest=importlib.util.module_from_spec(spec);spec.loader.exec_module(quest)


class LabItemsRun(quest.QuestRun):
    def __init__(self,directory,language='en',condition=1,prediction=1):
        super().__init__(directory,language,'lock')
        self.report_path=self.directory/'lab-items-report.json'
        if self.report_path.exists():
            self.report=json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256']==self.manifest['rom_sha256']
                         and self.report['seed']==self.seed
                         and self.report['language']==int(language=='pt')
                         and self.report['condition']==condition and self.report['prediction']==prediction,
                         'Lab run selection changed')
        else:
            self.report.update(suite='helix-lab-items-v1',checkpoints=[],ordinary_saves=[],status='partial',
                               language=int(language=='pt'),condition=condition,prediction=prediction)
        self.prefix='lab-items-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')

    def lab(self):return self.emu.state()['helixLab']

    def checkpoint(self,name,expected=None):
        super().checkpoint(name,expected)
        now=self.report['checkpoints'][-1]['state']
        first=next((x['state'] for x in self.report['checkpoints'] if x['name']=='lab-seed-loaded'),None)
        if first:
            quest.care.utility.checks.preserved_snapshot(now,first,self.manifest['helix_native_mapping'])
            for key in ('helixRegion','helixQuest','helixExpansion','helixUniversal'):
                self.require(now[key]['raw']==first[key]['raw'],'Lab changed '+key)

    def mira(self):
        self.post();self.talk('HelixResearchPost',(4,6))

    def ada(self,label='lab-ada'):
        self.village();self.talk('HelixFieldVillage',(20,15));self.feedback(label)

    def kit(self,cancel=False):
        before=self.lab()['raw'];self.mira();self.choice('lab-kit-offer')
        self.press('B' if cancel else 'A',frames=3,settle=180)
        self.feedback('lab-kit-declined' if cancel else 'lab-kit-received')
        self.require(self.lab()['raw']==(before if cancel else 0x7001),'Kit receipt mismatch')

    def labmenu(self,menu,label):
        for i in range(16):
            if self.task(self.emu.state(),'Task_HandleMultichoiceInput'):break
            self.require(not self.free(self.emu.state()),'Assay ended before menu')
            self.checkpoint(label+'-text-'+str(i))
            if self.task(self.emu.state(),'Task_HandleMultichoiceInput'):break
            self.press('A',frames=3,settle=180)
        self.require(self.task(self.emu.state(),'Task_HandleMultichoiceInput') and self.lab()['menu']==menu,'Wrong assay menu')
        self.checkpoint(label)

    def assay(self,cancel=None,offline=False):
        before=self.lab()['raw'];self.mira();self.labmenu(1,'lab-condition')
        self.select(None if cancel=='condition' else self.report['condition']-1)
        if cancel!='condition':
            self.labmenu(2,'lab-prediction')
            self.select(None if cancel=='prediction' else self.report['prediction']-1)
            if cancel!='prediction':
                self.choice('lab-cost-before-confirmation')
                self.press('B' if cancel=='confirm' else 'A',frames=3,settle=180)
        self.feedback('lab-'+('cancel-'+cancel if cancel else 'offline-refused' if offline else 'result'))
        if cancel or offline:
            self.require(self.lab()['raw']==before and self.lab()['medium']==1,'Refusal consumed medium or changed receipt')
        else:
            expected=0x7043|(self.report['condition']<<2)|(self.report['prediction']<<4)|((self.record()['recipe']-1)<<7)
            self.require(self.lab()['raw']==expected and self.lab()['medium']==0 and self.lab()['reader']==1,'Assay transaction incorrect')
            self.require(self.lab()['bridge_result']==1,'Native bridge did not apply verified result')

    def save_reload(self,label):
        before=self.lab()['raw'];super().save_reload(label)
        self.require(self.lab()['raw']==before,'Lab receipt changed during ordinary Save/Continue')
        self.report['ordinary_saves'][-1]['lab_raw']=before;self.write_report()

    def bag(self,label):
        self.press('START',settle=60)
        for _ in range(16):
            s=self.emu.state()
            if s['start_menu_actions'][s['start_menu_cursor']]==2:break
            self.press('DOWN',settle=12)
        else:raise AssertionError('Bag absent')
        self.press('A',settle=180)
        self.emu.wait(lambda s:self.task(s,'Task_BagMenu_HandleInput'),description='field Bag')
        for pocket in (0,4):
            for _ in range(6):
                if self.emu.state()['companion']['bag_pocket']==pocket:break
                self.press('RIGHT',frames=3,settle=60)
            # Retained seeds have few items; inspect each visible row by normal input.
            for row in range(5):
                self.checkpoint(label+f'-pocket-{pocket}-row-{row}')
                self.press('DOWN',frames=3,settle=30)
        self.press('B',settle=180);self.close_menus()


def stage(run,name):
    if name=='boot':
        run.boot_continue();run.checkpoint('lab-seed-loaded');run.reconnect_language()
        run.locked_preview('lab-before');run.ada('lab-ada-before-kit');run.kit(cancel=True)
    elif name=='kit':
        run.reconnect_language();run.kit();run.bag('lab-new-items')
        run.save_reload('lab-kit-offline');run.mira();run.feedback('lab-still-needs-ada')
        run.ada('lab-ada-asks-comparison');run.save_reload('lab-ready-offline')
    elif name=='cancel':
        run.reconnect_language()
        for point in ('condition','prediction','confirm'):run.assay(cancel=point)
        run.save_reload('lab-cancelled-offline')
        run.assay(offline=True);run.save_reload('lab-unavailable-offline')
    elif name=='complete':
        run.reconnect_language();run.assay();run.save_reload('lab-result-offline')
        before=run.lab()['raw'];run.mira();run.feedback('lab-replay-offline')
        run.ada('lab-ada-remembers');run.require(run.lab()['raw']==before,'Replay changed result')
    elif name=='offline-pt-review':
        run.require(run.report['language']==1,'This additional visual route requires PT')
        run.reconnect_language();run.emu.command('disconnect')
        run.require(run.emu.state()['settings']['language']==1,'PT not retained in RAM')
        run.mira();run.emu.advance(200);run.feedback('lab-replay-pt-offline')
        run.ada('lab-ada-remembers-pt-offline')
        run.require(run.lab()['medium']==0 and run.lab()['reader']==1,'Offline replay changed inventory')
    elif name=='finish':
        run.reconnect_language();run.bag('lab-reader-retained')
        run.original_interactions();run.notes('sign','lab-previous-sign-quest')
        run.laboratory();run.locked_preview('lab-after');run.sheet('lab-after');run.summary()
        run.save_reload('lab-final-offline')
        run.report.update(status='passed-state-assertions',visual_review='pending',final_state=run.emu.state())
        run.write_report()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path);p.add_argument('stage',choices=['boot','kit','cancel','complete','offline-pt-review','finish'])
    p.add_argument('--language',choices=['en','pt'],default='en')
    p.add_argument('--condition',type=int,choices=[1,2],default=1)
    p.add_argument('--prediction',type=int,choices=[1,2],default=1)
    a=p.parse_args();run=LabItemsRun(a.directory,a.language,a.condition,a.prediction)
    try:stage(run,a.stage)
    except BaseException as e:
        run.report.setdefault('diagnostics',[]).append(str(e));run.write_report();raise
    finally:run.emu.command('release')

if __name__=='__main__':main()
