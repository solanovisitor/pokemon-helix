#!/usr/bin/env python3
"""Explicit normal-speed observer/timeout adapter; original r5 route stays pinned.

Uses ordinary inputs, the existing injured-founder adapter, and the same state
gates. Timings record emulator frames and driver settling separately; they do
not measure human reading time or isolated native execution latency.
"""
from pathlib import Path
import importlib.util
import json
import time


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


route = load('run-helix-training-route')
injured = load('run-helix-injured-field-e2e')


class ClarityRun(injured.InjuredFieldRun):
    def __init__(self, directory, language='en'):
        super().__init__(directory, language)
        self.require(json.loads((self.directory / 'run.json').read_text()).get('emulation_speed') == 1,
                     'Clarity route requires explicitly normal speed')
        wait, advance = self.emu.wait, self.emu.advance
        self.emu.wait = lambda predicate, timeout=10, description='game state': wait(
            predicate, timeout=timeout * 2, description=description)
        def measured_advance(frames=30):
            before, started = self.emu.state().get('frame'), time.monotonic()
            try:
                return advance(frames)
            finally:
                self.timing('driver-settle', started, before, requested_frames=frames)
        self.emu.advance = measured_advance

    def timing(self, kind, started, frame, **extra):
        state = self.emu.state()
        with (self.directory / 'clarity-timing.jsonl').open('a') as stream:
            stream.write(json.dumps({'kind': kind, 'language': self.report['language'],
                'wall_seconds': time.monotonic() - started, 'frame_before': frame,
                'frame_after': state.get('frame'), 'at': time.time(), **extra}) + '\n')

    def stage(self, name, *args):
        started, frame = time.monotonic(), self.emu.state().get('frame')
        try:
            return super().stage(name, *args)
        finally:
            self.timing('stage', started, frame, stage=name,
                        injury_adapter='helix-injured-field-v1', timeout_multiplier=2)


original_plan = route.create_plan
def create_plan(*args, **kwargs):
    plan = original_plan(*args, **kwargs)
    for name in ('run-helix-training-clarity-route.py', 'run-helix-injured-field-e2e.py', 'e2e_client.py'):
        plan['sources'][name] = route.pin(Path(__file__).with_name(name))
    plan['normal_speed_adapter'] = 'helix-training-clarity-v1'
    return plan


if __name__ == '__main__':
    route.create_plan = create_plan
    route.training_class = lambda: ClarityRun
    route.main()
