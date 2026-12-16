"""Ordinary-button North Pool evidence harness for isolated prepared adventures.

Stages are resumable and retain screenshots plus read-only snapshots. Visual
review remains separate. No RAM writes, seed rewrites, or emulator save states.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from e2e_client import Emulator
from e2e_paths import walk_map
from hack_common import TOOLCHAIN
from e2e_build_inputs import observer_gdb, validate_source_reference
from genetics.rom_snapshot import resolve_adventure_snapshot
spec=importlib.util.spec_from_file_location("scene",Path(__file__).with_name("run-scene-e2e.py"))
scene=importlib.util.module_from_spec(spec); spec.loader.exec_module(scene)


class AdventureRun(scene.SceneRun):
    def __init__(self,directory:Path):
        self.directory=directory.resolve()
        if not self.directory.is_relative_to(ROOT/"artifacts/e2e"):
            raise ValueError("Use an isolated prepare-e2e run")
        self.manifest=json.loads((self.directory/"build.json").read_text())
        self.seed=json.loads((self.directory/"seed.json").read_text())
        self.symbols=self.manifest["symbols"]
        validate_source_reference(self.manifest)
        gdb=observer_gdb(self.manifest,TOOLCHAIN)
        # Static function names repeat across opponent/link/player controllers.
        # Resolve the player controller from DWARF instead of nm's last duplicate.
        elf=Path(self.manifest["artifacts"]["pokeemerald.elf"]["path"])
        action=subprocess.check_output([str(gdb),"-batch",
            "-ex",f"file {elf}","-ex","p/x &'battle_controller_player.c'::HandleInputChooseAction"],text=True)
        self.symbols["HandleInputChooseAction"]=int(re.search(r"= (0x[0-9a-f]+)",action).group(1),16)
        move=subprocess.check_output([str(gdb),"-batch",
            "-ex",f"file {elf}","-ex","p/x &'battle_controller_player.c'::HandleInputChooseMove"],text=True)
        self.symbols["HandleInputChooseMove"]=int(re.search(r"= (0x[0-9a-f]+)",move).group(1),16)
        self.emu=Emulator(self.directory)
        self.report_path=self.directory/"adventure-report.json"
        self.report=json.loads(self.report_path.read_text()) if self.report_path.exists() else {
            "suite":"two-adventures-two-families","status":"partial","rom_sha256":self.manifest["rom_sha256"],
            "elf_sha256":self.manifest["elf_sha256"],"adventure_id":self.manifest.get("adventure_id"),
            "seed":self.seed,"input_method":"ordinary GBA buttons only; read-only snapshots",
            "visual_review":"pending","checkpoints":[]}
        if self.report["rom_sha256"]!=self.manifest["rom_sha256"] or self.report["seed"]!=self.seed:
            raise ValueError("Evidence belongs to another ROM or seed")
        self.prefix=datetime.now(timezone.utc).strftime("adventure-%Y%m%dT%H%M%S")

    def confirm_until(self,predicate,description,limit=70):
        for _ in range(limit):
            state=self.emu.state()
            if predicate(state): return state
            self.press("A",frames=8,settle=36)
        raise TimeoutError(f"No {description}; inspect current screenshot/state")

    def checkpoint(self,name,expected=None):
        super().checkpoint(name,expected)
        self.report["source_seed_unchanged"]=sha256(Path(self.seed["path"]).read_bytes()).hexdigest()==self.seed["sha256"]
        self.require(self.report["source_seed_unchanged"],"Read-only source seed changed")
        self.write_report()

    def family(self,state=None):
        state=state or self.emu.state()
        resolved=resolve_adventure_snapshot(state,expected_package_sha256=self.manifest["adventure_package_sha256"])
        self.require(resolved["adventure_id"]==self.manifest["adventure_id"],"Full adventure identity differs")
        mapping=self.manifest.get("native_mapping",[])
        found=[]
        for entry in mapping:
            matches=[m for area in ("party","boxed") for m in state["companion"][area]
                     if m["species"]==entry["species"] and m["personality"]==entry["personality"]]
            self.require(len(matches)==1 and matches[0]["checksum_valid"],"Missing/duplicate/corrupt native family member")
            found.append(matches[0])
        self.require(len(found)==2 and found[0]["ot_id"]==found[1]["ot_id"],"Expected both native family identities")
        return found

    def assert_legacy(self):
        baseline=next(c["state"] for c in self.report["checkpoints"] if c["name"]=="legacy-seed-loaded")
        now=self.emu.state()
        self.require(now["roster"]["raw"]==baseline["roster"]["raw"] and now["roster"]["original_raw"]==baseline["roster"]["original_raw"],
                     "Legacy identity/art/age/revisions changed")
        for mon in baseline["companion"]["party"]+baseline["companion"]["boxed"]:
            candidates=[m for area in ("party","boxed") for m in now["companion"][area] if m["personality"]==mon["personality"]]
            self.require(len(candidates)==1,"Legacy native member lost or duplicated")
            self.require(all(candidates[0][k]==mon[k] for k in ("species","ot_id","experience","level","moves")),"Legacy native identity or progression changed")

    def boot(self):
        self.boot_continue(); self.emu.command("disconnect")
        self.checkpoint("legacy-seed-loaded")
        self.require(self.emu.state()["individual"]["valid"] and self.emu.state()["roster"]["valid"],"Legacy records invalid")
        self.require(set(self.emu.state()["adventure"]["raw"])=={"0"},"Seed already bound to an adventure")

    def lab(self):
        state=self.emu.state()
        self.require(self.map_of(state)==(2,0),"Adoption starts inside Oldale field lab")
        self.walk("OldaleTown_House1",(2,3)); self.press("UP"); self.press("A")
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"),"family adoption offer")
        self.checkpoint("family-adoption-offer")
        self.press("B"); self.close_dialogue()
        self.require(set(self.emu.state()["adventure"]["raw"])=={"0"},"Declining changed binding")
        self.checkpoint("family-adoption-declined")
        self.press("A")
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"),"second adoption offer")
        self.press("A"); self.close_dialogue()
        self.family(); self.assert_legacy(); self.checkpoint("family-adopted")

    def save_reload(self,label="offline-reload"):
        before=self.emu.state(); count=before["saved"]
        self.press("START",settle=60)
        for _ in range(16):
            state=self.emu.state()
            if state["start_menu_actions"][state["start_menu_cursor"]]==5: break
            self.press("DOWN",settle=12)
        else: raise ValueError("Save absent from menu")
        self.press("A")
        self.confirm_until(lambda s:s["saved"]>count and self.free(s),"normal game save")
        self.checkpoint(label+"-saved")
        self.emu.command("disconnect"); self.emu.command("reset"); self.emu.advance(180)
        self.boot_continue()
        after=self.emu.state()
        self.require((after["group"],after["map"],after["x"],after["y"])==(before["group"],before["map"],before["x"],before["y"]),"Reload location changed")
        for key in ("raw","chapter","discoveries"):
            self.require(after["adventure"][key]==before["adventure"][key],"Adventure content or story rerolled")
        self.require(after["companion"]["party"]==before["companion"]["party"] and after["companion"]["boxed"]==before["companion"]["boxed"],"Native collection changed on offline reload")
        self.assert_legacy(); self.checkpoint(label)

    def flee_random(self):
        self.confirm_until(lambda s:s["companion"]["battle_input"]&~1==self.symbol("HandleInputChooseAction"), "wild encounter action")
        self.press("RIGHT"); self.press("DOWN"); self.press("A")
        self.confirm_until(self.free,"escape from route encounter")
        self.checkpoint("ordinary-route-encounter-escaped")

    def walk(self,name,position):
        for _ in range(10):
            try:
                walk_map(self,name,position)
                return
            except AssertionError:
                state=self.emu.state()
                if self.overworld(state): raise
                self.flee_random()
        raise TimeoutError("Too many random encounters on bounded route")

    def talk(self,map_name,position,direction="UP"):
        self.walk(map_name,position); self.press(direction); self.press("A"); self.emu.advance(90)

    def town(self):
        current=self.map_of(self.emu.state())
        if current==(2,2):
            self.walk("OldaleTown_PokemonCenter_1F",(7,7)); self.walk_into_map("DOWN",(0,10))
        elif current==(2,0):
            self.walk("OldaleTown_House1",(3,7)); self.walk_into_map("DOWN",(0,10))
        elif current==(0,18):
            self.walk("Route103",(9,21)); self.walk_into_map("DOWN",(0,10))
        self.emu.wait(self.free,description="Oldale arrival")
        self.require(self.map_of(self.emu.state())==(0,10),"Expected Oldale Town")

    def go_lab(self):
        self.town(); self.walk("OldaleTown",(5,8)); self.walk_into_map("UP",(2,0)); self.emu.wait(self.free)

    def go_center(self):
        self.town(); self.walk("OldaleTown",(6,17)); self.walk_into_map("UP",(2,2)); self.emu.wait(self.free)

    def go_route(self):
        self.town(); self.walk("OldaleTown",(9,0)); self.walk_into_map("UP",(0,18)); self.emu.wait(self.free)

    def party_open(self):
        self.press("START",settle=60)
        for _ in range(16):
            state=self.emu.state()
            if state["start_menu_actions"][state["start_menu_cursor"]]==1:break
            self.press("DOWN",settle=12)
        else:raise ValueError("Pokemon option absent")
        self.press("A",settle=90); self.checkpoint("family-party-menu")

    def mira_accept(self):
        self.talk("OldaleTown",(9,14))
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"),"North Pool quest offer")
        self.checkpoint("north-pool-offer"); self.press("B"); self.close_dialogue()
        self.require(self.emu.state()["adventure"]["chapter"]==0,"Declined chapter advanced")
        self.press("A")
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"),"North Pool retry offer")
        self.press("A"); self.emu.advance(90); self.checkpoint("north-pool-objective"); self.close_dialogue()
        self.require(self.emu.state()["adventure"]["chapter"]==1,"Chapter not accepted")

    def clue(self,kind):
        self.talk("Route103",(12,8) if kind=="reed" else (7,8))
        self.checkpoint(kind+"-discovery-text"); self.close_dialogue()
        self.checkpoint(kind+"-discovered")

    def beacon(self):
        self.talk("Route103",(17,8),"RIGHT")
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"),"double encounter offer")
        self.checkpoint("double-encounter-offer"); self.press("B"); self.close_dialogue()
        self.require(self.emu.state()["adventure"]["chapter"]==1,"Declined battle advanced quest")
        self.press("A")
        self.confirm_until(lambda s:self.task(s,"Task_HandleYesNoInput"),"double encounter retry")
        self.press("A")
        self.emu.wait(lambda s:s["companion"]["battle_flags"]&1 and not self.overworld(s),timeout=15,description="actual double battle")
        self.emu.advance(240); self.checkpoint("same-primer-double-battle")

    def reward(self):
        self.town(); self.talk("OldaleTown",(9,14))
        self.checkpoint("north-pool-conclusion")
        self.close_dialogue()
        self.require(self.emu.state()["adventure"]["chapter"]==3,"Quest reward not committed")
        self.checkpoint("north-pool-completed")
        self.press("A"); self.emu.advance(180)
        self.checkpoint("north-pool-completed-reminder")
        self.close_dialogue()
        self.require(self.emu.state()["adventure"]["chapter"]==3,"Completed quest reentered reward state")
        self.assert_legacy()

    def storage_evidence(self,location):
        family=self.family()
        self.require(all((p["box"]>=0)==(location=="boxed") for p in family),"Both family members must actually change storage")
        self.assert_legacy()
        self.checkpoint("family-both-deposited" if location=="boxed" else "family-both-withdrawn")

    def win(self):
        before=self.emu.state(); self.family(before)
        self.require(before["companion"]["battle_flags"]&1,"Expected actual double battle")
        moves=0
        for _ in range(240):
            state=self.emu.state()
            if self.overworld(state): break
            active=state["companion"].get("battle_input",0)&~1
            if active==self.symbol("HandleInputChooseMove"): moves+=1
            self.press("A",frames=8,settle=40)
        else: raise TimeoutError("Battle did not finish within bounded input budget")
        self.close_dialogue()
        after=self.emu.state()
        self.require(after["companion"]["battle_outcome"]==1 and after["adventure"]["chapter"]>=2 and moves>0,"No verified quest victory/move inputs")
        self.require(all(a["experience"]>b["experience"] for a,b in zip(self.family(after),self.family(before))),"Both family partners must receive observed battle XP")
        self.report["double_battle"]={"before":before,"after":after,"observed_move_input_frames":moves}
        self.assert_legacy(); self.checkpoint("double-battle-won")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("stage",choices=("boot","lab","save","accept","reed","stone","beacon","win","capture","go_lab","go_center","go_route","town","party_open","reward"))
    parser.add_argument("--label",default="checkpoint")
    args=parser.parse_args(); run=AdventureRun(args.directory)
    try:
        if args.stage=="save":run.save_reload(args.label)
        elif args.stage=="accept":run.mira_accept()
        elif args.stage in ("reed","stone"):run.clue(args.stage)
        elif args.stage=="capture":run.checkpoint(args.label)
        else:getattr(run,args.stage)()
    finally:
        run.emu.command("release")
