"""Resumable guide utility with NAUTIL or FERRO via ordinary mGBA inputs only.

One operator controls each isolated copied save. No RAM/save edits, savestates,
forced clock, fabricated guide or new individual is permitted by this harness.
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


region = module("utility_region_run", "run-helix-region-e2e.py")
checks = module("utility_evidence_checks", "verify-helix-utility-evidence.py")


class UtilityRun(region.RegionRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "utility-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed, "Utility report belongs to another run")
        else:
            self.report.update(suite="helix-guide-village-utility", checkpoints=[], status="partial")
            self.report.pop("final_state", None)
        self.prefix = "utility-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def progress(self):
        return checks.progress(self.emu.state())[0]

    def utility(self):
        return checks.progress(self.emu.state())[1]

    def checkpoint(self, name, expected=None):
        # Reuse capture and copied-seed binding while avoiding v12's NAUTIL-only
        # preservation rule and its intentional rejection of later save values.
        region.blocked.BlockedRun.checkpoint(self, name, expected)
        state = self.report["checkpoints"][-1]["state"]
        checks.progress(state)
        self.blocked()
        first = next((entry["state"] for entry in self.report["checkpoints"]
                      if entry["name"] == "utility-seed-loaded"), None)
        if first is not None:
            checks.preserved_snapshot(state, first, self.manifest["helix_native_mapping"])
        if self.map_of(state) == (75, 0):
            checks.utility_tiles(state)

    def sheet(self, label):
        before = self.invariant()
        recipe = self.record()["recipe"] - 1
        self.open_dex(label)
        self.require(self.view()["recipe"] == recipe and self.view()["metadataReady"] == 1,
                     "Native sheet does not select the retained founder")
        self.checkpoint(label + "-founder-current")
        for name in ("traits", "origin", "dna"):
            self.press("R", frames=3, settle=120)
            self.checkpoint(label + "-founder-" + name)
        self.press("START", frames=3, settle=180)
        self.require(self.view()["inspection"] == 1 and self.view()["metadataReady"] == 0
                     and self.view()["recipe"] == 65535, "Pending sheet impersonates a born child")
        self.checkpoint(label + "-child-pending")
        self.press("START", frames=3, settle=180)
        self.require(self.view()["recipe"] == recipe and self.view()["metadataReady"] == 1,
                     "START did not return to the founder")
        self.checkpoint(label + "-founder-returned")
        self.press("B", frames=3, settle=180)
        self.close_menus()
        self.require(self.invariant() == before, "Viewing native sheets changed gameplay")
        self.checkpoint(label + "-sheet-closed")

    def explore(self, name):
        # Village resident now offers the utility; capture it explicitly in its
        # own stage so perimeter traversal cannot silently accept an effect.
        self.require(name in checks.region.MAPS, "Unknown exploration map")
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
            self.require(self.map_of(self.emu.state()) == checks.region.MAPS[name]
                         and (self.emu.state()["x"], self.emu.state()["y"]) == point,
                         "Native boundary collision did not retain the map")
            self.checkpoint(name + "-collision-" + edge)
        self.require(self.invariant() == before, "Perimeter traversal changed gameplay")
        if name == "village":
            for label, point in (("village-sign-south", (18, 24)), ("village-sign-north", (18, 4))):
                self.talk(native_name, point)
                self.explain(label)
        self.checkpoint(name + "-explored")

    def utility_offer(self, cancel=False):
        self.village()
        self.require(self.progress() == 15 and self.utility() == 0, "Utility offer needs the retained field guide")
        before = self.invariant()
        self.talk("HelixFieldVillage", (5, 11))
        self.choice("utility-offer-cancel-choice" if cancel else "utility-offer-retry-choice")
        self.press("B" if cancel else "A", frames=3, settle=180)
        self.checkpoint("utility-offer-cancel-feedback" if cancel else "utility-offer-accepted-feedback")
        self.close_dialogue()
        self.require(self.utility() == (0 if cancel else 1), "Utility offer did not follow the player's confirmation")
        if cancel:
            self.require(self.invariant() == before, "Cancelled utility offer changed gameplay")
        self.checkpoint("utility-offer-cancelled" if cancel else "utility-started")

    def no_guide(self):
        self.village()
        self.require(self.progress() == self.utility() == 0, "Missing-guide check needs original unstarted research")
        self.talk("HelixFieldVillage", (5, 11))
        self.explain("utility-no-guide")

    def utility_site(self, site, cancel=None):
        self.require(site in ("wall", "reeds") and cancel in (None, "preview", "effect"), "Unknown utility action")
        self.village()
        expected = 2 if site == "wall" else 3
        previous = self.utility()
        self.require(self.progress() == 15 and previous in (1, 2, 3) and previous != expected,
                     "Utility site requires offered work and a different destination")
        before = self.invariant()
        position, facing = ((8, 9), "UP") if site == "wall" else ((6, 20), "DOWN")
        self.talk("HelixFieldVillage", position, facing)
        label = site + ("-cancel-" + cancel if cancel else "-retry")
        self.choice(label + "-try-choice")
        self.press("B" if cancel == "preview" else "A", frames=3, settle=180)
        if cancel != "preview":
            self.choice(label + "-effect-choice")
            self.require(self.emu.state()["helixRegion"]["phase"] == (29 if previous == 1 else 30),
                         "Install/relocation confirmation did not match saved state")
            self.press("B" if cancel == "effect" else "A", frames=3, settle=180)
        self.checkpoint(label + "-feedback")
        self.close_dialogue()
        self.require(self.utility() == (previous if cancel else expected), "Utility cancellation/installation differs")
        if cancel:
            self.require(self.invariant() == before, "Cancelled utility site changed gameplay")
        self.checkpoint(site + ("-cancelled-" + cancel if cancel else "-installed"))

    def utility_replay(self, site):
        self.village()
        self.require(self.utility() == (2 if site == "wall" else 3), "Replay requires the installed site")
        position, facing = ((8, 9), "UP") if site == "wall" else ((6, 20), "DOWN")
        self.talk("HelixFieldVillage", position, facing)
        self.explain(site + "-replay")

    def utility_resident(self):
        self.village()
        self.require(self.utility() in (2, 3), "Completed resident feedback requires installation")
        self.talk("HelixFieldVillage", (5, 11))
        self.explain("utility-resident")

    def guide(self):
        self.post()
        self.require(self.progress() == 15, "Guide requires completed research")
        self.talk("HelixResearchPost", (6, 4))
        self.explain("utility-guide")

    def pc_inspect(self):
        self.require(self.map_of(self.emu.state()) == (2, 5), "PC inspection starts at the laboratory")
        self.require(len(self.emu.state()["companion"]["party"]) == 1
                     and not self.emu.state()["companion"]["boxed"], "Last-founder inspection requires an empty PC")
        before = checks.region.retained_facts(self.emu.state())
        self.exit_lab(); self.go_center(); self.pc_menu()
        self.press("DOWN"); self.press("DOWN"); self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 2, "Expected normal PC withdrawal screen")
        self.checkpoint("utility-pc-empty-box")
        self.close_menus(); self.pc_menu()
        self.press("DOWN"); self.press("A", settle=180)
        # Native PCMainMenu rejects the only party mon before entering storage.
        # Capture that error without an extra A that would dismiss its message.
        self.require(self.task(self.emu.state(), "Task_PCMainMenu"), "Last-party refusal left the native PC menu")
        self.checkpoint("utility-pc-last-founder-feedback")
        self.require(len(self.emu.state()["companion"]["party"]) == 1
                     and not self.emu.state()["companion"]["boxed"], "Last-founder deposit unexpectedly succeeded")
        self.close_menus(); self.return_lab()
        self.require(checks.region.retained_facts(self.emu.state()) == before, "PC inspection changed individuals")
        self.checkpoint("utility-pc-last-founder-retained")

    def finish(self):
        self.require(self.free(self.emu.state()) and (self.progress(), self.utility()) == (15, 3),
                     "Finish requires completed utility and native field controls")
        self.blocked()
        self.report.update(status="passed-state-assertions", visual_review="pending", final_state=self.emu.state())
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "capture", "connect", "pt", "en", "reload", "village", "trail", "post", "lab",
        "explore-village", "explore-trail", "explore-post", "care", "offer-cancel", "offer",
        "shelter-cancel-try", "shelter-cancel-record", "shelter", "exposure-cancel-try", "exposure-cancel-record", "exposure",
        "compare-wrong", "compare-cancel", "compare", "replay", "blocked", "sheet", "summary", "box", "unbox", "pc-inspect",
        "no-guide", "utility-offer-cancel", "utility-offer", "wall-cancel-preview", "wall-cancel-effect", "wall", "wall-replay",
        "reeds-cancel-preview", "reeds-cancel-effect", "reeds", "reeds-replay", "utility-resident", "guide", "finish"))
    parser.add_argument("--label", default="utility")
    args = parser.parse_args()
    run = UtilityRun(args.directory)
    try:
        run.boot_continue()
        if args.stage == "boot":
            run.require((run.progress(), run.utility()) in ((0, 0), (15, 0)), "Seed has unexpected regional history")
            run.checkpoint("utility-seed-loaded")
        elif args.stage == "capture": run.checkpoint(args.label)
        elif args.stage == "connect": run.connect()
        elif args.stage in ("pt", "en"): run.language(args.stage)
        elif args.stage == "reload": run.save_reload(args.label)
        elif args.stage in ("village", "trail", "post"): getattr(run, args.stage)()
        elif args.stage == "lab": run.laboratory()
        elif args.stage.startswith("explore-"): run.explore(args.stage.split("-")[1])
        elif args.stage == "care": run.care()
        elif args.stage in ("offer", "offer-cancel"): run.offer(cancel=args.stage == "offer-cancel")
        elif args.stage.startswith(("shelter", "exposure")):
            parts = args.stage.split("-"); run.observation(parts[0], parts[2] if len(parts) == 3 else None)
        elif args.stage.startswith("compare"): run.compare(args.stage.split("-")[-1] if "-" in args.stage else "commit")
        elif args.stage == "replay": run.replay()
        elif args.stage == "blocked": run.locked_preview(args.label)
        elif args.stage == "sheet": run.sheet(args.label)
        elif args.stage == "summary": run.summary()
        elif args.stage == "box": run.box_founder()
        elif args.stage == "unbox": run.unbox_founder()
        elif args.stage == "pc-inspect": run.pc_inspect()
        elif args.stage == "no-guide": run.no_guide()
        elif args.stage in ("utility-offer-cancel", "utility-offer"): run.utility_offer(cancel=args.stage.endswith("cancel"))
        elif args.stage.startswith(("wall", "reeds")):
            parts = args.stage.split("-")
            if len(parts) == 2: run.utility_replay(parts[0])
            else: run.utility_site(parts[0], parts[2] if len(parts) == 3 else None)
        elif args.stage == "utility-resident": run.utility_resident()
        elif args.stage == "guide": run.guide()
        elif args.stage == "finish": run.finish()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error)); run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
