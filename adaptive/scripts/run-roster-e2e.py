"""Verify the two-individual roster through ordinary input and read-only snapshots.

Load prepare-e2e.py's isolated Lua bootstrap. Observe events around normal UI
interactions with --stage observe --event EVENT; use --stage adventure during a
single battle with the child active; --stage storage --storage-state boxed/party
records completed PC transfers. --stage finish requires the earlier evidence,
saves normally, disconnects, resets and Continue-reloads. Screenshot review is
still required. Source seeds are never overwritten; this runner never patches RAM.

Events: baseline, adopted, age-before, age-after, edit-before, edit-preview,
edit-declined, edit-somatic, edit-germline, signal-low, signal-high.
An edit-before is required for every new preview sequence. Age before/after may
span several ordinary rests. Full evidence requires maturation to seven days.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import struct
import zlib

_spec = importlib.util.spec_from_file_location("companion_e2e", Path(__file__).with_name("run-companion-e2e.py"))
assert _spec and _spec.loader
_companion = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_companion)
_lifecycle = _companion._lifecycle

EVENTS = ("baseline", "adopted", "age-before", "age-after", "edit-before", "edit-preview",
          "edit-declined", "edit-somatic", "edit-germline", "signal-low", "signal-high")
NATIVE_FIELDS = ("personality", "ot_id", "experience", "level", "hp", "max_hp", "moves", "pp")


def decode_extension(raw: str, expected_crc: int) -> dict:
    """Independently validate all persistent extension bytes, not a Lua boolean."""
    data = bytes.fromhex(raw)
    if len(data) != 28:
        raise ValueError("Roster extension must be exactly 28 bytes")
    if data == bytes(28):
        return {"legacy": True, "issued": False, "phenotype_revision": 0, "genotype_revision": 0,
                "original_days": 0, "child_days": 0, "manifest_crc": 0}
    magic, version, flags, phenotype, genotype, original, child, manifest, reserved, crc = struct.unpack("<IBBBBHHI8sI", data)
    if (magic != 0x31525541 or version != 1 or flags not in (0, 1)
            or not 0 <= genotype <= phenotype <= 1 or manifest != expected_crc
            or reserved != bytes(8) or crc != zlib.crc32(data[:24])
            or (flags == 0 and (child or phenotype or genotype))):
        raise ValueError("Invalid roster extension identity, revisions, flags, reserved bytes or CRC")
    return {"legacy": False, "issued": bool(flags), "phenotype_revision": phenotype,
            "genotype_revision": genotype, "original_days": original, "child_days": child,
            "manifest_crc": manifest}


def stage_for_days(days: int) -> int:
    return 0 if days < 3 else 1 if days < 7 else 2


class RosterRun(_companion.CompanionRun):
    def __init__(self, directory: Path, *, stage: str = "observe"):
        # Reuse the isolated-run/ROM/source-seed checks, but keep this suite's
        # persisted evidence completely separate from the Lumifin-only report.
        super().__init__(directory, True, stage=stage)
        self.report_path = self.directory / "roster-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            if self.report.get("rom_sha256") != self.manifest["rom_sha256"] or self.report.get("seed") != self.seed:
                raise ValueError("Cannot resume roster evidence for another ROM or source seed")
        else:
            self.report = {"suite": "compiled-roster-life-history", "status": "partial_state_assertions",
                "rom_sha256": self.manifest["rom_sha256"], "elf_sha256": self.manifest.get("elf_sha256"),
                "source_identity_sha256": self.manifest.get("source_identity_sha256"), "seed": self.seed,
                "mode": "fixture", "input_method": "ordinary GBA buttons only", "checkpoints": [],
                "stages": [], "milestones": {}, "visual_review": "required; not automatically certified"}
        self.prefix = datetime.now(timezone.utc).strftime("roster-%Y%m%dT%H%M%S")
        self.native_identity = self.report.get("native_identity")
        self.original_identity = self.report.get("original_native_identity")
        self.original_baseline = self.report.get("original_baseline")
        self.descriptor = self.report.get("descriptor")

    @staticmethod
    def roster(state: dict) -> dict:
        return state.get("roster") or {}

    def assert_roster(self, state: dict) -> dict:
        roster = self.roster(state)
        self.require(roster.get("valid") is True, "Read-only roster ABI is missing or invalid")
        descriptor = roster.get("descriptor")
        self.require(isinstance(descriptor, list) and len(descriptor) == 8, "Invalid compiled roster descriptor")
        self.require(descriptor[0] != descriptor[1] and descriptor[0] != _companion.SPECIES
                     and descriptor[2] != _companion.PERSONALITY, "Child must have distinct compiled native identity")
        self.require(descriptor[5] <= descriptor[3] < 13 <= descriptor[4] and descriptor[6:] == [3, 7],
                     "Expected bounded low/high signal variants and maturation thresholds")
        if self.descriptor is None:
            self.descriptor = descriptor
            self.report["descriptor"] = descriptor
            self.report["expected_manifest_crc"] = roster["expected_manifest_crc"]
        self.require(descriptor == self.descriptor and roster["expected_manifest_crc"] == self.report["expected_manifest_crc"],
                     "Compiled roster descriptor or manifest changed")
        decoded = decode_extension(roster["raw"], roster["expected_manifest_crc"])
        for field, value in decoded.items():
            self.require(roster.get(field) == value, f"Roster snapshot disagrees with raw bytes: {field}")
        self.require(self.individual(state).get("valid") is True, "Original Lumifin registry is invalid")
        if self.report.get("original_raw") is not None:
            self.require(roster.get("original_raw") == self.report["original_raw"], "Original 76-byte registry changed")
        return roster

    def original(self, state: dict) -> dict:
        matches = _companion.CompanionRun.companions(state)
        self.require(len(matches) == 1 and matches[0].get("checksum_valid") is True,
                     "Expected exactly one checksum-valid original Lumifin")
        mon = matches[0]
        observed = {key: mon[key] for key in _companion.NATIVE_IDENTITY_FIELDS}
        if self.original_identity is not None:
            self.require(observed == self.original_identity, "Original Lumifin native identity changed")
        if self.original_baseline is not None:
            for field in ("level", "experience", "moves"):
                self.require(mon[field] == self.original_baseline[field], f"Original Lumifin {field} changed")
        return mon

    def assert_identity(self, state: dict | None = None):
        state = self.emu.state() if state is None else state
        _lifecycle.LifecycleRun.assert_identity(self, state)
        self.assert_roster(state)
        self.original(state)

    def children(self, state: dict) -> list[dict]:
        descriptor = self.roster(state).get("descriptor", [])
        if len(descriptor) != 8:
            return []
        return [mon for area in ("party", "boxed") for mon in self.companion(state).get(area, [])
                if mon.get("species") in descriptor[:2] or mon.get("personality") == descriptor[2]]

    def assert_companion(self, state: dict | None = None, *, location=None, initial=False) -> dict:
        state = self.emu.state() if state is None else state
        self.assert_identity(state)
        roster = self.roster(state)
        self.require(roster["issued"], "Child has not been issued")
        matches = self.children(state)
        self.require(len(matches) == 1, "Expected exactly one child across party and every PC box")
        mon = matches[0]
        self.require(mon.get("checksum_valid") is True, "Child encrypted Pokemon checksum is invalid")
        species = self.descriptor[roster["phenotype_revision"]]
        self.require(mon["species"] == species and mon["personality"] == self.descriptor[2],
                     "Child species/personality differs from committed phenotype")
        self.require(mon["ot_id"] == self.original(state)["ot_id"], "Child original trainer differs from preserved save")
        if self.native_identity:
            self.require(all(mon[key] == self.native_identity[key] for key in ("personality", "ot_id")),
                         "Child native identity changed")
        self.native_identity = {key: mon[key] for key in _companion.NATIVE_IDENTITY_FIELDS}
        self.report["native_identity"] = self.native_identity
        if location:
            self.require(mon in self.companion(state).get(location, []), f"Child is not in {location}")
        if initial:
            self.require(mon["level"] == 5 and mon["experience"] == 125 and mon["moves"] == _companion.STARTER_MOVES,
                         "Child hatch must retain authored level-five moves and XP")
        return mon

    def checkpoint(self, name, expected=None):
        return super().checkpoint(name.replace("lumifin", "child"), expected)

    def latest(self, event: str) -> dict:
        matches = [item for item in self.report["checkpoints"] if item.get("event") == event]
        self.require(bool(matches), f"Missing prior {event} checkpoint")
        self.verify_checkpoint_file(matches[-1])
        return matches[-1]

    def same_child(self, before: dict, after: dict, *, healing=False):
        old, new = self.assert_companion(before), self.assert_companion(after)
        for field in NATIVE_FIELDS:
            if healing and field in ("hp", "pp"):
                continue
            self.require(old[field] == new[field], f"Child {field} changed outside training/storage")

    def verify_event(self, event: str, before: dict | None, state: dict):
        roster = self.assert_roster(state)
        self.assert_identity(state)
        if event == "baseline":
            self.require(not roster["issued"] and not self.children(state), "Baseline must precede child adoption")
            self.require(self.original(state)["level"] == 7, "Preserve the source level-seven Lumifin")
            return
        self.assert_companion(state, location="party", initial=event == "adopted")
        if event == "adopted":
            self.require(before is not None and not self.roster(before)["issued"] and not self.children(before),
                         "Adoption needs an observed absent child")
            self.require(roster["child_days"] == 0, "Adopted child age must start at zero")
        elif event == "age-after":
            old = self.roster(before)
            delta = roster["child_days"] - old["child_days"]
            self.require(delta > 0 and roster["original_days"] - old["original_days"] == delta,
                         "Rest must advance both saved ages together")
            self.require((roster["phenotype_revision"], roster["genotype_revision"]) ==
                         (old["phenotype_revision"], old["genotype_revision"]), "Rest changed edits")
            self.same_child(before, state, healing=True)
        elif event in ("edit-preview", "edit-declined", "edit-somatic", "edit-germline"):
            old = self.roster(before)
            self.same_child(before, state)
            self.require((roster["original_days"], roster["child_days"]) ==
                         (old["original_days"], old["child_days"]), "Edit changed age")
            if event in ("edit-preview", "edit-declined"):
                self.require(roster["raw"] == old["raw"], "Preview/decline mutated persistent roster")
            if event == "edit-preview":
                self.require(roster["last_result"] == 9 and roster.get("preview_ready") is True,
                             "Edit preview was not observed")
                self.require(roster["vars"]["8005"] == 1 and roster["vars"]["8006"] in (1, 2), "Preview selection missing")
            elif event == "edit-declined":
                self.require(roster.get("preview_ready") is False, "Declined edit remains armed")
            else:
                self.require(roster["last_result"] == 10 and not roster.get("preview_ready"), "Edit commit not observed")
                self.require(roster["phenotype_revision"] == 1, "Edit phenotype missing")
                expected = old["genotype_revision"] if event == "edit-somatic" else 1
                self.require(roster["genotype_revision"] == expected, "Somatic/germline inheritance semantics changed")
                self.require(roster["raw"] != old["raw"], "Confirmed edit made no persistent change")
        elif event in ("signal-low", "signal-high"):
            high = event == "signal-high"
            expected = self.descriptor[4 if roster["phenotype_revision"] else 3]
            self.require(roster["vars"]["8005"] == 1 and roster["vars"]["8007"] == expected,
                         "Trait observation must select this child's actual signal")
            self.require(roster["last_result"] in (0, 1) and (expected >= 13) == high,
                         "Observed signal did not select the expected gameplay branch")
            self.require(roster.get("lab_clue") == int(high) and roster["child_days"] >= 7,
                         "Trait branch must persist the actual mature-child clue outcome")

    def observe(self, event: str):
        self.require(event in EVENTS, "Unknown observation event")
        state = self.emu.state()
        prior_event = {"adopted": "baseline", "age-after": "age-before", "edit-preview": "edit-before",
                       "edit-declined": "edit-before", "edit-somatic": "edit-before", "edit-germline": "edit-before"}.get(event)
        prior = self.latest(prior_event) if prior_event else None
        self.verify_event(event, prior["state"] if prior else None, state)
        if event == "baseline":
            mon = self.original(state)
            self.original_identity = {key: mon[key] for key in _companion.NATIVE_IDENTITY_FIELDS}
            self.original_baseline = dict(mon)
            self.report.update(original_native_identity=self.original_identity, original_baseline=mon,
                               original_raw=self.roster(state)["original_raw"])
        checkpoint = self.checkpoint(event)
        checkpoint["event"] = event
        if prior:
            checkpoint["before_screenshot"] = prior["screenshot"]
        if event in ("edit-declined", "edit-somatic", "edit-germline"):
            preview = self.latest("edit-preview")
            self.require(preview.get("before_screenshot") == prior["screenshot"], "Edit outcome needs its own observed preview")
            kind = preview["state"]["roster"]["vars"]["8006"]
            self.require(event == "edit-declined" or kind == (1 if event == "edit-somatic" else 2),
                         "Committed edit differs from preview kind")
            checkpoint["preview_screenshot"] = preview["screenshot"]
        self.write_report()

    def observe_storage(self, location: str):
        mon = self.assert_companion(location=location)
        milestone = "deposit" if location == "boxed" else "withdraw"
        if location == "party":
            self.milestone_checkpoint("deposit")
        checkpoint = self.checkpoint(f"child-{milestone}")
        checkpoint["storage_evidence"] = {"location": location, "box": mon["box"], "slot": mon["slot"]}
        self.mark(milestone, checkpoint)

    def choose_menu(self, index: int):
        self.confirm_until(lambda state: self.task(state, "Task_HandleMultichoiceInput"),
                           "field-lab choice menu", limit=16)
        # Script multichoices open at zero; six-entry menus wrap, so do not
        # attempt to home them by repeatedly pressing Up.
        for _ in range(index):
            self.press("DOWN", settle=12)
        self.press("A", settle=24)

    def confirm_until(self, predicate, description, limit=40):
        """Use a short new-key edge, then wait with all keys released.

        Long A holds can advance text and accept a newly opened choice before
        its state is observed, particularly while mGBA fast-forward is active.
        A missed transient choice must fail instead of implying confirmation.
        """
        for _ in range(limit):
            state = self.emu.state()
            if predicate(state):
                return state
            self.press("A", frames=8, settle=48)
        raise TimeoutError(f"No {description} after {limit} confirmations: {self.emu.state()}")

    def lab_menu(self, index: int):
        state = self.emu.state()
        self.require(self.free(state) and self.map_of(state) == (2, 0) and state["x"] == 2 and state["y"] == 3,
                     "Lab stage starts below the Oldale House1 scientist at (2,3)")
        self.press("UP")
        self.press("A")
        self.choose_menu(index)

    def lab_rest(self):
        old = self.roster(self.emu.state())
        self.lab_menu(2)
        self.confirm_until(lambda state: self.task(state, "Task_HandleYesNoInput"), "rest confirmation", limit=12)
        self.press("A")
        self.close_dialogue()
        new = self.roster(self.emu.state())
        self.require(new["original_days"] == old["original_days"] + 1, "Confirmed rest did not advance one day")
        self.assert_identity()

    def lab_preview(self, kind: int):
        self.observe("edit-before")
        self.lab_menu(4)
        self.choose_menu(kind - 1)
        self.confirm_until(lambda state: self.task(state, "Task_HandleYesNoInput"), "edit confirmation", limit=16)
        self.observe("edit-preview")

    def lab_notes(self, expected_stage: int):
        self.lab_menu(1)
        self.choose_menu(1)
        self.emu.wait(lambda state: self.roster(state).get("last_result") == expected_stage,
                      description="child life-stage notes")
        self.emu.advance(60)
        self.checkpoint(f"child-life-stage-{expected_stage}-notes")
        self.close_dialogue()

    def lab_clear_signal(self):
        """Observe discovery persistence, then the repeatable signal branch.

        The ordinary giveitem script uses VAR_0x8007 as scratch space. Its
        successful reward is retained as separate evidence; a second Listen
        skips that grant and pairs the real signal value with the saved clue.
        """
        self.lab_menu(3)
        self.choose_menu(1)
        self.close_dialogue()
        self.require(self.roster(self.emu.state()).get("lab_clue") == 1,
                     "Clear-signal discovery did not persist its clue")
        self.checkpoint("child-clue-reward-recorded")
        self.lab_menu(3)
        self.choose_menu(1)
        self.emu.wait(lambda state: self.roster(state).get("lab_clue") == 1
                      and self.roster(state).get("last_result") == 1
                      and self.roster(state).get("vars", {}).get("8007") == self.descriptor[4],
                      description="repeated clear signal with saved discovery")
        self.emu.advance(90)
        self.observe("signal-high")
        self.close_dialogue()

    def lab(self):
        """Complete lab mechanics using only its ordinary menu transitions."""
        self.nursery()
        self.development()

    def nursery(self):
        """Adopt without editing, allowing ordinary base-art summary inspection."""
        self.observe("baseline")
        for _ in range(max(0, 7 - self.roster(self.emu.state())["original_days"])):
            self.lab_rest()
        self.lab_menu(0)
        self.confirm_until(lambda state: self.task(state, "Task_HandleYesNoInput"), "child adoption confirmation", limit=12)
        before = self.roster(self.emu.state())["raw"]
        self.checkpoint("child-adoption-choice")
        self.press("B")
        self.close_dialogue()
        self.require(self.roster(self.emu.state())["raw"] == before and not self.children(self.emu.state()),
                     "Declined adoption changed saved roster")
        self.checkpoint("child-adoption-declined")
        self.lab_menu(0)
        self.confirm_until(lambda state: self.task(state, "Task_HandleYesNoInput"), "child adoption confirmation", limit=12)
        self.press("A")
        self.close_dialogue()
        self.observe("adopted")
        self.lab_notes(0)

    def development(self):
        """Mature and edit an adopted child after its base artwork was inspected."""
        self.assert_companion(location="party")
        roster = self.roster(self.emu.state())
        self.require(roster["phenotype_revision"] == 0 and roster["child_days"] <= 7,
                     "Development resumes only maturation before the first edit")
        for target_days in (3, 7):
            achieved = [item for item in self.report["checkpoints"] if item.get("event") == "age-after"
                        and self.roster(item["state"])["child_days"] == target_days]
            if achieved:
                # Revalidate the existing transition instead of replacing it
                # with a zero-day before/after pair on stage resumption.
                checkpoint = achieved[-1]
                prior = [item for item in self.report["checkpoints"]
                         if item["screenshot"] == checkpoint.get("before_screenshot")]
                self.require(len(prior) == 1, "Resumed age milestone lost its before-state evidence")
                self.verify_checkpoint_file(prior[0])
                self.verify_checkpoint_file(checkpoint)
                self.verify_event("age-after", prior[0]["state"], checkpoint["state"])
                continue
            current_days = self.roster(self.emu.state())["child_days"]
            self.require(current_days <= target_days, "Cannot recreate a missed life-stage checkpoint")
            lower_bound = 0 if target_days == 3 else 3
            age_events = [item for item in self.report["checkpoints"]
                          if item.get("event") in ("age-before", "age-after")]
            pending = age_events[-1] if age_events and age_events[-1].get("event") == "age-before" else None
            if pending is None:
                self.require(current_days == lower_bound, "Resuming midway needs the original age-before checkpoint")
                self.observe("age-before")
                pending = self.latest("age-before")
            self.require(lower_bound <= self.roster(pending["state"])["child_days"] < target_days,
                         "Pending age-before belongs to a different maturation interval")
            self.same_child(pending["state"], self.emu.state(), healing=True)
            for _ in range(target_days - current_days):
                self.lab_rest()
            self.observe("age-after")
            self.lab_notes(stage_for_days(target_days))
        self.lab_menu(3)
        self.choose_menu(1)
        self.close_dialogue()
        self.observe("signal-low")
        self.lab_preview(1)
        self.press("B")
        self.close_dialogue()
        self.observe("edit-declined")
        for kind, event in ((1, "edit-somatic"), (2, "edit-germline")):
            self.lab_preview(kind)
            self.press("A")
            self.emu.wait(lambda state: self.roster(state).get("last_result") == 10,
                          description="committed virtual edit")
            self.observe(event)
            self.close_dialogue()
        self.lab_clear_signal()

    def validate_milestones(self, *, require_reload=False):
        checkpoints = self.report["checkpoints"]
        by_image = {item["screenshot"]: (index, item) for index, item in enumerate(checkpoints)}
        self.require(len(by_image) == len(checkpoints), "Ambiguous duplicate checkpoint screenshots")
        for index, checkpoint in enumerate(checkpoints):
            self.verify_checkpoint_file(checkpoint)
            event = checkpoint.get("event")
            if event:
                reference = checkpoint.get("before_screenshot")
                prior = by_image.get(reference) if reference else None
                if reference:
                    self.require(prior is not None and prior[0] < index, "Missing/out-of-order before-state evidence")
                self.verify_event(event, prior[1]["state"] if prior else None, checkpoint["state"])
                if event in ("edit-declined", "edit-somatic", "edit-germline"):
                    preview = by_image.get(checkpoint.get("preview_screenshot"))
                    self.require(preview is not None and prior[0] < preview[0] < index
                                 and preview[1].get("event") == "edit-preview"
                                 and preview[1].get("before_screenshot") == reference,
                                 "Missing ordered preview/outcome evidence")
                    kind = preview[1]["state"]["roster"]["vars"]["8006"]
                    self.require(event == "edit-declined" or kind == (1 if event == "edit-somatic" else 2),
                                 "Outcome differs from preview edit kind")
        required = ("baseline", "adopted", "age-after", "edit-declined", "edit-somatic", "edit-germline", "signal-low", "signal-high")
        for event in required:
            self.latest(event)
        for life_stage in (1, 2):
            self.require(any(item.get("event") == "age-after"
                             and stage_for_days(item["state"]["roster"]["child_days"]) == life_stage
                             for item in checkpoints), "Full milestone requires observed juvenile and mature stages")
        adopted_index = by_image[self.latest("adopted")["screenshot"]][0]
        previous = adopted_index
        for milestone in ("battle", "deposit", "withdraw") + (("reload",) if require_reload else ()):
            index, checkpoint = self.milestone_checkpoint(milestone)
            self.require(index > previous, "Hatch/battle/storage/reload evidence is out of order")
            previous = index
            state = checkpoint["state"]
            mon = self.assert_companion(state, location="boxed" if milestone == "deposit" else "party")
            if milestone == "battle":
                evidence = checkpoint.get("battle_evidence", {})
                self.require(self.overworld(state) and self.companion(state).get("battle_outcome") == 1
                             and evidence.get("verified_move_inputs", 0) > 0 and evidence.get("outcome") == 1,
                             "Battle lacks actual child move input and completed victory")
                identity = {key: mon[key] for key in _companion.NATIVE_IDENTITY_FIELDS}
                self.require(evidence.get("active_identity") == identity, "Battle active child identity differs")
                starts = [item for item in checkpoints[adopted_index:index] if item["name"] == "child-battle-entered"
                          and item["state"]["frame"] >= evidence.get("started_frame", -1) and self.in_battle(item["state"])]
                self.require(bool(starts), "Victory lacks observed battle start")
                start_mon = self.assert_companion(starts[-1]["state"], location="party")
                self.require(mon["experience"] > start_mon["experience"], "Won battle did not award observed child XP")
                self.require(self.roster(state)["child_days"] == self.roster(starts[-1]["state"])["child_days"],
                             "Battle XP changed biological age")
            elif milestone in ("deposit", "withdraw"):
                expected = "boxed" if milestone == "deposit" else "party"
                self.require(checkpoint.get("storage_evidence", {}).get("location") == expected,
                             "Storage evidence does not show a completed transfer")

    def save_and_reload(self):
        before = self.emu.state()
        raw = self.roster(before)["raw"]
        clue = self.roster(before)["lab_clue"]
        super().save_and_reload()
        after = self.emu.state()
        self.require(self.roster(after)["raw"] == raw, "Age/edit/registry bytes changed across offline reload")
        self.require(self.roster(after)["lab_clue"] == clue, "Trait clue changed across offline reload")
        self.report["persistent_roster_after_reload"] = raw

    def run(self, *, event=None, storage_state=None):
        record = {"name": self.stage, "event": event, "status": "running",
                  "started_at_utc": datetime.now(timezone.utc).isoformat()}
        self.report["stages"].append(record)
        self.report["status"] = "running"
        try:
            self.emu.advance(12)
            if self.stage == "observe":
                self.observe(event)
            elif self.stage == "lab":
                self.lab()
            elif self.stage == "nursery":
                self.nursery()
            elif self.stage == "development":
                self.development()
            elif self.stage == "adventure":
                self.win_battle(name="child-won-battle")
            elif self.stage == "storage":
                self.require(storage_state in ("party", "boxed"), "Specify --storage-state")
                self.observe_storage(storage_state)
            elif self.stage == "finish":
                self.finish()
            record["status"] = "passed_state_assertions"
            self.report["status"] = "passed_state_assertions" if self.stage == "finish" else "partial_state_assertions"
        except Exception as error:
            record["status"] = self.report["status"] = "failed"
            record["error"] = f"{type(error).__name__}: {error}"
            print(record["error"], flush=True)
            try:
                self.emu.capture(f"{self.prefix}-failure")
            except Exception as capture_error:
                record["capture_error"] = str(capture_error)
        finally:
            self.report["final_state"] = self.emu.state()
            try:
                self.emu.command("release")
            except Exception as release_error:
                record["release_error"] = str(release_error)
                record["status"] = self.report["status"] = "failed"
            unchanged = self.seed_path.is_file() and _lifecycle.sha256(self.seed_path) == self.seed["sha256"]
            self.report["source_seed_unchanged"] = unchanged
            if not unchanged:
                record["status"] = self.report["status"] = "failed"
                record["error"] = "Source seed changed during isolated run"
            record["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
            self.write_report()
            print(f"Report: {self.report_path}", flush=True)
        return 0 if record["status"] == "passed_state_assertions" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--stage", choices=("observe", "lab", "nursery", "development", "adventure", "storage", "finish"), default="observe")
    parser.add_argument("--event", choices=EVENTS)
    parser.add_argument("--storage-state", choices=("boxed", "party"))
    args = parser.parse_args()
    if args.stage == "observe" and not args.event:
        parser.error("--stage observe requires --event")
    return RosterRun(args.directory, stage=args.stage).run(event=args.event, storage_state=args.storage_state)


if __name__ == "__main__":
    raise SystemExit(main())
