"""Verify Aurora startup and an existing companion save in isolated real mGBA.

uv run --with pillow==11.3.0 python scripts/run-presentation-e2e.py \
  artifacts/e2e/<run> --save-reload

Load that run's bootstrap first. Uses only ordinary inputs, reset, screenshots,
and read-only state; never changes the source seed or its companion report.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path

from PIL import Image, ImageChops

_spec = importlib.util.spec_from_file_location("companion_e2e", Path(__file__).with_name("run-companion-e2e.py"))
assert _spec and _spec.loader
_companion = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_companion)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PresentationRun(_companion.CompanionRun):
    def __init__(self, directory: Path, source_report: Path | None = None):
        super().__init__(directory)
        self.report_path = self.directory / "presentation-report.json"
        if self.report_path.exists():
            raise ValueError("Presentation evidence already exists; preserve it before another run")
        self.prefix = datetime.now(timezone.utc).strftime("presentation-%Y%m%dT%H%M%S")
        self.reference_path = source_report or self.seed_path.parent / "companion-report.json"
        self.reference_hash = digest(self.reference_path)
        reference = json.loads(self.reference_path.read_text())
        self.require(reference.get("status") == "passed_state_assertions", "Source companion run must have passed")
        self.require(reference["saved_file"]["sha256"] == self.seed["sha256"], "Reference must describe source seed")
        self.expected = reference["final_state"]
        self.native_identity = reference["native_identity"]
        self.identity = reference["individual"]
        self.expected_mon = self.companions(self.expected)[0]
        self.report.update(suite="aurora-presentation", status="running", checkpoints=[], milestones={},
                           native_identity=self.native_identity, individual=self.identity,
                           reference_report={"path": str(self.reference_path), "sha256": self.reference_hash},
                           visual_review="pending root inspection of actual mGBA screenshots")

    def callback(self, state: dict, name: str) -> bool:
        return (state.get("callback2", 0) & ~1) == self.symbol(name)

    def phase(self, state: dict, value: int) -> bool:
        return self.callback(state, "MainCB2_AuroraTitle") and state.get("presentation", {}).get("phase") == value

    def wait_title(self):
        return self.emu.wait(lambda s: self.phase(s, 2), timeout=12, description="settled Aurora title")

    def assert_saved_state(self):
        state = self.emu.state()
        self.require(self.free(state), "Continue must load the actual unlocked overworld")
        mon = self.assert_companion(state, location="party")
        for key in ("experience", "level", "hp", "max_hp", "moves", "pp"):
            self.require(mon[key] == self.expected_mon[key], f"Source native {key} changed")
        for key in ("group", "map", "x", "y", "quest", "motivation"):
            self.require(state[key] == self.expected[key], f"Source saved {key} changed")
        self.require(self.companion(state)["investigation"] == self.companion(self.expected)["investigation"],
                     "Saved investigation changed")

    def capture_pulse(self):
        shots = []
        for label, target in (("bright", 64), ("dim", 192)):
            self.emu.wait(lambda s: self.phase(s, 2) and target - 4 <= s["presentation"]["frame"] % 256 <= target + 4,
                          timeout=8, description=f"{label} cyan pulse")
            shots.append(self.checkpoint(f"cyan-pulse-{label}"))
        bright, dim = [Image.open(item["screenshot"]).convert("RGB") for item in shots]
        self.require(bright.size == dim.size == (240, 160), "Unexpected mGBA capture dimensions")
        changed = sum(pixel != (0, 0, 0) for pixel in ImageChops.difference(bright, dim).getdata())
        gain = sum(sum(a) - sum(b) for a, b in zip(bright.getdata(), dim.getdata()))
        self.require(0 < changed < 240 * 160 // 5 and gain > 0, "No bounded cyan bright/dim pixel change")
        self.report["pulse_pixels"] = {"changed": changed, "summed_rgb_brightening": gain,
                                       "checkpoints": [item["name"] for item in shots]}

    def start_to_menu(self, name: str):
        self.press("START", frames=1, settle=0)
        self.emu.wait(lambda s: self.callback(s, "CB2_MainMenu"), timeout=8, description="ordinary main menu")
        self.emu.advance(90)
        self.require(self.callback(self.emu.state(), "CB2_MainMenu"), "Start left the normal menu unexpectedly")
        self.checkpoint(name)

    def summary_front(self):
        self.require(self.assert_companion(location="party")["slot"] == 0, "Summary fixture requires Lumifin leading")
        self.press("START", settle=60)
        for _ in range(12):
            state = self.emu.state()
            actions, cursor = state.get("start_menu_actions", []), state.get("start_menu_cursor", -1)
            self.require(0 <= cursor < len(actions) and 1 in actions, "Missing normal Pokemon menu")
            if actions[cursor] == 1:
                break
            self.press("DOWN", settle=12)
        else:
            raise AssertionError("Could not select Pokemon menu")
        self.press("A", settle=100)
        self.emu.wait(lambda s: self.task(s, "Task_HandleChooseMonInput"), description="party selection")
        self.press("A", settle=30)
        self.emu.wait(lambda s: self.task(s, "Task_HandleSelectionMenuInput"), description="party Summary option")
        self.press("A", settle=180)
        self.require(not self.overworld(self.emu.state()) and not self.callback(self.emu.state(), "CB2_UpdatePartyMenu"),
                     "Summary did not open")
        self.checkpoint("saved-lumifin-native-front-summary")
        for _ in range(5):
            if self.free(self.emu.state()):
                break
            self.press("B", settle=75)
        self.assert_saved_state()

    def run(self, *, save_reload: bool = False) -> int:
        try:
            self.require("gAuroraTitlePhase" in self.symbols, "Matching build lacks presentation symbols")
            self.emu.advance(12)
            self.emu.command("disconnect")
            if not self.phase(self.emu.state(), 2):
                self.emu.command("reset")
            self.wait_title()
            self.checkpoint("aurora-title-settled")
            for dismiss in ("A", "B", "SELECT"):
                self.press("SELECT", settle=18)
                self.require(self.phase(self.emu.state(), 3), "Select did not open credits")
                self.checkpoint(f"credits-before-{dismiss.lower()}-dismiss")
                self.press(dismiss, settle=18)
                self.require(self.phase(self.emu.state(), 2), f"{dismiss} did not dismiss credits")
            self.capture_pulse()
            self.emu.command("reset")
            self.emu.advance(60)
            self.require(self.callback(self.emu.state(), "CB2_InitCopyrightScreenAfterBootup"), "Original copyright missing")
            self.checkpoint("original-copyright-preserved")
            self.emu.wait(lambda s: self.phase(s, 1), timeout=8, description="early beacon aperture")
            shot = self.checkpoint("beacon-aperture-early")
            self.require(self.phase(shot["state"], 1), "Aperture capture missed reveal")
            self.require(self.phase(self.emu.state(), 1), "Start skip must begin during reveal")
            self.start_to_menu("start-skips-reveal-to-menu")
            self.emu.command("reset")
            self.wait_title()
            self.checkpoint("aurora-title-after-reset")
            self.start_to_menu("start-opens-ordinary-menu")
            self.boot_continue()
            self.assert_saved_state()
            self.checkpoint("same-companion-and-quest-continued-offline")
            if save_reload:
                self.save_and_reload()
                self.assert_saved_state()
            self.summary_front()
            self.report["status"] = "passed_state_assertions"
        except Exception as error:
            self.report.update(status="failed", error=f"{type(error).__name__}: {error}")
            try:
                self.checkpoint("failure")
            except Exception as capture_error:
                self.report["capture_error"] = str(capture_error)
        finally:
            self.report["final_state"] = self.emu.state()
            try:
                self.emu.command("release")
            except Exception as error:
                self.report.update(status="failed", release_error=str(error))
            unchanged = digest(self.seed_path) == self.seed["sha256"] and digest(self.reference_path) == self.reference_hash
            self.report["source_evidence_unchanged"] = unchanged
            if not unchanged:
                self.report.update(status="failed", error="Source seed or companion report changed")
            self.report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
            self.write_report()
            print(f"{self.report['status']}: {self.report_path}", flush=True)
        return int(self.report["status"] != "passed_state_assertions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source-report", type=Path)
    parser.add_argument("--save-reload", action="store_true")
    args = parser.parse_args()
    raise SystemExit(PresentationRun(args.directory, args.source_report).run(save_reload=args.save_reload))
