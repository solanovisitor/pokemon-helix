"""Read-only lab notes and whole-room traversal via ordinary mGBA buttons.

Run against an isolated prepare-e2e session with its Lua controller loaded.
The report belongs to this exact ROM; screenshots still need human inspection.
"""
from __future__ import annotations

import argparse
from collections import deque
import importlib.util
import json
from pathlib import Path
import struct

spec = importlib.util.spec_from_file_location("genesis", Path(__file__).with_name("run-genesis-e2e.py"))
genesis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(genesis)


class LabRun(genesis.GenesisRun):
    def invariant(self):
        s = self.emu.state()
        return {"helix": s["helix"]["raw"], "party": s["companion"]["party"],
                "boxed": s["companion"]["boxed"], "trainer": s["companion"]["trainer_id"],
                "quest": s["quest"], "motivation": s["motivation"],
                "individual": s["individual"], "roster": s["roster"]["raw"],
                "original": s["roster"]["original_raw"], "lab_clue": s["roster"]["lab_clue"],
                "investigation": s["companion"]["investigation"],
                "adventure": s["adventure"]["raw"], "combat": s["combat"]["raw"]}

    def menu(self, s):
        return self.task(s, "Task_HandleMultichoiceInput")

    def open_notes(self):
        self.equipment((10, 10), "RIGHT")
        self.emu.wait(self.menu, description="companion notes menu")

    def language(self, language):
        """Select the new page language through the normal Options menu."""
        self.boot_continue()
        before = self.invariant()
        self.press("START", settle=60)
        for _ in range(16):
            state = self.emu.state()
            if state["start_menu_actions"][state["start_menu_cursor"]] == 6:
                break
            self.press("DOWN", settle=12)
        else:
            raise AssertionError("Options absent from Start menu")
        self.press("A", settle=180)
        self.press("R", settle=90)
        self.emu.wait(lambda s: s["settings"]["page"] == 1 and s["settings"]["available"],
                      description="local language preferences")
        for _ in range(4):
            self.press("DOWN", frames=3, settle=16)
        self.require(self.emu.state()["settings"]["selection"] == 4, "Wrong language row")
        self.press("RIGHT" if language == "pt" else "LEFT", frames=3, settle=90)
        self.emu.wait(lambda s: s["settings"]["language"] == (language == "pt")
                      and not s["settings"]["pending"], description="language acknowledgement")
        self.checkpoint("notes-language-" + language)
        self.press("B", settle=120)
        self.close_menus()
        self.require(self.invariant() == before, "Language selection changed player data")

    def title_controls(self):
        self.require(self.emu.state()["presentation"]["phase"] == 2, "Title must be settled")
        self.checkpoint("organic-title-settled")
        for dismiss in ("A", "B", "SELECT"):
            self.press("SELECT", frames=3, settle=24)
            self.require(self.emu.state()["presentation"]["phase"] == 3, "Credits did not open")
            self.checkpoint("organic-credits-" + dismiss.lower())
            self.press(dismiss, frames=3, settle=24)
            self.require(self.emu.state()["presentation"]["phase"] == 2, "Credits did not close")
        self.boot_continue()
        self.family()
        self.checkpoint("organic-title-continue")

    def read_notes(self, row, label):
        for _ in range(row):
            self.press("DOWN", frames=3, settle=16)
        self.press("A", frames=3, settle=330)
        state = self.emu.state()
        founder = self.family(state)
        expected = (3 if founder[0]["box"] >= 0 else 2) if founder else 1
        portrait = founder[0]["species"] if founder and row in (0, 2) else 0
        self.require(state["roster"]["script_result"] == expected, "Notes inspected the wrong save state")
        self.require(state["roster"]["vars"]["8009"] == portrait, "Notes selected the wrong portrait")
        self.require(self.task(state, "Task_PokemonPicWindow") == bool(portrait), "Portrait task differs from current companion")
        self.checkpoint(label + "-page-1")
        for page in range(2, 9):
            self.press("A", frames=3, settle=330)
            if self.menu(self.emu.state()):
                self.require(not self.task(self.emu.state(), "Task_PokemonPicWindow"), "Portrait leaked into menu")
                return
            self.checkpoint(label + "-page-" + str(page))
        raise TimeoutError("Lab page did not return to its menu")

    def notes(self, label):
        self.boot_continue()
        before = self.invariant()
        self.open_notes()
        self.checkpoint(label + "-menu")
        self.press("B")
        self.emu.wait(self.free)
        self.require(self.invariant() == before, "Cancel changed saved state")
        self.checkpoint(label + "-cancel")
        self.open_notes()
        for row, name in enumerate(("companion", "origins", "traits", "next")):
            self.read_notes(row, label + "-" + name)
            self.require(self.invariant() == before, "Reading notes mutated player data")
        self.press("B")
        self.emu.wait(self.free)
        self.open_notes()
        self.read_notes(0, label + "-resumed")
        self.press("B")
        self.emu.wait(self.free)
        self.require(self.invariant() == before, "Reopening notes changed saved state")
        self.checkpoint(label + "-complete")

    def exit_lab(self):
        self.walk("HelixLaboratory", (6, 10))
        self.walk_into_map("DOWN", (2, 0))
        self.emu.wait(lambda s: self.free(s) and self.map_of(s) == (2, 0), description="original lab exit")
        self.checkpoint("lab-exit-preserved")

    def return_lab(self):
        self.go_lab()
        self.talk("OldaleTown_House1", (2, 3))
        self.confirm_until(lambda s: self.task(s, "Task_HandleYesNoInput"), "inner lab entrance")
        self.press("A")
        self.emu.wait(lambda s: self.free(s) and self.map_of(s) == (2, 5), description="inner lab return")
        self.checkpoint("lab-return-preserved")

    def rest(self):
        before = self.invariant()
        self.open_notes()
        for attempt in range(2):
            for _ in range(4):
                self.press("DOWN", frames=3, settle=16)
            self.press("A", frames=3, settle=330)
            self.emu.wait(lambda s: self.task(s, "Task_HandleYesNoInput"), description="rest confirmation")
            self.checkpoint("rest-offer-" + str(attempt))
            self.press("B" if attempt == 0 else "A", frames=3, settle=330)
            if attempt == 0:
                self.emu.wait(self.menu)
                self.require(self.invariant() == before, "Cancelled care changed player data")
                self.checkpoint("rest-cancelled")
            else:
                self.checkpoint("rest-completed-text")
                self.confirm_until(self.menu, "notes after care")
        self.press("B")
        self.emu.wait(self.free)
        after = self.invariant()
        self.require(all(after[k] == before[k] for k in before if k != "party"),
                     "Care changed boxed companion, quest or persistent records")
        for area in ("party", "boxed"):
            for old, new in zip(before[area], after[area]):
                self.require(all(old[k] == new[k] for k in ("species", "personality", "ot_id", "experience", "moves")), "Care changed identity or XP")
        self.require(after["helix"] == before["helix"], "Care changed birth or duel record")
        self.require(all(m["hp"] == m["max_hp"] for m in after["party"]), "Care did not heal party")
        self.checkpoint("care-without-xp")

    def box_founder(self):
        self.exit_lab()
        self.go_center()
        initial = self.emu.state()["companion"]
        self.require(len(initial["party"]) == 1 and len(initial["boxed"]) == 1
                     and self.family()[0]["box"] == -1 and initial["boxed"][0]["species"] == 278,
                     "Expected founder plus previously caught boxed Wingull")
        self.pc_menu()
        self.press("DOWN"); self.press("DOWN"); self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 2, "Wrong PC withdraw option")
        self.press("A", settle=45); self.press("A", settle=150)
        self.require(len(self.emu.state()["companion"]["party"]) == 2, "Ordinary catch not withdrawn")
        self.close_menus()
        self.pc_menu()
        self.press("DOWN"); self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 1, "Wrong PC deposit option")
        for settle in (45, 60, 150): self.press("A", settle=settle)
        self.require(self.family()[0]["box"] == 0, "Founder not deposited")
        self.checkpoint("notes-founder-boxed")
        self.close_menus()
        self.return_lab()

    def unbox_founder(self):
        self.exit_lab()
        self.go_center()
        self.require(self.family()[0]["box"] == 0, "Expected boxed founder")
        self.pc_menu()
        self.press("DOWN"); self.press("DOWN"); self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["storage_option"] == 2, "Wrong PC withdraw option")
        self.press("A", settle=45); self.press("A", settle=150)
        self.require(self.family()[0]["box"] == -1, "Founder not withdrawn")
        self.close_menus()
        # Put the ordinary caught companion back; founder becomes the lead again.
        self.pc_menu()
        self.press("DOWN"); self.press("A", settle=180)
        self.require(self.emu.state()["companion"]["party"][0]["species"] == 278, "Expected ordinary catch first")
        for settle in (45, 60, 150): self.press("A", settle=settle)
        self.require(self.family()[0]["box"] == -1 and len(self.emu.state()["companion"]["party"]) == 1, "Founder party not restored")
        self.checkpoint("notes-founder-withdrawn")
        self.close_menus()
        self.return_lab()

    def sweep(self):
        """Visit every statically reachable tile without activating the exit."""
        self.boot_continue()
        self.require(self.map_of(self.emu.state()) == (2, 5), "Sweep requires Helix lab")
        game = Path(__file__).resolve().parents[1] / "game"
        data = json.loads((game / "data/maps/HelixLaboratory/map.json").read_text())
        layout = next(x for x in json.loads((game / "data/layouts/layouts.json").read_text())["layouts"] if x["id"] == data["layout"])
        raw = (game / layout["blockdata_filepath"]).read_bytes()
        width, height = layout["width"], layout["height"]
        blocked = {(o["x"], o["y"]) for o in data["object_events"] + data["coord_events"]}

        def neighbors(pos):
            for key, dx, dy in (("UP", 0, -1), ("RIGHT", 1, 0), ("DOWN", 0, 1), ("LEFT", -1, 0)):
                x, y = pos[0] + dx, pos[1] + dy
                if not 0 <= x < width or not 0 <= y < height or (x, y) in blocked:
                    continue
                tile = struct.unpack_from("<H", raw, 2 * (y * width + x))[0]
                if tile & 0xC00 == 0 and tile >> 12 in (0, 3, 4):
                    yield key, (x, y)

        start = (self.emu.state()["x"], self.emu.state()["y"])
        queue, reachable = deque([start]), {start}
        while queue:
            for _, pos in neighbors(queue.popleft()):
                if pos not in reachable:
                    reachable.add(pos)
                    queue.append(pos)
        before = self.invariant()
        visited = {start}
        self.checkpoint("room-sweep-start")
        while visited != reachable:
            s = self.emu.state()
            current = (s["x"], s["y"])
            queue, paths = deque([current]), {current: []}
            while queue:
                pos = queue.popleft()
                if pos not in visited:
                    target = pos
                    break
                for key, nxt in neighbors(pos):
                    if nxt not in paths:
                        paths[nxt] = paths[pos] + [(key, nxt)]
                        queue.append(nxt)
            else:
                raise AssertionError("Unvisited room tile is unreachable")
            for key, pos in paths[target]:
                after = self.press(key)
                if (after["x"], after["y"]) != pos:
                    after = self.press(key)
                self.require(self.free(after) and self.map_of(after) == (2, 5)
                             and (after["x"], after["y"]) == pos, "Room traversal or camera interrupted")
                visited.add(pos)
            if len(visited) % 10 == 0 or target[0] in (0, width-1) or target[1] in (2, height-1):
                self.checkpoint(f"room-{target[0]}-{target[1]}")
        self.require(self.invariant() == before, "Traversal changed companion/progress")
        self.report["room_sweep"] = {"visited": sorted(visited), "reachable_count": len(reachable),
                                      "excluded": sorted(blocked), "state_unchanged": True}
        self.checkpoint("whole-room-traversed")

    def acceptance(self):
        """Final-ROM route from the retained NAUTIL + boxed Wingull seed."""
        self.notes("party-en")
        self.sweep()
        self.language("pt")
        self.notes("party-pt")
        self.language("en")
        self.rest()
        self.summary()
        self.replay_birth()
        self.duel(cancel=True)
        self.duel()
        self.win()
        self.notes("after-duel")
        self.box_founder()
        before = self.invariant()
        self.open_notes()
        self.read_notes(0, "boxed-companion")
        self.press("B")
        self.emu.wait(self.free)
        self.require(self.invariant() == before, "Boxed notes changed state")
        self.emu.command("settingsdisconnect")
        self.save_reload("boxed-offline-reload")
        self.open_notes()
        self.read_notes(0, "boxed-without-host")
        self.press("B")
        self.emu.wait(self.free)
        self.unbox_founder()
        self.open_notes()
        self.read_notes(0, "withdrawn-same-companion")
        self.press("B")
        self.emu.wait(self.free)
        self.replay_birth()
        self.save_reload("final-party-offline-reload")
        self.report["status"] = "passed-state-assertions"
        self.report["visual_review"] = "pending inspection of final-ROM screenshots"
        self.report["final_state"] = self.emu.state()
        self.write_report()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=("notes", "sweep", "reload", "rest", "box", "unbox", "exit", "return", "en", "pt", "title", "accept"))
    parser.add_argument("--label", default="lab-notes")
    args = parser.parse_args()
    run = LabRun(args.directory)
    try:
        if args.stage == "notes":
            run.notes(args.label)
        elif args.stage == "sweep":
            run.sweep()
        elif args.stage in ("en", "pt"):
            run.language(args.stage)
        elif args.stage == "title":
            run.title_controls()
        elif args.stage == "accept":
            run.acceptance()
        elif args.stage in ("rest", "box", "unbox", "exit", "return"):
            {"rest": run.rest, "box": run.box_founder, "unbox": run.unbox_founder,
             "exit": run.exit_lab, "return": run.return_lab}[args.stage]()
        else:
            run.save_reload(args.label)
    finally:
        run.emu.command("release")
        run.write_report()
