"""First real study: ordinary game inputs, native offline saves, no RAM writes."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import argparse
import importlib.util
import json
import struct
import time
import zlib

spec = importlib.util.spec_from_file_location("science_interview", Path(__file__).with_name("run-helix-interview-e2e.py"))
interview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(interview)


def decode(raw):
    data = bytes.fromhex(raw)
    if data == bytes(64):
        return dict(empty=True, hypothesis=0, conclusion=0, receipt=0)
    assert len(data) == 64
    assert struct.unpack_from("<IHH", data) == (0x31534348, 1, 1)
    assert struct.unpack_from("<I", data, 8)[0] == zlib.crc32(data[:8] + bytes(4) + data[12:])
    return dict(empty=False, seen=data[12], evidence=data[13], completed=data[14],
                hypothesis=data[16], conclusion=data[22], receipt=struct.unpack_from("<H", data, 28)[0])


class ScienceRun(interview.InterviewRun):
    def __init__(self, directory, language="en"):
        super().__init__(directory, language, 2 if language == "pt" else 1, 1)
        self.report_path = self.directory / "science-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"]
                         and self.report["elf_sha256"] == self.manifest["elf_sha256"]
                         and self.report["source_identity_sha256"] == self.manifest["source_identity_sha256"]
                         and self.report["seed"] == self.seed
                         and self.report["language"] == int(language == "pt")
                         and self.report["condition"] == (2 if language == "pt" else 1)
                         and self.report["prediction"] == 1,
                         "Science run selection changed")
        else:
            self.report.update(suite="helix-science-v20", checkpoints=[], ordinary_saves=[], status="partial")
        self._science_last = None
        self._science_last_advance = time.monotonic()
        self.wait_science_observer()
        original_state = self.emu.state
        def state():
            current = original_state()
            current["science"] = self.science()
            return current
        self.emu.state = state
        self.prefix = "science-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def science(self):
        path = self.directory / "science-state.json"
        for attempt in range(10):
            try:
                current = json.loads(path.read_text())
                age = time.time() - path.stat().st_mtime
                break
            except (OSError, json.JSONDecodeError):
                time.sleep(0.02)
        else:
            raise AssertionError("Science observer unavailable")
        tick, generation = current.get("observer_tick"), current.get("observer_generation")
        if (type(tick) is not int or tick < 10 or tick % 10
                or type(generation) is not int or generation < 1):
            raise AssertionError("Science observer has no valid frame stamp; reload its bootstrap")
        if not -1 <= age < 3:
            raise AssertionError("Science observer stopped updating its sidecar")
        now = time.monotonic()
        if self._science_last is not None:
            old_generation, old_tick = self._science_last
            if generation != old_generation or tick < old_tick:
                raise AssertionError("Science observer restarted during this controller stage")
            if tick > old_tick:
                self._science_last_advance = now
            elif now - self._science_last_advance >= 3:
                raise AssertionError("Science observer frame stamp stopped advancing")
        self._science_last = generation, tick
        return current

    def wait_science_observer(self):
        # A fresh controller must see the observer advance before sending input;
        # merely finding JSON left by an earlier stage is insufficient.
        first = self.science()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            time.sleep(0.02)
            current = self.science()
            if current["observer_tick"] > first["observer_tick"]:
                return
        raise AssertionError("Science observer did not advance before controller start")

    def smenu(self, menu, label):
        for index in range(24):
            if self.task(self.emu.state(), "Task_HandleMultichoiceInput"):
                break
            self.require(not self.free(self.emu.state()), "Study ended before menu")
            self.checkpoint(label + "-text-" + str(index))
            if self.task(self.emu.state(), "Task_HandleMultichoiceInput"):
                break
            self.press("A", frames=3, settle=100)
        self.require(self.task(self.emu.state(), "Task_HandleMultichoiceInput")
                     and self.science()["menu"] == menu, "Wrong science menu")
        self.checkpoint(label)

    def book(self):
        super().mira()
        self.smenu(0, "mira-main")
        self.select(0)
        self.smenu(1, "notebook")

    def mira(self):
        # Existing regression routes explicitly select the retained practice test.
        super().mira()
        self.smenu(0, "mira-practice-menu")
        self.select(1)

    def study(self, cancel=None, choice=1):
        before = self.science()["raw"]
        previous = decode(before)
        self.book()
        if cancel == "book":
            self.select(None)
        else:
            self.select(0)
            if not previous["hypothesis"]:
                self.smenu(2, "initial-hypothesis")
                self.select(None if cancel == "hypothesis" else 0)
            if cancel != "hypothesis":
                self.smenu(3, "evidence-conclusion")
                self.require(self.science()["raw"] == before, "Preview wrote saved progress")
                self.select(None if cancel == "conclusion" else choice)
                if cancel != "conclusion":
                    self.choice("record-confirmation")
                    self.require(self.science()["raw"] == before, "Choice wrote before confirmation")
                    self.press("B" if cancel == "confirmation" else "A", frames=3, settle=100)
        self.feedback("study-" + ("cancel-" + cancel if cancel else "recorded"))
        after = self.science()["raw"]
        self.require(not self.science()["pending"], "Draft retained after leaving")
        if cancel:
            self.require(after == before, "B changed the saved note")
        else:
            state = decode(after)
            self.require(state["completed"] == 1 and state["hypothesis"] == 1
                         and state["conclusion"] == choice + 1 and state["receipt"] == 1,
                         "Saved conclusion/hypothesis/receipt differs")
        self.write_report()

    def read_book(self, option, label):
        before = self.science()["raw"]
        self.book()
        self.select(option)
        self.smenu(1, label)
        self.select(None)
        self.feedback(label + "-closed")
        self.require(self.science()["raw"] == before, "Read-only notebook changed save")

    def save_reload(self, label):
        before = self.science()["raw"]
        super().save_reload(label)
        self.require(self.science()["raw"] == before, "Science progress lost in Save/Continue")
        self.report["ordinary_saves"][-1]["science_raw"] = before
        self.write_report()


def stage(run, name):
    if name == "boot":
        run.boot_continue()
        run.checkpoint("lab-seed-loaded")
        run.require(decode(run.science()["raw"])["empty"], "Need an untouched legacy seed")
        run.require(run.emu.state()["settings"]["language"] == run.report["language"], "Seed language differs")
        run.read_book(2, "public-source")
        for point in ("book", "hypothesis", "conclusion", "confirmation"):
            run.study(cancel=point)
        run.save_reload("science-cancelled-legacy")
    elif name == "complete":
        run.study(choice=1)
        run.save_reload("science-first-note")
        run.read_book(1, "saved-note")
        run.study(cancel="confirmation", choice=2)
        run.study(choice=2)
        run.save_reload("science-revised-note")
        run.read_book(1, "revised-note")
        run.study(choice=2)
        run.save_reload("science-idempotent-replay")
    elif name == "regression":
        before = run.science()["raw"]
        run.ada_plan(run.report["condition"] - 1, "retained-ada-plan")
        run.assay(cancel="confirm")
        run.assay()
        run.save_reload("science-and-assay")
        run.read_book(1, "notebook-without-medium")
        run.require(run.lab()["medium"] == 0 and run.science()["raw"] == before,
                    "Notebook consumed medium or changed during assay")
        run.laboratory()
        run.locked_preview("science-coral-blocked")
        run.sheet("science-identity-retained")
        run.save_reload("science-final")
        run.report.update(status="passed-state-assertions", visual_review="pending", final_state=run.emu.state())
        run.write_report()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "complete", "regression"))
    parser.add_argument("--language", choices=("en", "pt"), default="en")
    args = parser.parse_args()
    run = ScienceRun(args.directory, args.language)
    try:
        stage(run, args.stage)
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error))
        run.write_report()
        raise
    finally:
        run.emu.command("release")
