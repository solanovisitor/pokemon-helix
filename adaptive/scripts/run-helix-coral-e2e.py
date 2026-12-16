"""Play the prepared NAUTIL × REVA birth using only ordinary mGBA inputs.

One controller owns each isolated prepare-e2e session. Stages resume from actual
gameplay; no RAM/save edits, savestates, forced clocks or inferred birthdays.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import struct
import zlib


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


dex = module("coral_pokedex_run", "run-helix-pokedex-e2e.py")
checks = module("coral_state_checks", "verify-helix-coral-evidence.py")


class CoralRun(dex.PokedexRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "coral-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["seed"] == self.seed, "CORAL report belongs to another run")
        else:
            self.report.update(suite="helix-coral-native", checkpoints=[], status="partial")
        self.prefix = "coral-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def record(self):
        value = self.emu.state()["helix"]
        raw = bytes.fromhex(value["raw"])
        self.require(len(raw) == 52 and struct.unpack_from("<I", raw)[0] == 0x31475848
                     and zlib.crc32(raw[:48]) == struct.unpack_from("<I", raw, 48)[0], "Invalid Helix identity record")
        return value

    def invariant(self):
        return {**super().invariant(), "cross": self.emu.state()["helixCross"]["raw"]}

    def child(self):
        return checks.find_individual(self.emu.state(), self.manifest["helix_native_mapping"][3])

    def cross(self):
        return checks.cross_record(self.emu.state())

    def open_cross(self, label):
        self.equipment((10, 8))
        for page in range(12):
            self.require(not self.cross()["flags"] & 2, "Preview unexpectedly crossed the birth confirmation")
            if self.task(self.emu.state(), "Task_HandleYesNoInput"):
                break
            self.checkpoint(label + "-explanation-" + str(page + 1))
            # Captures wait for text to settle. The choice may have opened
            # during that wait; never press A based on the preceding state.
            if self.task(self.emu.state(), "Task_HandleYesNoInput"):
                break
            self.require(not self.cross()["flags"] & 2 and not self.free(self.emu.state()),
                         "Preview left its dialogue without a captured confirmation")
            self.press("A", frames=3, settle=180)
        else:
            raise TimeoutError("CORAL preview did not reach the ordinary confirmation")
        self.checkpoint(label)

    def cancel(self):
        before = self.invariant()
        self.open_cross("coral-preview")
        self.press("B", frames=3, settle=180)
        self.close_dialogue()
        self.require(self.invariant() == before, "Cancelled cross changed saved progress or XP")
        self.checkpoint("coral-cancelled")
        self.save_reload("coral-cancel-offline-reload")

    def unavailable(self):
        self.require(self.family()[0]["box"] >= 0, "Unavailable route requires normally boxed NAUTIL")
        before = self.invariant()
        self.equipment((10, 8))
        self.emu.advance(300)
        self.checkpoint("coral-boxed-parent-feedback")
        self.close_dialogue()
        self.require(self.invariant() == before, "Unavailable cross changed identities or XP")
        self.checkpoint("coral-unavailable")

    def admit(self):
        before = self.invariant()
        parent = self.family()[0]
        self.require(parent["box"] == -1 and parent["hp"] > 0 and not self.cross()["flags"] & 2,
                     "Birth requires the living unissued parent")
        self.open_cross("coral-birth-ready")
        calendar_path = self.directory / "device-calendar-observation.json"
        self.require(not calendar_path.exists(), "Retain previous calendar evidence; do not overwrite a birth attempt")
        def observation():
            now = datetime.now().astimezone()
            return {"observed_at_utc": now.astimezone(timezone.utc).isoformat(), "date": now.date().isoformat()}
        calendar = {"schema_version": 1, "source": "host-device-calendar-observation", "before": observation()}
        self.press("A", frames=3, settle=180)
        self.close_dialogue()
        calendar["after"] = observation()
        calendar_path.write_text(json.dumps(calendar, indent=2) + "\n")
        current = self.family()[0]
        checks.reward_delta(parent["experience"], current["experience"])
        self.require(self.cross()["flags"] == 15 and self.cross()["reva_xp"] == 250,
                     "Both parents did not receive the single saved reward")
        self.require(self.child()["birth_date"] is not None, "Native birth did not record device calendar")
        self.checkpoint("coral-admitted")
        self.report["birth_before"] = before
        self.write_report()

    def replay_cross(self, label):
        before = self.invariant()
        self.equipment((10, 8))
        self.emu.advance(300)
        self.checkpoint(label + "-feedback")
        self.close_dialogue()
        self.require(self.invariant() == before, "Birth replay changed receipt, individuals or XP")
        self.checkpoint(label)

    def coral_sheet(self, label):
        before = self.invariant()
        self.open_dex(label)
        self.press("START", frames=3, settle=180)
        self.require(self.view()["recipe"] == 2 and self.view()["metadataReady"] == 1,
                     "START did not select CORAL's native companion sheet")
        self.checkpoint(label + "-current")
        self.press("R", frames=3, settle=120)
        self.checkpoint(label + "-traits")
        self.press("DOWN", frames=3, settle=90)
        self.checkpoint(label + "-traits-2")
        self.press("R", frames=3, settle=120)
        self.require(self.view()["page"] == 2, "CORAL Origin page not reached")
        self.checkpoint(label + "-origin")
        self.press("R", frames=3, settle=120)
        self.checkpoint(label + "-dna")
        for section in range(1, 8):
            self.press("DOWN", frames=3, settle=90)
            self.checkpoint(label + "-dna-" + str(section + 1))
        self.press("A", frames=3, settle=120)
        self.checkpoint(label + "-dna-help")
        self.press("A", frames=3, settle=120)
        self.press("B", frames=3, settle=180)
        self.close_menus()
        self.require(self.invariant() == before, "Native CORAL inspection mutated gameplay")
        self.checkpoint(label + "-closed")

    def child_summary(self):
        self.require(self.child()["box"] == -1, "Summary route requires party CORAL")
        before = self.invariant()
        self.party_open()
        for _ in range(self.child()["slot"]):
            self.press("DOWN", frames=3, settle=30)
        self.press("A", settle=45)
        self.press("A", settle=180)
        self.checkpoint("coral-native-summary")
        self.press("RIGHT", settle=90)
        self.checkpoint("coral-native-summary-stats")
        self.close_menus()
        self.require(self.invariant() == before, "Summary changed CORAL identity or XP")

    def box_child(self):
        if self.map_of(self.emu.state()) == (2, 5):
            self.exit_lab()
        self.go_center()
        child = self.child()
        self.require(child["box"] == -1 and child["slot"] == 1
                     and len(self.emu.state()["companion"]["party"]) == 2,
                     "PC deposit requires NAUTIL followed by CORAL")
        self.pc_menu()
        self.press("DOWN")
        self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 1, "PC did not open Deposit")
        self.press("DOWN", frames=3, settle=30)
        for settle in (45, 60, 150):
            self.press("A", settle=settle)
        self.require(self.child()["box"] == 0, "CORAL was not deposited normally")
        self.checkpoint("coral-boxed")
        self.close_menus()

    def withdraw_child(self):
        self.require(self.map_of(self.emu.state()) == (2, 2), "Withdrawal starts inside Oldale Pokemon Center")
        self.require(self.child()["box"] == 0, "Expected normally boxed CORAL")
        slot = self.child()["slot"]
        self.pc_menu()
        self.press("DOWN")
        self.press("DOWN")
        self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 2, "PC did not open Withdraw")
        for _ in range(slot // 6):
            self.press("DOWN", frames=3, settle=30)
        for _ in range(slot % 6):
            self.press("RIGHT", frames=3, settle=30)
        self.press("A", settle=45)
        self.press("A", settle=150)
        self.require(self.child()["box"] == -1, "CORAL was not withdrawn normally")
        self.checkpoint("coral-withdrawn")
        self.close_menus()
        self.return_lab()

    def finish(self):
        self.require(self.free(self.emu.state()), "Finish requires native field controls")
        self.child()
        self.report.update(status="passed-state-assertions", visual_review="pending", final_state=self.emu.state())
        self.write_report()


def archive_diagnostic_epoch(directory, reason):
    """Preserve an unsaved harness attempt; never issue game inputs or edit saves."""
    directory = directory.resolve()
    seed = json.loads((directory / "seed.json").read_text())
    checks.require(set(seed) == {"path", "sha256"}
                   and checks.digest(seed["path"]) == seed["sha256"]
                   and checks.digest(directory / "emerald-hack.sav") == seed["sha256"],
                   "Diagnostic restart requires the unchanged isolated copied seed")
    report_path = directory / "coral-report.json"
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    checks.require(report.get("status") != "passed-state-assertions" and not report.get("diagnostic_prelude"),
                   "Do not replace accepted evidence or nest diagnostic epochs")
    inputs_bytes = (directory / "inputs.jsonl").read_bytes()
    rows = [json.loads(line) for line in inputs_bytes.splitlines()]
    checks.require(rows and rows[-1]["command"].split("|")[1] == "release"
                   and all(row["state"].get("saved") == 0 for row in rows),
                   "Unsaved diagnostic must finish with released input and no ordinary Save")
    name = "preview-choice-race-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    archive = directory / "diagnostics" / name
    archive.mkdir(parents=True, exist_ok=False)
    (archive / "coral-report.json").write_bytes(report_bytes)
    (archive / "inputs.jsonl").write_bytes(inputs_bytes)
    (archive / "state.json").write_bytes((directory / "state.json").read_bytes())
    prelude = {"schema_version": 1, "reason": reason, "directory": str(archive),
               "input_count": len(rows), "input_bytes": len(inputs_bytes),
               "inputs_sha256": checks.digest(archive / "inputs.jsonl"),
               "report_sha256": checks.digest(archive / "coral-report.json"),
               "state_sha256": checks.digest(archive / "state.json"),
               "unchanged_save_sha256": seed["sha256"],
               "recovery": "Ordinary emulator Reset and Continue required; no save or RAM editing."}
    (archive / "diagnostic.json").write_text(json.dumps(prelude, indent=2) + "\n")
    report.update(checkpoints=[], status="partial", diagnostic_prelude=prelude,
                  diagnostics=["Retained unsaved harness diagnostic: " + reason])
    report.pop("final_state", None)
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    return prelude


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "cancel", "box-parent", "unavailable", "recover-parent", "birth", "replay",
                                         "sheet", "summary", "box-child", "withdraw-child", "reload", "pt", "en", "capture", "finish", "archive-diagnostic"))
    parser.add_argument("--label", default="coral-party")
    args = parser.parse_args()
    if args.stage == "archive-diagnostic":
        print(json.dumps(archive_diagnostic_epoch(args.directory, args.label), indent=2))
        return
    run = CoralRun(args.directory)
    try:
        run.boot_continue()
        if args.stage == "boot": run.checkpoint("coral-seed-loaded")
        elif args.stage == "cancel": run.cancel()
        elif args.stage == "box-parent": run.box_founder()
        elif args.stage == "unavailable": run.unavailable()
        elif args.stage == "recover-parent":
            run.unbox_founder()
            run.checkpoint("coral-recovered")
        elif args.stage == "birth": run.admit()
        elif args.stage == "replay": run.replay_cross(args.label)
        elif args.stage == "sheet": run.coral_sheet(args.label)
        elif args.stage == "summary": run.child_summary()
        elif args.stage == "box-child": run.box_child()
        elif args.stage == "withdraw-child": run.withdraw_child()
        elif args.stage == "reload": run.save_reload(args.label)
        elif args.stage in ("pt", "en"): run.language(args.stage)
        elif args.stage == "capture": run.checkpoint(args.label)
        elif args.stage == "finish": run.finish()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
