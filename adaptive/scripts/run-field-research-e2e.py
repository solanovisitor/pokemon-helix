"""One-owner field research qualification using ordinary GBA buttons only.

Prepare a fresh personalized fixture, load its generated Lua bootstrap, and use
an installed-research test save. No process launch, save/RAM patch, clock change,
or automatic screenshot approval is performed here. Blocked states are tested
only when they actually exist in the ordinary run; this controller never creates
a fainted partner, exhausted move or full Bag by changing memory.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
spec = importlib.util.spec_from_file_location('field_research_personalized', ROOT / 'scripts/run-personalized-e2e.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

ORAN = 520
COLLECT, PROCESS = 11, 12


def expedition(raw_hex):
    raw = bytes.fromhex(raw_hex)
    if len(raw) != 64:
        raise ValueError('Expedition must contain exactly 64 bytes')
    if not any(raw):
        return dict(raw=raw_hex, version=0, flags=0, condition=0, cargo=0,
                    source=0, collected=0, processed=0)
    if (raw[:2] != b'EJ' or raw[2] not in (1, 2) or not raw[3] & 1
            or raw[3] & 128 or raw[4] not in (1, 2) or raw[5] > 2
            or not struct.unpack_from('<H', raw, 6)[0]
            or zlib.crc32(raw[:60]) != struct.unpack_from('<I', raw, 60)[0]):
        raise ValueError('Expedition identity, version or CRC differs')
    cargo, source, collected, processed, reserved = struct.unpack_from('<BBHHH', raw, 52)
    if raw[2] == 1:
        if any(raw[52:60]):
            raise ValueError('Legacy expedition reserved extension is nonzero')
    elif (cargo > 1 or not collected or processed > collected
          or collected - processed != cargo or source != (raw[5] if cargo else 0)
          or reserved or not raw[3] & 16):
        raise ValueError('Field cargo and processing history are inconsistent')
    if ((raw[3] & 64 and raw[3] & 6 != 6)
            or (raw[3] & 8 and not raw[3] & 64)
            or (raw[3] & 16 and not raw[3] & 8)
            or (raw[3] & 32 and not raw[3] & 16)
            or raw[51] != (50 if raw[3] & 64 else 0)):
        raise ValueError('Expedition evidence dependencies differ')
    control, span = struct.unpack_from('<HH', raw, 46)
    if raw[3] & 8:
        if raw[5] not in (1, 2) or control != 10 or span != (3 if raw[5] == 1 else 8) or raw[50]:
            raise ValueError('Controlled result or original sample differs')
    elif raw[5] or control or span or raw[50] != 1:
        raise ValueError('Uncontrolled expedition has a fabricated result')
    return dict(raw=raw_hex, version=raw[2], flags=raw[3], condition=raw[5],
                cargo=cargo, source=source, collected=collected, processed=processed)


def research_snapshot(raw_hex):
    raw = bytes.fromhex(raw_hex)
    if len(raw) != 2912:
        raise ValueError('Trainer snapshot size differs')
    h = struct.unpack_from('<32I', raw)
    if (h[:3] != (0x31584754, 2, 2912) or h[23] != 0x31524648
            or h[26] > 1 or h[27] > 65535 or h[28] > h[27]
            or h[27] - h[28] != h[26] or h[29] & ~255
            or h[30] > 65535 or h[31] > 255):
        raise ValueError('TGX2/HFR1 field research snapshot differs')
    return dict(cargo=h[26], collected=h[27], processed=h[28], flags=h[29], move=h[30], pp=h[31])


def berries(observed):
    raw = bytes.fromhex(observed['berry_inventory'])
    key = observed['bag_key'] & 65535
    if not raw or len(raw) % 4:
        raise ValueError('Read-only Berry pocket extent differs')
    return [dict(index=i // 4, item=item, count=encrypted ^ key)
            for i in range(0, len(raw), 4)
            for item, encrypted in [struct.unpack_from('<HH', raw, i)] if item]


def actions(raw, index, visited=()):
    """Find mechanical effects below a logical choice; reject cycles."""
    if index == 255:
        return set()
    if len(raw) != 2384 or not 0 <= index < raw[8] <= 32 or index in visited:
        raise ValueError('Invalid bounded program path')
    node = struct.unpack_from('<BBBBHHHHHBB', raw, 80 + 16 * index)
    path = visited + (index,)
    if node[0] == 1:
        return set().union(*(actions(raw, raw[592 + 8 * (node[8] + i)], path) for i in range(node[9])))
    return ({node[1]} if node[0] == 3 else set()) | actions(raw, node[2], path) | actions(raw, node[3], path)


class FieldResearchRun(base.PersonalizedRun):
    def __init__(self, directory, language='en'):
        super().__init__(directory, language)
        self.require(self.manifest.get('helix_dynamic_capabilities', 0) & (1 << COLLECT)
                     and self.manifest.get('helix_dynamic_capabilities', 0) & (1 << PROCESS),
                     'This build has no released field research capability pair')
        self.report_path = self.directory / 'field-research-report.json'
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256'] == self.manifest['rom_sha256']
                         and self.report['language'] == language, 'Research report identity differs')
        else:
            self.report.update(suite='field-research-native', actions=[], ordinary_saves=[], checkpoints=[],
                               unknowns=['fainted, PP-short, stale-preview and full-Bag routes require actual ordinary states'])

    def research(self):
        return expedition(self.observed()['expedition'])

    def berry_count(self):
        return sum(row['count'] for row in berries(self.observed()) if row['item'] == ORAN)

    def checkpoint(self, name, expected=None):
        super().checkpoint(name, expected)
        self.report['checkpoints'][-1]['research'] = self.research()
        self.report['checkpoints'][-1]['berries'] = berries(self.observed())
        self.write_report()

    def project_entry(self, site='lab', action=0):
        if site not in ('water', 'signal'):
            return super().project_entry(site, action)
        self.emu.command('questconnect')
        self.talk('HelixShelterTrail', (5, 22) if site == 'water' else (17, 8),
                  'DOWN' if site == 'water' else 'UP')
        self.wait_menu('Task_HandleYesNoInput', 'field-project-offer')
        self.press('A', frames=3, settle=90)
        self.wait_menu('Task_HandleMultichoiceInput', 'field-project-management')
        self.select(action)
        self.wait_menu('Task_HandleMultichoiceInput', 'field-project-slots')

    def pause(self, slot=0):
        for _ in range(12):
            state = self.emu.state()
            if self.free(state):
                return
            if self.menu(state):
                self.press('B', frames=3, settle=120)
            else:
                self.press('A', frames=3, settle=120)
        self.require(self.free(self.emu.state()), 'Research did not release ordinary movement')

    def continue_navigation(self):
        state = self.emu.state()
        if (self.task(state, 'Task_HandleMultichoiceInput')
                and self.symbols['HelixDynamic_NonSegmentLoop'] <= state['script']
                < self.symbols['HelixDynamic_RenderStep']):
            self.select(0)

    def seek_action(self, capability, slot=0):
        for _ in range(32):
            selected = self.storage().slots[slot]
            self.require(selected.status == 1, 'Project completed before the requested research action')
            raw = self.program(slot)
            node = struct.unpack_from('<BBBBHHHHHBB', raw, 80 + 16 * selected.checkpoint)
            self.continue_navigation()
            if node[0] == 3:
                self.require(node[1] == capability, 'Refusing an unrequested effect on the research route')
                return
            self.require(node[0] in (1, 2, 4), 'Research path reached a segment boundary or END')
            row = 0
            if node[0] == 1:
                rows = [i for i in range(node[9])
                        if capability in actions(raw, raw[592 + 8 * (node[8] + i)])]
                self.require(len(rows) == 1 and node[9] <= 4,
                             'Research must have one unambiguous first-page mechanical choice')
                row = rows[0]
            self.step(slot=slot, row=row, label='field-research-path-' + str(selected.checkpoint))
        raise AssertionError('Research path exceeded its admitted bound')

    def effect(self, capability, *, slot=0, cancel=False):
        if capability == COLLECT:
            self.require(self.research()['flags'] & 16, 'Install a real research result before collecting')
            self.trail()
            site = 'water' if self.research()['condition'] == 1 else 'signal'
        else:
            if self.map_of(self.emu.state()) != (2, 5):
                self.laboratory()
            site = 'lab'
        self.project(slot, site)
        captured = research_snapshot(self.observed()['snapshot'])
        current_research = self.research()
        self.require(all(captured[key] == current_research[key] for key in ('cargo', 'collected', 'processed')),
                     'Fresh native project capture has a different cargo history')
        self.seek_action(capability, slot)
        before = self.research()
        party = deepcopy(self.emu.state()['companion'])
        count = self.berry_count()
        pin = self.storage().slots[slot]
        self.step(slot=slot, cancel=cancel, label=('cancel-' if cancel else '') + 'field-effect-' + str(capability))
        after = self.research()
        current = self.emu.state()['companion']
        if cancel:
            self.require(before == after and party == current and count == self.berry_count(),
                         'Declined native research action consumed a resource')
        else:
            expected = deepcopy(party)
            if capability == COLLECT:
                candidates = [m for m in expected['party'] if m['species'] in (1579, 1580)]
                self.require(len(candidates) == 1 and candidates[0]['hp'] > 0 and candidates[0]['pp'][0] >= 2,
                             'Collection founder state differs')
                candidates[0]['pp'][0] -= 2
                self.require(after['cargo'] == 1 and after['collected'] == before['collected'] + 1
                             and after['processed'] == before['processed'] and self.berry_count() == count,
                             'Collection did not make exactly one culture')
            else:
                self.require(after['cargo'] == 0 and after['processed'] == before['processed'] + 1
                             and after['collected'] == before['collected'] and self.berry_count() == count + 1,
                             'Processing did not exchange one culture for one Oran Berry')
            self.require(expected == current, 'Research changed unrelated party/PC state')
            old, new = bytes.fromhex(before['raw']), bytes.fromhex(after['raw'])
            self.require(old[:2] == new[:2] and old[3:6] == new[3:6] and old[8:52] == new[8:52],
                         'Renewal rewrote accepted research evidence or its spent original sample')
            self.require(self.storage().slots[slot].committed_effects & (1 << pin.checkpoint),
                         'Research effect lacks its exact native project receipt')
        self.report['actions'].append(dict(capability=capability, cancelled=cancel, before=before, after=after))
        self.pause(slot)
        self.checkpoint('field-research-effect-finished')

    def finish(self, slot=0):
        """Reach ordinary END using only the already accepted harmless suffix."""
        state = self.emu.state()
        if self.free(state):
            location = self.map_of(state)
            self.require(location in ((2, 5), (75, 1)), 'Finish at the lab or matched trail apparatus')
            site = 'lab' if location == (2, 5) else 'water' if self.research()['condition'] == 1 else 'signal'
            self.project(slot, site)
        before, count = self.research(), self.berry_count()
        party = deepcopy(self.emu.state()['companion'])
        for _ in range(32):
            selected = self.storage().slots[slot]
            if selected.status == 2:
                break
            self.require(selected.status == 1, 'Research suffix lost its active project')
            raw = self.program(slot)
            operation = raw[80 + 16 * selected.checkpoint]
            self.require(operation in (2, 4, 5), 'Refusing a choice or additional effect while finishing research')
            self.continue_navigation()
            self.step(slot=slot, label='field-research-finish-' + str(selected.checkpoint))
        else:
            raise AssertionError('Research suffix exceeded its admitted bound')
        self.pause(slot)
        self.require(self.research() == before and self.berry_count() == count
                     and self.emu.state()['companion'] == party, 'Finishing research changed native resources')
        self.checkpoint('field-research-project-completed')

    def use_berry(self):
        self.require(self.free(self.emu.state()), 'Use a Berry from ordinary field controls')
        before = deepcopy(self.emu.state()['companion'])
        self.require(len(before['party']) == 1 and 0 < before['party'][0]['hp'] < before['party'][0]['max_hp'],
                     'The Bag-use qualification needs one living, actually injured founder')
        count = self.berry_count()
        self.require(count > 0, 'No produced Oran Berry is present')
        research = self.research()
        self.press('START', settle=60)
        for _ in range(16):
            state = self.emu.state()
            if state['start_menu_actions'][state['start_menu_cursor']] == 2:
                break
            self.press('DOWN', settle=12)
        else:
            raise AssertionError('Ordinary Bag menu is absent')
        self.press('A', settle=180)
        self.emu.wait(lambda s: self.task(s, 'Task_BagMenu_HandleInput'), description='field Bag')
        for _ in range(5):
            if self.emu.state()['companion']['bag_pocket'] == 3:
                break
            self.press('RIGHT', frames=3, settle=90)
        self.require(self.emu.state()['companion']['bag_pocket'] == 3, 'Berry pocket was not reached')
        rows = [r for r in berries(self.observed()) if r['item'] == ORAN]
        self.require(len(rows) == 1, 'Oran Berry must occupy one known Bag row')
        for _ in range(256):
            index = self.observed()['bag_index']
            if index == rows[0]['index']:
                break
            self.press('UP' if index > rows[0]['index'] else 'DOWN', frames=3, settle=30)
        else:
            raise AssertionError('Oran Berry row could not be reached')
        self.checkpoint('produced-oran-in-bag')
        self.press('A', frames=3, settle=90)
        self.require(self.observed()['selected_item'] == ORAN, 'Selected item is not Oran Berry')
        self.emu.wait(lambda s: self.task(s, 'Task_ItemContext_MultipleRows'), description='Berry action grid')
        self.press('DOWN', frames=3, settle=30)  # CHECK TAG → USE in the native two-column grid.
        self.checkpoint('produced-oran-use-selected')
        self.press('A', frames=3, settle=180)
        self.emu.wait(lambda s: self.task(s, 'Task_HandleChooseMonInput'), description='choose injured founder')
        self.checkpoint('produced-oran-target')
        self.press('A', frames=3, settle=180)
        self.emu.wait(lambda s: s['companion']['party'][0]['hp'] > before['party'][0]['hp'], description='native Oran healing')
        self.checkpoint('produced-oran-native-healing')
        self.close_menus()
        expected = deepcopy(before)
        expected['party'][0]['hp'] = min(before['party'][0]['max_hp'], before['party'][0]['hp'] + 10)
        after = self.emu.state()['companion']
        # UI cursor fields are excluded; complete party and boxed records remain compared.
        self.require(expected['party'] == after['party'] and expected['boxed'] == after['boxed']
                     and self.berry_count() == count - 1 and self.research() == research,
                     'Oran use changed more than one Berry and its native HP recovery')
        self.report['actions'].append(dict(action='ordinary-bag-oran', hp_before=before['party'][0]['hp'],
                                           hp_after=after['party'][0]['hp'], berries_before=count, berries_after=count-1))
        self.checkpoint('produced-oran-used')

    def save_reload(self, label):
        research, inventory = self.research(), berries(self.observed())
        super().save_reload(label)
        self.require(self.research() == research and berries(self.observed()) == inventory,
                     'Cargo, research receipts or produced inventory changed on Continue')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('stage', choices=('boot', 'collect', 'process', 'finish', 'use', 'save', 'capture'))
    parser.add_argument('--language', choices=('en', 'pt'), default='en')
    parser.add_argument('--slot', type=int, choices=(0, 1), default=0)
    parser.add_argument('--cancel', action='store_true')
    parser.add_argument('--label', default='field-research')
    args = parser.parse_args()
    run = FieldResearchRun(args.directory, args.language)
    try:
        if args.stage == 'boot':
            run.boot_continue()
            run.require(run.emu.state()['settings']['language'] == int(args.language == 'pt'), 'Native locale differs')
            run.checkpoint('field-research-seed-loaded')
        elif args.stage in ('collect', 'process'):
            run.effect(COLLECT if args.stage == 'collect' else PROCESS, slot=args.slot, cancel=args.cancel)
        elif args.stage == 'finish':
            run.finish(args.slot)
        elif args.stage == 'use':
            run.use_berry()
        elif args.stage == 'save':
            run.save_reload(args.label)
        else:
            run.checkpoint(args.label)
    except BaseException as error:
        run.report.setdefault('diagnostics', []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command('release')


if __name__ == '__main__':
    main()
