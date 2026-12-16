"""Resumable ordinary-button individual combat acceptance in isolated mGBA.

Uses the existing read-only Lua observer. No game-memory writes or save states.
Screenshots require a separate explicit visual review.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import struct
import zlib

spec = importlib.util.spec_from_file_location("adventure_run", Path(__file__).with_name("run-adventure-e2e.py"))
adventure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adventure)


class CombatRun(adventure.AdventureRun):
    def __init__(self, directory):
        super().__init__(directory)
        self.report_path = self.directory / "combat-report.json"
        if self.report_path.exists(): self.report = json.loads(self.report_path.read_bytes())
        else: self.report.update(suite="individual-combat-capture-birth", checkpoints=[])
        self.package = Path(self.manifest["adventure_package"])

    def record(self, state=None):
        state = state or self.emu.state()
        raw = bytes.fromhex(state["combat"]["raw"])
        if raw == bytes(32): return {"flags": 0, "attempts": 0, "before": [0, 0], "after": [0, 0]}
        magic, version, flags, attempts, b0, b1, a0, a1, outcome, profile, crc = struct.unpack("<4H4I2HI", raw)
        self.require(magic == 0xC071 and version == 2 and profile == 1 and zlib.crc32(raw[:28]) == crc,
                     "Invalid persisted combat record")
        return dict(flags=flags, attempts=attempts, before=[b0,b1], after=[a0,a1], outcome=outcome)

    def go_lab(self):
        if self.map_of(self.emu.state()) != (2,0): super().go_lab()

    def go_route(self):
        if self.map_of(self.emu.state()) != (0,18): super().go_route()

    def go_center(self):
        if self.map_of(self.emu.state()) != (2,2): super().go_center()

    def family(self, state=None):
        state = state or self.emu.state()
        result = []
        for mapping in self.manifest["native_mapping"]:
            matches = [m for area in ("party", "boxed") for m in state["companion"][area]
                       if m["species"] == mapping["species"] or m["personality"] == mapping["personality"]]
            self.require(len(matches) <= 1, "Duplicate native identity")
            if matches:
                mon = matches[0]
                self.require(mon["checksum_valid"] and not mon["is_egg"] and not mon["is_bad_egg"]
                             and mon["species"] == mapping["species"] and mon["personality"] == mapping["personality"]
                             and mon["ot_id"] == state["companion"]["trainer_id"], "Native identity mismatch")
                result.append(mon)
        return result

    def save_reload(self, label="offline-reload"):
        raw = self.emu.state()["combat"]["raw"]
        super().save_reload(label)
        self.require(self.emu.state()["combat"]["raw"] == raw, "Combat event/reward rerolled on reload")

    def adopt(self):
        self.go_lab()
        self.talk("OldaleTown_House1", (2,3))
        self.confirm_until(lambda s: self.task(s,"Task_HandleYesNoInput"), "parent offer")
        self.checkpoint("parent-offer")
        self.press("B")
        # Decline returns to the existing lab menu. Cancel it with B; A would
        # choose a legacy care action instead of closing that menu.
        for _ in range(20):
            if self.free(self.emu.state()): break
            self.press("B")
        self.require(self.record()["flags"] == 0, "Declined adoption changed progress")
        self.checkpoint("parent-adoption-declined")
        self.press("A")
        self.confirm_until(lambda s: self.task(s,"Task_HandleYesNoInput") or self.record(s)["flags"] == 1, "parent reoffer")
        if self.record()["flags"] == 0: self.press("A")
        self.close_dialogue()
        self.require(self.record()["flags"] == 1 and len(self.family()) == 1, "First-parent-only adoption failed")
        self.assert_legacy(); self.checkpoint("first-parent-adopted")

    def nursery(self, choice=True):
        self.go_lab(); self.talk("OldaleTown_House1", (6,5))
        self.confirm_until(lambda s: self.task(s,"Task_HandleYesNoInput"), "nursery offer")
        self.checkpoint("nursery-offer")
        self.press("A" if choice else "B"); self.close_dialogue()

    def nursery_before_capture(self):
        before = self.family(); raw = self.emu.state()["combat"]["raw"]
        self.nursery(False)
        self.require(self.family() == before and self.emu.state()["combat"]["raw"] == raw, "Cancelled birth changed XP")
        self.checkpoint("cancelled-birth-no-xp")
        self.nursery(True)
        self.require(self.family() == before and self.emu.state()["combat"]["raw"] == raw, "Missing-parent birth changed XP")
        self.checkpoint("missing-parent-no-xp")

    def lead_parent(self):
        mapping = self.manifest["native_mapping"][0]
        mon = next(m for m in self.family() if m["species"] == mapping["species"])
        if mon["slot"] == 0: return
        self.party_open(); self.emu.wait(lambda s:self.task(s,"Task_HandleChooseMonInput"))
        for _ in range(mon["slot"]): self.press("DOWN",frames=3,settle=20)
        self.press("A",frames=3,settle=30)
        self.emu.wait(lambda s:self.task(s,"Task_HandleSelectionMenuInput"))
        self.press("DOWN",frames=3,settle=20); self.press("A",frames=3,settle=30)
        self.emu.wait(lambda s:self.task(s,"Task_HandleChooseMonInput"))
        self.press("LEFT",frames=3,settle=20); self.press("A",frames=3,settle=150)
        self.emu.wait(lambda s:self.task(s,"Task_HandleChooseMonInput"))
        self.press("B",settle=150); self.press("B",settle=45)
        self.emu.wait(self.free)
        self.require(next(m for m in self.family() if m["species"]==mapping["species"])["slot"] == 0, "Parent did not lead")

    def battle_ready(self):
        state = self.confirm_until(lambda s:s["companion"]["battle_input"] & ~1 in (self.symbol("HandleInputChooseAction"),self.symbol("HandleInputChooseMove")), "battle action menu")
        if state["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseMove"):
            self.press("B")
        return self.emu.wait(lambda s:s["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseAction"))

    def encounter(self):
        self.go_route(); self.walk("Route103",(17,8)); self.press("RIGHT"); self.press("A")
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"), "wild individual offer")
        self.checkpoint("persistent-wild-offer")
        self.press("A"); self.battle_ready()
        state = self.emu.state(); c=state["combat"]
        self.require(c["resolved"][:2] == [1,3], "Both battle sides must resolve exact individuals")
        for battler, slot in ((0,0),(1,2)):
            profile = bytes.fromhex(c["profiles"][slot])
            native = c["battlers"][battler]
            mapping = self.manifest["native_mapping"][slot]
            self.require(native["personality"] == mapping["personality"] and native["species"] == mapping["species"], "Battler identity mismatch")
            self.require(native["types"] == list(profile[6:8]), "Expression-derived battle types differ")
            # Both fresh creatures use explicit IV15, EV0, level5. HP has no
            # nature multiplier, so this independently checks profile effect.
            self.require(native["maxHP"] == ((2*profile[0]+15)*native["level"]//100)+native["level"]+10, "Expression-derived HP not applied")
        self.checkpoint("both-expression-profiles-in-battle")

    def flee(self):
        self.battle_ready(); self.press("RIGHT"); self.press("DOWN"); self.press("A")
        self.confirm_until(self.free,"escape with persistent encounter")
        self.require(self.record()["flags"] == 33 and len(self.family()) == 1, "Escape changed ownership")
        self.checkpoint("escaped-same-individual-awaits")

    def one_turn(self):
        self.battle_ready()
        before = self.emu.state()["combat"]["battlers"][:2]
        self.press("A")
        self.emu.wait(lambda s:s["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseMove"))
        self.checkpoint("individual-move-menu")
        self.press("A",settle=180)
        self.battle_ready()
        after = self.emu.state()["combat"]["battlers"][:2]
        self.require(after[1]["hp"] < before[1]["hp"] and after[1]["hp"] > 0, "Observed attack must damage, not defeat, capture target")
        self.report["combat_turn"] = {"before": before, "after": after}
        self.checkpoint("expression-battle-turn")

    def complete_birth(self):
        before = {m["species"]:m["experience"] for m in self.family()}
        self.nursery(False)
        self.require({m["species"]:m["experience"] for m in self.family()} == before, "Cancelled ready birth awarded XP")
        self.checkpoint("ready-birth-cancelled-no-xp")
        self.nursery(True)
        record = self.record()
        self.require(record["flags"] & 15 == 15 and len(self.family()) == 3, "Birth did not commit child and parent rewards")
        for mon in self.family():
            if mon["species"] in before: self.require(mon["experience"] == before[mon["species"]]+125, "Parent reward differs")
        self.require(all(a-b==125 for a,b in zip(record["after"],record["before"])), "Birth ledger missing both rewards")
        self.checkpoint("birth-two-parents-xp-once")
        retained = [(m["personality"],m["experience"],m["level"]) for m in self.family()]
        self.nursery(True)
        self.require(retained == [(m["personality"],m["experience"],m["level"]) for m in self.family()], "Repeated birth duplicated XP")
        self.checkpoint("birth-replay-no-extra-xp")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("stage",choices=("boot","adopt","no-birth","lead","encounter","flee","turn","birth","reload"))
    args=parser.parse_args()
    run=CombatRun(args.directory)
    try:
        {"boot":run.boot,"adopt":run.adopt,"no-birth":run.nursery_before_capture,"lead":run.lead_parent,
         "encounter":run.encounter,"flee":run.flee,"turn":run.one_turn,"birth":run.complete_birth,"reload":run.save_reload}[args.stage]()
    finally:
        run.emu.command("release")
        run.write_report()
