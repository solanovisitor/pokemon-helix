"""Read-only individual Pokédex UI checks through ordinary isolated mGBA inputs."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("signal_run", Path(__file__).with_name("run-helix-signal-e2e.py"))
signal_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(signal_run)


class PokedexRun(signal_run.SignalRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "pokedex-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"], "Wrong Pokédex report ROM")
        else:
            self.report.update(suite="helix-individual-pokedex", status="partial", checkpoints=[])
        self.prefix = "dex-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def view(self):
        return self.emu.state().get("helixPokedex") or {}

    def open_dex(self, label=None):
        self.require(self.free(self.emu.state()), "Pokédex opens from the field")
        self.press("START", frames=3, settle=60)
        for _ in range(16):
            state = self.emu.state()
            if state["start_menu_actions"][state["start_menu_cursor"]] == 0:
                break
            self.press("DOWN", frames=3, settle=16)
        else:
            raise ValueError("Pokédex missing from Start menu")
        self.press("A", frames=3, settle=180)
        self.emu.wait(lambda s: (s.get("helixPokedex") or {}).get("open") == 1
                      or self.task(s, "Task_HandlePokedexInput"),
                      description="native Pokédex entry")
        if not self.view().get("open"):
            if label:
                self.checkpoint(label + "-native-list")
                self.press("DOWN", frames=3, settle=90)
                self.checkpoint(label + "-native-list-scrolled")
                self.press("UP", frames=3, settle=90)
                self.press("SELECT", frames=3, settle=180)
                self.emu.wait(lambda s: self.task(s, "Task_HandleSearchTopBarInput"),
                              description="original SELECT search")
                self.checkpoint(label + "-native-search")
                self.press("B", frames=3, settle=180)
                self.emu.wait(lambda s: self.task(s, "Task_HandlePokedexInput"),
                              description="original search return")
            self.press("R", frames=3, settle=180)
        self.emu.wait(lambda s: (s.get("helixPokedex") or {}).get("open") == 1,
                      description="native individual Pokédex")

    def verify_view(self, page, section=0, help_open=0):
        view = self.view()
        self.require(view["open"] == 1 and view["page"] == page and view["section"] == section
                     and view["help"] == help_open, "Unexpected individual Pokédex page")
        self.require(view["recipe"] + 1 == self.record()["recipe"] and view["metadataReady"] == 1,
                     "Pokédex metadata does not match the retained founder")
        self.require(view["inspection"] == (3 if self.family()[0]["box"] >= 0 else 2),
                     "Pokédex location does not match current party/PC")

    def browse(self, label):
        self.boot_continue()
        before = self.invariant()
        self.open_dex(label)
        self.verify_view(0)
        self.checkpoint(label + "-current")
        for page, name in ((1, "traits"), (2, "origin"), (3, "dna")):
            self.press("R", frames=3, settle=120)
            self.verify_view(page)
            self.checkpoint(label + "-" + name)
            if page == 1:
                self.press("DOWN", frames=3, settle=90)
                self.verify_view(1, 1)
                self.checkpoint(label + "-traits-section-2")
            if page == 3:
                for section in range(1, 8):
                    self.press("DOWN", frames=3, settle=90)
                    self.verify_view(3, section)
                    self.checkpoint(label + "-dna-group-" + str(section + 1))
                self.press("A", frames=3, settle=120)
                self.verify_view(3, 7, 1)
                self.checkpoint(label + "-dna-legend")
                self.press("A", frames=3, settle=120)
                self.verify_view(3, 7, 0)
                self.press("DOWN", frames=3, settle=90)
                self.verify_view(3, 0)
                self.press("UP", frames=3, settle=90)
                self.verify_view(3, 7)
                self.checkpoint(label + "-dna-wraparound")
        self.press("RIGHT", frames=3, settle=90)
        self.verify_view(0)
        self.press("LEFT", frames=3, settle=90)
        self.verify_view(3)
        self.press("L", frames=3, settle=90)
        self.verify_view(2)
        self.checkpoint(label + "-reverse-navigation")
        self.press("B", frames=3, settle=180)
        self.require(not self.view()["open"], "Pokédex did not close on B")
        self.close_menus()
        self.emu.wait(self.free, description="Pokédex B return")
        self.unchanged(before)
        self.checkpoint(label + "-cancel-unchanged")
        self.open_dex()
        self.verify_view(0)
        self.press("SELECT", frames=3, settle=180)
        self.require(not self.view()["open"], "Original species Pokédex did not replace specsheet")
        self.checkpoint(label + "-species-pokedex")
        self.close_menus()
        self.unchanged(before)
        self.open_dex()
        self.verify_view(0)
        self.checkpoint(label + "-reopened")
        self.press("B", frames=3, settle=180)
        self.close_menus()
        self.emu.wait(self.free)
        self.unchanged(before)
        self.report.setdefault("browse_sessions", []).append({
            "label": label, "language": self.emu.state()["settings"]["language"],
            "location": "boxed" if self.family()[0]["box"] >= 0 else "party",
            "before": before, "after": self.invariant(), "unchanged": True,
        })
        self.write_report()

    def finish(self):
        self.require(self.free(self.emu.state()), "Finish requires field controls")
        self.family()
        self.report.update(status="passed-state-assertions", visual_review="pending",
                           final_state=self.emu.state())
        self.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=["browse", "pt", "en", "box", "unbox", "reload", "finish"])
    parser.add_argument("--label", default="pokedex")
    args = parser.parse_args()
    run = PokedexRun(args.directory)
    try:
        run.boot_continue()
        if args.stage == "browse": run.browse(args.label)
        elif args.stage in ("pt", "en"): run.language(args.stage)
        elif args.stage == "box": run.box_founder()
        elif args.stage == "unbox": run.unbox_founder()
        elif args.stage == "reload": run.save_reload(args.label)
        elif args.stage == "finish": run.finish()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
