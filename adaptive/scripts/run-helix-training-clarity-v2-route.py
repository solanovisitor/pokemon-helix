#!/usr/bin/env python3
"""Normal-speed route retaining original feedback frames and settled supplements.

The first clarity audit keeps its pinned driver. This adapter adds one second
without input after feedback captures, preserving both frames and measured waits.
"""
from pathlib import Path
import importlib.util

spec = importlib.util.spec_from_file_location('clarity_v1', Path(__file__).with_name('run-helix-training-clarity-route.py'))
clarity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clarity)


class SettledClarityRun(clarity.ClarityRun):
    def checkpoint(self, name, expected=None):
        super().checkpoint(name, expected)
        if '-feedback-' in name or 'training-run-return-page-' in name:
            self.emu.advance(60)
            super().checkpoint(name + '-settled', expected)


def create_plan(*args, **kwargs):
    plan = clarity.create_plan(*args, **kwargs)
    name = Path(__file__).name
    plan['sources'][name] = clarity.route.pin(Path(__file__))
    plan['feedback_capture_adapter'] = 'helix-training-settled-feedback-v1'
    return plan


if __name__ == '__main__':
    clarity.route.create_plan = create_plan
    clarity.route.training_class = lambda: SettledClarityRun
    clarity.route.main()
