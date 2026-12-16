"""Ordinary-menu habit/cooldown checks; missing-health fixtures are operator prepared.

No emulator starts, party edits, pathfinding writes or savestate restores occur.
The PC round trip uses an existing ordinarily caught Wingull. The fainted stage
requires health changed by normal play; it refuses an unrelated fixture.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path

spec=importlib.util.spec_from_file_location('jev_habits_practice',Path(__file__).with_name('run-jev-practice-e2e.py'))
practice=importlib.util.module_from_spec(spec);spec.loader.exec_module(practice)


class HabitsRun(practice.routes.FieldRun):
    def __init__(self,directory,language='en'):
        super().__init__(directory,language,1)
        self.report_path=self.directory/'jev-habits-report.json'
        if self.report_path.exists():
            self.report=json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256']==self.manifest['rom_sha256'] and self.report['seed']==self.seed
                         and self.report['language']==int(language=='pt'),'Habits report binding differs')
        else:self.report.update(suite='jev-native-habits',checkpoints=[],ordinary_saves=[],status='partial')
        self.report.setdefault('cross_baseline',practice.opening_cross(self.emu.state()))

    blocked=practice.PracticeRun.blocked

    def to_lab(self):
        if self.map_of(self.emu.state()) == (75,3):
            self.talk('HelixQuietGarden',(10,17),'DOWN')
            self.choice('habits-garden-return')
            self.press('A',frames=3,settle=180)
            self.emu.wait(lambda s:self.free(s) and self.map_of(s)==(75,1),description='ordinary Garden return')
        if self.map_of(self.emu.state()) != (2,5):
            self.laboratory() if self.map_of(self.emu.state())[0]==75 else self.return_lab()

    def boxed_roundtrip(self):
        self.require(self.exp()['flags']!=0,'Prepare the expedition before the PC test')
        before=self.exp()['raw'];founder=self.family()[0]
        identity={key:founder[key] for key in ('species','personality','ot_id','experience','moves','birth_date_raw','universal_tag')}
        self.to_lab()
        # This inherited path requires the existing boxed ordinary Wingull. It
        # withdraws Wingull, deposits the founder and returns through real doors.
        self.box_founder()
        self.save_reload('habit-boxed-offline')
        self.manual(self.other_site(),'close',refused=True)
        self.advice(self.other_site())
        self.checkpoint('habit-boxed-refused-without-effect')
        self.require(self.exp()['raw']==before,'Boxed refusal or advice changed expedition')
        self.save_reload('habit-boxed-refusal-retained')
        self.to_lab();self.unbox_founder()
        self.require({key:self.family()[0][key] for key in identity}==identity,'PC round trip changed accepted identity or progress')
        self.require(self.exp()['raw']==before,'Ordinary PC recovery changed expedition')
        self.save_reload('habit-recovered-from-pc')

    def withdraw_backup(self):
        self.require(self.exp()['flags']!=0,'Prepare the expedition before the health test')
        before=self.exp()['raw'];self.to_lab();self.exit_lab();self.go_center()
        state=self.emu.state()['companion']
        self.require(len(state['party'])==1 and len(state['boxed'])==1
                     and self.family()[0]['box']==-1 and self.family()[0]['hp']>0
                     and state['boxed'][0]['species']==278,
                     'Health setup requires the healthy founder and an existing boxed Wingull')
        self.pc_menu();self.press('DOWN');self.press('DOWN');self.press('A',settle=180)
        self.require(self.emu.state()['companion']['storage_option']==2,'Wrong PC withdraw option')
        self.press('A',settle=45);self.press('A',settle=150);self.close_menus()
        party=self.emu.state()['companion']['party']
        self.require(len(party)==2 and party[0]['personality']==self.family()[0]['personality']
                     and party[1]['species']==278 and party[1]['hp']>0,
                     'Normal fainting setup needs a healthy backup behind the accepted founder')
        self.require(self.exp()['raw']==before,'PC withdrawal changed expedition')
        self.checkpoint('habit-healthy-backup-withdrawn')
        self.save_reload('habit-before-ordinary-wild-fainting')

    def obstacles(self):
        before=self.exp()['raw'];self.trail()
        for place,point,direction in ((2,(5,22),'DOWN'),(3,(17,8),'UP')):
            self.walk('HelixShelterTrail',point);self.press(direction,frames=8,settle=60)
            self.require(self.free(self.emu.state()) and (self.emu.state()['x'],self.emu.state()['y'])==point,
                         'An authored sign obstacle allowed movement through its collision tile')
            self.checkpoint('habit-site-'+str(place)+'-solid-obstacle')
        self.walk('HelixShelterTrail',(2,2));self.press('LEFT',frames=8,settle=60);self.press('A',frames=3,settle=90)
        self.require(self.free(self.emu.state()) and (self.emu.state()['x'],self.emu.state()['y'])==(2,2),
                     'Unregistered boundary interaction moved or locked the player')
        self.require(self.exp()['raw']==before,'Unregistered obstacle granted a habit effect')
        self.checkpoint('habit-unregistered-obstacle-no-action')

    def faint_wild(self):
        """Ordinary Growl turns with a backup; stop if the native escape fails."""
        before=self.exp()['raw'];mon=self.family()[0]
        identity={key:mon[key] for key in ('species','personality','ot_id','experience','moves','birth_date_raw','universal_tag')}
        party=self.emu.state()['companion']['party']
        self.require(mon['species']==1579 and mon['slot']==0 and mon['box']==-1 and mon['hp']>0
                     and len(party)==2 and party[1]['species']==278 and party[1]['hp']>0
                     and mon['moves'][3]==45 and mon['pp'][3]>0,
                     'Use withdraw-backup: healthy NAUTIL first, healthy Wingull second, Growl available')
        if self.map_of(self.emu.state())[0]==75:self.laboratory()
        if self.map_of(self.emu.state())==(2,5):self.exit_lab()
        if self.map_of(self.emu.state())!=(0,18):self.go_route()
        self.walk('Route103',(10,14))
        for _ in range(200):
            state=self.emu.state()
            if not self.free(state):break
            direction='RIGHT' if state['x']==10 else ('UP' if state['y']==14 else 'DOWN')
            self.press(direction,frames=8,settle=45)
        else:raise TimeoutError('No wild battle within 200 ordinary grass steps')
        turns=0
        for _ in range(500):
            state=self.emu.state();party=state['companion']['party'];founder=self.family()[0]
            self.require(not state['companion']['battle_flags'] & 8,'Expected a wild encounter, not a trainer')
            self.require(party[1]['hp']>0,'The backup must remain healthy')
            if self.free(state):
                self.require(founder['hp']==0,'Wild battle ended without the required fainted founder')
                break
            controller=state['companion']['battle_input']&~1
            if self.task(state,'Task_HandleChooseMonInput'):
                self.checkpoint('habit-wild-escape-failed-party-choice')
                raise AssertionError('Native escape failed: choose Wingull and Run normally, then use fainted stage')
            if founder['hp']==0 and controller==self.symbol('PlayerHandleYesNoInput'):
                self.checkpoint('habit-wild-fainted-use-next-prompt')
                self.press('DOWN',frames=3,settle=18);self.press('A',frames=3,settle=180)
            elif controller in (self.symbol('HandleInputChooseAction'),self.symbol('HandleInputChooseMove')):
                self.require(founder['hp']>0 and state['companion']['active_party_slot']==0,
                             'Wild action menu no longer belongs to the healthy accepted founder')
                self.require(turns<40 and founder['pp'][3]>0,'Growl budget exhausted before a natural faint')
                practice.routes.choose_founder_move(self,lose=True)
                turns+=1
            else:self.press('B',frames=3,settle=90)
        else:raise TimeoutError('Wild fainting exceeded its bounded dialogue/turn budget')
        self.require({key:self.family()[0][key] for key in identity}==identity,'Wild setup changed identity, moves or XP')
        self.require(self.exp()['raw']==before,'Wild health setup changed expedition')
        self.checkpoint('habit-ordinary-wild-fainted-retained')
        self.save_reload('habit-after-ordinary-wild-fainting')

    def at_site(self,place):
        self.trail()
        self.talk('HelixShelterTrail',(5,22) if place==2 else (17,8),'DOWN' if place==2 else 'UP')
        self.xmenu('habit-native-actions')

    def other_site(self):
        return 3 if bytes.fromhex(self.exp()['raw'])[44]==2 else 2

    def manual(self,place,habit,cancel=False,refused=False):
        self.require(habit in ('close','wait'),'Unknown habit')
        before=self.exp()['raw'];party=self.emu.state()['companion']['party'];boxed=self.emu.state()['companion']['boxed']
        self.at_site(place);self.select(3 if habit=='close' else 4)
        if not refused:
            self.choice('habit-'+habit+'-confirmation')
            self.press('B' if cancel else 'A',frames=3,settle=180)
        self.feedback('habit-'+habit+('-refused' if refused else '-cancelled' if cancel else '-shown'))
        after=self.exp()['raw']
        if cancel or refused:self.require(after==before,'Cancelled/refused habit changed record')
        else:
            old,new=bytes.fromhex(before),bytes.fromhex(after)
            self.require(new[44]==place and new[45]==(3 if habit=='close' else 4),'Wrong retained habit/site')
            self.require(old[3]==new[3] and old[48:52]==new[48:52],'Habit granted observation or changed assay')
        state=self.emu.state()
        self.require(state['companion']['party']==party and state['companion']['boxed']==boxed,'Habit modified the accepted companion')

    def advice(self,place):
        before=self.exp()['raw'];self.at_site(place);self.select(2);self.feedback('habit-advice-without-action')
        self.require(self.exp()['raw']==before,'Advice applied a habit without manual confirmation')

    def stage(self,name):
        self.boot_continue()
        self.require(self.emu.state()['settings']['language']==self.report['language'],'Prepare requested native language before this route')
        if name=='habits':
            if not self.exp()['flags']:self.begin()
            place=self.other_site()
            self.advice(place)
            self.manual(place,'close',cancel=True)
            self.manual(place,'close')
            self.manual(place,'wait',refused=True)
            self.save_reload('habit-stay-close-cooldown')
            self.manual(place,'wait',refused=True)
            place=3 if place==2 else 2
            self.manual(place,'wait',cancel=True)
            self.manual(place,'wait')
            self.save_reload('habit-wait-retained')
        elif name in ('boxed','fainted'):
            self.require(self.exp()['flags']!=0,'Prepare expedition while healthy before changing party location/health')
            people=self.family();mon=people[0]
            self.require(mon['box']>=0 if name=='boxed' else mon['box']==-1 and mon['hp']==0,
                         'The operator must prepare the exact boxed/fainted companion by ordinary play')
            self.manual(self.other_site(),'close',refused=True)
            self.advice(self.other_site())
            self.checkpoint('habit-'+name+'-refused-without-effect')
            self.save_reload('habit-'+name+'-refusal-retained')
        elif name=='box-roundtrip':
            self.boxed_roundtrip()
        elif name=='withdraw-backup':
            self.withdraw_backup()
        elif name=='faint-wild':
            self.faint_wild()
        elif name=='unplanned':
            self.require(self.exp()['raw']=='00'*64,'Unplanned case requires an untouched expedition record')
            for place in (2,3):
                self.manual(place,'close' if place==2 else 'wait',refused=True)
                self.advice(place)
            self.require(self.exp()['raw']=='00'*64,'Unavailable action created a night plan')
            self.save_reload('habit-unplanned-refusal-retained')
        elif name=='obstacle':
            self.obstacles()
        else:raise ValueError('Unknown habits stage')
        self.report.setdefault('completed_stages',[]).append(name)
        self.report.update(status='passed-state-assertions-for-listed-stages',visual_review='pending')
        self.write_report()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    parser.add_argument('stage',choices=('habits','boxed','fainted','box-roundtrip','withdraw-backup','faint-wild','unplanned','obstacle'));parser.add_argument('--language',choices=('en','pt'),default='en')
    args=parser.parse_args();run=HabitsRun(args.directory,args.language)
    try:run.stage(args.stage)
    except BaseException as error:
        run.report.setdefault('diagnostics',[]).append(str(error));run.write_report();raise
    finally:run.emu.command('release');run.write_report()


if __name__=='__main__':main()
