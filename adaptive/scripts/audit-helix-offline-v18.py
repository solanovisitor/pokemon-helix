#!/usr/bin/env python3
"""Read-only v18 allocation, preserved contract and ordinary-save review.

This never runs an emulator or writes a save. A successful audit establishes
compiled layout and saved facts; input causality and visual review are separate.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from genetics.universal_native import decode_save_slot
from hack_common import TOOLCHAIN


def helper(name):
    spec = importlib.util.spec_from_file_location("offline_review_" + name.replace("-", "_"), ROOT / "scripts" / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


OLD = helper("audit-helix-lab-v17")
require, digest, safe_path = OLD.require, OLD.digest, OLD.safe_path
PINS = OLD.PINS | {
    "artifacts/helix-lab-v17/verification-v17c.json": "eaa0cd268c6444659d636b8394a0b73beb5fa576d642cc28c3df93f2b2309881",
    "artifacts/helix-lab-v17/build-v17c/pokeemerald.gba": "cee810e834ccedda678416b9b3f3572274aeaad61bb80c5afe82d7a20b13bfab",
    "artifacts/helix-lab-v17/build-v17c/pokeemerald.elf": "4d7679e1084ee80a9d160256cc214dd852e04f3134bda66a49c1999447715e3c",
}


def preference(raw):
    """Independent exact four-byte v1 language decoder; never repairs input."""
    require(type(raw) is bytes and len(raw) == 4, "preference must have four bytes")
    if raw == bytes(4):
        return {"status": "legacy_zero", "language": 0, "raw": raw.hex()}
    signature, language, complement = struct.unpack("<HBB", raw)
    require(signature == 0x4C01 and language in (0, 1) and complement == language ^ 0xff,
            "unknown or corrupt preference; preserve without rewriting")
    return {"status": "saved_v1", "language": language, "raw": raw.hex()}


def dwarf(build, expressions):
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(build / "pokeemerald.elf")]
    for key, expression in expressions.items():
        command += ["-ex", f'printf "{key}=%u\\n", (unsigned int)({expression})']
    result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=40)
    values = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
    require(values.keys() == expressions.keys(), "incomplete matching ELF geometry")
    return values


def compiled(build):
    manifest = json.loads((build / "build.json").read_text())
    require(manifest["exit_code"] == 0 and manifest["game_revision"] == OLD.UPSTREAM, "unsuccessful or unpinned build")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        require(digest(build / name) == manifest[key], "candidate artifact mismatch: " + name)
    pins = [OLD.checked_file({"path": path, "sha256": sha}) for path, sha in PINS.items()]
    prior = OLD.RomSymbols(ROOT / "artifacts/helix-lab-v17/build-v17c")
    current = OLD.RomSymbols(build)
    names = {name for name in prior.symbols if name.startswith(("gHelix", "gAurora", "gPokemonBirthDate"))
             and any(key in name for key in ("SaveLayout", "Descriptor", "Ids", "AdmissionReleased"))}
    names |= {"gHelixSettingsAbi", "gAuroraCompanionLayout", "gAuroraInvestigationSaveOffset",
              "gAuroraCombatProfiles", "gAuroraCombatProfileHashes", "gHelixGenesisPackageHash",
              "gHelixGenesisPersonalities", "gHelixGenesisPredecessorHash", "gHelixGenesisProfileHashes",
              "gHelixGenesisProfiles", "gHelixPokedexChanges", "gHelixPokedexGenome", "gHelixPokedexPackageHash",
              "gHelixGeneratedTitleMap", "gHelixGeneratedTitlePalette", "gHelixGeneratedTitleSourceHash",
              "gHelixGeneratedTitleTiles", "gHelixTitleSpriteFrames", "gHelixTitleSpriteRegions"}
    # The lab's execution descriptor changes intentionally. Its mailbox, model,
    # receipt, individual and scientific contracts are checked separately.
    names.discard("gHelixLabBridgeDescriptor")
    retained = {}
    for name in sorted(names):
        before, after = prior.symbol(name), current.symbol(name)
        if name == "gHelixUniversalSaveLayout":
            left, right = list(struct.unpack("<16I", before)), list(struct.unpack("<16I", after))
            require(left[5] == 1476 and right[5] == 1480, "unexpected total SaveBlock3 growth")
            right[5] = left[5]
            require(left == right, "universal layout changed beyond total appended save size")
        else:
            require(before == after, "compiled prior contract changed: " + name)
        retained[name] = {"bytes": len(after), "sha256": hashlib.sha256(after).hexdigest()}
    require(current.symbol("gHelixCrossAdmissionReleased") == bytes(4), "CORAL no longer blocked")
    require(struct.unpack("<4H", current.symbol("gHelixPreferencesSaveLayout")) == (1, 1476, 4, 1480),
            "language descriptor is not the agreed append-only allocation")
    expressions = {name: f"sizeof(struct {name})" for name in ("SaveBlock1", "SaveBlock2", "SaveBlock3", "Pokemon", "BoxPokemon", "HelixUniversalStore")}
    expressions |= {"flags": "&((struct SaveBlock1*)0)->flags", "vars": "&((struct SaveBlock1*)0)->vars",
                    "universal": "&((struct SaveBlock3*)0)->helixUniversal", "encryption": "&((struct SaveBlock2*)0)->encryptionKey",
                    "sector_tail": "&((struct SaveSector*)0)->saveBlock3Chunk", "tail_bytes": "sizeof(((struct SaveSector*)0)->saveBlock3Chunk)",
                    "language": "&((struct SaveBlock3*)0)->helixLanguage", "language_bytes": "sizeof(((struct SaveBlock3*)0)->helixLanguage)"}
    geometry = dwarf(build, expressions)
    require(geometry == dict(SaveBlock1=15568, SaveBlock2=3884, SaveBlock3=1480, Pokemon=100,
                            BoxPokemon=80, HelixUniversalStore=1472, flags=4720, vars=5020,
                            universal=4, encryption=172, sector_tail=3968, tail_bytes=116,
                            language=1476, language_bytes=4), "unexpected compiled geometry")
    projection = helper("audit-helix-world-dna-build").source_projection(manifest)
    return {"rom_sha256": manifest["rom_sha256"], "elf_sha256": manifest["elf_sha256"],
            "source_projection": projection, "pins": pins, "retained_contracts": retained,
            "geometry": geometry, "SaveBlock3_capacity": 1624, "SaveBlock3_remaining": 144,
            "linked_memory": current.budget()}, manifest


def save_review(build, manifest, seed, saves):
    coral = helper("verify-helix-coral-evidence")
    universal = helper("verify-helix-universal-evidence")
    native = coral.NativeSave(manifest)
    layout = OLD.inventory_layout(native)
    order = native.read("sSubstructOffsets", 96)
    geometry = native.geometry
    sizes = [geometry["save_block_2"]]
    for key, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(3968, geometry[key] - index * 3968)) for index in range(count))

    def facts(path):
        saved, legacy = coral.saved_snapshot(native, path, {"companion": {}})
        companion = legacy["companion"]
        exact = decode_save_slot(path.read_bytes(), saved["slot"], tuple(sizes))
        block = saved["block1"]
        block3 = bytes.fromhex(exact["save_block_3_hex"])
        mons = universal.saved_native_mons(native, path, saved)
        collection = {(m["area"], m["box"], m["slot"]): OLD.normalized_mon(m, order) for m in mons}
        stable = {
            "trainer": companion["trainer_id"], "genesis": block[2440:2492].hex(),
            "old_field_flags": block[4724:4728].hex(),
            "old_receipts": {key: legacy[key] for key in ("helix", "helixCross", "adventure", "combat", "roster", "quest", "motivation")},
            "investigation": companion["investigation"],
            "later_quest_vars": block[layout["vars_offset"] + 0xfa * 2:layout["vars_offset"] + 0x100 * 2].hex(),
            "sb3_prefix": block3[:1476].hex(),
        }
        return {"path": str(path.relative_to(ROOT)), "sha256": digest(path), "slot": exact["slot"],
                "counter": exact["counter"], "preference": preference(block3[1476:1480]),
                "lab": OLD.lab_receipt(struct.unpack_from("<H", block, 4728)[0]),
                "inventory": OLD.saved_inventory(native, saved, layout), "stable": stable, "collection": collection}

    baseline = facts(seed)
    decoded, previous = [], baseline
    for path in saves:
        current = facts(path)
        require(current["stable"] == baseline["stable"], "save changed identity/registry/legacy vars: " + str(path))
        require(current["collection"].keys() == baseline["collection"].keys(), "save moved/added/lost a Pokémon")
        friendship = []
        for position, (raw, level) in current["collection"].items():
            old, old_level = baseline["collection"][position]
            require(raw == old and level >= old_level, "save changed a Pokémon beyond walking friendship")
            friendship.append({"position": list(position), "before": old_level, "after": level})
        initial, final = baseline["lab"], current["lab"]
        require(previous["lab"]["stage"] <= final["stage"] <= 3, "saved laboratory stage regressed")
        if previous["lab"]["stage"] == 3:
            require(previous["lab"] == final, "completed receipt was rewritten")
        expected = json.loads(json.dumps(baseline["inventory"]))
        kit = int(initial["stage"] == 0 and final["stage"] >= 1)
        consumed = int(initial["stage"] < 3 and final["stage"] == 3)
        for pocket, item, delta in (("keyItems", "874", kit), ("items", "875", kit - consumed)):
            value = expected["pockets"][pocket].get(item, 0) + delta
            require(value >= 0, "receipt claims consumption without saved medium")
            if value:
                expected["pockets"][pocket][item] = value
            else:
                expected["pockets"][pocket].pop(item, None)
        require(current["inventory"] == expected, "saved Bag/money/PC differs from one atomic kit/assay effect")
        decoded.append({key: value for key, value in current.items() if key not in ("stable", "collection")} | {"friendship": friendship})
        previous = current
    return {"seed": {key: value for key, value in baseline.items() if key not in ("stable", "collection")},
            "saves": decoded, "legacy_prefix_bytes_unchanged": 1476,
            "scope": "Strict complete ordinary sectors; exact old registry/identity/vars, all encrypted pockets and individual box bytes except nondecreasing walking friendship. No screenshot, input-causality or hardware claim."}


def language_flow_review(indexed, commands, seed_language, manifest):
    """Corroborate optional title/cold claims from bound native captures."""
    result = {}
    labels = ("offline-title-options-language", "offline-title-unsaved-language", "offline-title-unsaved-choice-discarded")
    if any(label in indexed for label in labels):
        require(all(len(indexed.get(label, [])) == 1 for label in labels), "incomplete/duplicated unsaved title-language sequence")
        original, changed, restored = [indexed[label][0] for label in labels]
        language = original["state"]["settings"]["language"]
        require(language in (0, 1) and changed["state"]["settings"]["language"] == 1 - language
                and restored["state"]["settings"]["language"] == language, "title language did not change and restore the saved choice")
        require(original["input_index"] < changed["input_index"] < restored["input_index"], "title-language captures reordered")
        require(original["state"]["saved"] == changed["state"]["saved"] == restored["state"]["saved"], "unsaved title claim contains an actual Save")
        for point in (original, changed):
            require((point["state"]["settings"]["page"], point["state"]["settings"]["selection"]) == (1, 4), "title language changed outside its native menu row")
            require(manifest["symbols"]["Task_OptionMenuProcessInput"] & ~1 in [task & ~1 for task in point["state"]["tasks"]], "title language capture is not native Options input")
        entered = indexed.get("offline-main-menu-loaded-language", [])
        require(entered and all(point["input_index"] < original["input_index"]
                and point["state"]["settings"]["language"] == language
                and manifest["symbols"]["Task_HandleMainMenuInput"] & ~1 in [task & ~1 for task in point["state"]["tasks"]]
                for point in entered), "language was not restored before the native title menu")
        require(any(command[1] == "reset" for command in commands[changed["input_index"] + 1:restored["input_index"]]), "unsaved title choice did not cross reset")
        result["title_unsaved_reset"] = {"saved_language": language, "unsaved_language": 1 - language, "original_title_captures": len(entered)}
    if "offline-cold-language-retained" in indexed:
        require(len(indexed["offline-cold-language-retained"]) == 1, "duplicate cold-language claim")
        point = indexed["offline-cold-language-retained"][0]
        require(point["state"]["settings"]["language"] == seed_language, "cold process language differs from its actual seed")
        require(all(command[1] != "press" or command[2] in ("START", "A", "B")
                    for command in commands[:point["input_index"]]), "cold language was selected through directional input before observation")
        result["cold_process"] = {"seed_language": seed_language, "language_selected_before_observation": False}
    return result


def run_review(directory, build, manifest):
    """Bind v18-only stopped sessions, ordinary commands, captures and saves."""
    coral = helper("verify-helix-coral-evidence")
    report_path = directory / "offline-report.json"
    report = json.loads(report_path.read_text())
    run = json.loads((directory / "run.json").read_text())
    require(report.get("suite") == "helix-offline-v18" and report.get("status") == "passed-state-assertions", "incomplete offline route")
    require(run.get("native_offline") is True and run.get("mode") == "fixture"
            and report.get("host_bridge_loaded") is False, "route is not explicitly native offline")
    require(report["rom_sha256"] == run["rom_sha256"] == manifest["rom_sha256"]
            and report["elf_sha256"] == manifest["elf_sha256"]
            and report["source_identity_sha256"] == manifest["source_identity_sha256"], "offline route ROM/ELF/source mismatch")
    require(run.get("stopped_at_utc") and coral.birth.aware_time(run["stopped_at_utc"]) >= coral.birth.aware_time(run["started_at_utc"]), "run is not recorded stopped")
    require(set(run.get("processes", {})) == {"emulator"}, "native route unexpectedly launched another process")
    process = run["processes"]["emulator"]
    require(type(process.get("pid")) is int and process["pid"] > 0 and isinstance(process.get("identity"), str) and process["identity"], "missing emulator process identity")
    state = subprocess.run(["ps", "-p", str(process["pid"]), "-o", "lstart=", "-o", "command="], capture_output=True, text=True, timeout=10)
    require(state.returncode in (0, 1) and (state.stdout.strip() if state.returncode == 0 else None) != process["identity"], "owned emulator still running")
    bootstrap = (directory / "bridge-bootstrap.lua").read_text()
    require("BRIDGE_CONFIG" not in bootstrap and all(value not in bootstrap for value in
            ("bridge/bridge.lua", "bridge/individual.lua", "bridge/settings.lua", "bridge/lab.lua")), "host bridge present in native bootstrap")
    for name in ("companion.jsonl", "lab-jobs.sqlite3", "memory.sqlite3", "settings.json", "save-identity.json"):
        require(not (directory / name).exists(), "unexpected host dependency artifact: " + name)
    require(report["seed"] == json.loads((directory / "seed.json").read_text()), "seed record mismatch")
    seed = OLD.checked_file(report["seed"])
    inputs, commands, captures = coral.birth.read_inputs(directory)
    require(all(command[1] not in ("connect", "settingsconnect") for command in commands), "native route tried to connect a host bridge")
    indexed = coral.bind_checkpoints(directory, report, captures)
    require(len(indexed.get("lab-seed-loaded", [])) == 1, "missing unique initial capture")
    first = indexed["lab-seed-loaded"][0]["state"]
    baseline = OLD.immutable_snapshot(first)
    previous_stage = OLD.lab_receipt(first["helixLab"]["raw"])["stage"]
    transitions = []
    for point in report["checkpoints"]:
        current = point["state"]
        require(OLD.immutable_snapshot(current) == baseline and current["helixCrossAdmissionReleased"] == 0, "native checkpoint changed legacy history")
        require(current["helixLab"]["bridge_result"] == 0 and not any(bytes.fromhex(current["helixLab"]["mailbox"])), "host mailbox used in offline run")
        receipt = OLD.lab_receipt(current["helixLab"]["raw"])
        require(previous_stage <= receipt["stage"] <= previous_stage + 1, "captured native progress skipped or regressed")
        if receipt["stage"] != previous_stage:
            transitions.append({"checkpoint": point["name"], **receipt})
            previous_stage = receipt["stage"]
    if OLD.lab_receipt(first["helixLab"]["raw"])["stage"] == 0:
        require([entry["stage"] for entry in transitions] == [1, 2, 3], "fresh route lacks three native commit stages")
        for label in ("lab-kit-declined", "offline-cancel-condition", "offline-cancel-prediction", "offline-cancel-confirm",
                      "offline-preparing-cancellable", "offline-cancel-pending", "offline-replay", "offline-ada-remembers"):
            require(any(name.startswith(label) for name in indexed), "missing offline branch: " + label)
        require(any(point["state"]["helixLab"]["native_result"] == 1 for point in report["checkpoints"]), "no captured native calculation commit")
        require(any(point["name"].startswith("offline-cancel-pending") and point["state"]["helixLab"]["native_result"] == 2
                    for point in report["checkpoints"]), "no native pending cancellation result")
    saves = []
    for entry in report["ordinary_saves"]:
        OLD.checked_file(entry)
        path = safe_path(entry["path"])
        require(path.is_relative_to(directory / "save-checkpoints"), "save checkpoint outside route")
        saves.append(path)
    require(saves, "offline route lacks ordinary saves")
    saved = save_review(build, manifest, safe_path(seed["path"]), saves)
    for entry, decoded in zip(report["ordinary_saves"], saved["saves"], strict=True):
        label = entry["label"]
        require(len(indexed.get(label, [])) == len(indexed.get(label + "-saved", [])) == 1, "missing unique Save/Continue captures: " + label)
        before, after = indexed[label + "-saved"][0], indexed[label][0]
        require(before["input_index"] < after["input_index"], "Continue precedes Save")
        between = commands[before["input_index"] + 1:after["input_index"]]
        require(any(command[1] == "reset" for command in between), "Continue lacks reset")
        require(decoded["preference"]["language"] == entry["language"]
                and decoded["lab"]["raw"] == entry["lab_raw"], "save differs from reported language/receipt")
        for capture in (before, after):
            require(capture["state"]["settings"]["language"] == entry["language"]
                    and capture["state"]["helixLab"]["raw"] == entry["lab_raw"]
                    and [capture["state"][key] for key in ("group", "map", "x", "y")] == entry["location"], "ordinary saved state differs from captured Continue")
    final = directory / "emerald-hack.sav"
    require(digest(final) == saved["saves"][-1]["sha256"], "final ordinary save differs from retained final checkpoint")
    language_flows = language_flow_review(indexed, commands, saved["seed"]["preference"]["language"], manifest)
    return {"directory": str(directory.relative_to(ROOT)), "passed": True, "report_sha256": digest(report_path),
            "inputs_sha256": digest(directory / "inputs.jsonl"), "bootstrap_sha256": digest(directory / "bridge-bootstrap.lua"),
            "run_sha256": digest(directory / "run.json"), "commands": len(commands), "checkpoints": len(report["checkpoints"]),
            "unique_screenshots": len({point["screenshot_sha256"] for point in report["checkpoints"]}),
            "transitions": transitions, "ordinary_saves": saved, "language_flows": language_flows, "physical_rg34xx_tested": False,
            "scope": "Hash-bound captured ordinary inputs/state and independently decoded saves; visual inspection and hardware acceptance remain separate."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--save", action="append", default=[], type=Path)
    parser.add_argument("--run", action="append", default=[], type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output, build = safe_path(args.output), safe_path(args.build)
    require(not output.exists(), "refuse to overwrite retained audit")
    require(bool(args.seed) == bool(args.save), "supply both a seed and one or more saves")
    check, manifest = compiled(build)
    result = {"schema": "helix-offline-v18-independent-audit-v1", "created_utc": datetime.now(timezone.utc).isoformat(),
              "passed": True, "accepted_default": "v14", "coral": "blocked", "compiled": check,
              "physical_rg34xx_tested": False}
    if args.seed:
        result["ordinary_saves"] = save_review(build, manifest, safe_path(args.seed), [safe_path(path) for path in args.save])
    if args.run:
        result["runs"] = [run_review(safe_path(path), build, manifest) for path in args.run]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({"output": str(output.relative_to(ROOT)), "sha256": digest(output), "passed": True}))


if __name__ == "__main__":
    main()
