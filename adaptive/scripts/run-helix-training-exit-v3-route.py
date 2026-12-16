#!/usr/bin/env python3
"""Supplement the normal-speed route with an ordinary RUN and Save/Continue.

Run only between completed stages of the exclusively owned session. No memory
writes, savestate loads or save edits. Ordinary Save/Continue and evaluation-only
captures retain the original route history.
"""
import argparse
import fcntl
import importlib.util
from pathlib import Path
import time

spec = importlib.util.spec_from_file_location('clarity_route', Path(__file__).with_name('run-helix-training-clarity-v2-route.py'))
settled = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settled)
clarity = settled.clarity


def await_confirmation(run):
    # The selection question can span multiple ordinary A-advanced pages.
    # Never send A to the YES/NO controller before explicit selection.
    for page in range(6):
        state = run.emu.wait(lambda state: state['companion']['battle_input'] & ~1 in
            (run.symbol('Controller_WaitForString'), run.symbol('PlayerHandleYesNoInput')),
            description='forfeit question or confirmation')
        if state['companion']['battle_input'] & ~1 == run.symbol('PlayerHandleYesNoInput'):
            return
        run.checkpoint('training-run-question-page-' + str(page))
        # Capturing a frame advances real time; the text may finish meanwhile.
        controller = run.emu.state()['companion']['battle_input'] & ~1
        if controller == run.symbol('PlayerHandleYesNoInput'):
            return
        run.require(controller == run.symbol('Controller_WaitForString'),
                    'Question changed to an unexpected controller during capture')
        run.press('A', frames=3, settle=60)
    raise TimeoutError('Forfeit question exceeded six pages')


def run_exit(run):
    run.require(not run.report.get('forfeit_attempts'), 'This language already has a retained RUN attempt')
    run.ready()
    before = run.emu.state()
    invariant = run.invariant()
    attempt = {'status': 'started', 'source': clarity.route.pin(Path(__file__))}
    run.report.setdefault('forfeit_attempts', []).append(attempt)
    run.write_report()
    records = (run.record()['raw'], run.practice()['raw'], run.exp()['raw'], run.receipt())
    run.training_offer()
    snapshot = run.snapshot()
    run.require(snapshot['turn'] == 0, 'Exit proof must precede every player move')
    run.press('B', frames=3, settle=30)
    run.require(run.emu.state()['companion']['battle_input'] & ~1 == run.symbol('HandleInputChooseAction'),
                'RUN requires the ordinary action menu')
    run.press('DOWN', frames=3, settle=12)
    run.press('RIGHT', frames=3, settle=12)
    run.require(run.emu.state()['companion']['battle_action_cursor'] == 3, 'RUN cursor differs')
    run.checkpoint('training-run-selected')
    run.press('A', frames=3, settle=180)
    await_confirmation(run)
    run.checkpoint('training-run-confirmation-default-no')
    run.press('UP', frames=3, settle=12)
    run.checkpoint('training-run-confirmation-yes')
    run.press('A', frames=3, settle=180)
    run.require(run.emu.state()['companion']['battle_input'] & ~1 not in
                (run.symbol('HandleInputChooseAction'), run.symbol('HandleInputChooseMove')),
                'Forfeit confirmation returned to the battle menu')
    outcome = run.emu.state()['companion']['battle_outcome']
    run.require(outcome == 9, 'Native outcome is not B_OUTCOME_FORFEITED')
    for page in range(20):
        state = run.emu.state()
        if run.free(state):
            break
        run.require(state['companion']['battle_input'] & ~1 not in
                    (run.symbol('HandleInputChooseAction'), run.symbol('HandleInputChooseMove'),
                     run.symbol('PlayerHandleYesNoInput')), 'Unexpected battle menu during return')
        run.require(not run.menu(state), 'Unexpected field menu during return')
        run.checkpoint('training-run-return-page-' + str(page))
        run.press('A', frames=3, settle=180)
    run.require(run.free(run.emu.state()), 'RUN failed to return control')
    run.checkpoint('training-run-return')
    after = run.emu.state()
    run.require(before['companion']['party'] == after['companion']['party']
                and before['companion']['boxed'] == after['companion']['boxed'], 'RUN did not restore the whole team/PC')
    run.require(records == (run.record()['raw'], run.practice()['raw'], run.exp()['raw'], run.receipt()),
                'RUN changed previous progress')
    run.require(invariant == run.invariant(), 'RUN changed protected field content')
    run.require(run.practice()['view'][3] == 2, 'FORFEITED did not normalize to the practice LOST outcome')
    attempt.update({'status': 'restored-before-save', 'turn_before': snapshot['turn'], 'native_outcome': outcome,
        'ordinary_run_input': True, 'restored': True, 'receipts_unchanged': True,
        'source': clarity.route.pin(Path(__file__))})
    run.save_reload('training-forfeited')
    attempt.update(status='completed-with-ordinary-save-continue', save=run.report['ordinary_saves'][-1])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--language', choices=('en', 'pt'), required=True)
    args = parser.parse_args()
    with (args.directory / 'training-route-owner.lock').open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = settled.SettledClarityRun(args.directory, args.language)
        started, frame = time.monotonic(), run.emu.state().get('frame')
        try:
            run_exit(run)
        except BaseException as error:
            run.report.setdefault('diagnostics', []).append(str(error))
            raise
        finally:
            run.emu.command('release')
            run.timing('stage', started, frame, stage='ordinary-run-exit')
            run.write_report()
