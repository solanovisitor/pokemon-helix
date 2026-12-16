"""Resumable scout/director checks with ordinary buttons and isolated saves.

Requires the exact candidate's observer to expose projects (32-byte hex) and
projects_view (12 u16), in addition to expedition and the existing state fields.
This script never starts an emulator, writes game memory or restores savestates.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import struct
import time
import zlib

spec = importlib.util.spec_from_file_location('jev_projects_field', Path(__file__).with_name('run-jev-e2e.py'))
field = importlib.util.module_from_spec(spec)
spec.loader.exec_module(field)
practice_spec = importlib.util.spec_from_file_location('jev_projects_practice', Path(__file__).with_name('run-jev-practice-e2e.py'))
practice = importlib.util.module_from_spec(practice_spec)
practice_spec.loader.exec_module(practice)
garden_spec = importlib.util.spec_from_file_location('jev_projects_garden', Path(__file__).with_name('run-helix-expansion-e2e.py'))
garden_route = importlib.util.module_from_spec(garden_spec)
garden_spec.loader.exec_module(garden_route)


def advice_source(raw_hex, language):
    """Recognize the rendered native prefix, never infer provider from a host log."""
    if type(raw_hex) is not str or len(raw_hex) != 512 or language not in (0, 1):
        raise ValueError('Advice observer requires 256 bytes and a native language')
    raw = bytes.fromhex(raw_hex)
    prefixes = (('local', 'Local advice:', 'Conselho local:'),
                ('fixture', 'Local fixture advice:', 'Conselho de teste local:'),
                ('jev', 'Jev advice:', 'Conselho Jev:'))
    def encode(text):
        return bytes(0 if c == ' ' else 0xF0 if c == ':' else
                     0xBB + ord(c) - ord('A') if c.isupper() else 0xD5 + ord(c) - ord('a') for c in text) + b'\xfb'
    return next((source for source, en, pt in prefixes if raw.startswith(encode(pt if language else en))), None)


def garden_stage(raw, recipe):
    """Decode saved flags; the observer's native view can be stale after boot."""
    if type(raw) is not int or not 0 <= raw <= 65535 or recipe not in (1, 2):
        raise ValueError('Garden save flags or admitted founder differ')
    if not raw:
        return 0
    clues, method, resolution = raw & 3, raw >> 2 & 3, raw >> 4 & 3
    if (raw & 0xFFC0 != 0x6000 or method == 3 or resolution == 3
            or method and (clues != 3 or method != recipe) or resolution and not method):
        raise ValueError('Garden saved flags are invalid for this companion')
    return 3 if resolution else 2 if method else 1


def decode_projects(raw_hex, view):
    if type(raw_hex) is not str or len(raw_hex) != 64:
        raise ValueError('Projects observer requires exactly 32 bytes')
    raw = bytes.fromhex(raw_hex)
    if type(view) is not list or len(view) != 12 or any(type(x) is not int or not 0 <= x <= 65535 for x in view):
        raise ValueError('Projects observer requires twelve unsigned view words')
    if any(raw):
        if (struct.unpack_from('<H', raw)[0] != 0x4A50 or raw[2] != 1 or not raw[3] or raw[3] & ~7
                or raw[4] > 1 or raw[5] > 2 or raw[6] > 2 or raw[7] != 1
                or not struct.unpack_from('<H', raw, 8)[0] or any(raw[14:16])
                or zlib.crc32(raw[:28]) != struct.unpack_from('<I', raw, 28)[0]
                or bool(raw[3] & 1) != bool(raw[4]) or bool(raw[4]) != bool(raw[5])
                or raw[3] & 2 and raw[3] & 4 or bool(raw[3] & 6) != bool(raw[6])):
            raise ValueError('Projects record identity, CRC or invariants differ')
    return {'raw': raw_hex, 'flags': raw[3], 'pair': raw[4], 'goal': raw[5], 'offer': raw[6],
            'revision': struct.unpack_from('<H', raw, 8)[0],
            'garden_revision': struct.unpack_from('<H', raw, 10)[0],
            'expedition_revision': struct.unpack_from('<H', raw, 12)[0], 'view': view}


class ProjectsRun(field.FieldRun):
    def __init__(self, directory, language='en', condition=1):
        super().__init__(directory, language, condition)
        self.report_path = self.directory/'jev-projects-report.json'
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256'] == self.manifest['rom_sha256']
                         and self.report['seed'] == self.seed
                         and self.report['language'] == int(language == 'pt'), 'Projects evidence binding changed')
        else:
            self.report.update(suite='jev-native-projects', checkpoints=[], ordinary_saves=[], status='partial')
            self.report.pop('final_state', None)
        self.report.setdefault('cross_baseline', practice.opening_cross(self.emu.state()))
        self.prefix = 'jev-projects-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
        previous = self.emu.state
        def state():
            current = previous()
            current['jev_projects'] = self.projects()
            return current
        self.emu.state = state

    blocked = practice.PracticeRun.blocked
    e = garden_route.ExpansionRun.e
    garden = garden_route.ExpansionRun.garden
    emenu = garden_route.ExpansionRun.emenu
    board = garden_route.ExpansionRun.board
    garden_clue = garden_route.ExpansionRun.clue
    garden_test = garden_route.ExpansionRun.test
    garden_replay = garden_route.ExpansionRun.replay_garden

    def garden_stage(self):
        return garden_stage(self.emu.state()['helixExpansion']['raw'], self.record()['recipe'])

    def projects(self):
        path = self.directory/'jev-state.json'
        self.require(time.time()-path.stat().st_mtime < 3, 'Jev observer stale')
        value = json.loads(path.read_text())
        self.require('projects' in value and 'projects_view' in value, 'Projects observer fields missing')
        result = decode_projects(value['projects'], value['projects_view'])
        if result['flags']:
            self.require(bytes.fromhex(result['raw'])[16:28].hex() == self.manifest['helix_package_sha256'][:24], 'Projects package pin differs')
        return result

    def preserved(self, state=None):
        state = state or self.emu.state()
        return {key: state[key]['raw'] for key in ('helixRegion', 'helixQuest', 'helixLab', 'helixUniversal')}

    def reconnect_language(self):
        # The exact seed may already retain the requested native language. A
        # disconnected dialogue host is not required to keep that setting.
        if self.emu.state()['settings']['language'] == self.report['language']:
            self.close_menus()
            return
        super().reconnect_language()

    def checkpoint(self, name, expected=None):
        super().checkpoint(name, expected)
        if 'preserved_baseline' in self.report:
            current = self.report['checkpoints'][-1]['state']
            self.require(self.preserved(current) == self.report['preserved_baseline'], 'Projects changed an earlier native record')
            baseline = next((item['state'] for item in self.report['checkpoints'] if item['name'] == 'projects-seed-loaded'), None)
            if baseline:
                field.lab.quest.care.utility.checks.preserved_snapshot(current, baseline, self.manifest['helix_native_mapping'])
        if 'garden_playthrough' in self.report:
            pin = self.report['garden_playthrough']
            self.require(self.exp()['raw'] == pin['expedition_raw'] and self.projects()['raw'] == pin['projects_raw'],
                         'Playing the Garden changed expedition or director/scout records')

    def leave_garden(self):
        if self.map_of(self.emu.state()) != (75, 3):
            return
        self.talk('HelixQuietGarden', (10, 17), 'DOWN')
        self.choice('projects-garden-return-confirm')
        self.press('A', frames=3, settle=180)
        self.emu.wait(lambda state: self.free(state) and self.map_of(state) == (75, 1), description='garden return')
        self.checkpoint('projects-garden-returned')

    def trail(self):
        self.leave_garden()
        return super().trail()

    def terminal(self):
        if self.map_of(self.emu.state()) != (2, 5):
            self.leave_garden()
            self.laboratory()
        self.talk('HelixLaboratory', (10, 9), 'RIGHT')
        self.xmenu('projects-terminal-menu')
        self.select(1)

    def scout(self, goal=1, cancel=False):
        before = self.projects()['raw']
        self.terminal()
        if self.record()['recipe'] != 1:
            self.feedback('scout-no-prepared-pair')
            self.require(self.projects()['raw'] == before and self.projects()['view'][3] == 0, 'Unprepared pair admitted')
            return
        self.xmenu('scout-parent-evidence-and-goal')
        self.require(self.projects()['view'][3] == 1, 'Expected one actually prepared pair')
        self.select(goal-1)
        self.choice('scout-goal-confirm')
        self.press('B' if cancel else 'A', frames=3, settle=180)
        self.feedback('scout-goal-cancelled' if cancel else 'scout-goal-saved')
        self.require(self.projects()['raw'] == before if cancel else
                     self.projects()['pair'] == 1 and self.projects()['goal'] == goal, 'Scout transaction differs')

    def director_menu(self):
        self.leave_garden()
        self.mira()
        self.xmenu('projects-mira-activities')
        self.select(2)

    def advice(self, kind):
        self.require(kind in ('scout', 'director'), 'Unsupported projects advice')
        before = (self.projects()['raw'], self.exp()['raw'], self.e()['raw'])
        if kind == 'scout':
            self.terminal()
            if self.record()['recipe'] != 1:
                self.feedback('scout-advice-no-prepared-pair')
                self.require((self.projects()['raw'], self.exp()['raw'], self.e()['raw']) == before, 'No-pair advice changed records')
                return
            self.xmenu('scout-advice-goal-menu')
            row = 2
        else:
            self.director_menu()
            self.xmenu('director-advice-offer-menu')
            row = 3
        self.select(row)
        path = self.directory/'jev-state.json'
        observed = json.loads(path.read_text())
        source = 'pending-visual-review'
        if 'projects_advice_text' in observed:
            def shown(_):
                value = json.loads(path.read_text())
                return advice_source(value['projects_advice_text'], self.report['language']) is not None
            self.emu.wait(shown, timeout=5, description='rendered advice source')
            observed = json.loads(path.read_text())
            source = advice_source(observed['projects_advice_text'], self.report['language'])
        self.checkpoint(kind+'-advice-source-'+source)
        self.report.setdefault('advice', []).append({'kind': kind, 'source': source, 'frame': observed['frame'],
            'text_hex': observed.get('projects_advice_text'), 'applied': False})
        self.xmenu(kind+'-advice-returned-to-menu')
        self.select(None)
        self.feedback(kind+'-advice-declined')
        self.require((self.projects()['raw'], self.exp()['raw'], self.e()['raw']) == before,
                     'Advice applied a project, goal or underlying quest without confirmation')
        self.write_report()

    def offer(self, project=None, cancel=False):
        before = self.projects()['raw']
        expedition = self.exp()['raw']
        garden = self.emu.state()['helixExpansion']['raw']
        self.director_menu()
        self.xmenu('projects-native-offer')
        self.require(self.projects()['view'][4:6] == [1, 1], 'Both installed unfinished projects must be eligible')
        if project is None:
            self.select(2)
            self.feedback('projects-deferred')
            self.require(self.projects()['flags'] & 4, 'Defer receipt absent')
        else:
            self.select(project-1)
            self.choice('projects-offer-confirm')
            self.press('B' if cancel else 'A', frames=3, settle=180)
            # Expedition acceptance enters an actual action confirmation. Do
            # not accidentally accept it while collecting explanatory pages.
            if project == 2 and not cancel and not bytes.fromhex(expedition)[3]:
                self.choice('projects-resumed-expedition-confirm')
                self.press('B', frames=3, settle=180)
            self.feedback('projects-offer-cancelled' if cancel else 'projects-offer-accepted')
            self.require(self.projects()['raw'] == before if cancel else self.projects()['offer'] == project,
                         'Director transaction differs')
            if project == 1 and not cancel:
                self.require(self.map_of(self.emu.state()) == (75, 3), 'Garden offer did not enter its installed route')
        self.require(self.exp()['raw'] == expedition and self.emu.state()['helixExpansion']['raw'] == garden,
                     'Recommendation changed underlying quest records')

    def cooldown(self):
        before = self.projects()['raw']
        self.director_menu()
        self.feedback('projects-unchanged-offer-suppressed')
        self.require(self.projects()['view'][7] == 1 and self.projects()['raw'] == before, 'Offer repeated without a new observation')

    def start_two_projects(self):
        self.require(not self.exp()['flags'] & 32 and self.garden_stage() < 3,
                     'Need two unfinished installed projects')
        if not self.exp()['flags'] & 1:
            self.begin()
        if self.garden_stage() == 0:
            self.trail()
            self.talk('HelixShelterTrail', (18, 16))
            self.choice('projects-garden-travel-confirm')
            self.press('A', frames=3, settle=180)
            self.emu.wait(lambda state: self.free(state) and self.map_of(state) == (75, 3), description='garden arrival')
            self.talk('HelixQuietGarden', (7, 15))
            self.choice('projects-original-lia-offer')
            self.press('A', frames=3, settle=180)
            self.feedback('projects-original-garden-started')
        self.require(self.exp()['flags'] & 1 and self.garden_stage() in (1, 2), 'Both unfinished records not present')

    def save_reload(self, label):
        projects = self.projects()['raw']
        garden = self.emu.state()['helixExpansion']['raw']
        super().save_reload(label)
        self.require(self.projects()['raw'] == projects and self.emu.state()['helixExpansion']['raw'] == garden,
                     'Projects or garden changed across ordinary Save/Continue')
        self.report['ordinary_saves'][-1].update(projects_raw=projects, garden_raw=garden)
        self.write_report()

    def finish_garden(self):
        self.require(self.projects()['offer'] == 1 and self.projects()['flags'] & 2,
                     'Finish the installed Garden only after its accepted director offer')
        self.require(self.exp()['flags'] & 1 and not self.exp()['flags'] & 32,
                     'The independently resumable expedition must remain unfinished')
        self.require(self.garden_stage() in (1, 2, 3), 'Garden was not accepted through its original route')
        self.report.setdefault('garden_playthrough', {'expedition_raw': self.exp()['raw'],
            'projects_raw': self.projects()['raw'], 'garden_before': self.e()['raw'], 'resolution': 1})
        self.garden()
        before = self.e()['raw']
        self.talk('HelixQuietGarden', (7, 15))
        self.feedback('projects-lia-original-route-resumes')
        self.require(self.e()['raw'] == before, 'Reading LIA changed the underlying Garden')
        for role, flag in (('bed', 1), ('mouth', 2)):
            if not self.e()['raw'] & flag:
                self.garden_clue(role)
        if self.garden_stage() == 1:
            self.talk('HelixQuietGarden', (15, 9))
            self.feedback('projects-garden-tom-account')
            self.garden_test(cancel=True)
            self.garden_test()
            self.save_reload('projects-garden-observed')
        if self.garden_stage() == 2:
            for cancel in (True, False):
                before = self.e()['raw']
                self.board(1, 'projects-garden-screen')
                self.emenu(3, 'projects-garden-screen-position')
                self.select(None if cancel else 0)
                self.feedback('projects-garden-screen-cancelled' if cancel else 'projects-garden-screen-installed')
                self.require(self.e()['raw'] == before if cancel else self.garden_stage() == 3,
                             'Garden screen confirmation differs')
        self.require((self.e()['raw'] >> 4) & 3 == 1, 'Expected the chosen screen beside the bed')
        completed = self.e()['raw']
        self.save_reload('projects-garden-effect-persisted')
        self.garden_replay()
        self.walk('HelixQuietGarden', (6, 11))
        self.press('UP', frames=8, settle=60)
        self.require((self.emu.state()['x'], self.emu.state()['y']) == (6, 11),
                     'Saved Garden screen has no collision at its installed position')
        self.checkpoint('projects-garden-persisted-screen-collision')
        self.require(self.e()['raw'] == completed, 'Replaying the completed Garden changed its effect')
        pin = self.report['garden_playthrough']
        self.require(self.exp()['raw'] == pin['expedition_raw'] and self.projects()['raw'] == pin['projects_raw'],
                     'Completing the Garden changed the unfinished expedition or recommendation')
        self.report['garden_effect'] = {'raw': completed, 'resolution': 1, 'ordinary_save': 'projects-garden-effect-persisted',
            'screen_collision': True, 'expedition_raw': self.exp()['raw'], 'expedition_unfinished': True}
        self.write_report()

    def stage(self, stage):
        self.boot_continue()
        self.reconnect_language()
        if 'preserved_baseline' not in self.report:
            self.report['preserved_baseline'] = self.preserved()
            self.checkpoint('projects-seed-loaded')
        if stage == 'scout':
            self.advice('scout')
            self.scout(1, cancel=True)
            self.scout(1)
            self.save_reload('scout-goal-one')
            if self.record()['recipe'] == 1:
                self.scout(2, cancel=True)
                self.scout(2)
                self.save_reload('scout-goal-two')
        elif stage == 'two-projects':
            self.start_two_projects()
            self.save_reload('two-unfinished-projects')
        elif stage == 'defer':
            self.advice('director')
            self.offer(1, cancel=True)
            self.offer()
            self.save_reload('projects-deferred')
            self.cooldown()
        elif stage == 'accept-garden':
            # A real confirmed habit is the new observation which releases the
            # previous offer's cooldown. No clock or record editing is used.
            raw = bytes.fromhex(self.exp()['raw'])
            self.require(not raw[3] & 16, 'Projects route requires an expedition before device installation')
            self.habit(3 if raw[44] == 2 else 2)
            self.offer(1)
            self.save_reload('projects-garden-accepted')
            self.finish_garden()
        elif stage == 'finish-garden':
            self.finish_garden()
        else:
            raise ValueError('Unknown stage')
        self.report.setdefault('completed_stages', []).append(stage)
        if {'scout', 'two-projects', 'defer', 'accept-garden'} <= set(self.report['completed_stages']) and self.report.get('garden_effect'):
            self.report.update(status='passed-state-assertions', visual_review='pending')
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('stage', choices=('scout', 'two-projects', 'defer', 'accept-garden', 'finish-garden'))
    parser.add_argument('--language', choices=('en', 'pt'), default='en')
    parser.add_argument('--condition', type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    run = ProjectsRun(args.directory, args.language, args.condition)
    try:
        run.stage(args.stage)
    except BaseException as error:
        run.report.setdefault('diagnostics', []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command('release')
        run.write_report()


if __name__ == '__main__':
    main()
