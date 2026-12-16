"""Eight isolated catalogue cases through ordinary inputs and read-only evidence.

No RNG injection or probabilities: the later-accuracy case records the actual
hit/miss sequence from its normal game seed. A missing outcome stays a failure.
"""
from pathlib import Path
import argparse
import importlib.util
import json
import time
import struct
import zlib
from hashlib import sha256

spec=importlib.util.spec_from_file_location('catalog_engine_base',Path(__file__).with_name('run-jev-engine-fixture-e2e.py'))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)

CASE_NAMES=('priority_ko','priority_tie','accuracy_drop','accuracy_floor','ground_immunity',
            'later_hit_or_miss','normal_resistance','pp_exhaustion')
TURN_COUNTS=(1,1,2,7,1,8,1,3)


def validate_catalog_case(case,turns):
    first,last=turns[0],turns[-1]
    before,after=first['before'],first['after']
    checks={
        'native_turns_observed': len(turns)==TURN_COUNTS[case],
        'bounded_accuracy_stages': all(0<=row[part][who+'_accuracy']<=12
            for row in turns for part in ('before','after') for who in ('self','opponent')),
    }
    if case==0:
        checks.update(priority_beats_speed=before['self_speed']<before['opponent_speed'] and after['first_battler']==0,
            priority_ko=after['opponent_hp']==0 and after['self_hp']==before['self_hp'],
            interrupted_reply_spends_no_pp=after['opponent_pp0']==before['opponent_pp0']==1,
            quick_attack_spends_last_pp=before['self_pp0']==1 and after['self_pp0']==0)
    elif case==1:
        checks.update(equal_priority_equal_speed=before['self_speed']==before['opponent_speed'],
            engine_orders_tie=set((after['first_battler'],after['second_battler']))=={0,1},
            both_actions_spend_pp=after['self_pp0']==after['opponent_pp0']==0,
            both_survive=after['self_hp']>0 and after['opponent_hp']>0)
    elif case==2:
        checks.update(first_hit_lowers_accuracy=after['opponent_accuracy']==5 and after['opponent_hp']<before['opponent_hp'],
            subsequent_turn_keeps_effect=last['before']['opponent_accuracy']==5 and last['after']['opponent_accuracy']==4)
    elif case==3:
        checks.update(reaches_floor=turns[-2]['after']['opponent_accuracy']==0,
            floor_cannot_fall_further=last['before']['opponent_accuracy']==last['after']['opponent_accuracy']==0,
            damage_still_applies_at_floor=last['after']['opponent_hp']<last['before']['opponent_hp'])
    elif case==4:
        checks.update(flying_immune=after['opponent_hp']==before['opponent_hp'],
            immune_target_keeps_accuracy=after['opponent_accuracy']==before['opponent_accuracy']==6,
            attempted_move_spends_pp=after['self_pp0']==before['self_pp0']-1)
    elif case==5:
        checks.update(later_reduced_accuracy=any(row['before']['opponent_accuracy']<6 for row in turns[1:]),
            observed_later_miss=any(row['before']['opponent_accuracy']<6
                and row['after']['opponent_pp0']==row['before']['opponent_pp0']-1
                and row['after']['self_hp']==row['before']['self_hp'] for row in turns[1:]),
            observed_hit=any(row['after']['self_hp']<row['before']['self_hp'] for row in turns))
    elif case==6:
        checks.update(normal_resistance=before['opponent_type0']==6,
            priority_before_harden=after['first_battler']==0 and after['opponent_defense']==7,
            resisted_damage=0<after['opponent_hp']<before['opponent_hp'])
    elif case==7:
        checks.update(first_slot_exhausted=turns[0]['after']['self_pp0']==0 and turns[0]['after']['self_pp1']==1,
            second_slot_exhausted=turns[1]['after']['self_pp0']==turns[1]['after']['self_pp1']==0,
            engine_struggle_after_exhaustion=last['after']['self_last_move']==165)
    return checks


class CatalogRun(base.FixtureRun):
    def __init__(self,directory):
        super().__init__(directory)
        if self.manifest.get('engine_fixture',{}).get('catalog') is not True:
            raise ValueError('Prepared --catalog proof build required')
        self.report_path=self.directory/'catalog-fixture-route-report.json'
        if self.report_path.exists():
            retained=json.loads(self.report_path.read_text())
            self.require(all(retained[key]==self.report[key] for key in ('rom_sha256','elf_sha256','seed')),
                         'Retained proof report changed its build or seed')
            self.report=retained
        else:
            self.report.update(suite='jev-eight-move-engine-catalogue',cases=[],status='partial',
                interpretation='Exact observed turns; no hit rates, generalization or candidate forecast authorization.')
        rom=Path(self.manifest['artifacts']['pokeemerald.gba']['path']).read_bytes()
        self.require(sha256(rom).hexdigest()==self.manifest['rom_sha256'], 'Proof ROM bytes changed')
        self.admitted_packages=set()
        for symbol in ('gHelixGenesisPackageHash','gHelixGenesisPredecessorHash'):
            offset=self.symbol(symbol)-0x08000000
            self.require(0<=offset<=len(rom)-32, 'Compiled package pin outside ROM')
            value=rom[offset:offset+32]
            if any(value):self.admitted_packages.add(value.hex())

    def record(self):
        # Retained founders can use the native admitted predecessor package.
        # Bind to the exact compiled hashes rather than current authoring metadata.
        value=self.emu.state()['helix'];raw=bytes.fromhex(value['raw'])
        self.require(len(raw)==52 and struct.unpack_from('<I',raw)[0]==0x31475848
            and raw[4]==1 and value['valid_crc']
            and zlib.crc32(raw[:48])==struct.unpack_from('<I',raw,48)[0], 'Invalid proof founder receipt')
        self.require(value['package_sha256']==raw[16:48].hex()
            and value['package_sha256'] in self.admitted_packages, 'Unadmitted compiled founder package')
        return value

    def observed(self):
        path=self.directory/'fixture-state.json'
        if time.time()-path.stat().st_mtime>3:raise AssertionError('Stale read-only proof observer')
        return json.loads(path.read_text())

    def start(self,case):
        if self.overworld(self.emu.state()):
            self.close_menus()
        else:
            self.boot_continue()
        before=self.emu.state();record=self.record()['raw']
        self.equipment((9,10),'DOWN')
        self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'explicit catalogue fixture menu')
        self.checkpoint(CASE_NAMES[case]+'-explicit-proof-menu')
        for _ in range(case):self.press('DOWN',frames=3,settle=12)
        self.press('A',frames=3,settle=180)
        self.confirm_until(lambda s:s['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'),
            'catalogue fixture battle',limit=40)
        self.press('A',frames=3,settle=45)
        self.require(self.view()['scenario']==case+5 and self.view()['phase']==3,'Wrong catalogue fixture')
        self.checkpoint(CASE_NAMES[case]+'-first-move-menu')
        return before,record

    def turn(self,case,index):
        controller=self.emu.state()['companion']['battle_input']&~1
        before=self.observed()['native']
        exhausted=case==7 and index==2
        if controller==self.symbol('HandleInputChooseAction'):
            self.press('A',frames=3,settle=45)
        if not exhausted:
            self.require(self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'),'Move menu unavailable')
            self.press('UP',frames=3,settle=6);self.press('LEFT',frames=3,settle=6)
            if case==7 and index==1:self.press('RIGHT',frames=3,settle=6)
            self.checkpoint(CASE_NAMES[case]+'-turn-'+str(index+1)+'-choice')
            before=self.observed()['native']
            self.press('A',frames=3,settle=120)
        for _ in range(140):
            state=self.emu.state();observed=self.observed();native=observed['native']
            controller=state['companion']['battle_input']&~1
            if state['companion']['battle_outcome'] or (native['turn']>before['turn']
                    and controller in (self.symbol('HandleInputChooseAction'),self.symbol('HandleInputChooseMove'))):break
            self.press('A',frames=3,settle=24)
        else:raise TimeoutError('Native catalogue turn did not finish')
        observed=self.observed()
        if case==0:
            # Victory stops at its normal dialogue before the finish hook.
            # Read the actual terminal battle state now; phase4 is only emitted
            # after advancing the return animation and is not yet available.
            self.require(observed['view']['phase']==3
                and observed['native']['outcome']!=0
                and observed['native']['opponent_hp']==0,
                'Missing terminal battle state before fixture restoration')
        after=observed['native']
        row={'before':before,'after':after,'frame':observed['frame']}
        self.checkpoint(CASE_NAMES[case]+'-turn-'+str(index+1)+'-result')
        return row

    def restore(self,before,record):
        state=self.emu.state()
        if not state['companion']['battle_outcome']:
            if state['companion']['battle_input']&~1==self.symbol('HandleInputChooseMove'):
                self.press('B',frames=3,settle=30)
            if self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'):
                self.press('RIGHT',frames=3,settle=12);self.press('DOWN',frames=3,settle=12)
                self.press('A',frames=3,settle=60)
            self.confirm_until(lambda s:s['companion']['battle_input']&~1==self.symbol('PlayerHandleYesNoInput'),
                               'native forfeit confirmation',limit=30)
            self.checkpoint('catalogue-explicit-forfeit-confirmation')
            # The normal trainer-forfeit dialogue defaults to NO.
            self.press('UP',frames=3,settle=12);self.press('A',frames=3,settle=60)
        self.confirm_until(self.free,'temporary party restored by native fixture finish',limit=100)
        after=self.emu.state()
        self.require(after['companion']['party']==before['companion']['party']
            and after['companion']['boxed']==before['companion']['boxed'],'Original individuals not restored')
        self.require(self.record()['raw']==record,'Fixture changed original receipt')
        self.checkpoint('catalogue-original-party-restored')

    def case(self,case):
        self.require(not any(entry['case']==case for entry in self.report['cases']), 'Do not replay an existing proof case')
        before,record=self.start(case)
        entry={'case':case,'name':CASE_NAMES[case],'turns':[],'checks':{},'status':'partial'}
        self.report['cases'].append(entry);self.write_report()
        for index in range(TURN_COUNTS[case]):
            entry['turns'].append(self.turn(case,index));self.write_report()
        entry['checks']=validate_catalog_case(case,entry['turns']);self.write_report()
        self.restore(before,record)
        self.require(all(entry['checks'].values()),'Exact engine catalogue checks failed: '+str(entry['checks']))
        entry['status']='passed-state-assertions';self.write_report()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    parser.add_argument('--case',type=int,choices=range(8))
    parser.add_argument('--resume-restoration',type=int,choices=range(8),help='Explicitly finish an observed case whose only unfinished step is native party restoration')
    args=parser.parse_args();run=CatalogRun(args.directory)
    try:
        start=0
        if args.resume_restoration is not None:
            case=args.resume_restoration;entries=run.report['cases']
            run.require(args.case is None and [x['case'] for x in entries]==list(range(case+1))
                and all(x['status']=='passed-state-assertions' for x in entries[:-1]), 'Unknown case prefix for explicit restoration')
            entry=entries[-1]
            run.require(entry['status']=='partial' and len(entry['turns'])==TURN_COUNTS[case]
                and all(validate_catalog_case(case,entry['turns']).values()), 'Case mechanics were not fully observed')
            before=next(x['state'] for x in run.report['checkpoints'] if x['name']==CASE_NAMES[case]+'-explicit-proof-menu')
            run.restore(before,before['helix']['raw'])
            entry['status']='passed-state-assertions'
            run.report.setdefault('reconciliations',[]).append({'case':case,'action':'explicit native forfeit confirmation and restored original party; already observed turns were not replayed'})
            run.write_report();start=case+1
        for case in [args.case] if args.case is not None else range(start,8):run.case(case)
        run.report.update(status='passed-state-assertions',visual_review='pending')
    finally:run.emu.command('release');run.write_report()
