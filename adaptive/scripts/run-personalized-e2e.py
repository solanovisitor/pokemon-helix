"""One-owner dynamic-program qualification with ordinary GBA controls only."""
from __future__ import annotations
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]
from companion.quest_program_service import decode_storage
import e2e_paths
from e2e_build_inputs import candidate_game_source

def module(name, filename):
    spec=importlib.util.spec_from_file_location(name, ROOT/'scripts'/filename)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    return value

route=module('personalized_route','run-helix-quest-e2e.py')
scene=module('personalized_scene','run-scene-e2e.py')
genesis=module('personalized_genesis','run-genesis-e2e.py')


class QualificationEmulator(scene.Emulator):
    """Allow a loaded desktop to deliver frames without changing native leases."""
    def wait(self, predicate, timeout=45, description='game state'):
        return super().wait(predicate,timeout=timeout,description=description)


class PersonalizedRun(route.QuestRun):
    def __init__(self, directory, language='en'):
        game_source=candidate_game_source(json.loads((Path(directory)/'build.json').read_text()))
        super().__init__(directory, language, 'bed')
        self.emu=QualificationEmulator(self.directory)
        self.report_path=self.directory/'personalized-report.json'
        self.report=json.loads(self.report_path.read_text()) if self.report_path.exists() else {
            'suite':'dynamic-program-fixture-qualification','status':'partial',
            'rom_sha256':self.manifest['rom_sha256'],'elf_sha256':self.manifest['elf_sha256'],
            'source_identity_sha256':self.manifest['source_identity_sha256'],
            'seed':self.seed,'language':language,'checkpoints':[], 'ordinary_saves':[],
            'live_calls':0, 'visual_review':'pending', 'input_method':'ordinary GBA controls'}
        self.require(self.report['rom_sha256']==self.manifest['rom_sha256'], 'Report build differs')
        self.prefix='personalized-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
        e2e_paths.GAME=game_source

    def observed(self):
        path=self.directory/'personalized-state.json'
        self.require(path.exists() and time.time()-path.stat().st_mtime<3,'Dynamic observer missing/stale')
        return json.loads(path.read_text())

    def storage(self):
        raw=bytes.fromhex(self.observed()['storage'])
        return None if raw==bytes(256) else decode_storage(raw)

    def program(self, slot=0):
        observed=self.observed()
        payload=bytes.fromhex(observed.get('resident',''))
        if not payload:payload=bytes.fromhex(observed['mailbox'])[24:]
        self.require(len(payload)==2384 and payload[:4]==b'QPG1'
                     and payload[40:72].hex()==self.storage().slots[slot].package_sha256,
                     'Observed resident program does not match the accepted native pin')
        return payload

    def checkpoint(self, name, expected=None):
        # Capture without importing another suite's acceptance assertions.
        scene.SceneRun.checkpoint(self,name,expected)
        entry=self.report['checkpoints'][-1]
        entry['dynamic']=self.observed()
        self.require(sha256(Path(self.seed['path']).read_bytes()).hexdigest()==self.seed['sha256'],'Protected seed changed')
        self.write_report()

    def wait_menu(self, name, label):
        for page in range(16):
            # Let text reveal and the native menu task settle without input.
            # Otherwise a menu can open between a captured text frame and A,
            # turning a page-advance into an unobserved confirmation.
            self.emu.advance(120)
            state=self.emu.state()
            if self.task(state,name):
                self.checkpoint(label);return
            self.require(not self.free(state),'Dialogue ended before expected choice')
            self.require(not any(self.task(state,other) for other in
                ('Task_HandleMultichoiceInput','Task_HandleYesNoInput') if other!=name),
                'Different native menu is open; refusing to select an unrelated action')
            self.checkpoint(label+'-text-'+str(page))
            if self.task(self.emu.state(),name):continue
            self.press('A',frames=3,settle=90)
        raise TimeoutError('Expected native menu did not open')

    def planning_pending(self):
        state=self.emu.state()
        # MSGBOX_DEFAULT runs the shared message script, so its current script
        # pointer no longer identifies HelixDynamic_Planning. Require both the
        # native pending result and its exact freshly observed text instead.
        if state.get('roster',{}).get('script_result')!=2 or self.free(state):
            return False
        path=self.directory/'jev-state.json'
        try:
            if time.time()-path.stat().st_mtime>3:return False
            view=json.loads(path.read_text())
            if abs(view['frame']-state['frame'])>12:return False
            text=bytes.fromhex(view['projects_advice_text']).split(b'\xff',1)[0]
        except (OSError,ValueError,KeyError,TypeError):
            return False
        from companion.protocol import CHARMAP
        messages=('Planning your project.\nCheck back here later.',
                  'Planejando seu projeto.\nVolte aqui mais tarde.')
        return text in tuple(bytes(0xfe if c=='\n' else CHARMAP[c] for c in message)
                             for message in messages)

    def pending_reentry(self, label):
        self.require(self.planning_pending(),'Only the native planning page permits a pending reentry')
        self.checkpoint(label)
        for _ in range(6):
            if self.free(self.emu.state()):return
            self.require(not self.menu(self.emu.state()),'Unexpected choice during planning feedback')
            self.press('A',frames=3,settle=90)
        self.require(self.free(self.emu.state()),'Planning feedback did not release controls')

    def project_entry(self, site='lia', action=0):
        self.emu.command('questconnect')
        if site=='lia':
            self.talk('HelixLaboratory',(5,10))
            self.wait_menu('Task_HandleMultichoiceInput','reception')
            self.select(4)
        else:
            name,point={'lab':('HelixLaboratory',(7,2)), 'post':('HelixResearchPost',(7,6)),
                        'training':('HelixLaboratory',(9,10))}[site]
            self.talk(name,point,'DOWN' if site=='training' else 'UP')
            self.wait_menu('Task_HandleYesNoInput','equipment-project-offer')
            self.press('A',frames=3,settle=90)
        if self.manifest.get('personalized_gameplay',{}).get('save_storage_version',0)>=4:
            self.wait_menu('Task_HandleMultichoiceInput','project-management')
            self.select(action)
        else:
            self.require(action==0,'Inactive projects require HCS4')
        self.wait_menu('Task_HandleMultichoiceInput','project-slots')

    def project(self, slot=0, site='lia', _pending_attempts=0):
        self.require(_pending_attempts<8,'Background project did not become available within eight reentries')
        self.project_entry(site)
        before=self.storage()
        party=self.emu.state()['companion']
        self.select(slot)
        self.emu.advance(180)
        self.checkpoint('project-request-result')
        storage=self.storage()
        if self.planning_pending():
            self.require(storage is not None and self.emu.state()['companion']==party
                         and (all(s.status==0 for s in storage.slots) if before is None else
                              storage.slots==before.slots and storage.next_serial==before.next_serial),
                         'Pending planning changed accepted native progress or party')
            self.pending_reentry('project-planning-pending-'+str(_pending_attempts))
            return self.project(slot,site,_pending_attempts+1)
        self.require(storage is not None and storage.slots[slot].status==1,
                     'Native project admission failed; inspect request-result screenshot and service log')
        payload=self.program(slot)
        self.require(payload[:4]==b'QPG1' and payload[40:72].hex()==storage.slots[slot].package_sha256
                     and not self.free(self.emu.state()),
                     'Saved project exists but its pinned program did not rehydrate')

    def inactive(self, *, restore=False, slot=0, site='lab', cancel=False, next_count=0):
        self.project_entry(site,2 if restore else 1)
        before=self.storage()
        party=self.emu.state()['companion']
        self.require(before is not None and before.version in (4,5),'Inactive management needs initialized HCS4/HCS5')
        self.select(slot)
        if restore:
            self.wait_menu('Task_HandleMultichoiceInput','inactive-restore-review')
            for index in range(next_count):
                self.select(1)
                self.wait_menu('Task_HandleMultichoiceInput','inactive-next-review-'+str(index))
            self.select(2 if cancel else 0)
        else:
            self.wait_menu('Task_HandleYesNoInput','inactive-store-review')
            self.press('B' if cancel else 'A',frames=3,settle=90)
        self.checkpoint('inactive-result')
        for _ in range(8):
            if self.free(self.emu.state()):break
            self.require(not self.menu(self.emu.state()),'Unexpected input after inactive result')
            self.press('A',frames=3,settle=90)
        self.require(self.free(self.emu.state()),'Inactive result did not release control')
        after=self.storage()
        self.require(party==self.emu.state()['companion'],'Inactive management changed the party')
        if cancel:
            self.require(before==after,'Cancelled inactive review changed native storage')
        else:
            self.require(after.next_serial==before.next_serial and after.archive_count==before.archive_count+1
                         and after.mutation_revision==before.mutation_revision+1,'Inactive lifecycle did not commit exactly once')
            self.require(after.slots[1-slot]==before.slots[1-slot],'Inactive management changed the other slot')
            self.require(after.slots[slot].status==(1 if restore else 0),'Inactive slot state differs')
        self.checkpoint('inactive-finished')

    def save_reload(self, label):
        before=self.observed();storage=self.storage()
        genesis.GenesisRun.save_reload(self,label)
        after=self.observed();saved=self.storage()
        self.require(storage is not None and saved is not None,'Save requires initialized dynamic storage')
        self.require(storage.slots==saved.slots and storage.next_serial==saved.next_serial,'Dynamic checkpoint changed on Continue')
        self.require(before['expedition']==after['expedition'] and before['station']==after['station'],'Native effects changed on Continue')
        checkpoint=self.directory/'save-checkpoints'/(label+'.sav')
        checkpoint.parent.mkdir(exist_ok=True)
        with checkpoint.open('xb') as out:out.write((self.directory/'emerald-hack.sav').read_bytes())
        self.report['ordinary_saves'].append({'label':label,'path':str(checkpoint),'sha256':sha256(checkpoint.read_bytes()).hexdigest(),
            'storage':asdict(saved)})
        self.write_report()

    def step(self, *, row=0, cancel=False, label='program-step', slot=0):
        before=self.storage()
        self.require(before is not None and before.slots[slot].status==1,'No active native program')
        selected=before.slots[slot]
        node=selected.checkpoint
        payload=self.program(slot)
        operation=payload[80+16*node]
        self.require(operation in (1,2,3,4,5),'No admitted native program at the saved checkpoint')
        if operation in (1,4) and 'gHelixSuccessorMailbox' in self.symbols:
            from companion.dynamic_history import decode_ring
            events=decode_ring(bytes.fromhex(self.observed()['history'])).events
            relevant=[event for event in events if event.serial==selected.serial
                and event.instance_id==selected.instance_id
                and getattr(event,'segment_ordinal',0)==getattr(selected,'segment_ordinal',0)
                and event.kind in (4,7,9)]
            self.require(bool(relevant) and relevant[-1].kind==9 and relevant[-1].node==node,
                'Checkpoint navigation is open; select Continue project before stepping the project node')
        if operation in (1,3):
            self.wait_menu('Task_HandleMultichoiceInput' if operation==1 else 'Task_HandleYesNoInput', label+'-choice')
            if cancel:
                self.press('B',frames=3,settle=120)
            elif operation==1:
                self.select(row)
            else:
                self.press('A',frames=3,settle=120)
        else:
            self.checkpoint(label+'-text')
            self.advance_text_node(selected,slot)
        self.checkpoint(label)
        after=self.storage().slots[slot]
        if cancel:
            self.require(after.committed_effects==selected.committed_effects and after.checkpoint==node,
                         'Cancelled choice advanced native effect/checkpoint')
            self.require(self.free(self.emu.state()),'Cancellation did not return field controls')
        elif operation==3:
            self.require(after.committed_effects & (1<<node),'Confirmed native effect was not recorded')
        elif operation==5:
            self.require(after.status==2,'Program did not reach durable completion')
        else:
            self.require(after.checkpoint>node,'Native transition did not advance')

    def advance_text_node(self, selected, slot):
        # A short press can finish a text reveal without dismissing its page.
        # Stop on the first cursor change; never confirm a following choice.
        for _ in range(8):
            current=self.storage().slots[slot]
            self.require((current.instance_id,current.serial,current.revision,current.package_sha256,
                          current.segment_ordinal)==(selected.instance_id,selected.serial,selected.revision,
                          selected.package_sha256,selected.segment_ordinal),'Text page changed accepted identity')
            if current.checkpoint!=selected.checkpoint or current.status!=selected.status:return
            state=self.emu.state()
            self.require(not self.menu(state) and not self.free(state),
                         'Text node stopped or opened a choice before advancing')
            self.press('A',frames=3,settle=120)
        self.require(self.storage().slots[slot].checkpoint!=selected.checkpoint
                     or self.storage().slots[slot].status!=selected.status,'Text page did not advance within its bound')

    def negotiate(self, goal, *, cancel=False, slot=0, _pending_attempts=0):
        self.require(_pending_attempts<8,'Background successor did not become available within eight reentries')
        before=self.storage().slots[slot]
        self.require(before.status==1,'Negotiation requires an active project')
        self.emu.command('questconnect')
        self.emu.advance(120)
        self.require(self.symbols['HelixDynamic_Loop'] <= self.emu.state()['script']
                     < self.symbols['HelixDynamic_RenderStep'],
                     'Negotiation requires checkpoint navigation; do not advance original text to find another menu')
        self.wait_menu('Task_HandleMultichoiceInput','project-checkpoint-options')
        self.require(self.symbols['HelixDynamic_Loop'] <= self.emu.state()['script']
                     < self.symbols['HelixDynamic_RenderStep'],
                     'Original project choice is open; cancel and resume before negotiating again')
        self.select(1)
        self.wait_menu('Task_HandleMultichoiceInput','change-project-goal')
        self.select(goal)
        self.emu.advance(180)
        if self.planning_pending():
            self.require(self.storage().slots[slot]==before,'Pending successor changed the accepted pin or progress')
            self.pending_reentry('successor-planning-pending-'+str(_pending_attempts))
            location=self.map_of(self.emu.state())
            self.project(slot,'post' if location==(75,2) else 'lab')
            return self.negotiate(goal,cancel=cancel,slot=slot,_pending_attempts=_pending_attempts+1)
        successor=bytes.fromhex(self.observed()['successor'])
        self.require(struct.unpack_from('<I',successor,12)[0]==2,
                     'Successor proposal unavailable; stop before advancing the original project')
        self.wait_menu('Task_HandleYesNoInput','successor-native-review')
        self.press('B' if cancel else 'A',frames=3,settle=120)
        self.checkpoint('successor-declined' if cancel else 'successor-accepted')
        after=self.storage().slots[slot]
        self.require(after.instance_id==before.instance_id and after.serial==before.serial
                     and after.checkpoint==before.checkpoint and after.committed_effects==before.committed_effects,
                     'Negotiation changed historical progress')
        if cancel:
            self.require(after.revision==before.revision and after.package_sha256==before.package_sha256,
                         'Declined proposal replaced accepted content')
        else:
            self.require(after.revision==before.revision+1 and after.package_sha256!=before.package_sha256,
                         'Accepted successor did not change the immutable package pin')

    def training(self, slot=0):
        before=self.storage().slots[slot]
        payload=self.program(slot)
        self.require(payload[80+16*before.checkpoint:82+16*before.checkpoint]==bytes((3,9)),
                     'Current node is not the native training action')
        party=self.emu.state()['companion']
        observed_before=self.observed()
        helper=module('personalized_training_route','run-helix-training-e2e.py')
        battle=helper.TrainingRun(self.directory,'pt' if self.report['language'] in ('pt','pt-BR',1) else 'en')
        battle.emu=self.emu
        battle.report.update(host_absent=False,tactical_host_absent=True,project_host_present=True)
        prior=(battle.record()['raw'],battle.practice()['raw'],battle.receipt())
        self.wait_menu('Task_HandleYesNoInput','training-native-cost-and-restoration')
        self.press('A',frames=3,settle=180)
        def finished():
            return bool(self.storage().slots[slot].committed_effects & (1<<before.checkpoint)) or self.free(self.emu.state())
        def wait_turn(label):
            for page in range(48):
                if finished():return False
                state=self.emu.state()
                controller=state['companion']['battle_input'] & ~1
                if not state['companion']['battle_outcome'] and controller in (
                    self.symbol('HandleInputChooseAction'),self.symbol('HandleInputChooseMove')):return True
                self.checkpoint(label+'-feedback-'+str(page))
                self.press('A',frames=3,settle=180)
            raise TimeoutError('Training turn did not settle')
        self.require(wait_turn('training-start'),'Training did not start')
        battle.advice()
        sequence=(0,3,2,0)
        turns=[]
        for step in range(32):
            battle.enter_moves()
            snapshot=battle.snapshot()
            choice=sequence[step] if step<len(sequence) else 0
            battle.choose_practice_move(choice,'dynamic-training-turn-'+str(step))
            turns.append({'snapshot':snapshot,'choice':choice})
            if not wait_turn('training-turn-'+str(step)):break
        else:raise TimeoutError('Bounded training battle did not finish')
        after=self.emu.state()['companion'];state=self.storage().slots[slot]
        self.require(state.committed_effects & (1<<before.checkpoint),'Training did not yield a winning native receipt')
        self.require(party['party']==after['party'] and party['boxed']==after['boxed'],'Practice did not restore the full party/PC')
        self.require(prior==(battle.record()['raw'],battle.practice()['raw'],battle.receipt()),'Training rewrote earlier battle progress')
        self.require(observed_before['expedition']==self.observed()['expedition'],'Battle fabricated an expedition result')
        self.report.setdefault('training_battles',[]).append({'turns':turns,'restored':True,
            'native_checkpoint':asdict(state),'jev_report':str(battle.report_path)})
        battle.write_report()
        self.checkpoint('winning-training-native-receipt')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('stage',choices=('boot','lab','project','capture','save','press','step','choose','negotiate','training','park','restore'))
    parser.add_argument('--site',choices=('lia','lab','post','training'),default='lia')
    parser.add_argument('--slot',type=int,choices=(0,1),default=0)
    parser.add_argument('--language',choices=('en','pt'),default='en')
    parser.add_argument('--label',default='manual')
    parser.add_argument('--key',default='A')
    parser.add_argument('--row',type=int,default=0)
    parser.add_argument('--cancel',action='store_true')
    parser.add_argument('--next-count',type=int,default=0)
    args=parser.parse_args();run=PersonalizedRun(args.directory,args.language)
    try:
        if args.stage=='boot':run.boot_continue();run.checkpoint('seed-loaded')
        elif args.stage=='lab':run.laboratory()
        elif args.stage=='project':run.project(args.slot,args.site)
        elif args.stage=='capture':run.checkpoint(args.label)
        elif args.stage=='save':run.save_reload(args.label)
        elif args.stage=='press':run.press(args.key,frames=3,settle=90);run.checkpoint(args.label)
        elif args.stage=='step':run.step(row=args.row,cancel=args.cancel,label=args.label,slot=args.slot)
        elif args.stage=='choose':run.wait_menu('Task_HandleMultichoiceInput',args.label+'-menu');run.select(args.row);run.checkpoint(args.label)
        elif args.stage=='negotiate':run.negotiate(args.row,cancel=args.cancel,slot=args.slot)
        elif args.stage=='training':run.training(args.slot)
        elif args.stage in ('park','restore'):run.inactive(restore=args.stage=='restore',slot=args.slot,
            site=args.site,cancel=args.cancel,next_count=args.next_count)
    except BaseException as error:
        run.report.setdefault('diagnostics',[]).append(str(error));run.write_report();raise
    finally:run.emu.command('release')

if __name__=='__main__':main()
