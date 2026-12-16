"""Observe incompatible-save rejection in an isolated real mGBA run."""
from hashlib import sha256
import argparse
import importlib.util
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.rom_snapshot import decode_adventure_binding

spec = importlib.util.spec_from_file_location("adventure_runner", Path(__file__).with_name("run-adventure-e2e.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    run = runner.AdventureRun(args.directory)
    save = run.directory / "emerald-hack.sav"
    original = sha256(save.read_bytes()).hexdigest()
    try:
        run.emu.command("disconnect")
        run.press("START", settle=90)
        run.confirm_until(lambda s: run.task(s, "Task_AuroraIncompatibleSave"), "incompatible-content screen", limit=30)
        run.emu.advance(180)
        state = run.emu.state()
        binding = decode_adventure_binding(state["adventure"]["raw"], state["adventure"]["descriptor"], state["adventure"]["ids"])
        run.require(binding["state"] == "invalid", "Expected a save belonging to another package")
        run.require(not run.overworld(state), "Incompatible save rendered the overworld")
        run.checkpoint("incompatible-save-blocked")
        for key in ("A", "B", "START"):
            run.press(key, settle=60)
            after = run.emu.state()
            run.require(run.task(after, "Task_AuroraIncompatibleSave") and not run.overworld(after), "Input bypassed package rejection")
            run.require(after["adventure"]["raw"] == state["adventure"]["raw"], "Rejection altered the saved binding")
        run.require(sha256(save.read_bytes()).hexdigest() == original, "Rejected save was modified")
        run.checkpoint("incompatible-save-still-blocked")
        run.report.update(suite="incompatible-adventure-content", status="passed",
                          copied_save_sha256=original, copied_save_unchanged=True,
                          visual_review="pending screenshot inspection")
        run.write_report()
    finally:
        run.emu.command("release")


if __name__ == "__main__":
    main()
