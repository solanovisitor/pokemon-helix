"""Native DNA proof through ordinary play; only the isolated copy is writable."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.universal_native import decode_store

spec = importlib.util.spec_from_file_location("dna_quest_runner", Path(__file__).with_name("run-helix-quest-e2e.py"))
quest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quest)


class DnaRun(quest.QuestRun):
    def __init__(self, directory):
        super().__init__(directory, "en", "lock")
        self.report_path = self.directory / "universal-report.json"
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text())
            self.require(self.report["rom_sha256"] == self.manifest["rom_sha256"] and self.report["seed"] == self.seed,
                         "DNA evidence belongs to another run")
        else:
            self.report.update(suite="helix-native-individual-dna", checkpoints=[], ordinary_saves=[], status="partial")
        self.prefix = "dna-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def store(self):
        return decode_store(bytes.fromhex(self.emu.state()["helixUniversal"]["raw"]))

    def resolve(self, mon):
        records = [r for r in self.store()["records"] if
                   (r["personality"], r["ot_id"], r["tag"]) ==
                   (mon["personality"], mon["ot_id"], mon["universal_tag"])]
        self.require(len(records) == 1 and mon["checksum_valid"], "DNA must resolve one native record")
        return records[0]

    def checkpoint(self, name, expected=None):
        quest.care.utility.region.blocked.BlockedRun.checkpoint(self, name, expected)
        self.blocked()
        store = self.store()
        self.require(store["status"] == "ok", "Native DNA store invalid")
        for area in ("party", "boxed"):
            for mon in self.emu.state()["companion"][area]:
                if mon["species"] in (278, 279) and mon["universal_tag"]:
                    self.resolve(mon)

    def save_reload(self, label):
        before = self.emu.state()["helixUniversal"]["raw"]
        super().save_reload(label)
        self.require(self.emu.state()["helixUniversal"]["raw"] == before, "Save/Continue changed DNA registry")
        self.require(self.emu.state()["helixUniversal"]["migrated"] == 0, "Repeat Continue remigrated individuals")
        self.report["ordinary_saves"][-1]["universal_raw"] = before
        self.write_report()

    def to_lab(self):
        if self.map_of(self.emu.state()) == (2, 5):
            return
        if self.map_of(self.emu.state())[0] == 75:
            self.laboratory()
        else:
            self.return_lab()

    def pc_menu(self):
        self.talk("OldaleTown_PokemonCenter_1F", (10, 2))
        for _ in range(20):
            state = self.emu.state()
            if self.task(state, "Task_PCMainMenu"):
                return
            self.require(not self.task(state, "Task_OnSelectedMon"), "PC dialog already passed its mode menu")
            # A three-frame press can advance the owner prompt as the menu
            # appears. Recognize the resulting mode menu rather than continuing
            # to confirm while looking for a transient earlier owner menu.
            self.press("A", frames=3, settle=90)
        raise TimeoutError("PC did not reach its ordinary mode menu")

    def inspect_record(self, label):
        self.post()
        before = self.emu.state()["helixUniversal"]["raw"]
        self.talk("HelixResearchPost", (9, 6))
        self.choice(label + "-advanced-choice")
        self.press("A", frames=3, settle=180)
        self.feedback(label + "-record")
        self.require(self.emu.state()["helixUniversal"]["raw"] == before, "Read-only desk changed DNA")
        view = self.emu.state()["helixUniversal"]["view"]
        self.require(view["status"] == 1 and any(r["id_hex"] == view["individual_id"] and
                     r["genome"]["packed_hex"] == view["genome"] for r in self.store()["records"]),
                     "Native displayed record differs from independent reconstruction")

    def withdraw_legacy(self, suffix=""):
        self.to_lab()
        self.exit_lab()
        self.go_center()
        old = self.emu.state()["companion"]
        self.require(len(old["party"]) == 1 and len(old["boxed"]) == 1 and old["boxed"][0]["species"] == 278,
                     "Expected preserved legacy Wingull box0")
        identity = self.resolve(old["boxed"][0])
        self.pc_menu()
        self.press("DOWN"); self.press("DOWN"); self.press("A", settle=180)
        self.checkpoint("dna-legacy" + suffix + "-pc-preview")
        self.press("A", settle=45); self.press("A", settle=150)
        wingull = next(m for m in self.emu.state()["companion"]["party"] if m["species"] == 278)
        self.require(self.resolve(wingull) == identity, "Legacy PC withdrawal changed identity/DNA")
        self.checkpoint("dna-legacy" + suffix + "-withdrawn")
        self.close_menus()
        self.save_reload("dna-legacy" + suffix + "-party-offline")

    def deposit_legacy(self):
        if self.map_of(self.emu.state()) != (2, 2):
            self.to_lab(); self.exit_lab(); self.go_center()
        party = self.emu.state()["companion"]["party"]
        target = next(m for m in party if m["species"] == 278 and self.resolve(m)["origin"] == "legacy_registration")
        identity = self.resolve(target)
        self.pc_menu(); self.press("DOWN"); self.press("A", settle=180)
        for _ in range(target["slot"]): self.press("DOWN", frames=3, settle=30)
        self.checkpoint("dna-legacy-deposit-selection")
        for settle in (45, 60, 150): self.press("A", settle=settle)
        boxed = next(m for m in self.emu.state()["companion"]["boxed"] if m["personality"] == target["personality"])
        self.require(self.resolve(boxed) == identity, "Legacy deposit changed DNA")
        self.checkpoint("dna-legacy-boxed-again")
        self.close_menus()
        self.save_reload("dna-legacy-boxed-offline")

    def encounter(self):
        state = self.emu.state()
        self.confirm_until(lambda s: s["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseAction"),
                           "ordinary wild action menu", limit=40)
        state = self.emu.state()
        target = state["companion"]["enemies"][0]
        if target["species"] == 278:
            record = self.resolve(target)
            view = state["helixUniversal"]["encounter"]
            self.require(view["status"] == 1 and view["individual_id"] == record["id_hex"]
                         and view["genome"] == record["genome"]["packed_hex"], "Encounter identity differs before capture")
            self.report["capture_target"] = {"mon": target, "record": record,
                                            "party_count_before": len(state["companion"]["party"])}
            self.write_report()
            self.checkpoint("dna-wild-observed-before-capture")
        else:
            self.checkpoint("dna-uncovered-native-encounter")

    def lead_legacy(self):
        party = self.emu.state()["companion"]["party"]
        target = next(m for m in party if m["species"] == 278 and self.resolve(m)["origin"] == "legacy_registration")
        if target["slot"]:
            self.party_open()
            self.emu.wait(lambda s: self.task(s, "Task_HandleChooseMonInput"))
            for _ in range(target["slot"]): self.press("DOWN", frames=3, settle=20)
            self.press("A", frames=3, settle=30)
            self.emu.wait(lambda s: self.task(s, "Task_HandleSelectionMenuInput"))
            self.press("DOWN", frames=3, settle=20); self.press("A", frames=3, settle=30)
            self.emu.wait(lambda s: self.task(s, "Task_HandleChooseMonInput"))
            self.press("LEFT", frames=3, settle=20); self.press("A", frames=3, settle=150)
            self.emu.wait(lambda s: self.task(s, "Task_HandleChooseMonInput"))
            self.close_menus()
        self.require(self.emu.state()["companion"]["party"][0]["personality"] == target["personality"],
                     "Legacy Wingull must lead; accepted founder remains inactive")
        self.checkpoint("dna-legacy-leading")

    def captured(self):
        target = self.report["capture_target"]
        state = self.emu.state()
        found = [m for area in ("party", "boxed") for m in state["companion"][area]
                 if (m["personality"], m["ot_id"]) == (target["mon"]["personality"], target["mon"]["ot_id"])]
        self.require(self.free(state) and state["companion"]["battle_outcome"] == 7 and len(found) == 1,
                     "Expected a single ordinarily captured individual")
        self.require(self.resolve(found[0]) == target["record"], "Capture changed encounter identity/genome")
        self.require(found[0]["birth_date_raw"] == target["mon"]["birth_date_raw"], "Capture invented a birth date")
        self.require(target["party_count_before"] < 6 or found[0]["box"] >= 0,
                     "Full-party catch did not reach PC")
        self.checkpoint("dna-captured")
        self.report.setdefault("captures", []).append({**target, "captured_mon": found[0]})
        self.write_report()
        self.save_reload("dna-captured-pc-offline" if found[0]["box"] >= 0 else "dna-captured-party-offline")

    def battle_ready(self):
        for _ in range(50):
            state = self.emu.state()
            if state["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseAction"):
                return state
            self.require(not self.free(state), "No battle to inspect")
            self.press("B", frames=3, settle=60)
        raise TimeoutError("Wild battle did not offer an action")

    def battle_action(self, target):
        self.battle_ready()
        cursor = self.emu.state()["companion"]["battle_action_cursor"]
        self.require(cursor in range(4) and target in range(4), "Unknown battle cursor")
        if cursor // 2 != target // 2:
            self.press("DOWN" if target // 2 else "UP", frames=3, settle=15)
        if cursor % 2 != target % 2:
            self.press("RIGHT" if target % 2 else "LEFT", frames=3, settle=15)
        self.require(self.emu.state()["companion"]["battle_action_cursor"] == target, "Battle action differs")
        self.press("A", frames=3, settle=150)

    def find_wild(self, wingull_only=False):
        self.require(self.map_of(self.emu.state()) == (0, 18), "Walk to Route103 first")
        self.walk("Route103", (10, 14))
        for attempt in range(200):
            state = self.emu.state()
            if not self.free(state):
                self.battle_ready()
                if not wingull_only or self.emu.state()["companion"]["enemies"][0]["species"] == 278:
                    self.encounter()
                    return
                self.checkpoint("dna-uncovered-native-skipped")
                self.battle_action(3)
                for _ in range(50):
                    if self.free(self.emu.state()): break
                    if self.emu.state()["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseAction"):
                        self.battle_action(3)
                    else: self.press("B", frames=3, settle=60)
                self.require(self.free(self.emu.state()), "Failed to flee unsupported encounter")
            state = self.emu.state()
            direction = "RIGHT" if state["x"] == 10 else ("UP" if state["y"] == 14 else "DOWN")
            self.press(direction, frames=8, settle=45)
        raise TimeoutError("Normal grass traversal exhausted its 200-step budget")

    def throw_ball(self):
        before = self.battle_ready()["companion"]
        enemy = before["enemies"][0]
        self.battle_action(1)
        self.emu.wait(lambda s: self.task(s, "Task_BagMenu_HandleInput"), description="ordinary battle bag")
        for _ in range(5):
            if self.emu.state()["companion"]["bag_pocket"] == 1: break
            self.press("RIGHT", frames=3, settle=90)
        self.require(self.emu.state()["companion"]["bag_pocket"] == 1
                     and self.emu.state()["companion"]["bag_cursor"] == 0, "Expected first Poke Ball pocket row")
        self.checkpoint("dna-ball-pocket")
        self.press("A", frames=3, settle=45)
        self.emu.wait(lambda s: self.task(s, "Task_ItemContext_SingleRow"), description="ball use menu")
        self.checkpoint("dna-ball-use")
        self.press("A", frames=3, settle=180)
        for page in range(80):
            state = self.emu.state()
            if self.free(state) or state["companion"]["battle_input"] & ~1 == self.symbol("HandleInputChooseAction"):
                break
            if page % 3 == 0: self.checkpoint("dna-catch-flow-" + str(page))
            # B advances battle/Dex text and explicitly declines nickname/party
            # replacement. The native full-party catch consequently goes to PC.
            self.press("B", frames=3, settle=120)
        else: raise TimeoutError("Ordinary capture did not resolve")
        after = self.emu.state()["companion"]
        found = [m for area in ("party", "boxed") for m in after[area]
                 if (m["personality"], m["ot_id"]) == (enemy["personality"], enemy["ot_id"])]
        self.report.setdefault("ordinary_ball_attempts", []).append({"before": before, "after": after,
            "caught": len(found) == 1, "target": enemy})
        self.checkpoint("dna-ball-caught" if found else "dna-ball-failed")

    def inspect_captured_pc(self):
        target = self.report["capture_target"]["record"]
        if self.map_of(self.emu.state()) != (2, 2):
            self.go_center()
        boxed = next(m for m in self.emu.state()["companion"]["boxed"] if self.resolve(m)["id_hex"] == target["id_hex"])
        self.require((boxed["box"], boxed["slot"]) == (0, 0), "Expected caught Wingull in first PC slot")
        self.pc_menu(); self.press("A", frames=3, settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 0,
                     "Use Move Pokemon for full-party read-only inspection")
        self.checkpoint("dna-captured-pc-move-preview")
        self.require(self.resolve(self.emu.state()["companion"]["boxed"][0]) == target,
                     "PC inspection changed captured identity/genome")
        self.close_menus()
        self.save_reload("dna-pc-move-inspected-offline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("boot", "inspect", "inspect-pt", "reload", "withdraw", "withdraw-battle", "deposit", "lead", "route", "find", "find-wingull", "throw", "encounter", "capture", "captured", "pc-captured", "finish"))
    parser.add_argument("--label", default="dna-record")
    args = parser.parse_args()
    run = DnaRun(args.directory)
    try:
        if args.stage not in ("encounter", "capture", "captured", "throw"): run.boot_continue()
        if args.stage == "boot":
            run.require(run.store()["count"] == 1 and run.store()["records"][0]["origin"] == "legacy_registration",
                        "Expected exactly one authentic legacy migration")
            run.checkpoint("dna-legacy-migrated")
            run.save_reload("dna-migration-offline")
        elif args.stage in ("inspect", "inspect-pt"):
            run.connect(); run.language("pt" if args.stage == "inspect-pt" else "en")
            run.inspect_record(args.label)
        elif args.stage == "reload": run.save_reload(args.label)
        elif args.stage == "withdraw": run.withdraw_legacy()
        elif args.stage == "withdraw-battle": run.withdraw_legacy("-battle")
        elif args.stage == "deposit": run.deposit_legacy()
        elif args.stage == "lead": run.lead_legacy()
        elif args.stage == "route":
            run.to_lab(); run.exit_lab(); run.go_route(); run.checkpoint("dna-route103")
        elif args.stage == "encounter": run.encounter()
        elif args.stage in ("find", "find-wingull"): run.find_wild(wingull_only=args.stage == "find-wingull")
        elif args.stage == "throw": run.throw_ball()
        elif args.stage == "capture": run.checkpoint(args.label)
        elif args.stage == "captured": run.captured()
        elif args.stage == "pc-captured": run.inspect_captured_pc()
        elif args.stage == "finish":
            run.checkpoint("dna-final")
            run.report.update(status="passed-state-assertions", final_state=run.emu.state(), visual_review="pending")
            run.write_report()
    except BaseException as error:
        run.report.setdefault("diagnostics", []).append(str(error)); run.write_report(); raise
    finally:
        run.emu.command("release")


if __name__ == "__main__": main()
