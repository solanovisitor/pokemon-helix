"""Launch an isolated fixture session; print its Lua loader for mGBA Scripting."""
from __future__ import annotations

from datetime import datetime, timezone
import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
from hack_common import TOOLCHAIN
from e2e_build_inputs import observer_gdb, validate_source_reference

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, default=ROOT / ".local/play/emerald-baseline.sav")
    parser.add_argument("--native-offline", action="store_true", help="Observe a native-only ROM session without host bridges")
    parser.add_argument("--new-game", action="store_true", help="Start an isolated empty save; do not copy a personal seed")
    parser.add_argument("--emulation-speed", type=int, choices=(1, 2), default=1,
                        help="Transient native-offline test speed; no persisted mGBA preference")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "artifacts/hack")
    args = parser.parse_args()
    if args.emulation_speed != 1 and not args.native_offline:
        parser.error("--emulation-speed 2 requires --native-offline")
    if not args.new_game and not args.seed.is_file():
        parser.error("Provide --seed with the baseline in-game save after Mom's arrival dialogue.")
    manifest = json.loads((args.build_dir / "build.json").read_text())
    symbols = manifest["symbols"]
    validate_source_reference(manifest)
    gdb = observer_gdb(manifest, TOOLCHAIN) if "gAuroraCombatDescriptor" in symbols else None
    run = ROOT / "artifacts/e2e" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    (run / "screenshots").mkdir(parents=True)
    subprocess.run([sys.executable, str(ROOT / "scripts/play-hack.py"), "--play-dir", str(run),
                    *(["--native-offline"] if args.native_offline else []),
                    *(["--emulation-speed", str(args.emulation_speed)] if args.emulation_speed != 1 else []),
                    *([] if args.new_game else ["--save-seed", str(args.seed.resolve())]), "--port", str(args.port),
                    "--build-dir", str(args.build_dir.resolve())], check=True)
    config = "E2E = {directory=" + json.dumps(str(run)) + ", symbols={\n"
    for name in ("gMain", "gTasks", "sStartMenuCursorPos", "sCurrentStartMenuActions", "sNumStartMenuActions", "gAiBridgeMailbox", "gAiBridgeSaveOffsets", "gSaveBlock1Ptr", "gAiBridgeLastResult", "sLockFieldControls", "sGlobalScriptContext"):
        config += f"  {name}={symbols[name]},\n"
    for name in ("gSaveBlock2Ptr", "gAuroraIndividualSaveLayout", "gAuroraIndividualMailbox", "gAuroraIndividualLastResult", "gAuroraIndividualViewerOpen",
                 "gAuroraCompanionLayout", "gPlayerPartyPtr", "gPokemonStoragePtr", "sSubstructOffsets",
                 "gBattleOutcome", "gBattleTypeFlags", "gBattlerPartyIndexes", "gBattleMainFunc",
                 "sInPartyMenu", "sCurrentBoxOption", "sCursorArea", "sCursorPosition", "gBattlerControllerFuncs",
                 "gAuroraIndividualPartyState", "gAuroraInvestigationSaveOffset",
                 "gAuroraTitlePhase", "gAuroraTitleFrame",
                 "gHelixSettingsMailbox", "gHelixSettingsView", "gHelixSettingsPage", "gHelixSettingsSelection",
                 "gHelixSettingsAbi", "gHelixSettingsSubmenu", "gHelixSettingsSubselection",
                 "gHelixPokedexView", "gPokemonBirthDateDescriptor", "gHelixRegionSaveLayout", "gHelixRegionView",
                 "gHelixUtilityDescriptor", "gHelixCareDescriptor", "gBackupMapLayout",
                 "gHelixQuestSaveLayout", "gHelixQuestView",
                 "gHelixExpansionSaveLayout", "gHelixExpansionView",
                 "gHelixInterviewSaveLayout", "gHelixInterviewView",
                 "gHelixPreferencesSaveLayout", "gHelixLabNativeLastResult", "gHelixLabItemsSaveLayout", "gHelixLabItemsView", "gHelixLabMailbox", "gHelixLabBridgeLastResult",
                 "gHelixUniversalSaveLayout", "gHelixUniversalDescriptor", "gHelixUniversalView",
                 "gHelixUniversalEncounter", "gSaveBlock3Ptr", "gEnemyPartyPtr", "gActionSelectionCursor", "gBagPosition",
                 "gHelixUniversalMigrationStatus", "gHelixUniversalMigrated",
                 "gAuroraRosterSaveLayout", "gAuroraRosterDescriptor", "gAuroraRosterLastResult", "gAuroraRosterLastState",
                 "gSpecialVar_Result", "gSpecialVar_0x8005", "gSpecialVar_0x8006", "gSpecialVar_0x8007",
                 "gSpecialVar_0x8008", "gSpecialVar_0x8009", "gSpecialVar_0x800A",
                 "sEditPreviewReady", "sEditPreviewKind"):
        if name in symbols:
            config += f"  {name}={symbols[name]},\n"
    for name in ("gAuroraAdventureSaveLayout", "gAuroraAdventureDescriptor", "gAuroraAdventureIds",
                 "gAuroraAdventureLastResult"):
        if name in symbols:
            config += f"  {name}={symbols[name]},\n"
    for name in ("gAuroraCombatSaveLayout", "gAuroraCombatDescriptor", "gAuroraCombatIds",
                 "gAuroraCombatProfiles", "gAuroraCombatProfileHashes", "gAuroraCombatEventIds",
                 "gAuroraCombatLastResult", "gAuroraCombatResolvedBattlers", "gBattleMons"):
        if name in symbols:
            config += f"  {name}={symbols[name]},\n"
    for name in ("gHelixGenesisSaveLayout", "gHelixGenesisDescriptor", "gHelixGenesisIds",
                 "gHelixGenesisProfiles", "gHelixGenesisProfileHashes", "gHelixGenesisPackageHash", "gHelixGenesisPersonalities",
                 "gHelixGenesisLastResult", "gHelixGenesisResolvedBattlers",
                 "gHelixCrossSaveLayout", "gHelixCrossDescriptor", "gHelixCrossAdmissionReleased", "gHelixCrossEventIds", "gHelixGenesisPredecessorHash"):
        if name in symbols:
            config += f"  {name}={symbols[name]},\n"
    config += "}}\n"
    if "gAuroraCombatDescriptor" in symbols:
        fields = ("species", "attack", "defense", "speed", "spAttack", "spDefense", "types", "hp", "maxHP", "level", "personality", "otId", "moves", "experience")
        expressions = {"size": "sizeof(struct BattlePokemon)", **{name: f"&((struct BattlePokemon*)0)->{name}" for name in fields}}
        if "gHelixSettingsMailbox" in symbols:
            expressions["classicOptionsOffset"] = "&((struct SaveBlock2*)0)->optionsButtonMode"
        command = [str(gdb), "-batch", "-ex", "file " + manifest["artifacts"]["pokeemerald.elf"]["path"]]
        for name, expression in expressions.items():
            command += ["-ex", f'printf "{name}=%u\\n", (unsigned int)({expression})']
        result = subprocess.check_output(command, text=True)
        offsets = {name: int(value) for name, value in re.findall(r"^(\w+)=(\d+)$", result, re.M)}
        if offsets.keys() != expressions.keys(): raise ValueError("Missing battle observation layout")
        if "classicOptionsOffset" in offsets:
            config += "E2E.classicOptionsOffset=" + str(offsets.pop("classicOptionsOffset")) + "\n"
        config += "E2E.combatLayout={" + ",".join(f"{name}={value}" for name, value in offsets.items()) + "}\n"
    with (run / "bridge-bootstrap.lua").open("a") as stream:
        stream.write(config + f"dofile({json.dumps(str(ROOT / 'scripts/e2e-control.lua'))})\n")
    (run / "build.json").write_text(json.dumps(manifest, indent=2) + "\n")
    seed = {"new_game": True} if args.new_game else {"path":str(args.seed.resolve()), "sha256":hashlib.sha256(args.seed.read_bytes()).hexdigest()}
    (run / "seed.json").write_text(json.dumps(seed, indent=2)+"\n")
    print(f"E2E_DIR={run}\nLoad {run / 'bridge-bootstrap.lua'} in this session's Scripting window.\n"
          f"Then run: make e2e-run RUN={run}")


if __name__ == "__main__":
    main()
