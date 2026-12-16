"""V21 six-case arc through ordinary buttons on isolated genuine V20 saves.

One controller owns one run at a time. No emulator launch, RAM/save patching,
save states, network, inference or artificial calendar is provided here.
Screenshots remain pending visual review after state assertions pass.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


science = module("science_arc_v20", "run-helix-science-e2e.py")
audit = module("science_arc_readonly_decoder", "audit-helix-science.py")

SEEDS = {
    ("en", "primary"): "8062782305b8d66a80abd5dc93d761e23bdf8334734561c8363f0edb514aac69",
    ("pt", "primary"): "71fc5969e0a05d5fa9c6305796731e233ee4050645f29fc5dbe54c20bf657309",
    ("en", "legacy"): "902652d8d9032c19ec10c39a282b7110a70f07e759072b7f5b61c6d7e1699443",
    ("pt", "legacy"): "80a36b5f4eb8a88032e2615a0ee17270c5372303ec4d057b836d2d204fefab8b",
}
PRIMARY_STAGES = ("boot", "cases", "install", "pc", "move", "regression", "finish")
LEGACY_STAGES = ("boot", "finish")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def decode(raw):
    """Read both immutable editions; never repair or migrate captured bytes."""
    require(type(raw) is str and len(raw) == 128, "Science observation must be 64 bytes")
    data = bytes.fromhex(raw)
    edition = struct.unpack_from("<H", data, 6)[0] if any(data) else 2
    require(edition in (1, 2), "Unknown science catalogue edition")
    result = audit.science_record(data, edition)
    result.setdefault("edition", 0)
    return result


def semantic(record):
    return {key: deepcopy(value) for key, value in record.items()
            if key not in ("raw", "crc32", "status")}


def assert_note(before_raw, after_raw, case, hypothesis, conclusion):
    """Assert the only allowed confirmed-note delta, including V20 continuity."""
    require(type(case) is int and 0 <= case < 6, "Unsupported case index")
    require(hypothesis in (1, 2, 3) and conclusion in (1, 2, 3), "Unsupported answer")
    before, after = decode(before_raw), decode(after_raw)
    expected = semantic(before)
    bit = 1 << case
    expected["edition"] = 2
    expected["seen"] |= bit
    expected["evidence"] |= bit
    expected["completed"] |= bit
    expected["stages"][case] = 4
    if not expected["hypotheses"][case]:
        expected["hypotheses"][case] = hypothesis
    expected["conclusions"][case] = conclusion
    if not expected["receipts"][case]:
        expected["receipts"][case] = before["completed"].bit_count() + 1
    require(semantic(after) == expected,
            "Confirmed note changed a frozen hypothesis, another case, receipt or exhibition")
    if semantic(before) == expected:
        require(after_raw == before_raw, "Exact note replay changed saved bytes")


def assert_exhibition(before_raw, after_raw, location, card):
    require(location in (1, 2) and type(card) is int and 1 <= card <= 6,
            "Unsupported exhibition destination/card")
    before, after = decode(before_raw), decode(after_raw)
    require(before["edition"] == 2 and before["completed"] & (1 << (card - 1)),
            "Exhibition requires a completed edition-2 case")
    expected = semantic(before)
    old = before["exhibition"]
    changed = (old["location"], old["card"]) != (location, card)
    require(not changed or old["receipt"] < 65535, "Exhibition receipt would overflow")
    expected["exhibition"] = dict(location=location, card=card,
                                  receipt=old["receipt"] + int(changed))
    require(semantic(after) == expected, "Exhibition changed notes or repeated/lost its effect")
    if not changed:
        require(after_raw == before_raw, "Exhibition replay changed saved bytes")


def check_binding(report, manifest, seed, language, route):
    expected = {key: manifest[key] for key in
                ("rom_sha256", "elf_sha256", "source_identity_sha256")}
    expected.update(seed=seed, language=int(language == "pt"), route=route,
                    condition=2 if language == "pt" else 1, prediction=1,
                    suite="helix-science-v21")
    require(all(report.get(key) == value for key, value in expected.items()),
            "Science arc resumed with another build, source, seed, language or route")


def routing_source(manifest, *, root=ROOT):
    """Bind pathfinding to the retained and still-identical candidate sources."""
    root = Path(root).resolve()
    snapshot = Path(manifest["science_source_snapshot"]).resolve()
    game = (snapshot.parent / "game").resolve()
    require(game.is_dir() and snapshot.is_relative_to(root / "artifacts/helix-science-v21")
            and game.is_relative_to(root / "artifacts/helix-science-v21"),
            "The exact isolated candidate map sources are missing")
    retained = json.loads((snapshot / "manifest.json").read_text())
    expected = {key: retained[key] for key in
                ("game_revision", "tracked_patch_sha256", "untracked_files")}
    identity = sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
    require(identity == retained["source_identity_sha256"] == manifest["source_identity_sha256"],
            "Routing source snapshot fingerprint differs from the compiled build")
    require(sha256((snapshot / "game.patch").read_bytes()).hexdigest() == expected["tracked_patch_sha256"],
            "Retained routing source patch changed")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=game, text=True, timeout=20).strip()
    patch = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--"], cwd=game, timeout=20)
    names = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard", "-z"],
                                    cwd=game, timeout=20).decode().split("\0")
    current = {"game_revision": revision, "tracked_patch_sha256": sha256(patch).hexdigest(),
               "untracked_files": {name: sha256((game / name).read_bytes()).hexdigest()
                                   for name in sorted(names) if name and (game / name).is_file()}}
    require(current == expected, "Candidate routing sources changed since the exact ROM was built")
    for name, expected_hash in expected["untracked_files"].items():
        relative = Path(name)
        require(not relative.is_absolute() and ".." not in relative.parts,
                "Unsafe retained routing source path")
        require(sha256((snapshot / "untracked" / relative).read_bytes()).hexdigest() == expected_hash,
                "Retained routing source file changed")
    return game


class ScienceArcRun(science.ScienceRun):
    def __init__(self, directory, language="en", route="primary"):
        require((language, route) in SEEDS, "Unknown science arc route")
        super().__init__(directory, language)
        require(self.manifest.get("science", {}).get("edition") == 2,
                "The arc requires an exact catalogue-edition-2 build")
        require(self.seed["sha256"] == SEEDS[language, route],
                "Use the pinned genuine V20d ordinary-save checkpoint")
        require(sha256((self.directory / "emerald-hack.gba").read_bytes()).hexdigest()
                == self.manifest["rom_sha256"], "Played ROM differs from build")
        launch = json.loads((self.directory / "run.json").read_text())
        require(launch.get("mode") == "fixture" and launch.get("native_offline") is True,
                "Arc proof requires native-offline fixture mode")
        self.report_path = self.directory / "science-arc-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            check_binding(self.report, self.manifest, self.seed, language, route)
        else:
            self.report.update(suite="helix-science-v21", route=route, checkpoints=[],
                               ordinary_saves=[], stages=[], status="partial",
                               visual_review="pending", coverage={})
        self.prefix = "science-arc-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        self._bind_routes()

    def _bind_routes(self):
        # Old runners use active game/. Read this exact candidate's map sources
        # for pathfinding; actual movement/collision always comes from the ROM.
        import e2e_paths
        game = routing_source(self.manifest)
        e2e_paths.GAME = game
        self.report["routing_source"] = str(game)
        self.report["routing_source_identity_sha256"] = self.manifest["source_identity_sha256"]

    def exhibition(self):
        current = self.science().get("exhibition")
        require(type(current) is dict, "V21 exhibition observation is missing")
        return current

    def checkpoint(self, name, expected=None):
        super().checkpoint(name, expected)
        captured = self.report["checkpoints"][-1]["state"]
        decode(captured["science"]["raw"])
        first = next((entry["state"] for entry in self.report["checkpoints"]
                      if entry["name"] == "lab-seed-loaded"), None)
        if first is not None:
            self.require(captured["settings"]["language"] == self.report["language"],
                         "The route's saved language changed")
        self.write_report()

    def picker(self, case, label):
        self.smenu(4, label)
        self.select(case)
        if case is not None and case != 6:
            self.require(self.science()["caseIndex"] == case, "Wrong notebook case selected")

    def smenu(self, menu, label):
        self._await_menu(self.science, menu, label)

    def _await_menu(self, view, menu, label):
        for index in range(24):
            state = self.emu.state()
            if self.task(state, "Task_HandleMultichoiceInput"):
                break
            self.require(not self.free(state), "Dialogue ended before its expected menu")
            self.require(not self.menu(state), "Unexpected choice while waiting for a menu")
            self.checkpoint(label + "-text-" + str(index))
            state = self.emu.state()
            if self.task(state, "Task_HandleMultichoiceInput"):
                break
            self.require(not self.free(state) and not self.menu(state),
                         "A different choice appeared during menu capture")
            self.press("A", frames=3, settle=100)
        self.require(self.task(self.emu.state(), "Task_HandleMultichoiceInput")
                     and view()["menu"] == menu, "Wrong science/exhibition menu")
        self.checkpoint(label)

    def choice(self, label):
        before = self.invariant()
        for index in range(24):
            state = self.emu.state()
            if self.task(state, "Task_HandleYesNoInput"):
                break
            self.require(not self.free(state) and not self.menu(state),
                         "Unexpected choice before the requested confirmation")
            self.checkpoint(label + "-text-" + str(index))
            state = self.emu.state()
            if self.task(state, "Task_HandleYesNoInput"):
                break
            self.require(not self.free(state) and not self.menu(state),
                         "A different choice appeared during confirmation capture")
            self.press("A", frames=3, settle=100)
        self.require(self.task(self.emu.state(), "Task_HandleYesNoInput"),
                     "Dialogue did not reach the native confirmation")
        self.checkpoint(label)
        self.require(self.invariant() == before, "Confirmation preview changed gameplay")

    def read_book(self, option, label, case=0):
        before = self.science()["raw"]
        self.book()
        self.select(option)
        if option == 1:
            self.picker(case, label + "-case-picker")
        self.smenu(1, label)
        self.select(None)
        self.feedback(label + "-closed")
        self.require(self.science()["raw"] == before, "Reading initialized or changed science progress")

    def study_case(self, case, hypothesis=1, conclusion=2, cancel=None):
        self.require(cancel in (None, "book", "picker", "picker-back", "hypothesis", "conclusion", "confirmation"),
                     "Unsupported study cancellation")
        before = self.science()["raw"]
        previous = decode(before)
        label = f"case-{case + 1:02d}-" + ("cancel-" + cancel if cancel else f"answer-{conclusion}")
        self.book()
        if cancel == "book":
            self.select(None)
        else:
            self.select(0)
            self.picker(None if cancel == "picker" else 6 if cancel == "picker-back" else case,
                        label + "-picker")
            if cancel in ("picker", "picker-back"):
                self.smenu(1, label + "-returned-book")
                self.select(None)
            else:
                if not previous["hypotheses"][case]:
                    self.smenu(2, label + "-hypothesis")
                    self.select(None if cancel == "hypothesis" else hypothesis - 1)
                else:
                    self.require(cancel != "hypothesis", "A completed case cannot choose another initial hypothesis")
                if cancel != "hypothesis":
                    self.smenu(3, label + "-evidence")
                    self.require(self.science()["raw"] == before, "Evidence preview wrote the saved record")
                    self.select(None if cancel == "conclusion" else conclusion - 1)
                    if cancel != "conclusion":
                        self.choice(label + "-confirmation")
                        self.require(self.science()["raw"] == before, "Unconfirmed choice wrote the saved record")
                        self.press("B" if cancel == "confirmation" else "A", frames=3, settle=100)
        self.feedback(label)
        self.require(not self.science()["pending"], "Study draft survived exit")
        after = self.science()["raw"]
        if cancel:
            self.require(after == before, "Cancelled study changed saved bytes")
        else:
            assert_note(before, after, case, hypothesis, conclusion)
        self.write_report()

    def emenu(self, menu, label):
        self._await_menu(self.exhibition, menu, label)

    def ada_root(self):
        self.village()
        self.talk("HelixFieldVillage", (20, 15))
        self.emenu(0, "ada-root-menu")

    def exhibition_menu(self):
        self.ada_root()
        self.select(0)
        self.emenu(1, "ada-exhibition-menu")

    def ada_plan(self, choice, label, wait=False):
        before = self.interview()["raw"], self.lab()["raw"]
        self.ada_root()
        self.select(1)
        self.imenu(1, label + "-question")
        self.require(self.lab()["medium"] == 1, "Practice planning requires the retained medium")
        if wait:
            self.emu.advance(240)
            self.require((self.interview()["raw"], self.lab()["raw"]) == before,
                         "Waiting selected a practice plan")
            self.checkpoint(label + "-still-waiting")
        self.select(choice)
        self.feedback(label)
        expected = before if choice is None or choice == 2 else (self.encoded(choice + 1), 0x7003)
        self.require((self.interview()["raw"], self.lab()["raw"]) == expected
                     and not self.interview()["pending"] and self.lab()["medium"] == 1,
                     "Practice plan changed cost or ignored the explicit answer")

    def ada(self, label="arc-ada-practice-replay"):
        self.ada_root()
        self.select(1)
        self.feedback(label)

    def configure_exhibition(self, location=1, card=1, cancel=None, refusal=None):
        self.require(location in (1, 2) and card in range(1, 7)
                     and cancel in (None, "root", "home", "card", "card-back", "site", "site-back", "confirmation")
                     and refusal in (None, "incomplete", "companion"), "Unknown exhibition action")
        before = self.science()["raw"]
        label = "exhibit-" + ("cancel-" + cancel if cancel else "refused-" + refusal if refusal
                              else f"site-{location}-card-{card}")
        self.ada_root()
        if cancel == "root":
            self.select(None)
        else:
            self.select(0)
            self.emenu(1, label + "-home")
            self.select(None if cancel == "home" else 1)
            if cancel != "home":
                self.emenu(2, label + "-card")
                self.select(None if cancel == "card" else 6 if cancel == "card-back" else card - 1)
                if cancel not in ("card", "card-back") and refusal != "incomplete":
                    self.emenu(3, label + "-site")
                    self.select(None if cancel == "site" else 2 if cancel == "site-back" else location - 1)
                    if cancel not in ("site", "site-back"):
                        self.choice(label + "-confirmation")
                        self.require(self.exhibition()["pending"] == 1
                                     and self.exhibition()["phase"] == 4
                                     and self.science()["raw"] == before,
                                     "Physical work was not staged until confirmation")
                        self.press("B" if cancel == "confirmation" else "A", frames=3, settle=100)
        self.feedback(label)
        self.require(not self.exhibition()["pending"] and not self.science()["pending"],
                     "Exhibition retained a draft after exiting")
        after = self.science()["raw"]
        if cancel or refusal:
            self.require(after == before, "Cancelled/refused exhibition changed saved bytes")
            if refusal:
                self.require(self.exhibition()["phase"] == (7 if refusal == "incomplete" else 8),
                             "Exhibition refused for another reason")
                if refusal == "companion":
                    self.require(self.exhibition()["result"] == 2,
                                 "Boxed companion was not rechecked at confirmation")
        else:
            assert_exhibition(before, after, location, card)
            self.require(self.exhibition()["result"] in (1, 3), "Exhibition failed its native confirmation")
        self.write_report()

    def panel(self, label, *, at_ada=False):
        before = self.science()["raw"]
        record = decode(before)
        if at_ada:
            self.exhibition_menu()
            self.select(0)
        else:
            self.require(record["exhibition"]["location"] in (1, 2), "Need an installed panel")
            self.village()
            point = (21, 10) if record["exhibition"]["location"] == 1 else (11, 20)
            self.walk("HelixFieldVillage", point)
            self.press("UP", frames=3, settle=90)
            self.checkpoint(label + "-visible")
            self.panel_objects(record["exhibition"]["location"])
            self.press("A", frames=3, settle=100)
        self.feedback(label)
        self.require(self.science()["raw"] == before, "Reading the panel changed progress")
        if record["exhibition"]["card"]:
            self.require(self.science()["caseIndex"] == record["exhibition"]["card"] - 1,
                         "The panel displayed another completed case")

    def panel_objects(self, location):
        objects = self.exhibition().get("objects")
        self.require(type(objects) is list, "Read-only exhibition object observations are missing")
        expected = (5, 21, 9) if location == 1 else (6, 11, 19)
        self.require(len(objects) == 1 and tuple(objects[0][key] for key in ("local_id", "x", "y")) == expected,
                     "Loaded map did not project exactly one panel at its saved site")

    def save_reload(self, label):
        before = self.science()["raw"]
        super().save_reload(label)
        self.require(self.science()["raw"] == before, "Save/Continue changed science bytes")
        self.report["ordinary_saves"][-1]["science_decoded"] = decode(before)
        self.write_report()


def stage(run, name):
    stages = LEGACY_STAGES if run.report["route"] == "legacy" else PRIMARY_STAGES
    require(name in stages, "This stage does not belong to the selected route")
    require(run.report["stages"] == list(stages[:stages.index(name)]),
            "Stages must run once, in order; preserve failed attempts as diagnostics")
    run.boot_continue()
    if name == "boot":
        run.checkpoint("lab-seed-loaded")
        original = run.science()["raw"]
        record = decode(original)
        run.report["initial_science"] = record
        run.require(run.record()["recipe"] == run.report["language"] + 1,
                    "Selected language does not match its pinned founder seed")
        if run.report["route"] == "legacy":
            run.require(record["status"] == "legacy_zero", "Need untouched legacy science bytes")
        else:
            run.require(record["edition"] == 1 and record["completed"] == 1
                         and record["hypotheses"][0] == 1 and record["conclusions"][0] == 2
                         and record["receipts"][0] == 1, "Need the genuine V20d first-note record")
        run.read_book(2, "arc-lab-database")
        run.read_book(1, "arc-predecessor-note")
        for cancel in ("book", "picker", "picker-back", "conclusion", "confirmation"):
            run.study_case(0, conclusion=3, cancel=cancel)
        run.study_case(1, hypothesis=3, cancel="hypothesis")
        run.panel("arc-panel-not-installed", at_ada=True)
        run.configure_exhibition(card=2, refusal="incomplete")
        run.require(run.science()["raw"] == original, "Reading/cancellation migrated or initialized science bytes")
        run.save_reload("arc-read-cancel-retained")
        run.report["coverage"]["reading_and_cancellation_keep_original_bytes"] = True
    elif name == "cases":
        # This confirmation is the first edition migration. Case 1's genuine
        # first hypothesis and receipt must survive its revised conclusion.
        run.study_case(0, conclusion=3)
        run.save_reload("arc-v20-note-migrated")
        run.read_book(1, "arc-migrated-first-note")
        run.study_case(0, conclusion=3)
        # Exercise all three hypotheses and conclusions; an unsupported species
        # answer is explicitly revised, never reported as a scientific finding.
        for case, hypothesis, conclusion in ((1, 2, 2), (2, 3, 3), (3, 1, 1), (4, 2, 3), (5, 3, 3)):
            run.study_case(case, hypothesis=hypothesis, conclusion=conclusion)
            run.read_book(1, f"arc-case-{case + 1:02d}-saved-note", case)
            if case == 3:
                run.study_case(case, conclusion=3, cancel="confirmation")
                run.study_case(case, conclusion=3)
                run.study_case(case, conclusion=3)
            if case in (2, 5):
                run.save_reload(f"arc-cases-through-{case + 1:02d}")
        completed = decode(run.science()["raw"])
        run.require(completed["completed"] == 63 and completed["receipts"] == [1, 2, 3, 4, 5, 6],
                    "Six distinct case completions were not retained")
        run.report["coverage"].update(six_cases=True, all_three_hypotheses=True,
                                       all_three_conclusions=True, revision_and_replay=True,
                                       genuine_v20_confirmation_migration=True)
    elif name == "install":
        for cancel in ("root", "home", "card", "card-back", "site", "site-back", "confirmation"):
            run.configure_exhibition(cancel=cancel)
        run.save_reload("arc-exhibition-cancelled")
        run.configure_exhibition(location=1, card=1)
        run.panel("arc-first-panel-card-01")
        run.save_reload("arc-exhibition-installed")
        run.panel("arc-first-panel-continued")
        run.configure_exhibition(location=1, card=6)
        run.panel("arc-panel-card-06")
        run.save_reload("arc-exhibition-card-changed")
        run.panel("arc-card-change-continued")
        run.configure_exhibition(location=1, card=6)
        run.save_reload("arc-exhibition-replayed")
        run.report["coverage"].update(exhibition_install=True, exhibition_card_change=True,
                                       exhibition_replay=True, exhibition_cancellations=True)
    elif name == "pc":
        run.laboratory()
        before = run.science()["raw"]
        if run.record()["recipe"] == 1:
            run.box_founder()
            run.save_reload("arc-founder-boxed")
            run.read_book(1, "arc-boxed-notebook", case=5)
            run.panel("arc-boxed-panel-read")
            run.configure_exhibition(location=2, card=6, refusal="companion")
            run.require(run.science()["raw"] == before, "Boxed reading/refusal changed the notebook")
            run.save_reload("arc-boxed-refusal-retained")
            run.laboratory()
            run.unbox_founder()
            run.configure_exhibition(location=2, card=6)
            run.panel("arc-companion-recovered-panel")
            run.save_reload("arc-companion-recovered")
            run.report["coverage"]["boxed_companion"] = "deposit-read-refuse-withdraw-recover"
        else:
            run.pc_inspect()
            run.require(run.science()["raw"] == before, "Last-party refusal changed science progress")
            run.save_reload("arc-last-party-retained")
            run.report["coverage"]["boxed_companion"] = "native-last-party-refusal-only"
    elif name == "move":
        current = decode(run.science()["raw"])["exhibition"]["location"]
        destination = 3 - current
        run.configure_exhibition(location=destination, card=6, cancel="confirmation")
        run.configure_exhibition(location=destination, card=6)
        run.panel("arc-panel-moved")
        run.save_reload("arc-exhibition-moved")
        run.panel("arc-moved-panel-continued")
        run.configure_exhibition(location=destination, card=6)
        run.report["coverage"]["exhibition_movement"] = True
    elif name == "regression":
        before = run.science()["raw"]
        run.require(run.care_state() == 2, "Pinned routes require the completed earlier watering")
        run.replay_care()
        run.collisions("arc-watering-retained")
        run.report["coverage"]["watering"] = "completed-bench-and-resident-replay-plus-both-collisions"
        run.require(not run.lab()["raw"] & 0x40, "Pinned first-note source must precede its assay")
        run.ada_plan(None, "arc-practice-plan-cancel", wait=True)
        run.ada_plan(run.report["condition"] - 1, "arc-practice-plan")
        run.assay(cancel="confirm")
        run.assay()
        run.save_reload("arc-practice-assay-completed")
        run.mira()
        run.feedback("arc-practice-assay-replay")
        run.ada("arc-ada-remembers-assay")
        run.read_book(1, "arc-notebook-without-medium", case=5)
        run.require(run.lab()["medium"] == 0 and run.science()["raw"] == before,
                    "Earlier watering/assay changed science or failed its one-medium cost")
        run.report["coverage"]["assay"] = "plan-cancel-confirm-cancel-native-result-and-replay"
    elif name == "finish":
        if run.report["route"] == "legacy":
            run.require(run.science()["raw"] == "00" * 64, "Legacy reading initialized science progress")
        else:
            run.require(decode(run.science()["raw"])["completed"] == 63, "The six-case arc is incomplete")
            run.panel("arc-final-panel")
        run.laboratory()
        run.locked_preview("arc-coral-still-blocked")
        run.sheet("arc-founder-identity-dna")
        run.summary()
        run.save_reload("arc-final")
        run.report.update(status="passed-state-assertions", visual_review="pending", final_state=run.emu.state())
    run.report["stages"].append(name)
    run.write_report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=PRIMARY_STAGES)
    parser.add_argument("--language", choices=("en", "pt"), default="en")
    parser.add_argument("--route", choices=("primary", "legacy"), default="primary")
    args = parser.parse_args()
    # A second controller must fail before it can even read/send a game input.
    with (args.directory / ".science-arc-controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = ScienceArcRun(args.directory, args.language, args.route)
        try:
            stage(run, args.stage)
        except BaseException as error:
            run.report.setdefault("diagnostics", []).append(str(error))
            run.write_report()
            raise
        finally:
            run.emu.command("release")


if __name__ == "__main__":
    main()
