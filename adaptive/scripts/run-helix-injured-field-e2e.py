"""Ordinary field setup for an already-injured migrated founder.

Copies the pinned legacy finite route with two reviewed changes: accept a living
lead below max HP, and require additional HP loss relative to that exact input.
No healing, party replacement, RAM writes or save edits. The original route
failure must remain in its ledger; continue the old driver at its next stage.
"""
from __future__ import annotations
import argparse
import importlib.util
from pathlib import Path
import time
import json
spec=importlib.util.spec_from_file_location('training_injured_adapter',Path(__file__).with_name('run-helix-training-e2e.py'))
training=importlib.util.module_from_spec(spec);spec.loader.exec_module(training)
practice=training.base.practice

class InjuredFieldRun(training.TrainingRun):
    def injure(self):
        """Finite ordinary wild Growl/Harden turns then Run; no capture or XP."""
        mon = self.family()[0]
        self.require(mon['box'] == -1 and mon['slot'] == 0 and 0 < mon['hp'] <= mon['max_hp']
                     and mon['moves'][3] in (45, 106) and mon['pp'][3] >= 8,
                     'Use a conscious lead founder with the accepted status move')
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
        self.require(0 < after['hp'] < mon['hp'] and after['pp'][3] < mon['pp'][3], 'Natural battle did not produce both HP and PP loss')
        self.require({key: after[key] for key in identity} == identity, 'Natural setup changed identity or XP')
        self.require(self.receipt() == receipt and self.exp()['raw'] == expedition, 'Natural setup changed project receipts')
        self.report.setdefault('natural_encounters', []).append({'turns': turns, 'before': mon, 'after': after,
            'universal_registry_before': registry, 'universal_registry_after': self.emu.state()['helixUniversal']['raw'],
            'setup_adapter': 'helix-injured-field-v1', 'additional_hp_loss_required': True,
            'scope': 'Ordinary encountered lifetime record may be added; no capture, gift, forced RNG, RAM/save write or XP reward.'})
        self.checkpoint('expansion-natural-hp-and-pp-loss-retained')
        self.save_reload('natural-hp-pp-loss')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path);p.add_argument('--language',choices=('en','pt'),required=True)
    a=p.parse_args();run=InjuredFieldRun(a.directory,a.language)
    if 'injure' in run.report.get('completed_stages',[]):raise ValueError('Refusing to repeat completed injury stage')
    started=time.monotonic()
    try:run.stage('injure')
    except BaseException as error:
        run.report.setdefault('diagnostics',[]).append('injured-field-v1: '+str(error));raise
    finally:
        run.emu.command('release');run.write_report()
        print(json.dumps({'adapter':'helix-injured-field-v1','elapsed_seconds':time.monotonic()-started}))

if __name__=='__main__':main()
