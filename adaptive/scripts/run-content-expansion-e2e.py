"""Exact-ROM expansion walkthrough; one owner, ordinary buttons, read-only Lua.

Run `prepare` before loading the session bootstrap. This authoring helper never
launches mGBA. Each stage remains partial evidence until screenshots are inspected.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import shutil
import time

spec = importlib.util.spec_from_file_location('content_expansion_practice', Path(__file__).with_name('run-jev-practice-e2e.py'))
practice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(practice)
ROOT = Path(__file__).resolve().parents[1]


def prepare_observer(directory):
    directory = Path(directory).resolve()
    if not directory.is_relative_to(ROOT / 'artifacts/e2e'):
        raise ValueError('Use an isolated prepare-jev-e2e session')
    manifest = json.loads((directory / 'build.json').read_text())
    symbols = manifest['symbols']
    for name in ('gSaveBlock1Ptr', 'gHelixContentExpansionView', 'gHelixContentExpansionDescriptor'):
        if name not in symbols:
            raise ValueError('Exact build lacks expansion observer symbol ' + name)
    rom = Path(manifest['artifacts']['pokeemerald.gba']['path']).read_bytes()
    if sha256(rom).hexdigest() != manifest['rom_sha256']:
        raise ValueError('Exact build ROM drift')
    import struct
    offset = symbols['gHelixContentExpansionDescriptor'] - 0x08000000
    descriptor = struct.unpack_from('<8I', rom, offset)
    if descriptor[:5] != (1, 0x8F0, 16, 1624, 40) or descriptor[5] not in (0, 1) or descriptor[6:] != (4, 5):
        raise ValueError('Expansion descriptor/flag allocation differs: ' + repr(descriptor))
    lua = '''-- Read-only expansion observer. No memory writes or injected actions.
if contentExpansionObserverStop then contentExpansionObserverStop() end
local ids={}; local tick=0
function contentExpansionObserverStop()
 for _,id in ipairs(ids) do callbacks:remove(id) end; ids={}
end
ids[#ids+1]=callbacks:add('frame',function()
 tick=tick+1;if tick%6~=0 then return end
 local save=emu:read32(SAVE_PTR)
 local trial,field=0,0
 if save>=0x02000000 and save+5008<=0x02040000 then
  trial=emu:read8(save+5006);field=emu:read8(save+5007)
 end
 local view={};for i=0,7 do view[#view+1]=emu:read16(VIEW_PTR+i*2) end
 local file=assert(io.open(OUT_TMP,'w'))
 file:write('{"frame":'..emu:currentFrame()..',"trial":'..trial..',"field":'..field..',"view":['..table.concat(view,',')..']}')
 file:close();os.rename(OUT_TMP,OUT_JSON)
end)
ids[#ids+1]=callbacks:add('stop',contentExpansionObserverStop)
ids[#ids+1]=callbacks:add('crashed',contentExpansionObserverStop)
'''.replace('SAVE_PTR', str(symbols['gSaveBlock1Ptr'])).replace('VIEW_PTR', str(symbols['gHelixContentExpansionView']))
    lua = lua.replace('OUT_TMP', json.dumps(str(directory / 'content-expansion-state.tmp'))).replace('OUT_JSON', json.dumps(str(directory / 'content-expansion-state.json')))
    observer = directory / 'content-expansion-observer.lua'
    if observer.exists() and observer.read_text() != lua:
        raise ValueError('Retained expansion observer changed')
    observer.write_text(lua)
    bootstrap = directory / 'bridge-bootstrap.lua'
    statement = 'dofile(' + json.dumps(str(observer)) + ')\n'
    current = bootstrap.read_text()
    if statement not in current:
        with bootstrap.open('a') as stream:
            stream.write('\n' + statement)
    result = {'rom_sha256': manifest['rom_sha256'], 'elf_sha256': manifest['elf_sha256'],
              'observer': str(observer), 'observer_sha256': sha256(lua.encode()).hexdigest(),
              'read_only_flag_offsets': [5006, 5007], 'field_enabled': descriptor[5]}
    (directory / 'content-expansion-observer.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


def decode_expansion(value):
    if not isinstance(value, dict) or set(value) != {'frame', 'trial', 'field', 'view'}:
        raise ValueError('Expansion observer shape differs')
    if type(value['frame']) is not int or value['frame'] < 0 or type(value['trial']) is not int or type(value['field']) is not int:
        raise ValueError('Expansion observer scalar differs')
    if value['trial'] not in (0, 0xA1, 0xA3, 0xA5, 0xA7) or value['field'] not in (0, 0xB1, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6):
        raise ValueError('Unknown expansion state must remain refused')
    if not isinstance(value['view'], list) or len(value['view']) != 8 or any(type(x) is not int or not 0 <= x <= 65535 for x in value['view']):
        raise ValueError('Expansion view ABI differs')
    return value


def decode_catalog_opponent(values):
    # Reuse all original envelope checks without broadening the original harness.
    if not isinstance(values, list) or len(values) != 12:
        raise ValueError('Opponent observer ABI differs')
    normalized = list(values)
    if normalized[5] in (98, 189):
        normalized[5] = 33
    result = practice.decode_opponent(normalized)
    result['move'] = values[5]
    return result


class ExpansionRun(practice.PracticeRun):
    def wait_fresh_observer(self, name):
        # A brief OS scheduling pause must not make an old observation usable.
        # Wait for a fresh write, with a finite deadline, before reading it.
        path = self.directory / name
        deadline = time.monotonic() + 8
        while path.exists() and time.time() - path.stat().st_mtime >= 3 and time.monotonic() < deadline:
            time.sleep(.05)

    def exp(self, validate=True):
        self.wait_fresh_observer('jev-state.json')
        return super().exp(validate)

    def observed(self):
        self.wait_fresh_observer('jev-state.json')
        return super().observed()

    def __init__(self, directory, language='en'):
        super().__init__(directory, language, forecast_available=False)
        self.report_path = self.directory / ('content-expansion-' + language + '-report.json')
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256'] == self.manifest['rom_sha256']
                         and self.report['seed'] == self.seed and self.report['language'] == int(language == 'pt'),
                         'Expansion report binding changed')
        else:
            self.report.update(suite='helix-content-expansion-v1', checkpoints=[], ordinary_saves=[],
                               completed_stages=[], status='partial', language=int(language == 'pt'))
        self.prefix = 'content-expansion-' + language + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
        old = self.emu.state
        def state():
            value = old()
            value['content_expansion'] = self.expansion()
            return value
        self.emu.state = state

    def expansion(self):
        path = self.directory / 'content-expansion-state.json'
        self.wait_fresh_observer('content-expansion-state.json')
        self.require(path.exists() and time.time() - path.stat().st_mtime < 3,
                     'Load the prepared expansion observer; native state is missing/stale')
        return decode_expansion(json.loads(path.read_text()))

    def receipt(self):
        value = self.expansion()
        return value['trial'], value['field']

    def snapshot(self):
        from companion.jev_snapshot import decode_snapshot
        return decode_snapshot(bytes.fromhex(self.observed()['hex']))

    def save_reload(self, label):
        before = self.receipt()
        super().save_reload('expansion-' + ('pt-' if self.report['language'] else 'en-') + label)
        self.require(self.receipt() == before, 'Expansion receipt changed across ordinary Save/Continue')
        self.report['ordinary_saves'][-1]['expansion_receipt'] = list(before)
        self.write_report()

    def ready(self):
        if self.emu.state()['settings']['page'] == 1:
            self.press('B', settle=120)
            self.close_menus()
        elif self.emu.state().get("callback2", 0) & ~1 == self.symbol("CB2_Overworld"):
            self.close_menus()
        else:
            self.boot_continue()
        self.reconnect_language()
        self.blocked()

    def language(self, language):
        """Native save preference; host availability is unrelated to language."""
        before = self.invariant()
        self.close_menus()
        self.press('START', settle=60)
        for _ in range(16):
            state = self.emu.state()
            if state['start_menu_actions'][state['start_menu_cursor']] == 6:
                break
            self.press('DOWN', settle=12)
        else:
            raise AssertionError('Options absent from Start menu')
        self.press('A', settle=180)
        self.press('R', settle=90)
        self.emu.wait(lambda s: s['settings']['page'] == 1, description='native preferences page')
        for _ in range(4):
            self.press('DOWN', frames=3, settle=16)
        self.require(self.emu.state()['settings']['selection'] == 4, 'Wrong native language row')
        self.press('RIGHT' if language == 'pt' else 'LEFT', frames=3, settle=90)
        self.emu.wait(lambda s: s['settings']['language'] == int(language == 'pt'),
                      description='native save language acknowledgement')
        self.checkpoint('expansion-offline-language-' + language)
        self.press('B', settle=120)
        self.close_menus()
        self.require(self.invariant() == before, 'Language selection changed gameplay data')

    def to_lab(self):
        if self.map_of(self.emu.state()) == (2, 5):
            return
        if self.map_of(self.emu.state())[0] == 75:
            self.laboratory()
        else:
            self.return_lab()

    def xmenu(self, label):
        # Keep every explanatory page leading to a decision in visual evidence.
        for page in range(24):
            state = self.emu.state()
            if self.task(state, 'Task_HandleMultichoiceInput'):
                break
            self.require(not self.free(state) and not self.task(state, 'Task_HandleYesNoInput'),
                         'Unexpected state before expansion choice menu')
            self.checkpoint(label + '-explanation-' + str(page + 1))
            if self.task(self.emu.state(), 'Task_HandleMultichoiceInput'):
                break
            self.press('A', frames=3, settle=180)
        else:
            raise TimeoutError('Expansion explanation did not reach its bounded choice menu')
        self.checkpoint(label)

    def trial_offer(self, kit, *, cancel_register=False, cancel_battle=False):
        self.require(kit in (4, 5), 'Only the two authenticated expansion profiles are admitted')
        self.to_lab()
        before = self.receipt()
        old_practice = self.practice()['raw']
        self.talk('HelixLaboratory', (9, 10), 'DOWN')
        self.xmenu('expansion-optional-kit-menu')
        self.select(kit - 3)
        self.choice('expansion-trial-registration')
        self.press('B' if cancel_register else 'A', frames=3, settle=180)
        if cancel_register:
            self.feedback('expansion-trial-registration-cancelled')
            self.require(self.receipt() == before and self.practice()['raw'] == old_practice,
                         'Cancelled registration changed persisted state')
            return
        self.choice('expansion-trial-start-confirm')
        self.require(self.receipt() == (before[0] or 0xA1, before[1]), 'Registration did not persist pending trial')
        self.press('B' if cancel_battle else 'A', frames=3, settle=180)
        if cancel_battle:
            self.feedback('expansion-trial-battle-postponed')
            self.require(self.practice()['raw'] == old_practice, 'Postponing battle changed result')
            return
        self.wait_practice_menu()
        self.enter_moves()
        snapshot = self.snapshot()
        self.require(snapshot['knowledge_policy_id'] == 2 and snapshot['battlers'][1]['resolved'] == kit,
                     'Wrong authenticated optional opponent')
        expected = [33, 98, 189, 106] if kit == 4 else [55, 98, 189, 129]
        self.require(snapshot['battlers'][1]['moves'] == expected, 'Optional opponent four-slot kit changed')
        self.report.setdefault('trial_kits', []).append({'kit': kit, 'snapshot': snapshot})
        self.checkpoint('expansion-battle-kit-' + str(kit))

    def enter_moves(self):
        controller = self.emu.state()['companion']['battle_input'] & ~1
        if controller == self.symbol('HandleInputChooseAction'):
            self.press('UP', frames=3, settle=12)
            self.press('LEFT', frames=3, settle=12)
            self.press('A', settle=60)
        self.require(self.emu.state()['companion']['battle_input'] & ~1 == self.symbol('HandleInputChooseMove'), 'Moves unavailable')
        self.emu.wait(lambda _: decode_catalog_opponent(self.observed()['opponent'])['result'] in (1, 2),
                      timeout=3, description='bounded optional opponent proposal')
        self.capture_opponent('entered-expanded-move-menu', required=True)
        self.capture_evaluation_state()

    def capture_evaluation_state(self):
        """Four bounded, real menu states per founder; clones are not save proof."""
        observed = self.observed()
        snapshot = self.snapshot()
        if snapshot['status'] != 1 or snapshot['turn'] not in (0, 1):
            return
        directory = self.directory / 'catalog-captures'
        directory.mkdir(exist_ok=True)
        index_path = directory / 'replay.json'
        index = json.loads(index_path.read_text()) if index_path.exists() else {
            'schema_version': 'helix-jev-replay-v1', 'build_id': self.manifest['rom_sha256'],
            'session': self.directory.name, 'captures': []}
        key = [snapshot['battlers'][1]['resolved'], snapshot['turn']]
        if any(entry['kit_turn'] == key for entry in index['captures']):
            return
        self.require(len(index['captures']) < 4, 'Per-founder evaluation capture bound reached')
        name = 'capture-' + str(len(index['captures']) + 1).zfill(2)
        native_name = 'catalog-' + name
        self.require(not (self.directory / (native_name + '.ss0')).exists(), 'Capture output already exists')
        sequence = int(time.time() * 1000)
        (self.directory / 'jev-command.txt').write_text(f'{sequence}|capture|{native_name}\n')
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            ack = self.directory / 'jev-ack.txt'
            if ack.exists() and ack.read_text() == str(sequence):
                break
            time.sleep(.05)
        else:
            raise TimeoutError('Explicit evaluation clone capture timed out')
        after = self.snapshot()
        self.require(all(after[k] == snapshot[k] for k in ('state_hash', 'revision', 'battle_epoch')),
                     'Evaluation menu changed during capture')
        shutil.copy2(self.directory / (native_name + '.ss0'), directory / (name + '.ss0'))
        index['captures'].append({'file': name + '.ss0', 'kit_turn': key,
            'battle_epoch': snapshot['battle_epoch'], 'revision': snapshot['revision'],
            'state_hash': snapshot['state_hash'], 'wire_hex': observed['hex']})
        index_path.write_text(json.dumps(index, indent=2) + '\n')

    def capture_opponent(self, label, required=False):
        observed = self.observed()
        view = decode_catalog_opponent(observed['opponent'])
        if not view['version']:
            self.require(not required, 'Missing optional opponent proposal')
            return
        snapshot = self.snapshot()
        entry = {'label': label, 'frame': observed['frame'], 'view': view, 'snapshot': snapshot}
        events = self.report.setdefault('opponent_turns', [])
        key = (snapshot['battle_epoch'], view['turn'], view['count'], view['source'], view['result'])
        if events and tuple(events[-1]['key']) == key:
            return
        entry['key'] = list(key)
        events.append(entry)
        self.write_report()

    def trial(self, kit, opening_slot=None):
        before = self.emu.state()
        old, expedition = self.record()['raw'], self.exp()['raw']
        receipt = self.receipt()
        self.trial_offer(kit)
        self.advice()
        self.finish(win=True, opening_slot=opening_slot, expect_outcome=False)
        result = self.practice()
        after = self.emu.state()
        self.require(self.record()['raw'] == old and self.exp()['raw'] == expedition,
                     'Practice changed original duel or field project')
        self.require(before['companion']['party'] == after['companion']['party']
                     and before['companion']['boxed'] == after['companion']['boxed'], 'Practice did not restore party/PC')
        expected = (receipt[0] or 0xA1) | ((2 if kit == 4 else 4) if result['outcome'] == 1 else 0)
        self.require(self.receipt() == (expected, receipt[1]), 'Trial result receipt differs from native outcome')
        self.report.setdefault('trial_results', []).append({'kit': kit, 'outcome': result['outcome'], 'receipt': list(self.receipt())})
        self.save_reload('trial-' + str(kit))

    def station(self):
        self.to_lab()
        self.talk('HelixLaboratory', (7, 2), 'UP')
        self.xmenu('expansion-equipment-activity-menu')
        self.select(1)

    def compare(self, cancel=False):
        before = self.receipt()
        self.require(before[1] < 0xB2, 'Comparison already completed; use the pending stage')
        self.require(self.exp()['flags'] & 6 == 6, 'Both saved field clues are required')
        self.station()
        self.choice('expansion-equipment-compare-clues')
        self.press('B' if cancel else 'A', frames=3, settle=180)
        if cancel:
            self.feedback('expansion-equipment-comparison-cancelled')
            self.require(self.receipt() == before, 'Cancelled comparison changed state')
        else:
            self.xmenu('expansion-equipment-two-useful-responses')
            self.select(2)
            self.feedback('expansion-equipment-project-postponed')
            self.require(self.receipt() == (before[0], 0xB2), 'Comparison did not retain pending equipment choice')

    def install(self, solution, cancel=False):
        self.require(solution in (1, 2), 'Choose one of two admitted field responses')
        before = self.receipt()
        self.require(before[1] == 0xB2, 'Installation requires the saved comparison')
        self.station()
        self.xmenu('expansion-equipment-response-choice')
        self.select(solution - 1)
        self.choice('expansion-equipment-install-confirm')
        self.press('B' if cancel else 'A', frames=3, settle=180)
        self.feedback('expansion-equipment-install-cancelled' if cancel else 'expansion-equipment-installed')
        self.require(self.receipt() == (before if cancel else (before[0], 0xB2 + solution)),
                     'Equipment install cancellation/commit differed')

    def device(self, cancel=False, require_gain=True):
        self.post()
        before = self.emu.state()
        receipt = self.receipt()
        mon = dict(self.family()[0])
        self.require(receipt[1] in (0xB3, 0xB4, 0xB5, 0xB6), 'No admitted installed device')
        health = receipt[1] in (0xB3, 0xB5)
        self.talk('HelixResearchPost', (7, 6), 'UP')
        self.choice('expansion-recovery-world-device-confirm')
        self.press('B' if cancel else 'A', frames=3, settle=180)
        self.feedback('expansion-recovery-world-device-cancelled' if cancel else 'expansion-recovery-world-effect')
        after = self.emu.state()
        recovered = self.family()[0]
        self.require(before['companion']['boxed'] == after['companion']['boxed'], 'Device changed PC contents')
        for key in ('species', 'personality', 'ot_id', 'experience', 'level', 'moves', 'birth_date_raw', 'universal_tag'):
            self.require(mon[key] == recovered[key], 'Device changed accepted identity/progression: ' + key)
        if cancel:
            self.require(self.receipt() == receipt and mon == recovered, 'Cancelled use changed HP, PP or state')
        elif health:
            self.require(recovered['hp'] == recovered['max_hp'] and recovered['pp'] == mon['pp'], 'Warm rest effect differs')
            self.require(not require_gain or mon['hp'] < recovered['hp'], 'Warm rest was not exercised on actual HP loss')
            self.require(self.receipt() == (receipt[0], 0xB5), 'Warm rest use was not retained')
        else:
            self.require(recovered['hp'] == mon['hp'] and all(a >= b for a, b in zip(recovered['pp'], mon['pp'])), 'Paced practice effect differs')
            self.require(not require_gain or recovered['pp'] != mon['pp'], 'Paced practice was not exercised on actual PP loss')
            self.require(self.receipt() == (receipt[0], 0xB6), 'Paced practice use was not retained')
        self.report.setdefault('device_effects', []).append({'cancelled': cancel, 'kind': 'hp' if health else 'pp',
            'before': mon, 'after': recovered, 'receipt_before': list(receipt), 'receipt_after': list(self.receipt())})
        self.write_report()

    def injure(self):
        """Finite ordinary wild Growl/Harden turns then Run; no capture or XP."""
        mon = self.family()[0]
        self.require(mon['box'] == -1 and mon['slot'] == 0 and mon['hp'] == mon['max_hp']
                     and mon['moves'][3] in (45, 106) and mon['pp'][3] >= 8,
                     'Use a healthy lead founder with the accepted status move')
        identity = {key: mon[key] for key in ('species', 'personality', 'ot_id', 'experience', 'moves', 'birth_date_raw', 'universal_tag')}
        registry = self.emu.state()['helixUniversal']['raw']
        receipt, expedition = self.receipt(), self.exp()['raw']
        if self.map_of(self.emu.state())[0] == 75:
            self.laboratory()
        if self.map_of(self.emu.state()) == (2, 5):
            self.exit_lab()
        if self.map_of(self.emu.state()) != (0, 18):
            self.go_route()
        self.walk('Route103', (10, 14))
        for _ in range(200):
            state = self.emu.state()
            if not self.free(state):
                break
            direction = 'RIGHT' if state['x'] == 10 else ('UP' if state['y'] == 14 else 'DOWN')
            self.press(direction, frames=8, settle=45)
        else:
            raise TimeoutError('No natural encounter within 200 grass steps')
        turns, escaped = 0, False
        for _ in range(160):
            state = self.emu.state()
            founder = self.family()[0]
            if self.free(state):
                escaped = True
                break
            self.require(not state['companion']['battle_flags'] & 8, 'Expected ordinary wild battle')
            self.require(founder['hp'] > 0, 'Founder fainted; stop and retain diagnostic')
            controller = state['companion']['battle_input'] & ~1
            if controller in (self.symbol('HandleInputChooseAction'), self.symbol('HandleInputChooseMove')):
                if turns and founder['hp'] < founder['max_hp'] or turns >= 6 or founder['hp'] <= 6:
                    if controller == self.symbol('HandleInputChooseMove'):
                        self.press('B', frames=3, settle=30)
                    self.press('DOWN', frames=3, settle=12)
                    self.press('RIGHT', frames=3, settle=12)
                    self.checkpoint('expansion-natural-wild-run')
                    self.press('A', frames=3, settle=180)
                else:
                    practice.routes.choose_founder_move(self, lose=True, label='expansion-natural-status-turn')
                    turns += 1
            else:
                self.press('B', frames=3, settle=90)
        self.require(escaped, 'Natural encounter did not escape within its control budget')
        after = self.family()[0]
        self.require(0 < after['hp'] < after['max_hp'] and after['pp'][3] < mon['pp'][3], 'Natural battle did not produce both HP and PP loss')
        self.require({key: after[key] for key in identity} == identity, 'Natural setup changed identity or XP')
        self.require(self.receipt() == receipt and self.exp()['raw'] == expedition, 'Natural setup changed project receipts')
        self.report.setdefault('natural_encounters', []).append({'turns': turns, 'before': mon, 'after': after,
            'universal_registry_before': registry, 'universal_registry_after': self.emu.state()['helixUniversal']['raw'],
            'scope': 'Ordinary encountered lifetime record may be added; no capture, gift, forced RNG, RAM/save write or XP reward.'})
        self.checkpoint('expansion-natural-hp-and-pp-loss-retained')
        self.save_reload('natural-hp-pp-loss')

    def stage(self, name, solution=1, opening_slot=None, label='manual'):
        self.ready()
        if name == 'boot':
            self.checkpoint('expansion-seed-loaded')
            self.report.setdefault('initial_expansion_receipt', list(self.receipt()))
        elif name == 'pending':
            self.trial_offer(4, cancel_register=True)
            self.trial_offer(4, cancel_battle=True)
            self.save_reload('trial-pending')
        elif name in ('trial-talo', 'trial-brisa'):
            self.trial(4 if name == 'trial-talo' else 5, opening_slot)
        elif name == 'compare-cancel':
            self.compare(cancel=True)
        elif name == 'field-pending':
            self.compare()
            self.save_reload('field-choice-pending')
        elif name == 'install-cancel':
            self.install(solution, cancel=True)
        elif name == 'install':
            self.install(solution)
            self.save_reload('field-installed')
        elif name == 'injure':
            self.injure()
        elif name == 'use-cancel':
            self.device(cancel=True)
        elif name == 'use':
            self.device()
            self.save_reload('field-used')
        elif name == 'replay':
            self.device(require_gain=False)
            self.save_reload('field-replay')
        elif name == 'capture':
            self.checkpoint(label)
        elif name == 'save':
            self.save_reload(label)
        elif name == 'return-lab':
            before = self.receipt()
            self.to_lab()
            self.require(self.receipt() == before, 'Returning from the post changed project state')
            self.checkpoint('expansion-return-to-laboratory-after-world-effect')
            self.save_reload('field-return-laboratory')
        elif name == 'reopen-previous':
            before = self.receipt()
            prior = self.practice()['raw']
            self.require(before[0] == 0xA3 and before[1] in (0xB5, 0xB6),
                         'Migration route must retain TALO result and pending BRISA after a useful field effect')
            self.trial_offer(4, cancel_register=True)
            self.trial_offer(5, cancel_battle=True)
            self.require(self.receipt() == before and self.practice()['raw'] == prior,
                         'Reopening the previous quest changed its retained result or pending state')
            self.report.setdefault('previous_quest_reopened', []).append({
                'before': list(before), 'after': list(self.receipt()),
                'practice_before': prior, 'practice_after': self.practice()['raw'],
                'completed_kit': 4, 'pending_kit': 5,
                'interaction': 'NOA native menu; cancel completed kit registration, postpone pending kit battle'})
            self.checkpoint('expansion-previous-quest-reopened-after-migration')
            self.save_reload('previous-quest-reopened')
        else:
            raise ValueError('Unsupported expansion stage')
        self.report.setdefault('completed_stages', []).append(name)
        self.report.update(status='passed-state-assertions-for-listed-stages', visual_review='pending')
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('stage', choices=('prepare', 'boot', 'pending', 'trial-talo', 'trial-brisa', 'compare-cancel', 'field-pending',
                                          'install-cancel', 'install', 'injure', 'use-cancel', 'use', 'replay', 'capture', 'save', 'return-lab', 'reopen-previous'))
    parser.add_argument('--language', choices=('en', 'pt'), default='en')
    parser.add_argument('--solution', choices=(1, 2), type=int, default=1)
    parser.add_argument('--opening-slot', choices=range(4), type=int)
    parser.add_argument('--label', default='manual')
    args = parser.parse_args()
    if args.stage == 'prepare':
        print(json.dumps(prepare_observer(args.directory), indent=2))
        return
    run = ExpansionRun(args.directory, args.language)
    try:
        run.stage(args.stage, args.solution, args.opening_slot, args.label)
    except BaseException as error:
        run.report.setdefault('diagnostics', []).append(str(error))
        raise
    finally:
        run.emu.command('release')
        run.write_report()


if __name__ == '__main__':
    main()
