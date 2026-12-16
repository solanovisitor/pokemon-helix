"""Garden candidate walkthrough using ordinary inputs on isolated copied saves."""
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


quest = module("garden_previous_quest", "run-helix-quest-e2e.py")


class ExpansionRun(quest.QuestRun):
    def __init__(self, directory, language="en", solution="bed"):
        super().__init__(directory, language, solution)
        self.report_path = self.directory / "expansion-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed
                         and self.report["language"] == int(language == "pt")
                         and self.report["solution"] == solution, "Garden run selection changed")
        else:
            self.report.update(suite="helix-quiet-garden-native", checkpoints=[], status="partial",
                               language=int(language == "pt"), solution=solution, ordinary_saves=[])
        self.prefix = "garden-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def e(self):
        return self.emu.state()["helixExpansion"]

    def checkpoint(self, name, expected=None):
        super().checkpoint(name, expected)
        current = self.report["checkpoints"][-1]["state"]
        first = next((c["state"] for c in self.report["checkpoints"] if c["name"] == "garden-seed-loaded"), None)
        if first:
            quest.care.utility.checks.preserved_snapshot(current, first, self.manifest["helix_native_mapping"])
            self.require(current["helixQuest"]["raw"] == first["helixQuest"]["raw"]
                         and current["helixRegion"]["raw"] == first["helixRegion"]["raw"],
                         "Garden changed prior quest or care")

    def garden(self):
        if self.map_of(self.emu.state()) == (75, 3):
            return
        self.trail()
        self.talk("HelixShelterTrail", (18, 16))
        self.choice("garden-travel-choice")
        self.press("A", frames=3, settle=180)
        self.emu.wait(lambda s: self.free(s) and self.map_of(s) == (75, 3), description="garden arrival")
        self.checkpoint("garden-arrived")

    def leave_garden(self):
        if self.map_of(self.emu.state()) != (75, 3):
            return
        self.talk("HelixQuietGarden", (10, 17), "DOWN")
        self.choice("garden-return-choice")
        self.press("A", frames=3, settle=180)
        self.emu.wait(lambda s: self.free(s) and self.map_of(s) == (75, 1), description="trail return")
        self.checkpoint("garden-trail-returned")

    def emenu(self, expected, label):
        for page in range(18):
            if self.task(self.emu.state(), "Task_HandleMultichoiceInput"):
                break
            self.require(not self.free(self.emu.state()), "Garden ended before expected menu")
            self.checkpoint(label + "-page-" + str(page))
            if self.task(self.emu.state(), "Task_HandleMultichoiceInput"):
                break
            self.press("A", frames=3, settle=180)
        self.require(self.task(self.emu.state(), "Task_HandleMultichoiceInput")
                     and self.e()["menu"] == expected, "Wrong native garden menu")
        self.checkpoint(label)

    def lia(self, cancel=False):
        self.garden()
        before = self.e()["raw"]
        self.talk("HelixQuietGarden", (7, 15))
        self.choice("garden-offer-choice")
        self.press("B" if cancel else "A", frames=3, settle=180)
        self.feedback("garden-declined" if cancel else "garden-accepted")
        self.require(self.e()["raw"] == (before if cancel else 0x6000), "Wrong garden acceptance")

    def clue(self, role):
        self.garden()
        point = (5, 12) if role == "bed" else (15, 6)
        self.talk("HelixQuietGarden", point)
        self.feedback("garden-clue-" + role)

    def board(self, row, label):
        self.garden()
        self.talk("HelixQuietGarden", (10, 11))
        self.emenu(1, label + "-board")
        self.select(row)

    def test(self, cancel=False):
        before = self.e()["raw"]
        self.board(0, "garden-test")
        self.emenu(2, "garden-observation-choice")
        self.select(None if cancel else 0)
        self.feedback("garden-test-cancelled" if cancel else "garden-tested")
        if cancel:
            self.require(self.e()["raw"] == before and self.e()["prepared"] == 0, "Cancel retained work")
        else:
            self.require((self.e()["raw"] >> 2) & 3 == self.record()["recipe"], "Wrong method")

    def solution(self, cancel=False):
        before = self.e()["raw"]
        self.board(1, "garden-place")
        self.emenu(3, "garden-solution-choice")
        self.select(None if cancel else int(self.report["solution"] == "mouth"))
        self.feedback("garden-solution-cancelled" if cancel else "garden-resolved")
        self.require(self.e()["raw"] == before if cancel else
                     ((self.e()["raw"] >> 4) & 3) == (2 if self.report["solution"] == "mouth" else 1),
                     "Wrong garden solution")

    def replay_garden(self):
        before = self.e()["raw"]
        self.board(2, "garden-replay")
        self.feedback("garden-notes-replayed")
        for role, point in (("lia", (7, 15)), ("tom", (15, 9))):
            self.talk("HelixQuietGarden", point)
            self.feedback("garden-result-" + role)
        self.require(self.e()["raw"] == before, "Replay changed garden")

    def explore_garden(self):
        self.garden()
        before = self.e()["raw"]
        for i, point in enumerate(((2, 2), (17, 2), (17, 17), (2, 17))):
            self.walk("HelixQuietGarden", point)
            self.checkpoint("garden-perimeter-" + str(i))
        self.walk("HelixQuietGarden", (2, 2))
        self.press("LEFT", frames=8, settle=60)
        self.require((self.emu.state()["x"], self.emu.state()["y"]) == (2, 2), "Garden border allowed escape")
        self.checkpoint("garden-border-collision")
        self.require(self.e()["raw"] == before, "Exploration changed quest")

    def screen_collision(self):
        target = (6, 11) if self.report["solution"] == "bed" else (14, 7)
        self.walk("HelixQuietGarden", target)
        self.press("UP", frames=8, settle=60)
        self.require((self.emu.state()["x"], self.emu.state()["y"]) == target,
                     "Selected screen support is not solid")
        self.checkpoint("garden-selected-screen-collision")

    def save_reload(self, label):
        before = self.e()["raw"]
        super().save_reload(label)
        self.require(self.e()["raw"] == before, "Garden changed during ordinary Save/Continue")
        self.report["ordinary_saves"][-1]["expansion_raw"] = before
        self.write_report()


def stage(run, name):
    run.boot_continue()
    if name == "boot":
        run.require(run.e()["raw"] == 0 and run.care_state() == 2, "Expected predecessor with no garden quest")
        run.checkpoint("garden-seed-loaded")
    elif name == "intro":
        run.reconnect_language()
        run.locked_preview("garden-before")
        run.lia(cancel=True)
        run.clue("bed")
        run.require(run.e()["raw"] == 0, "Exploration accepted quest")
        run.explore_garden()
        run.leave_garden()
        run.garden()
    elif name == "offer":
        run.reconnect_language()
        run.lia()
        run.save_reload("garden-accepted-offline")
    elif name == "investigate":
        run.reconnect_language()
        for role in (("bed", "mouth") if run.record()["recipe"] == 1 else ("mouth", "bed")):
            run.clue(role)
        run.talk("HelixQuietGarden", (15, 9))
        run.feedback("garden-tom-account")
        run.test(cancel=True)
        run.save_reload("garden-test-cancelled-offline")
    elif name == "observe":
        run.reconnect_language()
        run.test()
        run.save_reload("garden-finding-offline")
    elif name == "complete":
        run.reconnect_language()
        run.solution(cancel=True)
        run.save_reload("garden-decision-pending-offline")
        run.reconnect_language()
        run.solution()
        run.save_reload("garden-completed-offline")
    elif name == "replay":
        run.reconnect_language()
        run.replay_garden()
        run.screen_collision()
        run.leave_garden()
        run.garden()
        run.replay_garden()
        run.leave_garden()
        run.original_interactions()
        run.notes("sign", "garden-previous-quest-replay")
        run.laboratory()
    elif name == "finish":
        run.reconnect_language()
        run.locked_preview("garden-after")
        run.sheet("garden-after")
        run.summary()
        run.save_reload("garden-final-offline")
        run.report.update(status="passed-state-assertions", visual_review="pending", final_state=run.emu.state())
        run.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "intro", "offer", "investigate", "observe", "complete", "replay", "finish"))
    parser.add_argument("--language", choices=("en", "pt"), default="en")
    parser.add_argument("--solution", choices=("bed", "mouth"), default="bed")
    args = parser.parse_args()
    run = ExpansionRun(args.directory, args.language, args.solution)
    try:
        stage(run, args.stage)
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
