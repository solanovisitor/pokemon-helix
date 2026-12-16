"""Resumable real-mGBA lab checks with ordinary buttons and read-only snapshots."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import zlib

spec=importlib.util.spec_from_file_location('adventure',Path(__file__).with_name('run-adventure-e2e.py'))
adventure=importlib.util.module_from_spec(spec);spec.loader.exec_module(adventure)

class GenesisRun(adventure.AdventureRun):
    def __init__(self,directory):
        super().__init__(directory)
        self.report_path=self.directory/'genesis-report.json'
        if self.report_path.exists(): self.report=json.loads(self.report_path.read_text())
        else:self.report.update(suite='helix-new-game-genesis',helix_package_sha256=self.manifest['helix_package_sha256'],checkpoints=[],visual_review='pending')
        if (self.report['rom_sha256'] != self.manifest['rom_sha256'] or self.report['seed'] != self.seed
                or self.report['helix_package_sha256'] != self.manifest['helix_package_sha256']):
            raise ValueError('Genesis evidence belongs to a different ROM, package or seed')
        self.prefix='helix-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')

    def checkpoint(self,name,expected=None):
        # The new-game flow has no source save. Retained seed runs still validate it.
        adventure.scene.SceneRun.checkpoint(self,name,expected)
        if 'path' in self.seed:
            self.require(sha256(Path(self.seed['path']).read_bytes()).hexdigest()==self.seed['sha256'],'Source seed changed')
        self.write_report()

    def record(self):
        h=self.emu.state()['helix'];raw=bytes.fromhex(h['raw'])
        self.require(len(raw)==52 and struct.unpack_from('<I',raw)[0]==0x31475848 and h['valid_crc'] and zlib.crc32(raw[:48])==struct.unpack_from('<I',raw,48)[0], 'Invalid Helix record')
        self.require(h['package_sha256']==self.manifest['helix_package_sha256'],'Wrong Helix package')
        return h

    def family(self,state=None):
        state=state or self.emu.state();h=state['helix'];mapping=self.manifest['helix_native_mapping']
        people=[m for area in ('party','boxed') for m in state['companion'][area] if m['species'] in (1579,1580,1581)]
        self.require(len(people)==h['issued'],'Missing or duplicate native founder')
        if people:
            m=people[0];e=mapping[h['recipe']-1]
            self.require(m['species']==e['species'] and m['personality']==e['personality'] and m['ot_id']==state['companion']['trainer_id'] and m['checksum_valid'],'Founder identity mismatch')
        return people

    def assert_legacy(self):
        pass

    def confirm_until(self,predicate,description,limit=70):
        # Short presses release before an asynchronously opened choice menu.
        # Holding A across that boundary can accidentally accept its default.
        for _ in range(limit):
            state=self.emu.state()
            if predicate(state):return state
            self.press('A',frames=8,settle=36)
        raise TimeoutError(f'No {description}; inspect current screenshot/state')

    def save_reload(self,label='offline-reload'):
        before=self.emu.state();raw=self.record()['raw'];count=before['saved']
        self.press('START',settle=60)
        for _ in range(16):
            s=self.emu.state()
            if s['start_menu_actions'][s['start_menu_cursor']]==5:break
            self.press('DOWN',settle=12)
        else:raise ValueError('Save absent')
        self.press('A');self.confirm_until(lambda s:s['saved']>count and self.free(s),'ordinary Save')
        self.checkpoint(label+'-saved');self.emu.command('disconnect');self.emu.command('reset');self.emu.advance(180)
        self.boot_continue();after=self.emu.state()
        self.require(self.record()['raw']==raw,'Genesis record changed after reload')
        self.require(after['companion']['party']==before['companion']['party'] and after['companion']['boxed']==before['companion']['boxed'],'Individual changed on reload')
        self.require((after['group'],after['map'],after['x'],after['y'])==(before['group'],before['map'],before['x'],before['y']),'Reload location changed')
        self.family();self.checkpoint(label)

    def boot_new(self):
        self.press('START',settle=90)
        self.confirm_until(lambda s:self.task(s,'Task_NewGameBirchSpeech_ChooseGender'),'avatar selection',limit=90)
        self.checkpoint('trainer-avatar-selection');self.press('A')
        self.confirm_until(lambda s:self.task(s,'Task_HandleInput') or self.task(s,'Task_NamingScreen'),'trainer name input',limit=40)

    def finish_name(self):
        # Test-only trainer name A via Emerald's visible native keyboard.
        self.press('A');self.press('START');self.press('A')
        self.confirm_until(lambda s:(s['group'],s['map'])==(2,5),'new laboratory',limit=80)
        self.emu.advance(150);self.close_dialogue()
        self.require(self.record()['stage']==1 and not self.emu.state()['companion']['party'],'New game must precede first admission')
        self.checkpoint('laboratory-first-session-no-starter')

    def summary(self):
        self.party_open();self.press('A',settle=30);self.press('A',settle=180)
        self.checkpoint('first-hybrid-summary');self.press('RIGHT',settle=90)
        self.checkpoint('first-hybrid-summary-stats')
        for _ in range(6):
            if self.free(self.emu.state()):break
            self.press('B',settle=120)
        self.require(self.free(self.emu.state()),'Summary did not close')

    def close_menus(self):
        for _ in range(10):
            if self.free(self.emu.state()):return
            self.press('B',settle=120)
        self.require(self.free(self.emu.state()),'Menus did not close')

    def pc_menu(self):
        self.talk('OldaleTown_PokemonCenter_1F',(10,2))
        self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'PC owner menu')
        self.press('A');self.confirm_until(lambda s:self.task(s,'Task_PCMainMenu'),'PC mode menu')

    def pc_cycle(self):
        # Reproduction seed has the admitted founder first, one ordinary catch
        # second, and empty box zero. Refuse other inventories rather than risk
        # selecting a different individual in the normal storage menus.
        initial=self.emu.state()['companion']
        self.require(len(initial['party'])==2 and not initial['boxed'] and self.family()[0]['slot']==0,'PC fixture inventory differs')
        self.pc_menu();self.press('DOWN');self.press('A',settle=180)
        self.require(self.emu.state()['companion']['storage_option']==1 and self.emu.state()['companion']['storage_cursor']==0,'Wrong deposit selection')
        self.press('A',settle=45);self.checkpoint('founder-pc-front-preview')
        self.press('A',settle=60);self.checkpoint('founder-pc-box-selection');self.press('A',settle=150)
        self.require(self.family()[0]['box']==0 and self.family()[0]['slot']==0,'Founder not boxed')
        self.checkpoint('founder-actually-boxed');self.close_menus();self.save_reload('founder-boxed-offline-reload')
        self.pc_menu();self.press('DOWN');self.press('DOWN');self.press('A',settle=180)
        self.press('A',settle=45);self.checkpoint('founder-pc-withdraw-preview');self.press('A',settle=150)
        self.require(self.family()[0]['box']==-1,'Founder not withdrawn');self.checkpoint('founder-withdrawn-same-identity-progress')
        self.press('B',settle=60);self.press('B',settle=150);self.emu.wait(lambda s:self.task(s,'Task_PCMainMenu'))
        self.press('UP');self.press('A',settle=180)
        self.require(self.emu.state()['companion']['party'][0]['personality']==initial['party'][1]['personality'],'Expected ordinary caught Pokemon first')
        for settle in (45,60,150):self.press('A',settle=settle)
        self.require(len(self.emu.state()['companion']['party'])==1 and self.family()[0]['box']==-1,'Captured companion not stored')
        self.checkpoint('native-pc-cycle-complete');self.close_menus();self.save_reload('founder-withdrawn-offline-reload')

    def equipment(self,position,direction='UP'):
        self.talk('HelixLaboratory',position,direction)

    def register(self):
        self.equipment((3,2))
        self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'soul menu')
        self.checkpoint('soul-declared-separately');self.press('A')
        self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'optional synthetic DNA menu')
        self.checkpoint('optional-dna-menu');self.press('B');self.close_dialogue()
        self.require(self.record()['stage']==2 and self.record()['soul']==1,'Registration failed')
        self.checkpoint('trainer-registration-complete')

    def recipe(self,choice=1,cancel=False):
        self.equipment((7,2));self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'recipe menu')
        self.checkpoint('viable-combinations')
        if choice==2:self.press('DOWN')
        self.press('A');self.confirm_until(lambda s:self.task(s,'Task_HandleYesNoInput'),'recipe confirmation')
        self.checkpoint('recipe-preview-'+str(choice));before=self.record()['raw'];self.press('B' if cancel else 'A');self.close_dialogue()
        if cancel:self.require(self.record()['raw']==before,'Cancelled recipe changed identity')
        else:self.require(self.record()['stage']==3 and self.record()['recipe']==choice,'Recipe not selected')
        self.checkpoint('recipe-cancelled' if cancel else 'recipe-selected')

    def prepare(self,cancel=False):
        self.equipment((2,9),'LEFT');self.confirm_until(lambda s:self.task(s,'Task_HandleYesNoInput'),'preparation confirmation')
        before=self.record()['raw'];self.checkpoint('genome-preparation-confirmation');self.press('B' if cancel else 'A');self.close_dialogue()
        if cancel:self.require(self.record()['raw']==before,'Cancelled preparation changed project')
        else:self.require(self.record()['stage']==4,'Preparation failed')
        self.checkpoint('preparation-cancelled' if cancel else 'genome-prepared')

    def incubate(self,cancel_birth=False):
        self.equipment((10,8));self.confirm_until(lambda s:self.task(s,'Task_HandleYesNoInput'),'incubator confirmation')
        if self.record()['stage']==4:
            self.checkpoint('incubator-start');self.press('A');self.confirm_until(lambda s:self.record()['stage']==5 and self.task(s,'Task_HandleYesNoInput'),'first birth ready')
        self.checkpoint('birth-ready');before=self.record()['raw'];self.press('B' if cancel_birth else 'A');self.close_dialogue()
        if cancel_birth:self.require(self.record()['raw']==before and not self.family(),'Cancelled birth issued individual')
        else:self.require(self.record()['stage']==6 and len(self.family())==1,'Birth did not admit exactly one individual')
        self.checkpoint('birth-cancelled-ready-retained' if cancel_birth else 'first-hybrid-admitted')

    def replay_birth(self):
        before=self.record()['raw'];people=self.family();self.equipment((10,8));self.close_dialogue()
        self.require(before==self.record()['raw'] and people==self.family(),'Birth replay duplicated or rerolled')
        self.checkpoint('birth-replay-no-duplicate')

    def duel(self,cancel=False):
        self.equipment((9,10),'DOWN');self.confirm_until(lambda s:self.task(s,'Task_HandleYesNoInput'),'optional duel')
        before=self.record()['raw'];self.checkpoint('optional-rival-offer');self.press('B' if cancel else 'A')
        if cancel:
            self.close_dialogue();self.require(before==self.record()['raw'],'Declining duel changed progress');self.checkpoint('optional-rival-declined');return
        # Trainer introduction waits for acknowledgement. Let each page and
        # animation settle before checking the controller and sending another A.
        for _ in range(15):
            if self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'):break
            self.press('A',frames=3,settle=180)
        self.emu.wait(lambda s:s['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'),description='rival battle action menu')
        s=self.emu.state();self.require(s['helix']['resolved'][:2]==[self.record()['recipe'],3],'Both native combat sides must resolve')
        p,r=s['combat']['battlers'][:2];m=self.manifest['helix_native_mapping'][2]
        self.require(r['species']==1581 and r['personality']==m['personality'] and r['otId']!=p['otId'],'Rival must own distinct permanent individual')
        for battler,profile_index in ((p,self.record()['recipe']-1),(r,2)):
            profile=bytes.fromhex(s['helix']['profiles'][profile_index])
            self.require(battler['types']==list(profile[6:8]),'Individual battle types differ')
            self.require(battler['maxHP']==((2*profile[0]+15)*battler['level']//100)+battler['level']+10,'Individual HP profile was not applied')
        self.checkpoint('distinct-rival-native-battle')

    def finish_duel(self,outcome):
        for _ in range(400):
            if self.free(self.emu.state()):break
            self.press('A',frames=40,settle=18)
        else:raise TimeoutError('Battle did not finish')
        self.require(self.record()['outcome']==outcome and self.record()['duel_wins']==(outcome==1),'No persisted duel result')
        self.require(all(m['hp']==m['max_hp'] for m in self.emu.state()['companion']['party']),'Party not healed')
        self.family();self.checkpoint('optional-rival-win-persisted' if outcome==1 else 'optional-rival-defeat-persisted')

    def choose_duel_move(self,lose=False):
        s=self.emu.state()
        self.require(s['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'),'Expected battle action menu')
        # This acceptance path uses the accepted NAUTIL fixture's four moves.
        # Refuse other layouts rather than silently choose an unintended move.
        self.require(s['companion']['party'][0]['moves']==[33,55,93,45],'Expected NAUTIL move layout')
        self.press('A',settle=60)
        self.emu.wait(lambda s:s['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'))
        if lose:self.press('RIGHT')
        self.press('DOWN')
        self.checkpoint('intentional-defeat-status-move' if lose else 'victory-confusion-selected')
        self.press('A',settle=180)

    def lose(self):
        self.choose_duel_move(lose=True);self.finish_duel(2)

    def win(self):
        self.choose_duel_move();self.finish_duel(1)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);p.add_argument('stage',choices=('boot-new','finish-name','summary','pc-cycle','register','recipe-cancel','recipe-one','recipe-two','prepare-cancel','prepare','incubate-cancel','incubate','replay','reload','duel-cancel','duel','lose','win','capture'));p.add_argument('--label',default='manual-checkpoint');a=p.parse_args();r=GenesisRun(a.directory)
    try:
        {'boot-new':r.boot_new,'finish-name':r.finish_name,'summary':r.summary,'pc-cycle':r.pc_cycle,'register':r.register,'recipe-cancel':lambda:r.recipe(cancel=True),'recipe-one':r.recipe,'recipe-two':lambda:r.recipe(choice=2),'prepare-cancel':lambda:r.prepare(cancel=True),'prepare':r.prepare,'incubate-cancel':lambda:r.incubate(cancel_birth=True),'incubate':r.incubate,'replay':r.replay_birth,'reload':lambda:r.save_reload(a.label if a.label!='manual-checkpoint' else 'offline-reload'),'duel-cancel':lambda:r.duel(cancel=True),'duel':r.duel,'lose':r.lose,'win':r.win,'capture':lambda:r.checkpoint(a.label)}[a.stage]()
    finally:r.emu.command('release');r.write_report()
