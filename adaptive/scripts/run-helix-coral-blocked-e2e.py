"""Verify CORAL stays unavailable in the opening, using ordinary mGBA inputs.

Use a fresh isolated run copied from the accepted v10 NAUTIL save. This route
cannot unlock or birth CORAL; the future-birth harness remains separate.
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


coral = module("coral_blocked_base", "run-helix-coral-e2e.py")


class BlockedRun(coral.CoralRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "coral-blocked-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed, "Blocked report belongs to another run")
        else:
            self.report.update(suite="helix-coral-opening-blocked", checkpoints=[], status="partial")
        self.prefix = "blocked-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def blocked(self):
        self.require(self.emu.state()["helixCross"]["raw"] == "00" * 20,
                     "Copied predecessor gained a cross receipt")
        self.require(coral.checks.find_individual(self.emu.state(), self.manifest["helix_native_mapping"][3], required=False) is None,
                     "CORAL unexpectedly exists in party or PC")
        self.require(len(self.family()) == 1, "The opening lost its single founder")

    def locked_preview(self, label):
        before = self.invariant()
        self.blocked()
        self.equipment((10, 8))
        observed_locked = False
        for page in range(12):
            if self.free(self.emu.state()):
                break
            self.require(not self.task(self.emu.state(), "Task_HandleYesNoInput"),
                         "Opening unexpectedly offers birth confirmation")
            self.checkpoint(label + "-locked-page-" + str(page + 1))
            state = self.emu.state()
            observed_locked |= state["roster"]["script_result"] == 9
            self.blocked()
            self.require(self.invariant() == before, "Locked explanation changed identity/progress/XP")
            if self.free(state):
                break
            self.require(not self.task(state, "Task_HandleYesNoInput"),
                         "Birth confirmation appeared during the capture wait")
            self.press("A", frames=3, settle=180)
        else:
            raise TimeoutError("Locked explanation did not return field controls")
        self.require(observed_locked and self.free(self.emu.state()), "Native locked status was not observed")
        self.require(self.invariant() == before, "Locked replay altered gameplay")
        self.blocked()
        self.checkpoint(label + "-locked-unchanged")

    def sheet(self, label):
        before = self.invariant()
        self.blocked()
        self.open_dex(label)
        self.require(self.view()["recipe"] == 0 and self.view()["metadataReady"] == 1,
                     "Native sheet no longer selects the accepted NAUTIL")
        self.checkpoint(label + "-founder-current")
        self.press("R", frames=3, settle=120)
        self.checkpoint(label + "-founder-traits")
        self.press("R", frames=3, settle=120)
        self.require(self.view()["page"] == 2, "Founder Origin did not open")
        self.checkpoint(label + "-founder-origin")
        self.press("R", frames=3, settle=120)
        self.checkpoint(label + "-founder-dna")
        self.press("START", frames=3, settle=180)
        view = self.view()
        self.require(view["inspection"] == 1 and view["metadataReady"] == 0 and view["recipe"] == 65535,
                     "Pending CORAL sheet impersonates a born companion")
        self.checkpoint(label + "-child-pending")
        self.press("START", frames=3, settle=180)
        self.require(self.view()["recipe"] == 0 and self.view()["metadataReady"] == 1,
                     "START did not return to the saved founder")
        self.checkpoint(label + "-founder-returned")
        self.press("B", frames=3, settle=180)
        self.close_menus()
        self.require(self.invariant() == before, "Native viewing changed the single companion")
        self.blocked()
        self.checkpoint(label + "-sheet-closed")

    def finish(self):
        self.require(self.free(self.emu.state()), "Finish requires native field controls")
        self.blocked()
        self.report.update(status="passed-state-assertions", visual_review="pending", final_state=self.emu.state())
        self.write_report()


def journey_facts(state):
    """Persisted identities/progression, allowing ordinary route HP/PP changes."""
    return {"helix": state["helix"]["raw"], "cross": state["helixCross"]["raw"],
            "legacy": coral.checks.birth.legacy_records(state),
            "quest": state["quest"], "motivation": state["motivation"],
            "investigation": state["companion"]["investigation"], "trainer": state["companion"]["trainer_id"],
            "mons": sorted([{key: mon[key] for key in ("species", "personality", "ot_id", "experience", "moves",
                                                        "checksum_valid", "is_egg", "is_bad_egg", "birth_date_raw", "birth_date")}
                            for area in ("party", "boxed") for mon in state["companion"][area]],
                           key=coral.checks.identity)}


class LegacyGuardRun(BlockedRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "legacy-guard-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["status"] != "passed-state-assertions", "Retain the completed legacy guard proof")
        else:
            self.report.update(suite="helix-opening-legacy-signal-guard", checkpoints=[], status="partial")
            self.report.pop("final_state", None)
        self.prefix = "legacy-guard-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def legacy_guard(self):
        self.require(self.map_of(self.emu.state()) == (2, 5), "Legacy guard route starts inside Helix laboratory")
        self.blocked()
        start = self.emu.state()
        facts = journey_facts(start)
        self.require(start["quest"] == 3, "Earlier signal requires completed first IVO investigation")
        self.checkpoint("legacy-guard-lab-start")
        self.travel("littleroot")
        self.require(journey_facts(self.emu.state()) == facts, "Ordinary journey changed identity/progress/XP")
        self.beacon()
        for _ in range(12):
            if self.phase(self.emu.state()) == 15 and self.menu(self.emu.state()):
                break
            self.emu.advance(180)
            if self.phase(self.emu.state()) == 15 and self.menu(self.emu.state()):
                break
            self.press("A", frames=3, settle=180)
        else:
            raise TimeoutError("Completed beacon did not offer its native replay menu")
        self.checkpoint("legacy-guard-earlier-choice")
        self.press("DOWN", frames=3, settle=30)
        self.checkpoint("legacy-guard-earlier-selected")
        self.press("A", frames=3, settle=180)
        for page in range(8):
            if self.free(self.emu.state()):
                break
            self.require(not self.task(self.emu.state(), "Task_HandleYesNoInput"),
                         "Earlier signal still offers an extra companion")
            self.checkpoint("legacy-guard-study-page-" + str(page + 1))
            self.require(journey_facts(self.emu.state()) == facts,
                         "Earlier signal admitted or changed a companion")
            if self.free(self.emu.state()):
                break
            self.require(not self.task(self.emu.state(), "Task_HandleYesNoInput"),
                         "Legacy hatch confirmation appeared during capture")
            self.press("A", frames=3, settle=180)
        else:
            raise TimeoutError("Earlier-signal study did not return controls")
        self.require(journey_facts(self.emu.state()) == facts, "Earlier signal changed XP/quest/identity")
        self.checkpoint("legacy-guard-no-extra-companion")
        self.travel("oldale")
        self.return_lab()
        self.require(journey_facts(self.emu.state()) == facts, "Return journey changed XP/quest/identity")
        # Restore incidental encounter HP/PP only through the normal care menu.
        # This keeps the preceding core acceptance's exact final state usable.
        if any(self.emu.state()["companion"][area] != start["companion"][area] for area in ("party", "boxed")):
            self.rest()
        self.walk("HelixLaboratory", (start["x"], start["y"]))
        self.require(all(self.emu.state()["companion"][area] == start["companion"][area] for area in ("party", "boxed"))
                     and journey_facts(self.emu.state()) == facts, "Guard route did not restore ordinary cared-for party")
        self.blocked()
        self.checkpoint("legacy-guard-returned-unchanged")
        self.report.update(status="passed-state-assertions", visual_review="pending", final_state=self.emu.state(),
                           scope="Completed IVO Earlier signal gives study text, no extra companion; route encounters are fled and any HP/PP recovered normally.")
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "locked", "sheet", "summary", "pt", "en", "reload", "capture", "finish", "legacy-guard"))
    parser.add_argument("--label", default="blocked-en")
    args = parser.parse_args()
    run = LegacyGuardRun(args.directory) if args.stage == "legacy-guard" else BlockedRun(args.directory)
    try:
        run.boot_continue()
        if args.stage == "boot":
            run.blocked()
            run.checkpoint("blocked-seed-loaded")
        elif args.stage == "locked": run.locked_preview(args.label)
        elif args.stage == "sheet": run.sheet(args.label)
        elif args.stage == "summary": run.summary()
        elif args.stage in ("pt", "en"): run.language(args.stage)
        elif args.stage == "reload": run.save_reload(args.label)
        elif args.stage == "capture": run.checkpoint(args.label)
        elif args.stage == "finish": run.finish()
        elif args.stage == "legacy-guard": run.legacy_guard()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
