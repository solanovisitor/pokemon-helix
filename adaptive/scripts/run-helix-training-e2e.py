"""Finite r5 route stages: ordinary input/saves; captures are evaluation-only."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import time

spec = importlib.util.spec_from_file_location('training_expansion_route', Path(__file__).with_name('run-content-expansion-e2e.py'))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def opponent(values):
    normalized = list(values)
    if normalized[5] in (98, 189, 182): normalized[5] = 33
    result = base.practice.decode_opponent(normalized)
    result['move'] = values[5]
    return result


def prepare(directory):
    directory = Path(directory).resolve()
    result = base.prepare_observer(directory)
    # Only observation and ordinary-input automation remain loaded. No advice,
    # field, forecast or exercise service is connected during offline proof.
    bootstrap = directory / 'bridge-bootstrap.lua'
    text = bootstrap.read_text()
    for filename in ('decisions.lua', 'field_decisions.lua', 'forecast.lua', 'exercise.lua'):
        statement = 'dofile(' + json.dumps(str(base.ROOT / 'bridge' / filename)) + ')\n'
        text = text.replace(statement, '-- r5 offline proof: external transport omitted\n')
    bootstrap.write_text(text)
    result['external_transport_loaded'] = False
    (directory / 'training-observer.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


class TrainingRun(base.ExpansionRun):
    def __init__(self, directory, language='en'):
        super().__init__(directory, language)
        self.report_path = self.directory / ('training-' + language + '-report.json')
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_bytes())
            self.require(self.report['rom_sha256'] == self.manifest['rom_sha256'], 'Report ROM differs')
        else:
            self.report.update(suite='helix-tactical-training-v1', checkpoints=[], ordinary_saves=[],
                completed_stages=[], status='partial', language=int(language == 'pt'), host_absent=True)
        self.prefix = 'training-' + language + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
        self.earlier = False

    def snapshot(self):
        from companion.jev_r5_snapshot import decode_snapshot
        return decode_snapshot(bytes.fromhex(self.observed()['hex']))

    def tactics(self):
        raw = bytes.fromhex(self.observed()['tactics'])
        normalized = bytearray(raw)
        move = struct.unpack_from('<H', raw, 14)[0]
        if move in (98, 189, 182): struct.pack_into('<H', normalized, 14, 33)
        value = base.practice.decode_tactics(normalized.hex())
        value['move'] = move
        return value

    def talk(self, *args, **kwargs):
        super().talk(*args, **kwargs)
        if self.earlier:
            self.xmenu('training-gateway-earlier-trials')
            self.select(0)

    def trial_offer(self, *args, **kwargs):
        self.earlier = True
        try: return super().trial_offer(*args, **kwargs)
        finally: self.earlier = False

    def enter_moves(self):
        controller = self.emu.state()['companion']['battle_input'] & ~1
        if controller == self.symbol('HandleInputChooseAction'):
            self.press('UP', frames=3, settle=12)
            self.press('LEFT', frames=3, settle=12)
            self.press('A', settle=60)
        self.require(self.emu.state()['companion']['battle_input'] & ~1 == self.symbol('HandleInputChooseMove'), 'Moves unavailable')
        self.emu.wait(lambda _: opponent(self.observed()['opponent'])['result'] in (1, 2),
            timeout=4, description='local opponent choice')
        self.capture_opponent('move-menu', True)
        self.capture_evaluation_state()

    def capture_opponent(self, label, required=False):
        observed = self.observed()
        view = opponent(observed['opponent'])
        if not view['version']:
            self.require(not required, 'Opponent view absent')
            return
        snapshot = self.snapshot()
        key = [snapshot['battle_epoch'], view['turn'], view['count'], view['result']]
        events = self.report.setdefault('opponent_turns', [])
        if events and events[-1]['key'] == key: return
        events.append({'key': key, 'label': label, 'frame': observed['frame'], 'view': view, 'snapshot': snapshot})
        self.write_report()

    def capture_evaluation_state(self):
        snapshot = self.snapshot()
        if snapshot['status'] != 1 or snapshot['turn'] > 4: return
        directory = self.directory / 'training-captures'
        directory.mkdir(exist_ok=True)
        index_path = directory / 'replay.json'
        index = json.loads(index_path.read_text()) if index_path.exists() else {
            'schema_version': 'helix-jev-replay-v1', 'build_id': self.manifest['rom_sha256'],
            'session': self.directory.name, 'evaluation_only': True, 'captures': []}
        key = [snapshot['battlers'][1]['resolved'], snapshot['battle_epoch'], snapshot['turn']]
        if any(entry['kit_epoch_turn'] == key for entry in index['captures']): return
        self.require(len(index['captures']) < 32, 'Bounded evaluation capture inventory full')
        name = 'capture-' + str(len(index['captures']) + 1).zfill(2)
        ack = self.directory / 'jev-ack.txt'
        sequence = max(int(time.time() * 1000), int(ack.read_text()) + 1 if ack.exists() else 0)
        (self.directory / 'jev-command.txt').write_text(f'{sequence}|capture|training-{name}\n')
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if ack.exists() and ack.read_text() == str(sequence): break
            time.sleep(.05)
        else: raise TimeoutError('Evaluation capture timeout')
        current = self.snapshot()
        self.require(current['state_hash'] == snapshot['state_hash'], 'Menu changed during capture')
        shutil.copyfile(self.directory / ('training-' + name + '.ss0'), directory / (name + '.ss0'))
        index['captures'].append({'file': name + '.ss0', 'kit_epoch_turn': key,
            'battle_epoch': snapshot['battle_epoch'], 'revision': snapshot['revision'],
            'state_hash': snapshot['state_hash'], 'wire_hex': self.observed()['hex']})
        index_path.write_text(json.dumps(index, indent=2) + '\n')

    def advice(self):
        self.enter_moves()
        before = self.snapshot()
        label = 'training-advice-' + str(time.time_ns())
        old = self.audit(label + '-before')
        self.press('SELECT', frames=3, settle=60)
        self.emu.wait(lambda _: self.tactics()['source'] != 4, description='native local tip')
        view = self.tactics()
        self.require(view['active'] and view['available'], 'Native tip unavailable')
        self.require(view['state_hash'] == before['state_hash'], 'Tip context differs')
        self.checkpoint('training-native-tip')
        self.press('R', frames=3, settle=60)
        self.emu.wait(lambda _: self.forecast_view()['status'] != 0, description='explicit unavailable forecast')
        self.require(self.forecast_view()['status'] == 2, 'Unmodeled forecast was made available')
        self.checkpoint('training-forecast-unavailable')
        self.press('B', frames=3, settle=18)
        self.press('B', frames=3, settle=30)
        self.require(not self.tactics()['active'], 'Tip failed to close')
        self.checkpoint('training-tip-refused')
        self.press('SELECT', frames=3, settle=60)
        self.press('A', frames=3, settle=30)
        self.require(not self.tactics()['active'] and self.snapshot()['state_hash'] == before['state_hash'], 'Tip performed an action')
        evidence = base.practice.compare_native_audits(old, self.audit(label + '-after'))
        self.report.setdefault('advice_audits', []).append({'tip': view, 'rng_evidence': evidence})
        self.checkpoint('training-tip-acknowledged-without-action')

    def choose_practice_move(self, slot, label):
        if self.snapshot()['knowledge_policy_id'] != 3:
            return super().choose_practice_move(slot, label)
        self.enter_moves()
        snapshot = self.snapshot()
        self.require(0 <= slot < 4 and snapshot['legal_mask'] & (1 << slot), 'Illegal training choice')
        self.press('UP', frames=3, settle=12)
        self.press('LEFT', frames=3, settle=12)
        if slot & 1: self.press('RIGHT', frames=3, settle=12)
        if slot & 2: self.press('DOWN', frames=3, settle=12)
        self.checkpoint(label + '-move-' + str(snapshot['battlers'][0]['moves'][slot]))
        self.report.setdefault('player_choices', []).append({'label': label, 'slot': slot, 'snapshot': snapshot})
        self.press('A', frames=3, settle=180)

    def training_offer(self, cancel=None):
        self.to_lab()
        before = self.invariant()
        receipt = self.practice()['raw']
        self.talk('HelixLaboratory', (9, 10), 'DOWN')
        self.xmenu('training-voluntary-menu')
        if cancel == 'menu':
            self.press('B', frames=3, settle=180)
        else:
            self.select(1)
            self.choice('training-temporary-kit-consent')
            self.press('B' if cancel == 'kit' else 'A', frames=3, settle=180)
            if cancel != 'kit':
                self.choice('training-final-start-consent')
                self.press('B' if cancel == 'start' else 'A', frames=3, settle=180)
        if cancel:
            self.feedback('training-cancel-' + cancel)
            self.require(self.invariant() == before and self.practice()['raw'] == receipt, 'Cancellation changed state')
            self.report.setdefault('cancellations', []).append(cancel)
            return
        self.wait_practice_menu()
        self.enter_moves()
        snapshot = self.snapshot()
        self.require(snapshot['status'] == 1 and snapshot['knowledge_policy_id'] == 3
            and snapshot['battlers'][1]['resolved'] == 6, 'Training profile not authenticated')
        self.require(snapshot['battlers'][0]['moves'] == [33, 55, 106, 182]
            and snapshot['battlers'][1]['moves'] == [55, 98, 189, 182], 'Training kit differs')
        self.checkpoint('training-consented-kit-visible')

    def lesson(self, sequence):
        before = self.emu.state()
        records = (self.record()['raw'], self.practice()['raw'], self.exp()['raw'], self.receipt())
        self.training_offer()
        self.advice()
        turns = []
        for step in range(32):
            state = self.emu.state()
            if self.free(state): break
            self.enter_moves()
            old = self.snapshot()
            slot = sequence[step] if step < len(sequence) else 0
            self.choose_practice_move(slot, 'training-turn-' + str(step))
            for page in range(48):
                state = self.emu.state()
                if self.free(state): break
                controller = state['companion']['battle_input'] & ~1
                if not state['companion']['battle_outcome'] and controller in (
                    self.symbol('HandleInputChooseAction'), self.symbol('HandleInputChooseMove')): break
                self.checkpoint('training-turn-' + str(step) + '-feedback-' + str(page))
                self.press('A', frames=3, settle=180)
            else: raise TimeoutError('Turn did not finish')
            if self.free(self.emu.state()):
                turns.append({'before': old, 'slot': slot, 'ended': True})
                break
            self.enter_moves()
            after = self.snapshot()
            self.require(after['turn'] == old['turn'] + 1, 'Missed training turn')
            turns.append({'before': old, 'slot': slot, 'after': after})
        else: raise TimeoutError('Bounded lesson did not end')
        self.require(self.free(self.emu.state()), 'Lesson left player locked')
        after = self.emu.state()
        self.require(before['companion']['party'] == after['companion']['party']
            and before['companion']['boxed'] == after['companion']['boxed'], 'Whole team/PC not restored')
        self.require(records == (self.record()['raw'], self.practice()['raw'], self.exp()['raw'], self.receipt()),
            'Receipt-free lesson changed earlier progress')
        self.report.setdefault('training_attempts', []).append({'turns': turns, 'restored': True,
            'receipts_unchanged': True, 'outcome': self.practice()['view'][3]})
        self.checkpoint('training-restored-return')
        self.save_reload('training-completed')

    def stage(self, name, solution=1, opening_slot=None, label='manual'):
        if name not in ('cancel', 'lesson', 'repeat', 'reopen'):
            return super().stage(name, solution, opening_slot, label)
        self.ready()
        if name == 'cancel':
            for choice in ('menu', 'kit', 'start'): self.training_offer(choice)
            self.save_reload('training-cancelled')
        elif name in ('lesson', 'repeat'):
            self.lesson([0, 3, 2, 0] if name == 'lesson' else [2, 0, 0, 3])
        else:
            before = self.receipt()
            prior = self.practice()['raw']
            self.trial_offer(4, cancel_register=True)
            self.trial_offer(5, cancel_battle=True)
            self.require(self.receipt() == before and self.practice()['raw'] == prior, 'Old trial changed on reopen')
            self.report.setdefault('previous_quest_reopened', []).append({'before': list(before),
                'after': list(self.receipt()), 'practice_before': prior, 'practice_after': self.practice()['raw']})
            self.save_reload('old-trial-reopened')
        self.report.setdefault('completed_stages', []).append(name)
        self.report.update(status='passed-state-assertions-for-listed-stages', visual_review='pending')
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('stage', choices=('prepare', 'boot', 'save', 'cancel', 'lesson', 'repeat', 'reopen',
        'trial-brisa', 'injure', 'use-cancel', 'use', 'replay', 'return-lab', 'capture'))
    parser.add_argument('--language', choices=('en', 'pt'), default='en')
    parser.add_argument('--label', default='migration')
    parser.add_argument('--opening-slot', type=int, choices=range(4))
    args = parser.parse_args()
    if args.stage == 'prepare':
        print(json.dumps(prepare(args.directory), indent=2)); return
    run = TrainingRun(args.directory, args.language)
    try: run.stage(args.stage, opening_slot=args.opening_slot, label=args.label)
    except BaseException as error:
        run.report.setdefault('diagnostics', []).append(str(error))
        raise
    finally:
        run.emu.command('release')
        run.write_report()


if __name__ == '__main__': main()
