"""Exercise Lumifin hatch, inspection, normal save/reload and offline inspection.

Prepare a disposable fixture session from the preserved completed-scene save:
    uv run python scripts/prepare-e2e.py --seed \
      artifacts/e2e/20260920T045412398213Z/emerald-hack.sav
Load that run's bridge-bootstrap.lua into its mGBA Scripting window, then:
    uv run python scripts/run-lifecycle-e2e.py artifacts/e2e/<run>

The seed must have quest 3, motivation 2, and no existing individual. The runner
uses ordinary GBA inputs and read-only observations, never save states or RAM
patches. --offline-hatch exercises initial disconnected adoption in a separate
disposable run; the default exercises actual companion delivery first. Both
paths save through the ordinary menu, reset, Continue, and inspect offline.
--cancel-hatch presses B while the art request is pending and checks that the
committed individual remains available for cached inspection and normal saving.
Screenshots still require visual review before a complete pass can be claimed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import zlib

from e2e_client import Emulator

ROOT = Path(__file__).resolve().parents[1]
LITTLEROOT = (0, 9)
SAVE_MENU_ACTION = 5
INDIVIDUAL_ID = "52e2b3deffe5fb017a34a2d1"
IDENTITY_FIELDS = ("individual_id", "genome", "asset_sha256", "capsule_crc", "metadata_crc")

# Keep the existing, emulator-tested navigation and menu primitives in one place.
_spec = importlib.util.spec_from_file_location("scene_e2e", Path(__file__).with_name("run-scene-e2e.py"))
assert _spec and _spec.loader
_scene = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_scene)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LifecycleRun(_scene.SceneRun):
    def __init__(self, directory: Path, offline_hatch: bool, cancel_hatch: bool = False):
        self.directory = directory.resolve()
        if not self.directory.is_relative_to(ROOT / "artifacts/e2e"):
            raise ValueError("Use a disposable directory created by prepare-e2e.py")
        self.manifest = json.loads((self.directory / "build.json").read_text())
        self.seed = json.loads((self.directory / "seed.json").read_text())
        launch = json.loads((self.directory / "run.json").read_text())
        if launch.get("mode") != "fixture":
            raise ValueError("This deterministic lifecycle run requires fixture mode")
        if launch.get("rom_sha256") != self.manifest["rom_sha256"]:
            raise ValueError("Run and build ROM identities differ")
        self.seed_path = Path(self.seed["path"]).resolve()
        if self.seed_path.is_relative_to(self.directory):
            raise ValueError("The source seed must be separate from this disposable run")
        if sha256(self.seed_path) != self.seed["sha256"]:
            raise ValueError("The source seed no longer matches its recorded identity")
        self.symbols = self.manifest["symbols"]
        self.emu = Emulator(self.directory)
        self.offline_hatch = offline_hatch
        self.cancel_hatch = cancel_hatch
        self.prefix = datetime.now(timezone.utc).strftime("lifecycle-%Y%m%dT%H%M%S")
        self.report_path = self.directory / f"{self.prefix}-report.json"
        self.report = {
            "suite": "individual-lifecycle", "status": "running",
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "rom_sha256": self.manifest["rom_sha256"],
            "elf_sha256": self.manifest.get("elf_sha256"),
            "source_identity_sha256": self.manifest.get("source_identity_sha256"),
            "seed": self.seed, "mode": "fixture", "offline_hatch": offline_hatch,
            "cancel_hatch": cancel_hatch,
            "input_method": "ordinary GBA buttons only",
            "visual_review": "required; screenshots are evidence, not automated visual assertions",
            "checkpoints": [],
        }
        self.identity: dict | None = None
        self.write_report()

    @staticmethod
    def individual(state: dict) -> dict:
        return state.get("individual", {})

    def assert_identity(self, state: dict | None = None):
        state = self.emu.state() if state is None else state
        individual = self.individual(state)
        self.require(individual.get("valid") is True, "Expected a valid saved individual")
        self.require(self.identity is not None, "Hatch identity has not been recorded")
        for field in IDENTITY_FIELDS:
            self.require(individual.get(field) == self.identity[field],
                         f"Individual identity changed: {field}")

    def approach_beacon(self):
        self.walk_to(13, 12, LITTLEROOT)
        self.walk_to(14, 12, LITTLEROOT)
        self.press("RIGHT")

    def open_choice(self):
        self.press("A")
        self.confirm_until(lambda state: self.task(state, "Task_HandleYesNoInput"),
                           "Lumifin yes/no menu", limit=12)

    def decline_hatch(self):
        before = self.individual(self.emu.state())["request"]
        self.open_choice()
        self.checkpoint("hatch-choice", {"quest": 3, "motivation": 2})
        self.press("B")
        self.close_dialogue()
        individual = self.individual(self.emu.state())
        self.require(individual.get("valid") is False, "Declining hatch created an individual")
        self.require(individual["request"] == before, "Declining hatch sent a request")
        self.checkpoint("hatch-declined")

    def wait_for_viewer(self):
        # Party admission now has authored directions to read before the
        # portrait. Holding A advances text but creates only one new-key edge;
        # stop as soon as the viewer is observed so it stays open for capture.
        self.confirm_until(lambda state: self.individual(state).get("viewer") is True,
                           "individual artwork viewer", limit=24)
        self.emu.advance(60)

    def close_viewer(self):
        self.require(self.individual(self.emu.state()).get("viewer") is True,
                     "Artwork viewer must be open before closing")
        self.press("B")
        self.close_dialogue()
        self.require(self.individual(self.emu.state()).get("viewer") is False,
                     "Artwork viewer remained open")

    def hatch(self):
        if self.offline_hatch:
            self.emu.command("disconnect")
        else:
            self.emu.command("connect")
            self.emu.advance(60)
        before = self.individual(self.emu.state())["request"]
        self.open_choice()
        self.press("A")  # Explicit Yes; only this action may commit the individual.
        if self.cancel_hatch:
            self.emu.wait(lambda state: self.individual(state).get("request", 0) > before
                          and self.individual(state).get("status") == 1,
                          description="pending art request before B cancellation")
            self.press("B")
            self.close_dialogue()
        else:
            self.wait_for_viewer()
        individual = self.individual(self.emu.state())
        expected_result = 3 if self.cancel_hatch else (5 if self.offline_hatch else 1)
        self.require(individual.get("valid") is True, "Hatch did not persist valid metadata")
        self.require(individual.get("result") == expected_result,
                     f"Hatch expected lifecycle result {expected_result}")
        self.require(individual["request"] > before, "Hatch did not initiate its bounded request")
        self.require(individual["individual_id"] == INDIVIDUAL_ID, "Unexpected authored individual")
        experiment = json.loads((ROOT / "assets/identity/lineage/working-experiment.json").read_text())
        expected = next(item for item in experiment["individuals"] if item["id"] == INDIVIDUAL_ID)
        self.require(individual["genome"] == expected["genotype"]["packed_hex"],
                     "Saved inherited genome differs from the preserved model context")
        source = ROOT / "assets/identity/lineage" / INDIVIDUAL_ID
        payload = (source / "front-64x64.4bpp").read_bytes() + (source / "front-64x64.gbapal").read_bytes()
        art_hash, art_crc = hashlib.sha256(payload).hexdigest(), zlib.crc32(payload)
        flags = 3 if "gAuroraCompanionLayout" in self.symbols else 1
        record = (struct.pack("<IHH", 0x31495541, 1, flags) + bytes.fromhex(INDIVIDUAL_ID)
                  + bytes.fromhex(expected["genotype"]["packed_hex"])
                  + bytes.fromhex(art_hash) + struct.pack("<I", art_crc))
        self.identity = {
            "individual_id": INDIVIDUAL_ID, "genome": expected["genotype"]["packed_hex"],
            "asset_sha256": art_hash, "capsule_crc": art_crc, "metadata_crc": zlib.crc32(record),
        }
        self.assert_identity()
        self.report["individual"] = self.identity
        self.report["source_indexed_image_sha256"] = sha256(source / "front-64x64.png")
        self.checkpoint("hatch-cancelled" if self.cancel_hatch else (
                            "offline-hatch-artwork" if self.offline_hatch else "received-artwork"),
                        {"quest": 3, "motivation": 2, "x": 14, "y": 12})
        if not self.cancel_hatch:
            self.close_viewer()
        self.assert_identity()

    def inspect(self, name: str):
        before = self.individual(self.emu.state())["request"]
        self.open_choice()
        self.press("A")
        self.wait_for_viewer()
        self.assert_identity()
        individual = self.individual(self.emu.state())
        self.require(individual.get("result") == 6, "Inspection must use cached artwork")
        self.require(individual["request"] == before, "Inspection unexpectedly made a new request")
        self.checkpoint(name, {"quest": 3, "motivation": 2})
        self.close_viewer()
        self.assert_identity()

    def save_and_reload(self):
        saved_before = self.emu.state()["saved"]
        self.press("START", settle=60)
        state = self.emu.state()
        self.require(state.get("locked") == 1 and SAVE_MENU_ACTION in state.get("start_menu_actions", []),
                     "Ordinary start menu must contain Save")
        for _ in range(16):
            state = self.emu.state()
            actions, cursor = state["start_menu_actions"], state["start_menu_cursor"]
            self.require(0 <= cursor < len(actions), "Invalid start-menu cursor")
            if actions[cursor] == SAVE_MENU_ACTION:
                break
            self.press("DOWN", settle=12)
        else:
            raise AssertionError("Could not select Save in ordinary start menu")
        self.checkpoint("normal-save-menu")
        self.press("A")
        self.confirm_until(lambda state: state.get("saved", 0) > saved_before and self.free(state),
                           "in-game save completing and returning controls", limit=30)
        self.assert_identity()
        self.checkpoint("individual-saved", {"quest": 3, "motivation": 2})
        save = self.directory / "emerald-hack.sav"
        self.require(save.is_file(), "Emulator did not write an ordinary .sav")
        self.report["saved_file"] = {
            "path": str(save), "bytes": save.stat().st_size, "sha256": sha256(save),
        }
        self.emu.command("reset")
        self.emu.advance(180)
        self.boot_continue()
        self.assert_identity()
        self.checkpoint("same-individual-reloaded", {"quest": 3, "motivation": 2, "x": 14, "y": 12})
        self.press("RIGHT")
        self.inspect("saved-artwork-after-reload")

    def offline_inspection(self):
        self.emu.command("disconnect")
        self.inspect("same-artwork-offline")
        self.walk_axis("x", 13, LITTLEROOT)
        self.assert_identity()
        self.checkpoint("offline-movement-resumed", {"quest": 3, "motivation": 2, "x": 13, "y": 12})

    def run(self):
        try:
            state = self.emu.state()
            self.require(all(key in state for key in ("callback2", "tasks", "start_menu_actions", "individual")),
                         "Reload bridge-bootstrap.lua with the lifecycle E2E controller")
            self.emu.advance(12)  # A stopped emulator's stale state file is not evidence.
            self.boot_continue()
            self.require(self.map_of(self.emu.state()) == LITTLEROOT, "Seed must load in Littleroot")
            self.checkpoint("completed-scene-loaded", {"quest": 3, "motivation": 2, "x": 14, "y": 18})
            self.require(self.individual(self.emu.state()).get("valid") is False,
                         "Use a completed-scene seed without an existing individual")
            self.approach_beacon()
            self.decline_hatch()
            self.hatch()
            self.inspect("same-artwork-before-save")
            self.save_and_reload()
            self.offline_inspection()
            self.report["status"] = "passed_state_assertions"
        except Exception as error:
            self.report["status"] = "failed"
            self.report["error"] = f"{type(error).__name__}: {error}"
            try:
                self.emu.capture(f"{self.prefix}-failure")
            except Exception as capture_error:
                self.report["failure_capture_error"] = str(capture_error)
            print(self.report["error"], flush=True)
        finally:
            self.report["final_state"] = self.emu.state()
            for command in ("release", "connect"):
                try:
                    self.emu.command(command)
                except Exception as cleanup_error:
                    self.report[f"{command}_error"] = str(cleanup_error)
            self.report["source_seed_unchanged"] = (
                self.seed_path.is_file() and sha256(self.seed_path) == self.seed["sha256"]
            )
            if not self.report["source_seed_unchanged"]:
                self.report["status"] = "failed"
                self.report["error"] = "Source seed changed during isolated run"
            self.report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
            self.write_report()
            print(f"Report: {self.report_path}", flush=True)
        return 0 if self.report["status"] == "passed_state_assertions" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path, help="Disposable run created by prepare-e2e.py")
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument("--offline-hatch", action="store_true", help="Test first hatch without a companion connection")
    scenario.add_argument("--cancel-hatch", action="store_true", help="Press B while the first art request is pending")
    args = parser.parse_args()
    return LifecycleRun(args.directory, args.offline_hatch, args.cancel_hatch).run()


if __name__ == "__main__":
    raise SystemExit(main())
