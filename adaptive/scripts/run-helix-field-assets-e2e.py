"""Inspect the field Bag and research-post art through ordinary mGBA inputs.

Prepare a new --native-offline E2E directory from a retained offline-kit save,
load its observer Lua, then run this file with <directory> all. No game-state
writes, savestates, host connection or inference are used. Captured screenshots
still require review; successful state assertions do not approve the artwork.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


interview = module("field_assets_interview", "run-helix-interview-e2e.py")
inventory_audit = module("field_assets_inventory", "audit-helix-lab-v17.py")
save_reader = module("field_assets_save_reader", "verify-helix-coral-evidence.py")

POST, TRAIL = (75, 2), (75, 1)
POCKET_NAMES = ("items", "balls", "tm-hm", "berries", "key-items")
REQUIRED_STAGES = ("boot", "bag", "building", "save")


class FieldAssetsRun(interview.InterviewRun):
    def __init__(self, directory, language="en"):
        # Check the launch before constructing any inherited report or sending
        # input. The existing SceneRun additionally binds ROM and seed identity.
        launch = json.loads((directory.resolve() / "run.json").read_text())
        if launch.get("native_offline") is not True or launch.get("runtime") != "native-offline":
            raise ValueError("Prepare a separate --native-offline session")
        super().__init__(directory, language)
        self.report_path = self.directory / "field-assets-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed
                         and self.report["language"] == int(language == "pt"),
                         "Field-asset report belongs to another ROM, seed or language")
            self.require(self.report["status"] != "passed-state-assertions",
                         "Retain this completed report; prepare a fresh isolated run")
        else:
            self.report.update(suite="helix-field-assets", checkpoints=[], ordinary_saves=[],
                               completed_stages=[], status="partial", visual_review="pending",
                               host_bridge_loaded=False, native_offline=True)
            self.report.pop("final_state", None)
        self.prefix = "field-assets-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self.require(hashlib.sha256((self.directory / "emerald-hack.gba").read_bytes()).hexdigest()
                     == self.manifest["rom_sha256"], "Running ROM copy differs from build manifest")
        self.native = save_reader.NativeSave(self.manifest)
        self.inventory_layout = inventory_audit.inventory_layout(self.native)

    def invariant(self):
        state = self.emu.state()
        return {**super().invariant(),
                **{key: state[key]["raw"] for key in
                   ("helixExpansion", "helixUniversal", "helixInterview", "helixLab")},
                "language": state["settings"]["language"],
                "classic_options": state["settings"]["classic_raw"]}

    def inventory(self, path):
        saved, _ = save_reader.saved_snapshot(self.native, path, {"companion": {}})
        return inventory_audit.saved_inventory(self.native, saved, self.inventory_layout)

    def preserved(self):
        self.require(self.invariant() == self.report["initial_invariant"],
                     "Asset review changed a companion, research, quest, language or settings")
        self.require(not self.emu.state()["settings"]["available"],
                     "Unexpected host settings acknowledgement in native-only run")
        self.require(self.emu.state()["request"] == self.report["initial_request"],
                     "Asset review issued a dialogue inference request")
        self.require(hashlib.sha256(Path(self.seed["path"]).read_bytes()).hexdigest() == self.seed["sha256"],
                     "Retained source save changed")

    def boot(self):
        self.require(not self.report.get("completed_stages"), "Boot is only for a fresh asset run")
        self.emu.advance(12)  # Reject stale state from a stopped observer.
        self.boot_continue()
        self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == POST,
                     "Use the retained research-post offline-kit checkpoint")
        self.require(self.lab()["raw"] == 0x7001 and self.interview()["raw"] == "00000000",
                     "Need the unchanged kit checkpoint before ADA's interview")
        self.require(self.emu.state()["settings"]["language"] == self.report["language"],
                     "Seed language differs; choose the matching --language")
        self.report["initial_invariant"] = deepcopy(self.invariant())
        self.report["initial_request"] = self.emu.state()["request"]
        self.report["initial_inventory"] = self.inventory(Path(self.seed["path"]))
        pockets = self.report["initial_inventory"]["pockets"]
        self.require(pockets["items"].get("875") == 1 and pockets["keyItems"].get("874") == 1,
                     "Copied seed does not contain one indicator medium and one reader")
        self.preserved()
        self.checkpoint("field-assets-seed-loaded")

    def bag_views(self):
        from helix_locale_e2e import _start_action

        self.preserved()
        position = tuple(self.emu.state()[key] for key in ("group", "map", "x", "y"))
        saved = self.emu.state()["saved"]
        _start_action(self, 2, "field-assets-start-menu")
        self.emu.wait(lambda s: self.task(s, "Task_BagMenu_HandleInput"), description="field asset Bag")
        initial_pocket = self.emu.state()["companion"]["bag_pocket"]
        self.require(initial_pocket in range(5), "Invalid starting Bag pocket")
        viewed = []
        for step in range(5):
            pocket = (initial_pocket + step) % 5
            self.require(self.emu.state()["companion"]["bag_pocket"] == pocket,
                         "Bag RIGHT did not select the next pocket")
            self.checkpoint("field-assets-bag-" + POCKET_NAMES[pocket])
            viewed.append(pocket)
            self.press("RIGHT", frames=3, settle=60)
            self.emu.wait(lambda s: self.task(s, "Task_BagMenu_HandleInput"),
                          description="field asset Bag pocket transition")
        self.require(self.emu.state()["companion"]["bag_pocket"] == initial_pocket,
                     "Bag full cycle did not return to its first pocket")
        self.press("B", frames=3, settle=180)
        self.close_menus()
        self.require(self.free(self.emu.state()), "Closing Bag did not release field controls")
        self.require(tuple(self.emu.state()[key] for key in ("group", "map", "x", "y")) == position,
                     "Bag viewing moved the trainer")
        self.require(self.emu.state()["saved"] == saved, "Bag viewing unexpectedly saved")
        self.preserved()
        self.checkpoint("field-assets-bag-closed")
        self.report["bag_pockets_viewed"] = viewed

    def building_views(self):
        self.preserved()
        self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == POST,
                     "Building review starts in the research post")
        self.walk("HelixResearchPost", (5, 8))
        self.checkpoint("field-assets-post-interior-before-exit", {"group": 75, "map": 2, "x": 5, "y": 8})
        self.walk_into_map("DOWN", TRAIL)
        self.emu.wait(self.free, description="research post exterior arrival")
        self.checkpoint("field-assets-post-exited", {"group": 75, "map": 1})
        # Stand directly below the door so all four roof/wall rows fit above
        # the player in the native 160-pixel viewport.
        self.walk("HelixShelterTrail", (11, 5))
        self.checkpoint("field-assets-post-facade", {"group": 75, "map": 1, "x": 11, "y": 5})
        # The 4x4 façade occupies x10..13/y1..4. Only x11/y4 is its door.
        for x in (10, 12, 13):
            self.walk("HelixShelterTrail", (x, 5))
            self.press("UP", frames=8, settle=60)
            self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == TRAIL
                         and (self.emu.state()["x"], self.emu.state()["y"]) == (x, 5),
                         "Non-door building wall was walkable")
            self.checkpoint(f"field-assets-wall-collision-{x}", {"x": x, "y": 5, "group": 75, "map": 1})
        self.walk("HelixShelterTrail", (11, 5))
        self.checkpoint("field-assets-door-approach", {"group": 75, "map": 1, "x": 11, "y": 5})
        self.walk_into_map("UP", POST)
        self.emu.wait(self.free, description="research post doorway return")
        self.checkpoint("field-assets-post-returned", {"group": 75, "map": 2})
        self.walk("HelixResearchPost", (5, 7))
        self.preserved()
        self.checkpoint("field-assets-interior-movement-restored", {"group": 75, "map": 2, "x": 5, "y": 7})

    def ordinary_save(self):
        self.preserved()
        self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == POST,
                     "Save verification requires the returned research-post interior")
        self.save_reload("field-assets-offline-continue")
        self.preserved()
        saved = self.report["ordinary_saves"][-1]
        inventory = self.inventory(Path(saved["path"]))
        self.require(inventory == self.report["initial_inventory"],
                     "Ordinary Save/Continue changed Bag quantities, money, coins or PC items")
        saved["inventory"] = inventory
        self.checkpoint("field-assets-inventory-and-progress-retained")

    def finish(self):
        self.require(all(name in self.report["completed_stages"] for name in REQUIRED_STAGES),
                     "Complete boot, Bag, building and ordinary Save/Continue before finishing")
        self.preserved()
        self.require(self.free(self.emu.state()) and self.map_of(self.emu.state()) == POST,
                     "Finish requires research-post field controls")
        self.report.update(status="passed-state-assertions", visual_review="pending",
                           final_state=self.emu.state(), finished_at_utc=datetime.now(timezone.utc).isoformat())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=(*REQUIRED_STAGES, "finish", "all"))
    parser.add_argument("--language", choices=("en", "pt"), default="en")
    args = parser.parse_args()
    run = FieldAssetsRun(args.directory, args.language)
    actions = {"boot": run.boot, "bag": run.bag_views, "building": run.building_views,
               "save": run.ordinary_save, "finish": run.finish}
    try:
        for name in (*REQUIRED_STAGES, "finish") if args.stage == "all" else (args.stage,):
            if name != "boot":
                run.require("boot" in run.report["completed_stages"], "Run boot first")
            run.require(name not in run.report["completed_stages"], "Do not repeat completed stages")
            actions[name]()
            run.report["completed_stages"].append(name)
            run.write_report()
    except BaseException as error:
        run.report.update(status="failed")
        run.report.setdefault("diagnostics", []).append(f"{type(error).__name__}: {error}")
        run.write_report()
        raise
    finally:
        try:
            run.emu.command("release")
        except Exception as error:
            run.report["release_error"] = str(error)
            run.report["status"] = "failed"
            raise
        finally:
            run.write_report()
            print(f"Report: {run.report_path}", flush=True)


if __name__ == "__main__":
    main()
