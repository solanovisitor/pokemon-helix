"""Verify the native Lumifin milestone with ordinary GBA inputs in isolated mGBA.

Load an isolated run's bridge-bootstrap.lua before invoking this runner. Stages
resume companion-report.json, preserving screenshots and source-seed identity:

    uv run python scripts/run-companion-e2e.py artifacts/e2e/<run> --stage lifecycle
    uv run python scripts/run-companion-e2e.py artifacts/e2e/<run> --stage adventure
    uv run python scripts/run-companion-e2e.py artifacts/e2e/<run> --stage storage --storage-state boxed
    uv run python scripts/run-companion-e2e.py artifacts/e2e/<run> --stage storage --storage-state party
    uv run python scripts/run-companion-e2e.py artifacts/e2e/<run> --stage finish

Lifecycle starts in the unlocked completed-scene Littleroot save. Adventure
starts at an actual battle with Lumifin active. Storage records the result of
ordinary PC menu interactions, first deposited, then withdrawn. Finish saves
at the current location, resets, and verifies Continue restores that location
and the same native individual. Partial stages never certify the full milestone.
Screenshots require human visual review. No command patches RAM or loads states.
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

_spec = importlib.util.spec_from_file_location("lifecycle_e2e", Path(__file__).with_name("run-lifecycle-e2e.py"))
assert _spec and _spec.loader
_lifecycle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lifecycle)

ROOT = Path(__file__).resolve().parents[1]
SPECIES = 1573
PERSONALITY = 0xDEB3E252
STARTER_MOVES = [55, 33, 39, 48]
NATIVE_IDENTITY_FIELDS = ("species", "personality", "ot_id")


class CompanionRun(_lifecycle.LifecycleRun):
    def __init__(self, directory: Path, offline_hatch: bool = False, *, stage: str = "finish"):
        # LifecycleRun dispatches write_report in its constructor. Delay it so
        # merely preparing a continuation never changes an existing report.
        self._initializing = True
        super().__init__(directory, offline_hatch)
        self._initializing = False
        self.report_path = self.directory / "companion-report.json"
        if self.report_path.exists():
            previous = json.loads(self.report_path.read_text())
            if previous.get("rom_sha256") != self.manifest["rom_sha256"] or previous.get("seed") != self.seed:
                raise ValueError("Cannot resume a report for a different ROM or source seed")
            self.report = previous
        self.prefix = datetime.now(timezone.utc).strftime("companion-%Y%m%dT%H%M%S")
        self.stage = stage
        self.report["suite"] = "playable-companion"
        self.report.setdefault("stages", [])
        self.report.setdefault("milestones", {})
        self.identity = self.expected_identity()
        self.native_identity = self.report.get("native_identity")
        # Older manually captured checkpoints already contain the native data;
        # preserve them, and initialize continuity from their earliest valid mon.
        if self.native_identity is None:
            for checkpoint in self.report["checkpoints"]:
                state = checkpoint.get("state", {})
                matches = self.companions(state)
                if len(matches) == 1 and matches[0].get("checksum_valid") is True:
                    self.native_identity = {key: matches[0][key] for key in NATIVE_IDENTITY_FIELDS}
                    break
        if self.native_identity:
            self.report["native_identity"] = self.native_identity
        self.report["individual"] = self.identity

    def write_report(self):
        if getattr(self, "_initializing", False):
            return
        temporary = self.report_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.report, indent=2) + "\n")
        temporary.replace(self.report_path)

    @staticmethod
    def companion(state: dict) -> dict:
        return state.get("companion") or {}

    @classmethod
    def companions(cls, state: dict) -> list[dict]:
        native = cls.companion(state)
        return [mon for area in ("party", "boxed") for mon in native.get(area, [])
                if mon.get("species") == SPECIES and mon.get("personality") == PERSONALITY]

    @staticmethod
    def expected_identity() -> dict:
        individual_id = _lifecycle.INDIVIDUAL_ID
        experiment = json.loads((ROOT / "assets/identity/lineage/working-experiment.json").read_text())
        expected = next(item for item in experiment["individuals"] if item["id"] == individual_id)
        genome = expected["genotype"]["packed_hex"]
        source = ROOT / "assets/identity/lineage" / individual_id
        payload = (source / "front-64x64.4bpp").read_bytes() + (source / "front-64x64.gbapal").read_bytes()
        art_hash, art_crc = hashlib.sha256(payload).hexdigest(), zlib.crc32(payload)
        record = (struct.pack("<IHH", 0x31495541, 1, 3) + bytes.fromhex(individual_id)
                  + bytes.fromhex(genome) + bytes.fromhex(art_hash) + struct.pack("<I", art_crc))
        return {"individual_id": individual_id, "genome": genome, "asset_sha256": art_hash,
                "capsule_crc": art_crc, "metadata_crc": zlib.crc32(record)}

    def assert_companion(self, state: dict | None = None, *, location: str | None = None,
                         initial: bool = False) -> dict:
        state = self.emu.state() if state is None else state
        self.assert_identity(state)
        self.require(isinstance(state.get("companion"), dict), "Load controller with native companion decoding")
        matches = self.companions(state)
        self.require(len(matches) == 1, "Expected exactly one matching individual across party and all PC boxes")
        mon = matches[0]
        self.require(mon.get("checksum_valid") is True, "Native encrypted Pokemon checksum is invalid")
        self.require(isinstance(mon.get("ot_id"), int), "Native original-trainer identity is unavailable")
        observed = {key: mon[key] for key in NATIVE_IDENTITY_FIELDS}
        if self.native_identity is None:
            self.native_identity = observed
            self.report["native_identity"] = observed
        self.require(observed == self.native_identity, "Native species, personality or original trainer changed")
        if location:
            self.require(location in ("party", "boxed"), "Invalid location assertion")
            self.require(mon in self.companion(state)[location], f"Expected Lumifin in {location}")
        if initial:
            self.require(mon.get("level") == 5 and mon.get("experience") == 125, "Hatch must create authored level 5")
            self.require(mon.get("moves") == STARTER_MOVES, "Hatch moves differ from authored starter moves")
        return mon

    def checkpoint(self, name: str, expected: dict | None = None):
        super().checkpoint(name, expected)
        # Checkpoint captures retain native encrypted-data checksums and exact
        # metadata, rather than only a free-text claim that a stage succeeded.
        return self.report["checkpoints"][-1]

    def mark(self, milestone: str, checkpoint: dict):
        # Later practice battles/PC visits add evidence without replacing the
        # first completed milestone and making its valid order appear reversed.
        if milestone != "reload" and milestone in self.report["milestones"]:
            self.milestone_checkpoint(milestone)
            self.write_report()
            return
        self.report["milestones"][milestone] = {"checkpoint": checkpoint["name"],
            "frame": checkpoint["state"]["frame"], "screenshot": checkpoint["screenshot"]}
        self.write_report()

    def verify_checkpoint_file(self, checkpoint: dict):
        image = Path(checkpoint["screenshot"]).resolve()
        self.require(image.is_relative_to(self.directory) and image.is_file(), "Missing checkpoint screenshot evidence")
        self.require(_lifecycle.sha256(image) == checkpoint["screenshot_sha256"], "Checkpoint screenshot changed")

    def milestone_checkpoint(self, milestone: str) -> tuple[int, dict]:
        reference = self.report["milestones"].get(milestone)
        self.require(isinstance(reference, dict), f"Missing verified {milestone} milestone")
        matches = [(index, item) for index, item in enumerate(self.report["checkpoints"])
                   if item.get("name") == reference.get("checkpoint")
                   and item.get("state", {}).get("frame") == reference.get("frame")
                   and item.get("screenshot") == reference.get("screenshot")]
        self.require(len(matches) == 1, f"Unresolvable or ambiguous {milestone} checkpoint")
        self.verify_checkpoint_file(matches[0][1])
        return matches[0]

    def verify_hatch_evidence(self):
        existing = self.milestone_checkpoint("hatch")[1] if "hatch" in self.report["milestones"] else None
        empty_seen = False
        for item in self.report["checkpoints"]:
            state = item.get("state", {})
            if self.individual(state).get("valid") is False and not self.companions(state):
                empty_seen = True
            if (empty_seen and item["name"] in ("hatched-native-party", "native-party-hatched")
                    and (existing is None or item is existing)):
                self.assert_companion(state, location="party", initial=True)
                self.verify_checkpoint_file(item)
                if existing is None:
                    self.mark("hatch", item)
                return
        raise AssertionError("Full milestone requires preserved before/after hatch checkpoints, not only an existing mon")

    def validate_milestone_state(self, milestone: str, index: int, checkpoint: dict):
        self.verify_checkpoint_file(checkpoint)
        state = checkpoint["state"]
        self.assert_companion(state, location="boxed" if milestone == "deposit" else "party")
        if milestone == "battle":
            evidence = checkpoint.get("battle_evidence", {})
            self.require(self.overworld(state) and self.companion(state).get("battle_outcome") == 1,
                         "Victory checkpoint does not show a completed won battle")
            self.require(evidence.get("outcome") == 1 and evidence.get("verified_move_inputs", 0) > 0
                         and evidence.get("active_identity") == self.native_identity,
                         "Victory lacks verified move and individual evidence")
            starts = [item for item in self.report["checkpoints"][:index]
                      if item["name"] == "lumifin-battle-entered"
                      and evidence.get("started_frame", -1) <= item["state"]["frame"] <= state["frame"]
                      and self.in_battle(item["state"])]
            self.require(bool(starts), "Victory lacks an observed battle start")
            self.assert_companion(starts[-1]["state"], location="party")
            self.verify_checkpoint_file(starts[-1])
        elif milestone in ("deposit", "withdraw"):
            location = "boxed" if milestone == "deposit" else "party"
            self.require(checkpoint.get("storage_evidence", {}).get("location") == location,
                         f"Missing {location} storage evidence")

    def validate_milestones(self, *, require_reload: bool = False):
        """Revalidate evidence and recover older references to later repeats.

        Early runners overwrote the victory marker during later practice. All
        referenced evidence must still be valid; select the earliest real,
        valid ordered sequence from its retained checkpoints, never invent one.
        """
        self.verify_hatch_evidence()
        sequence = ("hatch", "battle", "deposit", "withdraw") + (("reload",) if require_reload else ())
        references = {milestone: self.milestone_checkpoint(milestone) for milestone in sequence}
        for milestone, (index, checkpoint) in references.items():
            self.validate_milestone_state(milestone, index, checkpoint)
        previous = -1
        selected = {}
        for milestone in sequence:
            reference_index, reference = references[milestone]
            candidates = [(reference_index, reference)]
            if milestone in ("battle", "deposit", "withdraw"):
                candidates = []
                for index in range(previous + 1, reference_index + 1):
                    item = self.report["checkpoints"][index]
                    location = "boxed" if milestone == "deposit" else "party"
                    relevant = ("battle_evidence" in item if milestone == "battle" else
                                item.get("storage_evidence", {}).get("location") == location)
                    if relevant:
                        try:
                            self.validate_milestone_state(milestone, index, item)
                        except (AssertionError, KeyError, TypeError, ValueError):
                            continue
                        candidates.append((index, item))
                        break
            self.require(bool(candidates) and candidates[0][0] > previous,
                         "Milestone evidence is out of order; no valid earlier sequence exists")
            previous, checkpoint = candidates[0]
            selected[milestone] = {"checkpoint": checkpoint["name"], "frame": checkpoint["state"]["frame"],
                                   "screenshot": checkpoint["screenshot"]}
        # Replace references only after the entire ordered chain validates.
        self.report["milestones"].update(selected)

    def lifecycle(self):
        self.boot_continue()
        self.require(self.map_of(self.emu.state()) == _lifecycle.LITTLEROOT, "Lifecycle starts in Littleroot")
        self.require(self.emu.state().get("quest") == 3, "Complete Ivo's original investigation first")
        self.require(self.individual(self.emu.state()).get("valid") is False, "Lifecycle needs an unhatched isolated seed")
        self.checkpoint("unhatched-completed-scene")
        self.approach_beacon()
        self.decline_hatch()
        super().hatch()
        self.assert_companion(location="party", initial=True)
        self.mark("hatch", self.checkpoint("native-party-hatched"))
        self.inspect("immutable-front-before-adventure")
        self.assert_companion(location="party")
        self.report["source_indexed_image_sha256"] = _lifecycle.sha256(
            ROOT / "assets/identity/lineage" / _lifecycle.INDIVIDUAL_ID / "front-64x64.png")

    def battle_controller(self, state: dict, name: str) -> bool:
        return (self.companion(state).get("battle_input", 0) & ~1) == self.symbol(name)

    def in_battle(self, state: dict) -> bool:
        return (state.get("callback2", 0) & ~1) == self.symbol("BattleMainCB2")

    def assert_active_companion(self, state: dict) -> dict:
        mon = self.assert_companion(state, location="party")
        self.require(mon["slot"] == self.companion(state).get("active_party_slot"),
                     "A different Pokemon is active in battle")
        self.require(mon["hp"] > 0, "Lumifin cannot continue the battle while fainted")
        return mon

    def win_battle(self, *, name: str = "lumifin-won-battle", limit: int = 150):
        """Win an already entered single battle, proving actual Lumifin inputs.

        The controller pointer selects action/move handling. This deliberately
        refuses to count a stale B_OUTCOME_WON read after an unrelated battle.
        """
        self.require(self.in_battle(self.emu.state()), "Adventure stage must start inside an actual battle")
        start = self.emu.state()
        self.require(not (self.companion(start).get("battle_flags", 0) & 1), "This battle helper supports single battles only")
        self.assert_companion(start, location="party")
        self.checkpoint("lumifin-battle-entered")
        move_inputs = 0
        for _ in range(limit):
            state = self.emu.state()
            if self.overworld(state):
                self.require(move_inputs > 0, "No verified Lumifin move was selected in this battle")
                self.require(self.companion(state).get("battle_outcome") == 1, "Battle ended without a win")
                self.assert_companion(state, location="party")
                checkpoint = self.checkpoint(name)
                checkpoint["battle_evidence"] = {"started_frame": start["frame"], "verified_move_inputs": move_inputs,
                    "outcome": 1, "active_identity": self.native_identity}
                self.mark("battle", checkpoint)
                return state
            if self.battle_controller(state, "HandleInputChooseAction"):
                self.assert_active_companion(state)
                self.press("LEFT", settle=12)
                self.press("UP", settle=12)
                self.press("A", settle=18)
            elif self.battle_controller(state, "HandleInputChooseMove"):
                mon = self.assert_active_companion(state)
                if move_inputs == 0:
                    self.checkpoint("lumifin-back-and-authored-moves")
                # Starter Water Gun, then Tackle; refuse implicit status-only or
                # unrecognized moves if this fixture has changed substantially.
                choices = [index for index, move in enumerate(mon["moves"])
                           if move in (55, 33, 453, 352, 324, 57) and mon["pp"][index] > 0]
                self.require(bool(choices), "No supported damaging move has PP")
                selected = choices[0]
                self.press("LEFT", settle=12)
                self.press("UP", settle=12)
                if selected & 1:
                    self.press("RIGHT", settle=12)
                if selected & 2:
                    self.press("DOWN", settle=12)
                self.press("A", settle=18)
                move_inputs += 1
            else:
                self.press("A", frames=45, settle=18)
        raise TimeoutError(f"Battle did not finish within {limit} bounded input cycles")

    def observe_storage(self, location: str):
        mon = self.assert_companion(location=location)
        if location == "boxed":
            earlier = [item for item in self.report["checkpoints"]
                       if any(candidate.get("species") == SPECIES and candidate.get("personality") == PERSONALITY
                              for candidate in self.companion(item["state"]).get("party", []))]
            self.require(bool(earlier), "Deposit needs an earlier matching individual in the party")
            self.assert_companion(earlier[-1]["state"], location="party")
            checkpoint = self.checkpoint("same-individual-deposited")
            checkpoint["storage_evidence"] = {"location": "boxed", "box": mon["box"], "slot": mon["slot"]}
            self.mark("deposit", checkpoint)
        else:
            self.require("deposit" in self.report["milestones"], "Withdraw requires a prior observed PC deposit")
            checkpoint = self.checkpoint("same-individual-withdrawn")
            checkpoint["storage_evidence"] = {"location": "party", "slot": mon["slot"]}
            self.mark("withdraw", checkpoint)

    def save_and_reload(self):
        """Normal save/Continue at the current map, with no beacon assumptions."""
        self.require(self.free(self.emu.state()), "Close menus/dialogue before saving")
        before = self.emu.state()
        mon_before = dict(self.assert_companion(before, location="party"))
        saved_before = before["saved"]
        position = {key: before[key] for key in ("group", "map", "x", "y", "quest", "motivation")}
        investigation = self.companion(before).get("investigation")
        self.press("START", settle=60)
        for _ in range(16):
            state = self.emu.state()
            actions, cursor = state.get("start_menu_actions", []), state.get("start_menu_cursor", -1)
            self.require(state.get("locked") == 1 and _lifecycle.SAVE_MENU_ACTION in actions,
                         "Ordinary start menu must contain Save")
            self.require(0 <= cursor < len(actions), "Invalid start-menu cursor")
            if actions[cursor] == _lifecycle.SAVE_MENU_ACTION:
                break
            self.press("DOWN", settle=12)
        else:
            raise AssertionError("Could not select Save")
        self.checkpoint("normal-save-menu")
        self.press("A")
        self.confirm_until(lambda state: state.get("saved", 0) > saved_before and self.free(state),
                           "ordinary save completing", limit=30)
        self.assert_companion(location="party")
        self.checkpoint("companion-saved", position)
        saved = self.directory / "emerald-hack.sav"
        self.require(saved.is_file(), "Ordinary .sav was not written")
        self.report["saved_file"] = {"path": str(saved), "bytes": saved.stat().st_size,
                                     "sha256": _lifecycle.sha256(saved)}
        self.emu.command("disconnect")
        self.emu.command("reset")
        self.emu.advance(180)
        self.boot_continue()
        after = self.emu.state()
        mon_after = self.assert_companion(after, location="party")
        for field in ("experience", "level", "hp", "max_hp", "moves", "pp"):
            self.require(mon_after[field] == mon_before[field], f"Native {field} changed across save/reload")
        self.require(self.companion(after).get("investigation") == investigation, "Investigation state did not reload")
        self.mark("reload", self.checkpoint("same-native-individual-reloaded-offline", position))

    def finish(self):
        self.validate_milestones()
        self.save_and_reload()
        self.validate_milestones(require_reload=True)
        self.report["source_seed_unchanged"] = self.seed_path.is_file() and _lifecycle.sha256(self.seed_path) == self.seed["sha256"]
        self.require(self.report["source_seed_unchanged"], "Source seed changed during isolated run")
        self.report["status"] = "passed_state_assertions"

    def run(self, *, storage_state: str | None = None) -> int:
        stage_record = {"name": self.stage, "started_at_utc": datetime.now(timezone.utc).isoformat(), "status": "running"}
        self.report["stages"].append(stage_record)
        self.report["status"] = "running"
        self.write_report()
        try:
            self.emu.advance(12)
            if self.stage == "lifecycle":
                self.lifecycle()
            elif self.stage == "adventure":
                self.win_battle()
            elif self.stage == "storage":
                self.require(storage_state in ("party", "boxed"), "Storage stage requires --storage-state boxed or party")
                self.observe_storage(storage_state)
            elif self.stage == "finish":
                self.finish()
            else:
                raise ValueError(f"Unknown stage: {self.stage}")
            stage_record["status"] = "passed_state_assertions"
            if self.stage != "finish":
                self.report["status"] = "partial_state_assertions"
        except Exception as error:
            stage_record["status"] = self.report["status"] = "failed"
            stage_record["error"] = f"{type(error).__name__}: {error}"
            try:
                self.emu.capture(f"{self.prefix}-failure")
            except Exception as capture_error:
                stage_record["capture_error"] = str(capture_error)
            print(stage_record["error"], flush=True)
        finally:
            self.report["final_state"] = self.emu.state()
            try:
                self.emu.command("release")
            except Exception as release_error:
                stage_record["release_error"] = str(release_error)
                stage_record["status"] = self.report["status"] = "failed"
            unchanged = self.seed_path.is_file() and _lifecycle.sha256(self.seed_path) == self.seed["sha256"]
            self.report["source_seed_unchanged"] = unchanged
            if not unchanged:
                stage_record["status"] = self.report["status"] = "failed"
                stage_record["error"] = "Source seed changed during isolated run"
            stage_record["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
            self.write_report()
            print(f"Report: {self.report_path}", flush=True)
        return 0 if stage_record["status"] == "passed_state_assertions" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--stage", choices=("lifecycle", "adventure", "storage", "finish"), default="finish")
    parser.add_argument("--offline-hatch", action="store_true")
    parser.add_argument("--storage-state", choices=("boxed", "party"))
    args = parser.parse_args()
    return CompanionRun(args.directory, args.offline_hatch, stage=args.stage).run(storage_state=args.storage_state)


if __name__ == "__main__":
    raise SystemExit(main())
