"""V19 native interview: ordinary buttons, copied saves and read-only observer."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import time

spec = importlib.util.spec_from_file_location('interview_offline', Path(__file__).with_name('run-helix-offline-e2e.py'))
offline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(offline)


class InterviewRun(offline.OfflineRun):
    def __init__(self, directory, language='en', condition=1, prediction=1):
        super().__init__(directory, language, condition, prediction)
        self.report_path = self.directory / 'interview-report.json'
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256'] == self.manifest['rom_sha256']
                         and self.report['seed'] == self.seed
                         and self.report['language'] == int(language == 'pt')
                         and self.report['condition'] == condition
                         and self.report['prediction'] == prediction, 'Interview run selection changed')
        else:
            self.report.update(suite='helix-quest-v19', checkpoints=[], ordinary_saves=[],
                               status='partial', host_bridge_loaded=False)
        self.prefix = 'interview-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')

    def interview(self):
        return self.emu.state()['helixInterview']

    @staticmethod
    def encoded(choice):
        return bytes([1, 0x51, choice, choice ^ 0xff]).hex()

    def imenu(self, menu, label):
        for index in range(12):
            if self.task(self.emu.state(), 'Task_HandleMultichoiceInput'):
                break
            self.require(not self.free(self.emu.state()), 'Interview ended before question')
            self.checkpoint(label + '-text-' + str(index))
            if self.task(self.emu.state(), 'Task_HandleMultichoiceInput'):
                break
            self.press('A', frames=3, settle=120)
        self.require(self.task(self.emu.state(), 'Task_HandleMultichoiceInput')
                     and self.interview()['menu'] == menu and self.interview()['pending'] == 1,
                     'Wrong interview question')
        self.checkpoint(label)

    def ada_plan(self, choice, label, wait=False):
        before = self.interview()['raw'], self.lab()['raw']
        self.village()
        self.talk('HelixFieldVillage', (20, 15))
        self.imenu(1, label + '-question')
        medium = self.lab()['medium']
        self.require(medium == 1, 'Question did not observe the retained medium')
        if wait:
            self.emu.advance(240)
            self.require(self.interview()['pending'] == 1
                         and (self.interview()['raw'], self.lab()['raw']) == before
                         and self.lab()['medium'] == medium,
                         'A question advanced without a player choice')
            self.checkpoint(label + '-still-waiting')
        self.select(choice)
        self.feedback(label)
        self.require(self.interview()['pending'] == 0, 'Interview input retained after exit')
        if choice is None or choice == 2:
            self.require((self.interview()['raw'], self.lab()['raw']) == before
                         and self.lab()['medium'] == medium,
                         'Leaving recorded an intention or spent medium')
        else:
            self.require(self.interview()['raw'] == self.encoded(choice + 1)
                         and self.lab()['raw'] == 0x7003 and self.lab()['medium'] == 1,
                         'Intention/consultation mismatch')

    def save_reload(self, label):
        before = self.interview()['raw']
        super().save_reload(label)
        self.require(self.interview()['raw'] == before, 'Ordinary Save/Continue lost intention')
        self.report['ordinary_saves'][-1]['interview_raw'] = before
        self.write_report()

    def assay(self, cancel=None, compare=False):
        before = self.lab()['raw'], self.interview()['raw']
        self.mira()
        self.imenu(2, 'interview-mira-plan')
        self.select(None if cancel == 'plan' else 1 if compare else 0)
        if cancel != 'plan':
            if compare:
                self.labmenu(1, 'interview-other-condition')
                self.select(2 - self.report['condition'])
            self.labmenu(2, 'interview-prediction')
            expected = 3 - self.report['condition'] if compare else self.report['condition']
            self.require(self.lab()['condition'] == expected, 'Plan/override selected wrong native condition')
            self.select(None if cancel == 'prediction' else self.report['prediction'] - 1)
            if cancel != 'prediction':
                self.choice('interview-cost-before-confirmation')
                self.press('B' if cancel == 'confirm' else 'A', frames=3, settle=1)
                if cancel != 'confirm':
                    self.emu.wait(lambda s: self.task(s, 'Task_HelixLabNativeSimulation'), description='native assay preparation')
                    started = self.emu.state(); stamp = time.monotonic()
                    if cancel == 'pending':
                        next(cls for cls in type(self).__mro__ if cls.__name__ == 'SceneRun').checkpoint(self, 'interview-preparing-cancellable')
                        self.require(self.task(self.emu.state(), 'Task_HelixLabNativeSimulation'), 'Preparation ended before B')
                        self.press('B', frames=3, settle=20)
                        self.require(self.lab()['native_result'] == 2, 'Preparation B did not cancel')
                    else:
                        self.emu.wait(lambda s: s['helixLab']['native_result'] == 1, description='native assay result')
                        self.report.setdefault('pacing', []).append(dict(start_frame=started['frame'],
                            end_frame=self.emu.state()['frame'], elapsed_observer_seconds=time.monotonic() - stamp,
                            note='Remaining preparation after first poll; desktop observation only.'))
        self.feedback('interview-' + ('cancel-' + cancel if cancel else 'result'))
        self.require(self.interview()['raw'] == before[1], 'Assay changed saved interview intention')
        if cancel:
            self.require(self.lab()['raw'] == before[0] and self.lab()['medium'] == 1, 'Cancellation consumed medium')
        else:
            expected = 0x7043 | (self.report['condition'] << 2) | (self.report['prediction'] << 4) | ((self.record()['recipe'] - 1) << 7)
            self.require(self.lab()['raw'] == expected and self.lab()['medium'] == 0 and self.lab()['reader'] == 1,
                         'Native effect did not match accepted plan')
            self.require(self.lab()['native_result'] == 1 and self.lab()['bridge_result'] == 0, 'Unexpected execution authority')
        self.write_report()


def stage(run, name):
    if name == 'boot':
        run.boot_continue(); run.checkpoint('lab-seed-loaded')
        run.require(run.emu.state()['settings']['language'] == run.report['language'], 'Copied seed language differs')
        run.require(run.lab()['raw'] == 0x7001 and run.interview()['raw'] == '00000000', 'Need a genuine v18 kit seed')
        run.ada_plan(None, 'interview-b-cancel', wait=True)
        run.ada_plan(2, 'interview-maybe-later')
        run.save_reload('interview-cancelled')
    elif name == 'plan':
        run.ada_plan(run.report['condition'] - 1, 'interview-plan-kept')
        run.save_reload('interview-plan-saved')
        run.ada_plan(run.report['condition'] - 1, 'interview-plan-replay')
        run.ada_plan(2 - run.report['condition'], 'interview-unsaved-change')
        run.emu.command('reset'); run.emu.advance(180); run.boot_continue()
        run.require(run.interview()['raw'] == run.encoded(run.report['condition']), 'Unsaved change survived Reset')
        run.checkpoint('interview-unsaved-change-discarded')
    elif name == 'cancel':
        for point in ('plan', 'prediction', 'confirm', 'pending'):
            run.assay(cancel=point)
        run.assay(cancel='confirm', compare=True)
        run.save_reload('interview-after-cancellations')
    elif name == 'complete':
        run.assay(); run.save_reload('interview-completed')
        before = run.lab()['raw'], run.interview()['raw']
        run.mira(); run.feedback('interview-result-replay')
        run.ada('interview-ada-remembers')
        run.require((run.lab()['raw'], run.interview()['raw']) == before, 'Replay changed saved result')
        run.save_reload('interview-replay-saved')
    elif name == 'legacy':
        run.boot_continue(); run.checkpoint('lab-seed-loaded')
        run.require(run.lab()['raw'] & 0x40 and run.interview()['raw'] == '00000000', 'Need completed predecessor seed')
        before = run.lab()['raw']
        run.mira(); run.feedback('interview-legacy-result')
        run.ada('interview-legacy-ada')
        run.save_reload('interview-legacy-retained')
        run.require(run.lab()['raw'] == before and run.interview()['raw'] == '00000000', 'Legacy replay wrote new plan')
        run.report.update(status='passed-state-assertions', final_state=run.emu.state()); run.write_report()
    elif name == 'locale':
        from helix_locale_e2e import verify_locale_ui
        verify_locale_ui(run)
    elif name == 'finish':
        run.laboratory()
        run.locked_preview('interview-coral-blocked'); run.sheet('interview-founder-retained')
        run.save_reload('interview-final')
        run.report.update(status='passed-state-assertions', visual_review='pending', final_state=run.emu.state())
        run.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('stage', choices=['boot', 'plan', 'cancel', 'complete', 'locale', 'legacy', 'finish'])
    parser.add_argument('--language', choices=['en', 'pt'], default='en')
    parser.add_argument('--condition', type=int, choices=[1, 2], default=1)
    parser.add_argument('--prediction', type=int, choices=[1, 2], default=1)
    args = parser.parse_args(); run = InterviewRun(args.directory, args.language, args.condition, args.prediction)
    try:
        stage(run, args.stage)
    except BaseException as error:
        run.report.setdefault('diagnostics', []).append(str(error)); run.write_report(); raise
    finally:
        run.emu.command('release')


if __name__ == '__main__':
    main()
