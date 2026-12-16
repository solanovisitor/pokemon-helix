"""Play IVO's companion investigation using ordinary inputs in isolated mGBA.

Prepare a run with the selected new build and a copied Helix seed, then load its
Lua bootstrap. Stages are resumable; no save/RAM edits or savestates are used.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("lab", Path(__file__).with_name("run-helix-lab-e2e.py"))
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


class SignalRun(lab.LabRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "signal-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            if self.report["rom_sha256"] != self.manifest["rom_sha256"] or self.report["seed"] != self.seed:
                raise ValueError("Signal report belongs to another ROM or seed")
        else:
            self.report.update(suite="helix-companion-signal", checkpoints=[], status="partial")
        self.prefix = "signal-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    @staticmethod
    def phase(state):
        return state["roster"]["vars"]["800A"]

    def menu(self, state):
        return (super().menu(state)
                or self.task(state, "Task_HandleScrollingMultichoiceInput"))

    def checkpoint(self, name, expected=None):
        # Allow normal-speed dialogue printing to finish without advancing a page.
        self.emu.advance(180)
        super().checkpoint(name, expected)

    def at_phase(self, phase, menu=False):
        return lambda s: self.phase(s) == phase and (not menu or self.menu(s))

    def phase_until(self, phase, label, menu=False):
        self.confirm_until(self.at_phase(phase, menu), label)
        self.emu.advance(100)
        self.checkpoint(label)

    def close_dialogue(self):
        for _ in range(90):
            state = self.emu.state()
            if self.free(state):
                return state
            self.press("B" if self.menu(state) else "A", frames=3, settle=100)
        raise TimeoutError("Signal dialogue did not release controls")

    def unchanged(self, before, *, quest=False, motivation=False):
        after = self.invariant()
        ignored = ({"quest"} if quest else set()) | ({"motivation"} if motivation else set())
        self.require(all(after[k] == before[k] for k in before if k not in ignored),
                     "Signal interaction changed unrelated identity/progress/party data")
        self.family()

    def travel(self, destination):
        self.boot_continue()
        if self.map_of(self.emu.state()) == (2, 5):
            self.exit_lab()
        if self.map_of(self.emu.state()) in ((2, 0), (2, 2), (0, 18)):
            self.town()
        if destination == "littleroot":
            if self.map_of(self.emu.state()) == (0, 10):
                self.walk("OldaleTown", (10, 19))
                self.walk_into_map("DOWN", (0, 16))
                self.emu.wait(self.free)
            if self.map_of(self.emu.state()) == (0, 16):
                self.walk("Route101", (10, 19))
                self.walk_into_map("DOWN", (0, 9))
                self.emu.wait(self.free)
            self.require(self.map_of(self.emu.state()) == (0, 9), "Expected Littleroot")
        elif destination == "oldale":
            if self.map_of(self.emu.state()) == (0, 9):
                self.walk("LittlerootTown", (10, 0))
                self.walk_into_map("UP", (0, 16))
                self.emu.wait(self.free)
            if self.map_of(self.emu.state()) == (0, 16):
                self.walk("Route101", (10, 0))
                self.walk_into_map("UP", (0, 10))
                self.emu.wait(self.free)
            self.require(self.map_of(self.emu.state()) == (0, 10), "Expected Oldale")

    def beacon(self):
        self.talk("LittlerootTown", (14, 12), "RIGHT")

    def ivo(self):
        self.talk("LittlerootTown", (14, 18))

    def accept(self):
        self.travel("littleroot")
        before = self.invariant()
        self.require(before["quest"] == 0, "Accept requires untouched IVO quest")
        self.beacon()
        self.checkpoint("beacon-before-ivo")
        self.close_dialogue()
        self.unchanged(before)
        self.ivo()
        self.phase_until(2, "ivo-motivation-offer", menu=True)
        self.press("B", frames=3, settle=100)
        self.close_dialogue()
        self.unchanged(before)
        self.checkpoint("ivo-cancelled")
        self.ivo()
        self.phase_until(2, "ivo-offer-resumed", menu=True)
        self.press("DOWN", frames=3, settle=16)
        self.press("A", frames=3, settle=180)
        self.checkpoint("ivo-help-directions")
        self.close_dialogue()
        self.require(self.emu.state()["quest"] == 1 and self.emu.state()["motivation"] == 2,
                     "IVO did not retain help choice")
        self.unchanged(before, quest=True, motivation=True)
        self.checkpoint("ivo-accepted")

    def unavailable(self):
        self.travel("littleroot")
        before = self.invariant()
        self.require(self.family()[0]["box"] >= 0, "Unavailable scenario needs normally boxed founder")
        self.open_observation("boxed-companion-can-observe")
        self.press("DOWN", frames=3, settle=16)
        self.press("A", frames=3, settle=180)
        self.require(self.phase(self.emu.state()) == 16, "Boxed companion was not refused")
        self.checkpoint("boxed-companion-feedback")
        self.close_dialogue()
        self.unchanged(before)
        self.require(self.emu.state()["quest"] == 1, "Boxed companion advanced quest")
        self.save_reload("boxed-pending-offline-reload")

    def recover(self):
        self.travel("oldale")
        self.return_lab()
        self.unbox_founder()
        self.checkpoint("companion-recovered-normally")

    def open_observation(self, label):
        self.beacon()
        self.phase_until(7, label, menu=True)

    def answer_menu(self, label):
        self.press("DOWN", frames=3, settle=16)
        self.press("A", frames=3, settle=160)
        self.checkpoint(label + "-companion-action")
        self.phase_until(9, label + "-rhythm-choice", menu=True)

    def puzzle(self):
        self.travel("littleroot")
        before = self.invariant()
        self.require(before["quest"] == 1 and self.family()[0]["box"] == -1, "Puzzle requires accepted quest and party founder")
        self.open_observation("beacon-observed-two-pulses")
        self.press("B", frames=3, settle=100)
        self.close_dialogue()
        self.unchanged(before)
        self.checkpoint("observation-cancelled")
        self.open_observation("observation-resumed")
        self.press("A", frames=3, settle=180)
        self.phase_until(7, "double-pulse-watched-again", menu=True)
        self.answer_menu("first-answer")
        self.press("B", frames=3, settle=120)
        self.close_dialogue()
        self.unchanged(before)
        self.checkpoint("answer-cancelled")
        self.open_observation("wrong-answer-observation")
        self.answer_menu("wrong-answer")
        self.press("A", frames=3, settle=180)
        self.checkpoint("wrong-rhythm-feedback")
        self.close_dialogue()
        self.unchanged(before)
        self.checkpoint("wrong-rhythm-no-progress")
        self.save_reload("wrong-rhythm-offline-reload")

    def solve(self, cancel=False):
        self.travel("littleroot")
        before = self.invariant()
        self.require(before["quest"] == 1, "Solve requires pending quest")
        self.open_observation("answer-retry-observation")
        self.answer_menu("answer-retry")
        self.press("DOWN", frames=3, settle=16)
        self.press("A", frames=3, settle=180)
        self.emu.wait(self.at_phase(11), description="answer scene completed")
        self.emu.advance(360)
        self.checkpoint("signal-reply-discovered")
        self.press("A", frames=3, settle=250)
        self.checkpoint("signal-message-we-are-still-here")
        self.confirm_until(lambda s: self.task(s, "Task_HandleYesNoInput"), "discovery confirmation")
        self.checkpoint("discovery-record-confirmation")
        self.press("B" if cancel else "A", frames=3, settle=180)
        self.checkpoint("discovery-cancel-text" if cancel else "discovery-recorded-text")
        self.close_dialogue()
        self.require(self.emu.state()["quest"] == (1 if cancel else 2), "Discovery commit mismatch")
        self.unchanged(before, quest=not cancel)
        self.checkpoint("discovery-cancelled" if cancel else "discovery-committed-once")
        self.save_reload("discovery-cancel-offline-reload" if cancel else "discovery-offline-reload")

    def report_ivo(self):
        before = self.invariant()
        self.require(before["quest"] == 2, "Report requires recorded discovery")
        self.beacon()
        self.checkpoint("recorded-discovery-reminder")
        self.close_dialogue()
        self.unchanged(before)
        self.ivo()
        self.checkpoint("ivo-receives-discovery")
        self.close_dialogue()
        self.require(self.emu.state()["quest"] == 3, "IVO report not saved")
        self.unchanged(before, quest=True)
        after = self.invariant()
        self.ivo()
        self.checkpoint("ivo-remembers-discovery")
        self.close_dialogue()
        self.unchanged(after)
        self.save_reload("ivo-report-offline-reload")

    def replay(self):
        before = self.invariant()
        self.require(before["quest"] == 3, "Replay requires reported discovery")
        self.beacon()
        self.phase_until(15, "completed-beacon-choices", menu=True)
        self.press("B", frames=3, settle=100)
        self.close_dialogue()
        self.unchanged(before)
        self.beacon()
        self.phase_until(15, "completed-beacon-resumed", menu=True)
        self.press("A", frames=3, settle=180)
        self.checkpoint("completed-discovery-review")
        self.close_dialogue()
        self.unchanged(before)
        self.checkpoint("replay-no-birth-xp-or-progress")
        self.beacon()
        self.phase_until(15, "earlier-signal-explicit-choice", menu=True)
        self.press("DOWN", frames=3, settle=16)
        self.press("A", frames=3, settle=180)
        self.confirm_until(lambda s: self.task(s, "Task_HandleYesNoInput"), "original optional hatch offer")
        self.checkpoint("earlier-signal-original-offer")
        self.press("B", frames=3, settle=150)
        self.close_dialogue()
        self.unchanged(before)
        self.checkpoint("earlier-signal-declined-without-birth")
        self.travel("oldale")
        self.return_lab()
        self.open_notes()
        self.read_notes(3, "laboratory-remembers-discovery")
        self.press("B", frames=3, settle=100)
        self.emu.wait(self.free)
        self.summary()
        self.save_reload("final-signal-offline-reload")
        self.report["status"] = "completed-offline-reload"
        self.write_report()

    def save_reload(self, label="signal-offline-reload"):
        before = self.invariant()
        location = tuple(self.emu.state()[k] for k in ("group", "map", "x", "y"))
        count = self.emu.state()["saved"]
        self.emu.command("settingsdisconnect")
        self.press("START", frames=3, settle=60)
        for _ in range(16):
            state = self.emu.state()
            if state["start_menu_actions"][state["start_menu_cursor"]] == 5:
                break
            self.press("DOWN", frames=3, settle=16)
        else:
            raise ValueError("Save absent")
        self.press("A", frames=3, settle=100)
        # Once the save callback fires, stop pressing A. The native success
        # message closes automatically; extra presses could reopen the beacon.
        self.confirm_until(lambda s: s["saved"] > count, "ordinary Save write")
        self.emu.command("release")
        self.emu.wait(self.free, timeout=15, description="native Save message closing")
        self.checkpoint(label + "-saved")
        self.emu.command("disconnect")
        self.emu.command("reset")
        self.emu.advance(180)
        self.boot_continue()
        self.unchanged(before)
        self.require(tuple(self.emu.state()[k] for k in ("group", "map", "x", "y")) == location,
                     "Offline Continue changed location")
        self.checkpoint(label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=["boot", "box", "accept", "unavailable", "recover", "puzzle", "solve-cancel", "solve", "report", "replay", "pt", "en", "reload"])
    args = parser.parse_args()
    run = SignalRun(args.directory)
    try:
        run.boot_continue()
        if args.stage == "boot":
            run.family(); run.checkpoint("v7-seed-loaded")
        elif args.stage == "box": run.box_founder()
        elif args.stage == "accept": run.accept()
        elif args.stage == "unavailable": run.unavailable()
        elif args.stage == "recover": run.recover()
        elif args.stage == "puzzle": run.puzzle()
        elif args.stage == "solve-cancel": run.solve(cancel=True)
        elif args.stage == "solve": run.solve()
        elif args.stage == "report": run.report_ivo()
        elif args.stage == "replay": run.replay()
        elif args.stage in ("pt", "en"): run.language(args.stage)
        elif args.stage == "reload": run.save_reload()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
