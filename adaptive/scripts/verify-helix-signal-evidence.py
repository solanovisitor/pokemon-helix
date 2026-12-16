"""Bind completed Helix signal runs to their actual ROM, screenshots and seeds."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from genetics.genesis_package import verify_genesis_package


EXPECTED_STAGES = {
    "v7-seed-loaded": 0, "beacon-before-ivo": 0, "ivo-cancelled": 0,
    "observation-cancelled": 1, "answer-cancelled": 1,
    "wrong-rhythm-no-progress": 1, "wrong-rhythm-offline-reload": 1,
    "discovery-cancelled": 1, "discovery-cancel-offline-reload": 1,
    "discovery-committed-once": 2, "discovery-offline-reload": 2,
    "ivo-receives-discovery": 2, "ivo-remembers-discovery": 3,
    "ivo-report-offline-reload": 3, "replay-no-birth-xp-or-progress": 3,
    "final-signal-offline-reload": 3,
}
REQUIRED_ORDER = (
    "observation-cancelled", "answer-cancelled", "wrong-rhythm-no-progress",
    "wrong-rhythm-offline-reload", "discovery-cancelled",
    "discovery-cancel-offline-reload", "discovery-committed-once",
    "discovery-offline-reload", "ivo-remembers-discovery",
    "ivo-report-offline-reload", "replay-no-birth-xp-or-progress",
    "final-signal-offline-reload",
)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def collection(state):
    return sorted((mon["species"], mon["personality"], mon["ot_id"])
                  for area in ("party", "boxed") for mon in state["companion"][area])


def experience(state):
    return sorted((mon["species"], mon["personality"], mon["ot_id"], mon["experience"])
                  for area in ("party", "boxed") for mon in state["companion"][area])


def retained_state(state):
    """Persisted gameplay values, excluding transient UI/bridge/battle state."""
    return {"quest": state["quest"], "motivation": state["motivation"],
            "location": [state[key] for key in ("group", "map", "x", "y")],
            "helix": state["helix"]["raw"],
            "legacy": [state[key]["raw"] for key in ("roster", "adventure", "combat")],
            "original": state["roster"]["original_raw"],
            "investigation": state["companion"]["investigation"],
            "party": state["companion"]["party"], "boxed": state["companion"]["boxed"]}


def saved_binding(directory, snapshot, build):
    """Reuse the selected-save proof without invoking registry reconciliation."""
    spec = importlib.util.spec_from_file_location("signal_genesis_evidence", Path(__file__).with_name("reconcile-genesis.py"))
    genesis = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(genesis)
    package = verify_genesis_package(Path(build["helix_package"]))
    proof = genesis.saved_evidence(snapshot, package, build, directory / "emerald-hack.sav")
    evidence = genesis.module("signal_saved_geometry", "verify-adventure-evidence.py")
    reader = genesis.module("signal_saved_reader", "reconcile-combat-progress.py")
    elf_path = Path(build["artifacts"]["pokeemerald.elf"]["path"])
    elf = evidence.NATIVE.Elf32(elf_path.read_bytes())
    rom = Path(build["artifacts"]["pokeemerald.gba"]["path"]).read_bytes()
    saved = reader.read_saved_blocks((directory / "emerald-hack.sav").read_bytes(), evidence.save_layout(elf_path))

    def layout(name, count):
        address = elf.symbols[name]["address"]
        require(address == build["symbols"][name], "Saved layout differs from ELF")
        return list(struct.unpack(f"<{count}I", evidence.NATIVE.read_rom(rom, address, count * 4)))

    for key, symbol, count, size, magic in (
            ("adventure", "gAuroraAdventureSaveLayout", 24, 40, 0xAD71),
            ("combat", "gAuroraCombatSaveLayout", 20, 32, 0xC071)):
        record_layout = layout(symbol, count)
        require(reader.saved_vars(saved["block1"], record_layout, size=size, magic=magic).hex()
                == snapshot[key]["raw"], "Final saved legacy record differs: " + key)
    vars_offset = layout("gAuroraAdventureSaveLayout", 24)[0]
    values = {}
    for key, variable, expected in (("quest", 0x40F7, snapshot["quest"]),
                                    ("motivation", 0x40F8, snapshot["motivation"]),
                                    ("investigation", 0x40F9, snapshot["companion"]["investigation"])):
        offset = vars_offset + (variable - 0x4000) * 2
        require(0 <= offset <= len(saved["block1"]) - 2, "Saved quest variable is out of bounds")
        values[key] = struct.unpack_from("<H", saved["block1"], offset)[0]
        require(values[key] == expected, "Final saved quest differs: " + key)
    original_offset, original_size, reserved_size = layout("gAuroraIndividualSaveLayout", 3)
    require((original_size, reserved_size) == (76, 104), "Unsupported legacy identity layout")
    original = saved["block2"][original_offset:original_offset + reserved_size]
    require(original[:76].hex() == snapshot["roster"]["original_raw"]
            and original[76:].hex() == snapshot["roster"]["raw"], "Final saved original/roster identity differs")
    return {**proof, "signal_and_legacy_save_binding": True, "saved_values": values}


def verify(directory):
    directory = directory.resolve()
    manifest = json.loads((directory / "build.json").read_text())
    report_path = directory / "signal-report.json"
    report = json.loads(report_path.read_text())
    require(report["status"] == "completed-offline-reload", "Incomplete player route")
    require(manifest.get("exit_code") == 0, "Unsuccessful compiled build")
    require(report["rom_sha256"] == manifest["rom_sha256"]
            and report["elf_sha256"] == manifest["elf_sha256"]
            and report["helix_package_sha256"] == manifest["helix_package_sha256"], "Build binding differs")
    for artifact in manifest["artifacts"].values():
        require(digest(artifact["path"]) == artifact["sha256"], "Compiled artifact changed")
    require(digest(directory / "emerald-hack.gba") == manifest["rom_sha256"], "Played ROM differs")
    require(digest(report["seed"]["path"]) == report["seed"]["sha256"], "Source seed changed")
    checkpoints = report["checkpoints"]
    require(bool(checkpoints), "No checkpoints")
    input_path = directory / "inputs.jsonl"
    inputs = [json.loads(line) for line in input_path.read_text().splitlines()]
    allowed = {"press", "capture", "release", "reset", "disconnect", "connect", "settingsdisconnect", "settingsconnect"}
    captures = {}
    for index, entry in enumerate(inputs):
        parts = entry["command"].split("|")
        require(len(parts) >= 2 and parts[1] in allowed, "Unexpected controller command")
        if parts[1] == "capture":
            require(len(parts) in (3, 4) and parts[2] not in captures, "Duplicate or invalid capture command")
            captures[parts[2]] = (index, entry["state"])
    first = checkpoints[0]["state"]
    require(first["quest"] == 0 and first["motivation"] == 0, "A fresh investigation seed is required")
    prior_quest = first["quest"]
    names = set()
    indexed = {}
    prior_capture = -1
    accepted_motivation = None
    transitions = [prior_quest]
    reload_pairs = []
    for checkpoint in checkpoints:
        name, state = checkpoint["name"], checkpoint["state"]
        names.add(name)
        indexed.setdefault(name, []).append(checkpoint)
        require(digest(checkpoint["screenshot"]) == checkpoint["screenshot_sha256"], "Screenshot changed: " + name)
        require(type(state["quest"]) is int and prior_quest <= state["quest"] <= min(3, prior_quest + 1),
                "Quest regressed or skipped a stage: " + name)
        if state["quest"] != prior_quest:
            transitions.append(state["quest"])
        prior_quest = state["quest"]
        if name in EXPECTED_STAGES:
            require(state["quest"] == EXPECTED_STAGES[name], "Incorrect branch stage: " + name)
        if state["quest"] == 0:
            require(state["motivation"] == 0, "Cancelled registration retained a motivation")
        else:
            require(state["motivation"] in (1, 2), "Missing accepted motivation")
            if accepted_motivation is None:
                accepted_motivation = state["motivation"]
            require(state["motivation"] == accepted_motivation, "Accepted motivation changed")
        require(state["helix"]["raw"] == first["helix"]["raw"], "Genesis or duel record changed: " + name)
        require(collection(state) == collection(first), "Individual created/replaced: " + name)
        require(experience(state) == experience(first), "Unexpected XP reward: " + name)
        require(all(mon["checksum_valid"] for area in ("party", "boxed")
                    for mon in state["companion"][area]), "Invalid native identity: " + name)
        for key in ("roster", "adventure", "combat"):
            require(state[key]["raw"] == first[key]["raw"], "Legacy record changed: " + name)
        require(state["roster"]["original_raw"] == first["roster"]["original_raw"]
                and state["companion"]["investigation"] == first["companion"]["investigation"],
                "Older investigation changed: " + name)
        capture_name = Path(checkpoint["screenshot"]).stem
        require(capture_name in captures, "Screenshot has no native capture command: " + name)
        capture_index, captured_state = captures[capture_name]
        require(capture_index > prior_capture and captured_state == state,
                "Checkpoint differs from its ordered native capture: " + name)
        prior_capture = capture_index
        if name.endswith("-offline-reload"):
            saved_name = name + "-saved"
            require(saved_name in indexed and len(indexed[saved_name]) == 1, "Missing save checkpoint: " + name)
            saved_checkpoint = indexed[saved_name][0]
            require(retained_state(saved_checkpoint["state"]) == retained_state(state),
                    "Save/Continue changed retained state: " + name)
            saved_index = captures[Path(saved_checkpoint["screenshot"]).stem][0]
            commands = [entry["command"].split("|")[1] for entry in inputs[saved_index + 1:capture_index]]
            require("disconnect" in commands and "reset" in commands
                    and commands.index("disconnect") < commands.index("reset") and not {"connect", "settingsconnect"}.intersection(commands),
                    "Reload did not disconnect before reset: " + name)
            reload_pairs.append(name)
    required = set(REQUIRED_ORDER)
    require(required <= names, "Missing native branches: " + str(required - names))
    require(all(len(indexed[name]) == 1 for name in required), "Repeated required checkpoint label")
    positions = [checkpoints.index(indexed[name][0]) for name in REQUIRED_ORDER]
    require(positions == sorted(positions), "Required branches are out of order")
    require(transitions == [0, 1, 2, 3], "Missing native quest transitions")
    require(checkpoints[-1]["name"] == "final-signal-offline-reload"
            and checkpoints[-1]["state"]["quest"] == 3, "Final investigation incomplete")
    run = json.loads((directory / "run.json").read_text())
    require(run.get("stopped_at_utc"), "Test processes not recorded stopped")
    require(run.get("rom_sha256") == manifest["rom_sha256"] and run.get("mode") == "fixture",
            "Run identity or deterministic mode differs")
    final_saved = saved_binding(directory, checkpoints[-1]["state"], manifest)
    return {"directory": str(directory), "report_sha256": digest(report_path),
            "rom_sha256": manifest["rom_sha256"], "elf_sha256": manifest["elf_sha256"],
            "package_sha256": manifest["helix_package_sha256"],
            "checkpoint_count": len(checkpoints), "input_count": len(inputs),
            "inputs_sha256": digest(input_path), "checkpoint_states_bound_to_input_captures": True,
            "seed": report["seed"], "seed_unchanged": True,
            "final_save_sha256": digest(directory / "emerald-hack.sav"),
            "all_screenshot_hashes_verified": True, "no_birth_or_identity_replacement": True,
            "genesis_and_legacy_records_unchanged": True, "quest_completed": True,
            "quest_transitions": transitions, "motivation": accepted_motivation,
            "no_xp_awarded": True, "xp_by_native_identity": experience(first),
            "offline_save_reload_pairs": reload_pairs, "final_saved_evidence": final_saved,
            "stopped_at_utc": run["stopped_at_utc"],
            "diagnostics": report.get("diagnostics", [])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runs = [verify(path) for path in args.runs]
    require(len({r["rom_sha256"] for r in runs}) == 1, "Mixed ROM evidence")
    result = {"schema": 1, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
              "passed": True, "runs": runs,
              "checkpoint_count": sum(r["checkpoint_count"] for r in runs),
              "scope": "Artifact, source-seed, identity and checkpoint binding; separate visual review is required."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": True, "runs": len(runs), "checkpoints": result["checkpoint_count"]}))


if __name__ == "__main__":
    main()
