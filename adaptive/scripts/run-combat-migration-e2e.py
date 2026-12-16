"""Bounded ordinary-button v1-to-v2 migration evidence in an isolated mGBA run.

Prepare a fresh copied run from the completed Two Banks v1 save with the current
individual-combat build, load that run's Lua bootstrap, then invoke one stage.
This script never starts an emulator, writes game memory, edits a source save,
or loads an emulator save state. Screenshots need separate visual inspection.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import zlib

spec = importlib.util.spec_from_file_location("combat_run", Path(__file__).with_name("run-combat-e2e.py"))
combat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(combat)

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "artifacts/e2e/20260920T141536687429Z/emerald-hack.sav"
SEED_SHA256 = "2d8e7d851b4a4ce23f373b86babff0d3b4b31779a8159c1ae789d192046ce1dd"
PACKAGE_SHA256 = "70c3285f4cb723cb0aa68e2b3be7375a3d53d63b30aacbb31831f7497db7d37d"
PREDECESSOR_SHA256 = "30fba72474c6fde38a5863b3be62e74021fb246388dc7758666ff94ba1b9579a"
ROM_SHA256 = "af1a47541f54bf032b5773a612e041a0d1aed18c171893f606301619280c8637"


class MigrationRun(combat.CombatRun):
    def __init__(self, directory):
        super().__init__(directory)
        # These guards deliberately reject unrelated seeds/builds before input.
        if Path(self.seed["path"]).resolve() != SEED or self.seed["sha256"] != SEED_SHA256:
            raise ValueError("Migration proof requires the unchanged completed Two Banks v1 source seed")
        if sha256(SEED.read_bytes()).hexdigest() != SEED_SHA256:
            raise ValueError("The read-only v1 source save differs from retained evidence")
        if self.manifest["adventure_package_sha256"] != PACKAGE_SHA256 or self.manifest["rom_sha256"] != ROM_SHA256:
            raise ValueError("Migration proof requires the corrected retained v2 package/build")
        self.report_path = self.directory / "combat-migration-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_bytes())
            if self.report["rom_sha256"] != ROM_SHA256 or self.report["seed"] != self.seed:
                raise ValueError("Migration evidence belongs to another ROM or seed")
        else:
            self.report.update(suite="individual-combat-v1-migration", status="partial", checkpoints=[],
                               visual_review="pending", predecessor_package_sha256=PREDECESSOR_SHA256,
                               destination_package_sha256=PACKAGE_SHA256)

    def baseline(self):
        return next(c["state"] for c in self.report["checkpoints"] if c["name"] == "legacy-seed-loaded")

    @staticmethod
    def collection(state):
        return sorted((dict(mon) for area in ("party", "boxed") for mon in state["companion"][area]),
                      key=lambda mon: (mon["personality"], mon["species"], mon["ot_id"]))

    def binding(self, state=None):
        state = state or self.emu.state()
        raw = bytes.fromhex(state["adventure"]["raw"])
        self.require(len(raw) == 40 and struct.unpack_from("<HH", raw) == (0xAD71, 0x103)
                     and zlib.crc32(raw[:36]) == struct.unpack_from("<I", raw, 36)[0],
                     "Invalid old/current package binding")
        return raw[4:36].hex()

    def assert_progress_preserved(self):
        self.assert_legacy()  # Common baseline label also includes both v1 family members.
        before, after = self.collection(self.baseline()), self.collection(self.emu.state())
        self.require(len(before) == len(after), "Migration issued, lost or duplicated a native individual")
        for old, now in zip(before, after):
            for field in ("species", "personality", "ot_id", "experience", "level", "moves", "pp", "is_egg", "is_bad_egg"):
                self.require(old[field] == now[field], f"Migration changed retained {field}")
            self.require(now["checksum_valid"], "Migration damaged a native checksum")
        self.require(len(self.family()) == 2, "Migration must preserve exactly the original parent and child")
        base, now = self.baseline(), self.emu.state()
        for field in ("chapter", "discoveries"):
            self.require(base["adventure"][field] == now["adventure"][field], "Migration changed completed North Pool progress")
        self.require(base["roster"]["lab_clue"] == now["roster"]["lab_clue"], "Migration changed the lab reward")

    def cancel_to_free(self):
        # A bound scientist returns to the legacy choice menu after directions.
        # B closes both dialogue and that menu without selecting a care action.
        for _ in range(30):
            state = self.emu.state()
            if self.free(state):
                return state
            self.press("B", frames=8, settle=40)
        raise TimeoutError("Migration dialogue/menu did not close within its bounded B-input budget")

    def boot(self):
        self.boot_continue()
        self.emu.command("disconnect")
        state = self.emu.state()
        self.require(state["individual"]["valid"] and state["roster"]["valid"], "Legacy identity records invalid")
        self.require(self.binding(state) == PREDECESSOR_SHA256, "Expected the retained v1 predecessor binding")
        self.require(bytes.fromhex(state["combat"]["raw"]) == bytes(32), "Migration extension is already populated")
        self.require(len(self.family(state)) == 2, "Expected both original issued v1 family members")
        self.checkpoint("legacy-seed-loaded")
        self.assert_progress_preserved()
        self.checkpoint("v1-bound-save-admitted-before-consent")

    def offer(self):
        self.go_lab()
        self.talk("OldaleTown_House1", (2, 3))
        self.confirm_until(lambda s: self.task(s, "Task_HandleYesNoInput"), "explicit migration consent", limit=24)

    def decline(self):
        self.require(self.binding() == PREDECESSOR_SHA256 and self.record()["flags"] == 0,
                     "Decline proof must begin before migration")
        before = self.emu.state()
        self.offer()
        self.checkpoint("migration-explicit-offer")
        self.press("B")
        self.cancel_to_free()
        after = self.emu.state()
        self.require(after["adventure"]["raw"] == before["adventure"]["raw"]
                     and after["combat"]["raw"] == before["combat"]["raw"], "Declining changed either saved binding")
        self.require(self.collection(before) == self.collection(after), "Declining silently changed native stats/progress")
        self.assert_progress_preserved()
        self.checkpoint("migration-declined-all-records-unchanged")
        self.save_reload("declined-migration-offline-reload")
        self.require(self.binding() == PREDECESSOR_SHA256 and self.record()["flags"] == 0,
                     "Reload silently accepted a declined migration")

    def accept(self):
        self.require(self.binding() == PREDECESSOR_SHA256 and self.record()["flags"] == 0,
                     "Accept proof must start from the unmigrated predecessor")
        self.offer()
        self.checkpoint("migration-reoffered")
        self.press("A")
        self.confirm_until(lambda s: self.record(s)["flags"] == 29, "atomic historical migration", limit=12)
        self.checkpoint("migration-confirmed-history-retained")
        self.cancel_to_free()
        record = self.record()
        self.require(self.binding() == PACKAGE_SHA256 and record["flags"] == 29 and record["attempts"] == 0,
                     "Historical migration did not bind the v2 profile policy")
        self.require(record["before"] == record["after"] == [0, 0], "Historical migration fabricated a birth XP award")
        self.assert_progress_preserved()
        state = self.emu.state()
        # This retained v1 family was authored at IV15 and fought only opponents
        # awarding attack/speed EVs. Neither member has HP EVs in the fixed seed.
        original = {mon["personality"]: mon for mon in self.collection(self.baseline())}
        for index, mon in enumerate(self.family(state)):
            profile = bytes.fromhex(state["combat"]["profiles"][index])
            expected_hp = ((2 * profile[0] + 15) * mon["level"] // 100) + mon["level"] + 10
            self.require(mon["max_hp"] == expected_hp, "Migration did not apply the individual HP profile")
            self.require(mon["max_hp"] != original[mon["personality"]]["max_hp"], "Migration profile change was not observable")
        self.checkpoint("migration-profile-stats-without-xp-or-move-change")

    def replay(self):
        self.require(self.record()["flags"] == 29, "Replay proof requires a historical migrated birth")
        before = self.emu.state()
        self.go_lab()
        self.talk("OldaleTown_House1", (2, 3))
        self.emu.advance(90)
        self.checkpoint("migrated-scientist-directions-no-readoption")
        self.cancel_to_free()
        self.require(self.emu.state()["combat"]["raw"] == before["combat"]["raw"], "Scientist replay changed the receipt")
        self.nursery(True)
        self.assert_progress_preserved()
        self.require(self.emu.state()["combat"]["raw"] == before["combat"]["raw"], "Historical birth replay changed its receipt")
        self.require(self.collection(before) == self.collection(self.emu.state()), "Replay gave XP, altered stats or issued a child")
        self.checkpoint("historical-birth-replay-no-extra-child-or-xp")

    def reload(self):
        self.require(self.record()["flags"] == 29, "Final reload requires a migrated save")
        self.save_reload("migrated-offline-reload")
        self.assert_progress_preserved()
        self.require(self.binding() == PACKAGE_SHA256 and self.record()["flags"] == 29,
                     "Saved migration or historical reward consumption changed on reload")
        self.replay()
        self.report["state_assertions"] = "passed"
        self.report["status"] = "state-assertions-passed-visual-review-pending"
        self.checkpoint("migration-acceptance-state-assertions-complete")

    def all_stages(self):
        self.boot()
        self.decline()
        self.accept()
        self.replay()
        self.reload()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "decline", "accept", "replay", "reload", "all"))
    args = parser.parse_args()
    run = MigrationRun(args.directory)
    try:
        {"boot": run.boot, "decline": run.decline, "accept": run.accept,
         "replay": run.replay, "reload": run.reload, "all": run.all_stages}[args.stage]()
    finally:
        run.emu.command("release")
        run.write_report()
