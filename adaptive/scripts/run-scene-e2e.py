"""Play the Ivo scene through ordinary inputs and verify an in-game save reload.

Prepare a disposable run with prepare-e2e.py and load its bridge-bootstrap.lua
in that mGBA process. Then run:
    bash scripts/python-local.sh scripts/run-scene-e2e.py artifacts/e2e/<run>

The default seed is the existing male-player baseline save in the first-floor
house at (8,7), before setting the clock. --scene-only instead accepts a normal
in-game save in Littleroot at (14,18), immediately before first meeting Ivo.
The source seed is never modified. This runner saves only the disposable copy.
It does not load emulator save states, patch RAM, or certify screenshot visuals.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from e2e_client import Emulator

ROOT = Path(__file__).resolve().parents[1]
HOUSE_1F = (1, 0)
HOUSE_2F = (1, 1)
LITTLEROOT = (0, 9)
SAVE_MENU_ACTION = 5  # MENU_ACTION_SAVE in game/src/start_menu.c.


class SceneRun:
    def __init__(self, directory: Path, scene_only: bool):
        self.directory = directory.resolve()
        if not self.directory.is_relative_to(ROOT / "artifacts/e2e"):
            raise ValueError("Use a disposable directory created by prepare-e2e.py")
        self.manifest = json.loads((self.directory / "build.json").read_text())
        self.seed = json.loads((self.directory / "seed.json").read_text())
        launch = json.loads((self.directory / "run.json").read_text())
        if launch.get("mode") != "fixture":
            raise ValueError("This deterministic scene run requires fixture companion mode")
        if launch.get("rom_sha256") != self.manifest["rom_sha256"]:
            raise ValueError("Run and build ROM identities differ")
        self.symbols = self.manifest["symbols"]
        self.emu = Emulator(self.directory)
        self.scene_only = scene_only
        self.prefix = datetime.now(timezone.utc).strftime("auto-%Y%m%dT%H%M%S")
        self.report_path = self.directory / f"{self.prefix}-report.json"
        self.report = {
            "status": "running", "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "rom_sha256": self.manifest["rom_sha256"],
            "source_identity_sha256": self.manifest.get("source_identity_sha256"),
            "seed": self.seed, "scene_only": scene_only,
            "mode": "fixture", "input_method": "ordinary GBA buttons only",
            "visual_review": "required; screenshots are evidence, not automated visual assertions",
            "checkpoints": [],
        }
        self.write_report()

    def write_report(self):
        self.report_path.write_text(json.dumps(self.report, indent=2) + "\n")

    def symbol(self, name):
        return self.symbols[name] & ~1

    def task(self, state, name):
        return self.symbol(name) in [address & ~1 for address in state.get("tasks", [])]

    def overworld(self, state):
        return state.get("callback2", 0) & ~1 == self.symbol("CB2_Overworld")

    def free(self, state):
        return self.overworld(state) and state.get("locked") == 0 and state.get("script") == 0

    @staticmethod
    def map_of(state):
        return state.get("group"), state.get("map")

    def require(self, condition, message):
        if not condition:
            raise AssertionError(f"{message}: {self.emu.state()}")

    def checkpoint(self, name, expected=None):
        state = self.emu.state()
        for key, value in (expected or {}).items():
            self.require(state.get(key) == value, f"{name}: expected {key}={value}")
        capture_name = f"{self.prefix}-{len(self.report['checkpoints']) + 1:02}-{name}"
        state = self.emu.capture(capture_name)
        screenshot = self.directory / "screenshots" / f"{capture_name}.png"
        self.require(screenshot.is_file(), f"Screenshot was not written: {screenshot}")
        self.report["checkpoints"].append({
            "name": name, "asserted": expected or {}, "state": state,
            "screenshot": str(screenshot),
            "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        })
        self.write_report()
        print(f"PASS {name}: quest={state['quest']} motivation={state['motivation']} "
              f"result={state['result']} map={self.map_of(state)} xy={state['x'], state['y']}", flush=True)

    def press(self, key, frames=8, settle=24):
        self.emu.press(key, frames)
        return self.emu.advance(settle) if settle else self.emu.state()

    def confirm_until(self, predicate, description, limit=40):
        """A remains held through text reveal; fresh presses advance pages."""
        for _ in range(limit):
            state = self.emu.state()
            if predicate(state):
                return state
            self.press("A", 60)
        raise TimeoutError(f"No {description} after {limit} confirmations: {self.emu.state()}")

    def close_dialogue(self):
        return self.confirm_until(self.free, "unlocked overworld", limit=40)

    def boot_continue(self):
        # Map/save coordinates can already be readable on the title screen.
        # Only the actual main callback proves that Continue loaded the world.
        if self.free(self.emu.state()):
            return self.emu.state()
        self.press("START", settle=60)
        self.confirm_until(lambda state: self.overworld(state), "Continue loading the overworld", limit=16)
        return self.emu.wait(self.free, timeout=12, description="overworld fade-in complete")

    def walk_axis(self, axis, target, expected_map):
        blocked = 0
        for _ in range(70):
            state = self.emu.state()
            self.require(self.map_of(state) == expected_map, "Unexpected map while walking")
            self.require(self.free(state), "Controls locked while walking")
            current = state[axis]
            if current == target:
                return
            key = ("RIGHT" if current < target else "LEFT") if axis == "x" else (
                "DOWN" if current < target else "UP")
            after = self.press(key)
            blocked = blocked + 1 if after.get(axis) == current and self.free(after) else 0
            if blocked >= 4:
                raise TimeoutError(f"Path obstructed while walking {axis} to {target}: {after}")
        raise TimeoutError(f"Could not walk {axis} to {target}; path obstructed: {self.emu.state()}")

    def walk_to(self, x, y, expected_map):
        self.walk_axis("x", x, expected_map)
        self.walk_axis("y", y, expected_map)

    def walk_into_map(self, direction, expected_map, limit=14):
        for _ in range(limit):
            state = self.emu.state()
            if self.map_of(state) == expected_map and self.overworld(state):
                return state
            if not state.get("locked"):
                self.press(direction)
            else:
                self.emu.advance(30)
        raise TimeoutError(f"No warp into {expected_map}: {self.emu.state()}")

    def baseline_intro(self):
        state = self.emu.state()
        self.require(self.map_of(state) == HOUSE_1F and (state["x"], state["y"]) == (8, 7),
                     "Baseline seed must be the male player's first-floor (8,7) arrival save")
        self.checkpoint("baseline-loaded", {"quest": 0, "motivation": 0})
        self.press("DOWN", 24)  # Mom's ordinary reminder to set the clock.
        self.close_dialogue()
        self.walk_axis("y", 3, HOUSE_1F)
        self.walk_into_map("UP", HOUSE_2F)
        self.emu.wait(self.free, description="upstairs arrival")
        self.walk_to(5, 2, HOUSE_2F)
        self.press("UP")
        self.press("A")
        self.confirm_until(lambda state: self.task(state, "Task_SetClock_HandleInput"),
                           "wall-clock input task")
        self.checkpoint("clock-input")
        self.press("A")
        self.emu.wait(lambda state: self.task(state, "Task_SetClock_HandleConfirmInput"),
                      description="clock confirmation menu")
        self.press("UP")  # The original clock asks with No selected by default.
        self.press("A")
        self.emu.wait(self.overworld, timeout=12, description="return from clock")
        self.close_dialogue()
        self.walk_to(7, 2, HOUSE_2F)
        self.walk_into_map("UP", HOUSE_1F)
        self.emu.advance(90)  # Let Mom's automatic TV scene take control.
        self.close_dialogue()
        self.checkpoint("original-intro-complete", {"quest": 0, "motivation": 0})
        self.walk_axis("x", 8, HOUSE_1F)
        self.walk_axis("y", 7, HOUSE_1F)
        self.walk_into_map("DOWN", LITTLEROOT)
        self.emu.wait(self.free, description="Littleroot arrival")
        self.walk_to(13, 18, LITTLEROOT)
        self.walk_to(14, 18, LITTLEROOT)

    def first_meeting(self):
        self.require(self.map_of(self.emu.state()) == LITTLEROOT, "Scene seed must be in Littleroot")
        self.require(self.free(self.emu.state()), "Scene seed must have free overworld controls")
        self.checkpoint("before-ivo", {"quest": 0, "motivation": 0, "x": 14, "y": 18})
        self.press("UP")
        self.press("A")
        self.emu.advance(90)
        self.checkpoint("ivo-introduction", {"quest": 0, "motivation": 0})
        self.confirm_until(lambda state: self.task(state, "Task_HandleScrollingMultichoiceInput"),
                           "Ivo's two-choice menu")
        self.checkpoint("motivation-choice", {"quest": 0, "motivation": 0})
        self.press("DOWN")
        self.press("A")
        self.emu.wait(lambda state: state.get("quest") == 1 and state.get("motivation") == 2,
                      description="authored motivation and quest assignment")
        self.checkpoint("help-selected", {"quest": 1, "motivation": 2})
        self.confirm_until(lambda state: state.get("request", 0) >= 1 and state.get("result") != 0,
                           "first bridge result")
        self.require(self.emu.state()["result"] == 1, "Fixture response must be received by ROM")
        self.emu.advance(120)
        self.checkpoint("fixture-response", {"quest": 1, "motivation": 2, "result": 1})
        self.close_dialogue()

    def find_and_report(self):
        self.walk_to(13, 12, LITTLEROOT)
        self.walk_to(14, 12, LITTLEROOT)
        self.press("RIGHT")
        self.checkpoint("beacon-visible", {"quest": 1, "x": 14, "y": 12})
        self.press("A")
        self.emu.advance(120)
        self.checkpoint("beacon-dialogue", {"quest": 1})
        self.confirm_until(lambda state: state.get("quest") == 2, "finding the clue")
        self.checkpoint("clue-found", {"quest": 2, "motivation": 2})
        self.close_dialogue()
        self.walk_to(13, 18, LITTLEROOT)
        self.walk_to(14, 18, LITTLEROOT)
        self.press("UP")
        before = self.emu.state()["request"]
        self.press("A")
        self.confirm_until(lambda state: state.get("quest") == 3, "reporting clue to Ivo")
        self.emu.advance(120)
        self.checkpoint("ivo-remembers-help", {"quest": 3, "motivation": 2})
        self.confirm_until(lambda state: state.get("request", 0) > before and state.get("result") != 0,
                           "return conversation bridge response")
        self.require(self.emu.state()["result"] == 1, "Return fixture response must be received")
        self.checkpoint("return-response", {"quest": 3, "motivation": 2, "result": 1})
        self.close_dialogue()

    def save_and_reload(self):
        saved_before = self.emu.state()["saved"]
        self.press("START", settle=60)
        state = self.emu.state()
        self.require(state.get("locked") == 1 and SAVE_MENU_ACTION in state.get("start_menu_actions", []),
                     "Ordinary start menu must contain Save")
        for _ in range(16):
            state = self.emu.state()
            actions = state["start_menu_actions"]
            cursor = state["start_menu_cursor"]
            self.require(0 <= cursor < len(actions), "Invalid start-menu cursor")
            if actions[cursor] == SAVE_MENU_ACTION:
                break
            self.press("DOWN", settle=12)
        else:
            raise AssertionError("Could not select Save in ordinary start menu")
        self.checkpoint("save-menu")
        self.press("A")
        self.confirm_until(lambda state: state.get("saved", 0) > saved_before and self.free(state),
                           "in-game save completing and returning controls", limit=30)
        self.checkpoint("saved", {"quest": 3, "motivation": 2})
        save = self.directory / "emerald-hack.sav"
        self.require(save.is_file(), "Emulator did not write an ordinary .sav")
        self.report["saved_file"] = {
            "path": str(save), "bytes": save.stat().st_size,
            "sha256": hashlib.sha256(save.read_bytes()).hexdigest(),
        }
        self.emu.command("reset")
        self.emu.advance(180)
        self.boot_continue()
        self.checkpoint("reload-persisted", {"quest": 3, "motivation": 2, "x": 14, "y": 18})
        self.press("UP")
        self.press("A")
        self.emu.advance(120)
        self.checkpoint("memory-after-reload", {"quest": 3, "motivation": 2, "locked": 1})
        self.close_dialogue()
        self.require(self.free(self.emu.state()), "Reloaded scene must leave movement available")

    def run(self):
        try:
            initial = self.emu.state()
            self.require(all(key in initial for key in ("callback2", "tasks", "start_menu_cursor", "start_menu_actions")),
                         "Reload bridge-bootstrap.lua with the current E2E controller before running")
            self.emu.advance(12)  # Reject a stale state.json from a stopped process.
            self.boot_continue()
            if not self.scene_only:
                self.baseline_intro()
            self.first_meeting()
            self.find_and_report()
            self.save_and_reload()
            self.report["status"] = "passed_state_assertions"
            self.report["final_state"] = self.emu.state()
            return 0
        except Exception as error:
            self.report["status"] = "failed"
            self.report["error"] = f"{type(error).__name__}: {error}"
            self.report["final_state"] = self.emu.state()
            try:
                self.emu.capture(f"{self.prefix}-failure")
            except Exception as capture_error:
                self.report["failure_capture_error"] = str(capture_error)
            print(self.report["error"], flush=True)
            return 1
        finally:
            try:
                self.emu.command("release")
            except Exception as release_error:
                self.report["release_error"] = str(release_error)
            self.report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
            self.write_report()
            print(f"Report: {self.report_path}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path, help="Disposable run created by prepare-e2e.py")
    parser.add_argument("--scene-only", action="store_true", help="Seed is an ordinary save at Ivo (14,18), quest/motivation zero")
    args = parser.parse_args()
    return SceneRun(args.directory, args.scene_only).run()


if __name__ == "__main__":
    raise SystemExit(main())
