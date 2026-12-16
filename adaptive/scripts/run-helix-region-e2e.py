"""Resumable first-region play through ordinary inputs in isolated mGBA.

Only one controller may own the session. The runner captures native state and
screenshots, never edits RAM/saves, forces the device clock or uses savestates.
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


blocked = module("region_blocked_run", "run-helix-coral-blocked-e2e.py")
checks = module("region_evidence_checks", "verify-helix-region-evidence.py")


class RegionRun(blocked.BlockedRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "region-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed, "Region report belongs to another run")
        else:
            self.report.update(suite="helix-first-native-region", checkpoints=[], status="partial")
            self.report.pop("final_state", None)
        self.prefix = "region-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def invariant(self):
        return {**super().invariant(), "research": self.emu.state()["helixRegion"]["raw"]}

    def progress(self):
        return checks.research(self.emu.state())

    def menu(self, state):
        # Closing an explanatory page must never accept a newly appeared choice.
        return super().menu(state) or self.task(state, "Task_HandleYesNoInput")

    def checkpoint(self, name, expected=None):
        super().checkpoint(name, expected)
        state = self.report["checkpoints"][-1]["state"]
        checks.research(state)
        self.blocked()
        first = next((item["state"] for item in self.report["checkpoints"]
                      if item["name"] == "region-seed-loaded"), None)
        if first is not None:
            checks.preserved_snapshot(state, first, self.manifest["helix_native_mapping"])

    def connect(self):
        before = self.invariant()
        self.emu.command("connect")
        self.emu.command("settingsconnect")
        self.emu.advance(120)
        self.require(self.invariant() == before, "Fixture reconnect changed native progression")

    def choice(self, label):
        """Capture text and stop safely at the actual native yes/no task."""
        before = self.invariant()
        for page in range(14):
            if self.task(self.emu.state(), "Task_HandleYesNoInput"):
                break
            self.checkpoint(label + "-explanation-" + str(page + 1))
            if self.task(self.emu.state(), "Task_HandleYesNoInput"):
                break
            self.require(not self.free(self.emu.state()), "Dialogue ended before its expected choice")
            self.press("A", frames=3, settle=180)
        else:
            raise TimeoutError("Research dialogue did not reach its normal confirmation")
        self.checkpoint(label)
        self.require(self.task(self.emu.state(), "Task_HandleYesNoInput"), "Research choice disappeared")
        self.require(self.invariant() == before, "Research preview changed progression")

    def save_reload(self, label="region-offline-reload"):
        # Preserve each ordinary per-map save independently; later native Saves
        # may rotate sectors and cannot stand in for earlier map persistence.
        path = self.directory / "save-checkpoints" / (label + ".sav")
        self.require(not path.exists(), "Do not replace an earlier ordinary-save checkpoint")
        super().save_reload(label)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write((self.directory / "emerald-hack.sav").read_bytes())
        self.report.setdefault("ordinary_saves", []).append({
            "label": label, "path": str(path), "sha256": checks.digest(path),
            "location": [self.emu.state()[key] for key in ("group", "map", "x", "y")],
            "research_raw": self.emu.state()["helixRegion"]["raw"],
        })
        self.write_report()

    def village(self):
        current = self.map_of(self.emu.state())
        if current == (75, 0):
            return
        if current == (75, 1):
            self.walk("HelixShelterTrail", (11, 31))
            self.walk_into_map("DOWN", (75, 0))
        elif current == (75, 2):
            self.walk("HelixResearchPost", (5, 8))
            self.walk_into_map("DOWN", (75, 1))
            self.emu.wait(self.free, description="research post exit")
            self.village()
            return
        else:
            if current == (2, 5):
                self.exit_lab()
            self.town()
            self.talk("OldaleTown", (12, 12))
            self.choice("region-entry-choice")
            self.press("A", frames=3, settle=180)
            self.emu.wait(lambda state: self.free(state) and self.map_of(state) == (75, 0),
                          description="ordinary guide travel to field village")
        self.emu.wait(self.free, description="field village controls")
        self.checkpoint("region-village-arrived")

    def trail(self):
        if self.map_of(self.emu.state()) == (75, 1):
            return
        if self.map_of(self.emu.state()) == (75, 2):
            self.walk("HelixResearchPost", (5, 8))
            self.walk_into_map("DOWN", (75, 1))
            self.emu.wait(self.free, description="research post exit")
            self.checkpoint("region-trail-arrived")
            return
        self.village()
        self.walk("HelixFieldVillage", (15, 0))
        self.walk_into_map("UP", (75, 1))
        self.emu.wait(self.free, description="research trail controls")
        self.checkpoint("region-trail-arrived")

    def post(self):
        if self.map_of(self.emu.state()) == (75, 2):
            return
        self.trail()
        self.walk("HelixShelterTrail", (11, 5))
        self.walk_into_map("UP", (75, 2))
        self.emu.wait(self.free, description="research post controls")
        self.checkpoint("region-post-arrived")

    def laboratory(self):
        self.village()
        self.talk("HelixFieldVillage", (15, 24), "LEFT")
        self.choice("region-return-choice")
        self.press("A", frames=3, settle=180)
        self.emu.wait(lambda state: self.free(state) and self.map_of(state) == (0, 10),
                      description="ordinary guide return to Oldale")
        self.checkpoint("region-oldale-returned")
        self.return_lab()
        self.checkpoint("region-laboratory-returned")

    def return_lab(self):
        """Stop at the ordinary doorway arrival even if its choice was brief."""
        before = self.invariant()
        self.go_lab()
        self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == (2, 0),
                     "Laboratory return must start in the original entrance house")
        self.talk("OldaleTown_House1", (2, 3))

        def arrived(state):
            return (self.map_of(state) == (2, 5) and (state.get("x"), state.get("y")) == (6, 10)
                    and self.free(state))

        for attempt in range(19):
            state = self.emu.state()
            self.require(self.map_of(state) in ((2, 0), (2, 5)),
                         "Laboratory doorway reached an unexpected map")
            if self.map_of(state) == (2, 5):
                self.require((state.get("x"), state.get("y")) == (6, 10),
                             "Laboratory doorway reached an unexpected position")
                self.emu.wait(arrived, timeout=12, description="ordinary laboratory doorway arrival")
                break
            if self.task(state, "Task_HandleYesNoInput"):
                self.press("A", frames=3, settle=180)
                self.emu.wait(arrived, timeout=12, description="confirmed laboratory doorway arrival")
                break
            self.require(not self.free(state), "Laboratory doorway dialogue ended without entering")
            if attempt == 18:
                raise TimeoutError("Laboratory doorway did not reach its confirmation or ordinary arrival")
            self.press("A", frames=3, settle=180)
        self.require(arrived(self.emu.state()), "Laboratory return did not reach its normal entrance")
        self.require(self.invariant() == before, "Laboratory return changed identity or progression")
        self.checkpoint("lab-return-preserved")

    def explain(self, label):
        before = self.invariant()
        for page in range(12):
            if self.free(self.emu.state()):
                break
            self.require(not self.menu(self.emu.state()), "Unexpected choice in read-only explanation")
            self.checkpoint(label + "-page-" + str(page + 1))
            if self.free(self.emu.state()):
                break
            self.require(not self.menu(self.emu.state()), "Choice appeared during explanation capture")
            self.press("A", frames=3, settle=180)
        else:
            raise TimeoutError("Research explanation did not release native controls")
        self.require(self.invariant() == before, "Reading an explanation changed gameplay")
        self.checkpoint(label + "-unchanged")

    def explore(self, name):
        self.require(name in checks.MAPS, "Unknown exploration map")
        getattr(self, name)()
        native_name, corners = {
            "village": ("HelixFieldVillage", ((2, 2), (29, 2), (2, 25), (29, 25))),
            "trail": ("HelixShelterTrail", ((2, 2), (21, 2), (2, 29), (21, 29))),
            "post": ("HelixResearchPost", ((1, 3), (10, 3), (1, 8), (10, 8))),
        }[name]
        before = self.invariant()
        for index, point in enumerate(corners, 1):
            self.walk(native_name, point)
            self.checkpoint(name + "-perimeter-" + str(index))
        for edge, point, direction in (("west", corners[0], "LEFT"), ("east", corners[1], "RIGHT")):
            self.walk(native_name, point)
            self.press(direction, frames=8, settle=90)
            self.require(self.map_of(self.emu.state()) == checks.MAPS[name]
                         and (self.emu.state()["x"], self.emu.state()["y"]) == point,
                         "Boundary collision did not keep the player on the map")
            self.checkpoint(name + "-collision-" + edge)
        self.require(self.invariant() == before, "Perimeter traversal changed native gameplay")
        if name == "village":
            for label, point in (("village-resident", (5, 11)), ("village-sign-south", (18, 24)),
                                 ("village-sign-north", (18, 4))):
                self.talk(native_name, point)
                self.explain(label)
        self.checkpoint(name + "-explored")

    def care(self):
        self.village()
        before = self.invariant()
        for cancel in (True, False):
            self.talk("HelixFieldVillage", (7, 19))
            self.choice("village-care-cancel-choice" if cancel else "village-care-retry-choice")
            self.press("B" if cancel else "A", frames=3, settle=180)
            self.close_dialogue()
            if cancel:
                self.require(self.invariant() == before, "Cancelled village care changed gameplay")
            else:
                self.require(checks.retained_facts(self.emu.state()) == checks.retained_facts(
                    self.report["checkpoints"][0]["state"]), "Village care changed identity or progression")
                self.require(all(mon["hp"] == mon["max_hp"] for mon in self.emu.state()["companion"]["party"]),
                             "Village care did not heal the party")
            self.checkpoint("village-care-cancelled" if cancel else "village-care-completed")

    def offer(self, cancel=False, label="research"):
        self.post()
        before = self.invariant()
        self.require(self.progress() == 0, "Initial research offer requires untouched notes")
        self.talk("HelixResearchPost", (6, 4))
        self.choice(label + ("-offer-cancel-choice" if cancel else "-offer-retry-choice"))
        self.press("B" if cancel else "A", frames=3, settle=180)
        self.close_dialogue()
        self.require(self.progress() == (0 if cancel else 1), "Research offer was not committed as chosen")
        if cancel:
            self.require(self.invariant() == before, "Cancelled research changed native gameplay")
        self.checkpoint(label + ("-offer-cancelled" if cancel else "-started"))

    def observation(self, kind, cancel=None):
        self.require(kind in ("shelter", "exposure"), "Unknown observation")
        self.trail()
        before = self.invariant()
        previous = self.progress()
        bit = 2 if kind == "shelter" else 4
        self.require(previous & 1 and not previous & bit, "Observation already recorded or not started")
        position, facing = ((5, 22), "DOWN") if kind == "shelter" else ((17, 8), "UP")
        self.talk("HelixShelterTrail", position, facing)
        label = kind + ("-cancel-" + cancel if cancel else "-retry")
        self.choice(label + "-try-choice")
        self.press("B" if cancel == "try" else "A", frames=3, settle=180)
        if cancel != "try":
            self.choice(label + "-record-choice")
            self.press("B" if cancel == "record" else "A", frames=3, settle=180)
        self.close_dialogue()
        self.require(self.progress() == (previous if cancel else previous | bit),
                     "Observation cancellation/commit differs")
        if cancel:
            self.require(self.invariant() == before, "Cancelled observation changed progression")
        self.checkpoint(kind + ("-cancelled-" + cancel if cancel else "-recorded"))

    def compare(self, decision):
        self.require(decision in ("wrong", "cancel", "commit"), "Unknown comparison decision")
        self.post()
        before = self.invariant()
        self.require(self.progress() == 7, "Comparison requires both retained observations")
        self.talk("HelixResearchPost", (6, 4))
        self.choice("compare-" + decision + "-answer-choice")
        if decision == "wrong":
            self.press("DOWN", frames=3, settle=30)
            self.press("A", frames=3, settle=180)
        else:
            self.press("A", frames=3, settle=180)
            self.choice("compare-" + decision + "-record-choice")
            self.press("B" if decision == "cancel" else "A", frames=3, settle=180)
        self.checkpoint("compare-" + decision + "-feedback")
        self.close_dialogue()
        self.require(self.progress() == (15 if decision == "commit" else 7),
                     "Comparison result differs from chosen action")
        if decision != "commit":
            self.require(self.invariant() == before, "Uncommitted comparison changed native gameplay")
        self.checkpoint("research-completed" if decision == "commit" else "compare-" + decision + "-unchanged")

    def replay(self, label="research"):
        self.require(self.progress() == 15, "Replay requires completed research")
        before = self.invariant()
        self.post()
        self.talk("HelixResearchPost", (6, 4))
        self.checkpoint(label + "-guide-replayed")
        self.close_dialogue()
        self.require(self.invariant() == before, "Guide replay changed completed research or companions")
        self.trail()
        for kind, point, direction in (("shelter", (5, 22), "DOWN"), ("exposure", (17, 8), "UP")):
            self.talk("HelixShelterTrail", point, direction)
            self.checkpoint(("" if label == "research" else label + "-") + kind + "-replayed")
            self.close_dialogue()
            self.require(self.invariant() == before, "Observation replay changed completed research or companions")
        self.checkpoint(label + "-replay-unchanged")

    def finish(self):
        self.require(self.free(self.emu.state()), "Finish requires native field controls")
        self.require(self.progress() == 15, "Research has not been completed")
        self.blocked()
        self.report.update(status="passed-state-assertions", visual_review="pending", final_state=self.emu.state())
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "capture", "connect", "pt", "en", "reload", "village", "trail", "post", "lab",
                                         "explore-village", "explore-trail", "explore-post", "care",
                                         "offer-cancel", "offer", "shelter-cancel-try", "shelter-cancel-record", "shelter",
                                         "exposure-cancel-try", "exposure-cancel-record", "exposure",
                                         "compare-wrong", "compare-cancel", "compare", "replay",
                                         "blocked", "sheet", "summary", "box", "unbox", "finish"))
    parser.add_argument("--label", default="region")
    args = parser.parse_args()
    run = RegionRun(args.directory)
    try:
        run.boot_continue()
        if args.stage == "boot":
            run.require(run.progress() == 0, "Copied seed already has regional research")
            run.checkpoint("region-seed-loaded")
        elif args.stage == "capture": run.checkpoint(args.label)
        elif args.stage == "connect": run.connect()
        elif args.stage in ("pt", "en"): run.language(args.stage)
        elif args.stage == "reload": run.save_reload(args.label)
        elif args.stage == "village": run.village()
        elif args.stage == "trail": run.trail()
        elif args.stage == "post": run.post()
        elif args.stage == "lab": run.laboratory()
        elif args.stage.startswith("explore-"): run.explore(args.stage.split("-")[1])
        elif args.stage == "care": run.care()
        elif args.stage in ("offer", "offer-cancel"):
            run.offer(cancel=args.stage == "offer-cancel", label="research" if args.label == "region" else args.label)
        elif args.stage.startswith(("shelter", "exposure")):
            parts = args.stage.split("-")
            run.observation(parts[0], parts[2] if len(parts) == 3 else None)
        elif args.stage.startswith("compare"):
            run.compare(args.stage.split("-")[-1] if "-" in args.stage else "commit")
        elif args.stage == "replay": run.replay(label="research" if args.label == "region" else args.label)
        elif args.stage == "blocked": run.locked_preview(args.label)
        elif args.stage == "sheet": run.sheet(args.label)
        elif args.stage == "summary": run.summary()
        elif args.stage == "box": run.box_founder()
        elif args.stage == "unbox": run.unbox_founder()
        elif args.stage == "finish": run.finish()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
