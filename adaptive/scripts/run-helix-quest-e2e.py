"""One-controller native quest walkthrough; ordinary buttons, isolated copied saves."""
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


care = module("quest_care_runner", "run-helix-care-e2e.py")
checks = module("quest_native_checks", "verify-helix-quest-evidence.py")


class QuestRun(care.CareRun):
    def __init__(self, directory, language, solution):
        super().__init__(directory)
        self.report_path = self.directory / "quest-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed
                         and self.report["language"] == (language == "pt")
                         and self.report["solution"] == solution, "Quest run selection changed")
        else:
            self.report.update(suite="helix-wayward-sign-native", checkpoints=[], status="partial",
                language=int(language == "pt"), solution=solution,
                source_identity_sha256=self.manifest["source_identity_sha256"])
            self.report.pop("final_state", None)
        self.prefix = "quest-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def q(self):
        return checks.quest(self.emu.state())

    def invariant(self):
        return {**super().invariant(), "quest_raw": self.emu.state().get("helixQuest", {}).get("raw")}

    def checkpoint(self, name, expected=None):
        care.utility.region.blocked.BlockedRun.checkpoint(self, name, expected)
        state = self.report["checkpoints"][-1]["state"]
        checks.quest(state)
        care.checks.progress(state)
        self.blocked()
        first = next((c["state"] for c in self.report["checkpoints"] if c["name"] == "quest-seed-loaded"), None)
        if first is not None:
            care.utility.checks.preserved_snapshot(state, first, self.manifest["helix_native_mapping"])
            self.require(state["helixRegion"]["raw"] == first["helixRegion"]["raw"], "Quest changed care/research/bench")
        if self.map_of(state) == (75, 0):
            care.checks.utility_tiles(state)

    def qmenu(self, expected, label):
        for index in range(16):
            state = self.emu.state()
            if self.task(state, "Task_HandleMultichoiceInput"):
                break
            self.require(not self.free(state), "Quest ended before expected menu")
            self.checkpoint(label + "-text-" + str(index + 1))
            if self.task(self.emu.state(), "Task_HandleMultichoiceInput"):
                break
            self.require(not self.task(self.emu.state(), "Task_HandleYesNoInput"), "Wrong menu type")
            self.press("A", frames=3, settle=180)
        self.require(self.task(self.emu.state(), "Task_HandleMultichoiceInput")
                     and self.emu.state()["helixQuest"]["menu"] == expected, "Wrong native quest menu")
        self.checkpoint(label)

    def select(self, row):
        if row is None:
            self.press("B", frames=3, settle=180)
            return
        for _ in range(row):
            self.press("DOWN", frames=3, settle=30)
        self.press("A", frames=3, settle=180)

    def open_role(self, role, label):
        if role == "post":
            self.post()
            self.talk("HelixResearchPost", (6, 4))
            menu = 2
        else:
            self.village()
            if role == "guide":
                self.talk("HelixFieldVillage", (15, 24), "LEFT")
                menu = 1
            else:
                self.talk("HelixFieldVillage", (18, 4))
                menu = 3
        self.qmenu(menu, label)

    def feedback(self, label):
        # Capture every page. Never advance through a newly appeared menu.
        for index in range(20):
            if self.free(self.emu.state()):
                break
            self.require(not self.menu(self.emu.state()), "Unplanned choice during feedback")
            self.checkpoint(label + "-page-" + str(index + 1))
            if self.free(self.emu.state()):
                break
            self.require(not self.menu(self.emu.state()), "Choice appeared during feedback capture")
            self.press("A", frames=3, settle=180)
        self.require(self.free(self.emu.state()), "Quest failed to release movement")
        self.checkpoint(label)

    def reconnect_language(self):
        self.connect()
        self.language("pt" if self.report["language"] else "en")

    def save_reload(self, label):
        before = self.q()["raw"]
        super().save_reload(label)
        self.require(self.q()["raw"] == before, "Ordinary Save/Continue changed quest")
        self.report["ordinary_saves"][-1]["quest_raw"] = before
        self.write_report()

    def offer(self, cancel=False):
        before = self.invariant()
        self.open_role("guide", "quest-guide-menu")
        self.select(1)
        self.choice("quest-offer-choice")
        self.press("B" if cancel else "A", frames=3, settle=180)
        self.feedback("quest-declined-unchanged" if cancel else "quest-accepted")
        if cancel:
            self.require(self.invariant() == before, "Refusal created quest progress")
        else:
            self.require(self.q()["raw"] != 0, "Native acceptance missing")

    def clue(self, role):
        self.open_role(role, "quest-" + role + "-menu")
        self.select(1)
        self.feedback("quest-reference" if role == "post" else "quest-scratches")

    def hypothesis(self, kind="moved"):
        self.open_role("guide", "quest-hypothesis-guide-menu")
        self.select(1)
        self.qmenu(5, "quest-hypothesis-choice")
        self.select(1 if kind == "moved" else 0)
        self.feedback("quest-hypothesis-recorded")

    def test(self, cancel=False):
        before = self.invariant()
        self.open_role("sign", "quest-test-sign-menu")
        self.select(2)
        self.qmenu(4, "quest-observation-choice")
        self.select(None if cancel else 0)
        self.feedback("quest-prepare-cancelled" if cancel else "quest-observed")
        if cancel:
            self.require(self.invariant() == before and self.emu.state()["helixQuest"]["prepared"] == 0,
                         "Cancelled test changed notes or kept the hold")
        else:
            self.require(self.q()["method"] == self.record()["recipe"], "Wrong founder test recorded")

    def solution(self, cancel=False):
        before = self.invariant()
        self.open_role("sign", "quest-solution-sign-menu")
        self.select(3)
        self.qmenu(6, "quest-solution-choice")
        self.select(None if cancel else int(self.report["solution"] == "split"))
        self.feedback("quest-solution-cancelled" if cancel else "quest-resolved")
        if cancel:
            self.require(self.invariant() == before, "Cancelled solution made an effect")
        else:
            self.require(self.q()["resolution"] == (2 if self.report["solution"] == "split" else 1), "Wrong solution")

    def notes(self, role, label):
        before = self.invariant()
        self.open_role(role, label + "-menu")
        self.select(4 if role == "sign" else 2)
        self.feedback(label)
        self.require(self.invariant() == before, "Notes or replay repeated an effect")

    def original_interactions(self):
        for role, label in (("sign", "directions"), ("post", "research")):
            self.open_role(role, "quest-original-" + label + "-menu")
            self.select(0)
            self.explain("quest-original-" + label)
        self.village()
        self.talk("HelixFieldVillage", (18, 24))
        self.explain("quest-original-south-sign")
        self.replay_care()

    def laboratory(self):
        self.open_role("guide", "quest-return-menu")
        self.select(0)
        self.choice("quest-return-travel-choice")
        self.press("A", frames=3, settle=180)
        self.emu.wait(lambda s: self.free(s) and self.map_of(s) == (0, 10), description="ordinary return to Oldale")
        self.return_lab()
        self.checkpoint("quest-lab-returned")

    def explore(self, name):
        getattr(self, name)()
        native_name, corners = {
            "village": ("HelixFieldVillage", ((2, 2), (29, 2), (2, 25), (29, 25))),
            "trail": ("HelixShelterTrail", ((2, 2), (21, 2), (2, 29), (21, 29))),
            "post": ("HelixResearchPost", ((1, 3), (10, 3), (1, 8), (10, 8))),
        }[name]
        before = self.invariant()
        for index, point in enumerate(corners, 1):
            self.walk(native_name, point)
            self.checkpoint("quest-" + name + "-perimeter-" + str(index))
        for edge, point, direction in (("west", corners[0], "LEFT"), ("east", corners[1], "RIGHT")):
            self.walk(native_name, point)
            self.press(direction, frames=8, settle=90)
            self.require(self.map_of(self.emu.state()) == (75, {"village": 0, "trail": 1, "post": 2}[name])
                         and (self.emu.state()["x"], self.emu.state()["y"]) == point, "Map boundary collision changed")
            self.checkpoint("quest-" + name + "-collision-" + edge)
        self.require(self.invariant() == before, "Exploration changed progression")


def stage(run, name, label):
    run.boot_continue()
    if name == "boot":
        run.require(run.q()["raw"] == 0 and run.care_state() == 2, "Need untouched accepted v14 seed")
        run.checkpoint("quest-seed-loaded")
    elif name == "intro":
        run.reconnect_language()
        run.locked_preview("quest-before")
        run.offer(cancel=True)
        run.clue("sign")
        run.require(run.q()["raw"] == 0, "Exploration silently accepted quest")
    elif name == "offer":
        run.reconnect_language()
        run.offer()
        run.save_reload("quest-accepted-offline")
    elif name == "investigate":
        run.reconnect_language()
        if run.record()["recipe"] == 1 and not run.report["language"]:
            run.hypothesis("moved")
        elif run.record()["recipe"] == 2 and run.report["language"]:
            run.hypothesis("joint")
        for role in (("sign", "post") if run.record()["recipe"] == 1 else ("post", "sign")):
            run.clue(role)
        run.notes("post", "quest-pending-notes")
        run.explore("trail")
        run.save_reload("quest-trail-offline")
    elif name == "cancel":
        run.reconnect_language()
        run.test(cancel=True)
        run.save_reload("quest-cancelled-test-offline")
    elif name == "pc":
        run.reconnect_language()
        run.laboratory()
        if run.record()["recipe"] == 1:
            run.box_founder()
            run.save_reload("quest-boxed-offline")
            run.reconnect_language()
            run.open_role("sign", "quest-boxed-menu")
            run.select(2)
            run.feedback("quest-boxed-refused")
            run.require(run.q()["method"] == 0, "Boxed founder performed test")
            run.laboratory()
            run.unbox_founder()
        else:
            run.pc_inspect()
    elif name == "observe":
        run.reconnect_language()
        run.test()
        run.save_reload("quest-found-offline")
    elif name == "decision":
        run.reconnect_language()
        run.solution(cancel=True)
        run.save_reload("quest-solution-pending-offline")
    elif name == "complete":
        run.reconnect_language()
        run.solution()
        run.save_reload("quest-result-offline")
    elif name == "replay":
        run.reconnect_language()
        for role, suffix in (("sign", "replay-unchanged"), ("guide", "guide-replay"), ("post", "post-replay")):
            run.notes(role, "quest-" + suffix)
        run.explore("post")
        run.save_reload("quest-post-offline")
        run.reconnect_language()
        run.explore("village")
        run.collisions("quest-preserved-bench")
        run.original_interactions()
        run.laboratory()
    elif name == "finish":
        run.reconnect_language()
        run.locked_preview("quest-after")
        run.sheet("quest-after")
        run.summary()
        run.save_reload("quest-final-offline")
        run.require(run.free(run.emu.state()) and run.map_of(run.emu.state()) == (2, 5) and run.q()["resolution"] != 0,
                    "Quest finish needs result and safe lab return")
        run.report.update(status="passed-state-assertions", final_state=run.emu.state(), visual_review="pending")
        run.write_report()
    elif name == "capture":
        run.checkpoint(label)
    else:
        raise ValueError("unknown stage")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "intro", "offer", "investigate", "cancel", "pc", "observe", "decision", "complete", "replay", "finish", "capture"))
    parser.add_argument("--language", choices=("en", "pt"), required=True)
    parser.add_argument("--solution", choices=("lock", "split"), required=True)
    parser.add_argument("--label", default="quest-diagnostic")
    args = parser.parse_args()
    run = QuestRun(args.directory, args.language, args.solution)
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
