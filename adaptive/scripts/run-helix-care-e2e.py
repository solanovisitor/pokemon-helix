"""First shared watering through ordinary inputs on an isolated copied v13 save.

Only this controller owns the emulator. Stages retain screenshots and assertions;
no RAM/save edits, save states, artificial calendar or remote inference are used.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


utility = module("care_utility_run", "run-helix-utility-e2e.py")
checks = module("care_evidence_checks", "verify-helix-care-evidence.py")


class CareRun(utility.UtilityRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "care-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed, "Care report belongs to another run")
        else:
            self.report.update(suite="helix-companion-seedling-care", checkpoints=[], status="partial")
            self.report.pop("final_state", None)
        self.prefix = "care-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def progress(self):
        return checks.progress(self.emu.state())[0]

    def utility(self):
        return checks.progress(self.emu.state())[1]

    def care_state(self):
        return checks.progress(self.emu.state())[2]

    def checkpoint(self, name, expected=None):
        # The v13 verifier remains strict about its old allowlist. Reuse only
        # capture/identity helpers; this increment has its own exact decoder.
        utility.region.blocked.BlockedRun.checkpoint(self, name, expected)
        state = self.report["checkpoints"][-1]["state"]
        checks.progress(state)
        self.blocked()
        first = next((entry["state"] for entry in self.report["checkpoints"]
                      if entry["name"] == "care-seed-loaded"), None)
        if first is not None:
            utility.checks.preserved_snapshot(state, first, self.manifest["helix_native_mapping"])
        if self.map_of(state) == (75, 0):
            checks.utility_tiles(state)

    def active_bench(self):
        self.village()
        self.require(self.utility() in (2, 3), "Care requires an existing watering bench")
        point, facing = ((8, 9), "UP") if self.utility() == 2 else ((6, 20), "DOWN")
        self.talk("HelixFieldVillage", point, facing)

    def not_started(self):
        self.require(self.care_state() == 0, "Unaccepted care must stay unaccepted")
        self.active_bench()
        self.explain("care-not-started")

    def care_offer(self, cancel=False):
        self.village()
        self.require(self.care_state() == 0, "Offer requires no earlier care acceptance")
        before = self.invariant()
        label = "care-offer-cancel" if cancel else "care-offer-accept"
        self.talk("HelixFieldVillage", (5, 11))
        self.choice(label + "-choice")
        self.require(self.emu.state()["helixRegion"]["phase"] == 37, "Wrong native care offer")
        self.press("B" if cancel else "A", frames=3, settle=180)
        self.checkpoint(label + "-feedback")
        self.close_dialogue()
        self.require(self.care_state() == (0 if cancel else 1), "Care offer ignored player choice")
        if cancel:
            self.require(self.invariant() == before, "Declined care changed gameplay")
        self.checkpoint("care-offer-cancelled" if cancel else "care-started")

    def water(self, cancel=None):
        self.require(cancel in (None, "preview", "effect") and self.care_state() == 1,
                     "Watering requires the player's accepted, unfinished care")
        before = self.invariant()
        label = "care-cancel-" + cancel if cancel else "care-complete"
        self.active_bench()
        self.choice(label + "-try-choice")
        self.require(self.emu.state()["helixRegion"]["phase"] == 45, "Wrong native preparation choice")
        self.press("B" if cancel == "preview" else "A", frames=3, settle=180)
        if cancel != "preview":
            self.choice(label + "-effect-choice")
            self.require(self.emu.state()["helixRegion"]["phase"] == 40, "Wrong native watering confirmation")
            self.press("B" if cancel == "effect" else "A", frames=3, settle=180)
        self.checkpoint(label + "-feedback")
        if cancel is None:
            self.explain(label + "-result")
        else:
            self.close_dialogue()
        self.require(self.care_state() == (1 if cancel else 2), "Watering did not follow final confirmation")
        if cancel:
            self.require(self.invariant() == before, "Cancelled watering changed gameplay")
        self.checkpoint("care-cancelled-" + cancel if cancel else "care-completed")

    def unavailable_care(self):
        self.require(self.family()[0]["box"] >= 0 and self.care_state() == 1,
                     "Refusal needs an ordinarily boxed founder and pending care")
        self.active_bench()
        self.explain("care-boxed-unavailable")

    def replay_care(self):
        self.require(self.care_state() == 2, "Replay needs a completed watering")
        self.active_bench()
        self.explain("care-bench-replay")
        self.talk("HelixFieldVillage", (5, 11))
        self.explain("care-resident-replay")

    def collisions(self, label):
        self.village()
        before = self.invariant()
        for name, point, facing in (("wall", (8, 9), "UP"), ("reeds", (6, 20), "DOWN")):
            self.walk("HelixFieldVillage", point)
            self.press(facing, frames=8, settle=90)
            state = self.emu.state()
            self.require(self.map_of(state) == (75, 0) and (state["x"], state["y"]) == point,
                         "Care changed a bench/marker collision")
            self.require(self.invariant() == before, "Collision changed gameplay")
            self.checkpoint(label + "-" + name + "-collision")

    def reconnect_language(self):
        self.connect()
        self.language("pt" if self.record()["recipe"] == 2 else "en")

    def finish(self):
        self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == (2, 5)
                     and self.care_state() == 2 and self.progress() == 15,
                     "Finish requires completed care and a safe return to the laboratory")
        self.blocked()
        self.report.update(status="passed-state-assertions", visual_review="pending", final_state=self.emu.state())
        self.write_report()


def stage(run, name, label):
    run.boot_continue()
    if name == "boot":
        run.require(checks.progress(run.emu.state()) == (15, 3, 0), "Expected untouched completed v13 seed")
        run.checkpoint("care-seed-loaded")
    elif name == "intro":
        run.reconnect_language()
        run.locked_preview("care-before")
        run.sheet("care-before")
        run.explore("village")
        run.not_started()
        run.care_offer(cancel=True)
        run.save_reload("care-before-offline")
    elif name == "offer":
        run.reconnect_language()
        run.care_offer()
        run.save_reload("care-started-offline")
    elif name == "prepare":
        run.reconnect_language()
        run.water("preview")
        run.water("effect")
        run.utility_site("wall")
        run.checkpoint("care-pending-relocated")
        run.save_reload("care-pending-wall-offline")
    elif name == "pc":
        run.reconnect_language()
        run.village()
        run.talk("HelixFieldVillage", (5, 11))
        run.explain("care-pending-instructions")
        run.laboratory()
        if run.record()["recipe"] == 1:
            run.box_founder()
            run.save_reload("care-boxed-offline")
            run.reconnect_language()
            run.unavailable_care()
            run.laboratory()
            run.unbox_founder()
        else:
            run.pc_inspect()
    elif name == "travel":
        run.reconnect_language()
        run.explore("trail")
        run.save_reload("care-trail-offline")
        run.reconnect_language()
        run.explore("post")
        run.guide()
        run.save_reload("care-post-offline")
        run.reconnect_language()
        run.village()
        if run.record()["recipe"] == 2:
            run.utility_site("reeds")
        run.collisions("care-pending")
    elif name == "complete":
        run.reconnect_language()
        run.water()
        run.save_reload("care-complete-offline")
    elif name == "replay":
        run.reconnect_language()
        run.utility_site("reeds" if run.record()["recipe"] == 1 else "wall")
        run.checkpoint("care-relocated-after-complete")
        run.save_reload("care-moved-offline")
        run.reconnect_language()
        run.replay_care()
        run.collisions("care-complete")
        run.guide()
        run.laboratory()
    elif name == "finish":
        run.reconnect_language()
        run.locked_preview("care-after")
        run.sheet("care-after")
        run.summary()
        run.save_reload("care-final-offline")
        run.finish()
    elif name == "capture":
        run.checkpoint(label)
    else:
        raise ValueError("Unknown care route stage")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "intro", "offer", "prepare", "pc", "travel", "complete", "replay", "finish", "capture"))
    parser.add_argument("--label", default="care-diagnostic")
    args = parser.parse_args()
    run = CareRun(args.directory)
    try:
        stage(run, args.stage, args.label)
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
