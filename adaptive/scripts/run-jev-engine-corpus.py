"""Prepare or collect a bounded, test-only separate-emulator engine corpus.

This command never launches, selects, or injects input into an emulator. Load its
explicit clone-only bootstrap in an owned second instance with isolated saves.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from companion.jev_evaluation import EngineBinding, EngineSample, conditional_forecast
from companion.jev_snapshot import decode_snapshot, legal_candidates, public_projection, public_state_hash
from hack_common import TOOLCHAIN

SYMBOLS = ("gHelixDecisionSnapshot", "gBattleMons", "gBattleResults", "gBattleCommunication",
           "gBattleControllerExecFlags", "gChosenActionByBattler", "gChosenMoveByBattler",
           "gBattleStruct", "gMoveSelectionCursor", "gRngValue", "gRng2Value", "gCurrentMove",
           "gBattlerAttacker", "gBattleOutcome")
LAYOUT = {"monSize": "sizeof(struct BattlePokemon)", "hp": "&((struct BattlePokemon *)0)->hp",
          "maxHP": "&((struct BattlePokemon *)0)->maxHP", "moves": "&((struct BattlePokemon *)0)->moves",
          "turn": "&((struct BattleResults *)0)->battleTurnCounter",
          **{name: f"&((struct BattlePokemon *)0)->{name}" for name in ("attack", "defense", "speed", "spAttack", "spDefense", "level")},
          **{name: f"&((struct BattleStruct *)0)->{name}" for name in ("chosenMovePositions", "moveTarget", "speedTieBreaks")}}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def lua(value):
    if isinstance(value, dict):
        return "{" + ",".join(f"[{json.dumps(str(k))}]={lua(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "{" + ",".join(lua(v) for v in value) + "}"
    if value is True:
        return "true"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(value)


def opponent_assumptions(snapshot, requested=None):
    """Choose explicit conditional hypotheses, never an opponent likelihood."""
    legal = [i for i in range(4) if snapshot["opponent_legal_mask"] & (1 << i)]
    if requested is None:
        return legal
    if (not requested or len(requested) > 4 or len(set(requested)) != len(requested)
            or any(type(slot) is not int or slot not in legal for slot in requested)):
        raise ValueError("Opponent assumptions must be distinct currently legal slots")
    return sorted(requested)


def prepare(args):
    destination = args.output_dir.resolve()
    if destination.exists():
        raise ValueError("Use a new isolated corpus directory")
    if not destination.is_relative_to(ROOT / "artifacts"):
        raise ValueError("Clone corpus belongs under ignored artifacts/")
    if not args.snapshot.is_file() or args.snapshot.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Source state missing or exceeds 16 MiB bound")
    wire = bytes.fromhex(args.wire_hex)
    snapshot = decode_snapshot(wire)
    if snapshot["status"] != 1:
        raise ValueError("Source state is outside the supported native move menu")
    if any(mon["confused"] for mon in snapshot["battlers"]):
        raise ValueError("Already-confused hidden duration has no validated belief model; numeric forecast unavailable")
    build = json.loads((args.build_dir / "build.json").read_bytes())
    rom = Path(build["artifacts"]["pokeemerald.gba"]["path"])
    elf = Path(build["artifacts"]["pokeemerald.elf"]["path"])
    for path, key in ((rom, "pokeemerald.gba"), (elf, "pokeemerald.elf")):
        if digest(path) != build["artifacts"][key]["sha256"]:
            raise ValueError("Build artifact no longer matches its manifest")
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", f"file {elf}"]
    expressions = {**{name: f"&{name}" for name in SYMBOLS}, **LAYOUT}
    for name, expression in expressions.items():
        command += ["-ex", f'printf "{name}=%u\\n", (unsigned int)({expression})']
    result = subprocess.check_output(command, text=True)
    resolved = {name: int(value) for name, value in re.findall(r"^(\w+)=(\d+)$", result, re.M)}
    if resolved.keys() != expressions.keys():
        raise ValueError("Exact ELF does not supply every clone symbol/layout")
    candidates = legal_candidates(snapshot)
    native_source = args.build_dir.resolve().parent / "game"
    config_dir = native_source / "include/config"
    config_files = {str(p.relative_to(native_source)): digest(p) for p in sorted(config_dir.glob("*.h"))}
    if not config_files:
        raise ValueError("Retain exact isolated native config before preparing replay")
    binding = EngineBinding(rom_sha256=digest(rom), elf_sha256=digest(elf),
                            source_sha256=build["source_identity_sha256"],
                            battle_config_sha256=sha256(json.dumps(config_files, sort_keys=True).encode()).hexdigest(),
                            emulator_version=args.emulator_version,
                            coverage_version=("helix-open-catalog-singles-v2" if snapshot["knowledge_policy_id"] == 2
                                              else "helix-noa-singles-v1"))
    generator = random.Random(args.seed_base)
    seeds = generator.sample(range(2**32), args.samples_per_pair)
    opponent_slots = opponent_assumptions(snapshot, getattr(args, "opponent_slots", None))
    jobs = [{"self_slot": c["slot"], "opponent_slot": o, "seed": seed} for o in opponent_slots for c in candidates for seed in seeds]
    if len(jobs) > 256:
        raise ValueError("Bounded clone run exceeds 256 complete turns")
    destination.mkdir(parents=True)
    (destination / "screenshots").mkdir()
    target_state = destination / "source.ss0"
    shutil.copyfile(args.snapshot, target_state)
    token = uuid.uuid4().hex
    (destination / "CLONE_ONLY").write_text(token + "\n")
    context = {"session_id": token, "save_branch_id": "clone-" + token,
               "encounter_id": args.encounter, "scenario_family_id": args.family,
               "turn": snapshot["turn"], "snapshot_sha256": digest(target_state),
               "public_state_sha256": public_state_hash(snapshot),
               "candidate_set_sha256": sha256(json.dumps(candidates, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
               "knowledge_policy": public_projection(snapshot)["knowledge_policy"],
               "legal_action_ids": [c["id"] for c in candidates]}
    config = {"clone": True, "directory": str(destination), "snapshot": str(target_state), "token": token,
              "rom_crc32": (zlib.crc32(rom.read_bytes()) & 0xFFFFFFFF).to_bytes(4, "big").hex(),
              "native_state_hash": snapshot["state_hash"], "symbols": {n: resolved[n] for n in SYMBOLS},
              "layout": {n: resolved[n] for n in LAYOUT}, "jobs": jobs, "frame_deadline": 2400}
    script = destination / "engine-clone.lua"
    shutil.copyfile(ROOT / "scripts/jev-engine-clone.lua", script)
    manifest = {"schema_version": "helix-jev-clone-plan-v1", "split": args.split,
                "engine": binding.model_dump(), "context": context, "config": config,
                "rom": str(rom), "elf": str(elf), "wire_hex": wire.hex(), "public": public_projection(snapshot),
                "candidates": candidates, "seed_base": args.seed_base, "config_files": config_files,
                "source_state_original": str(args.snapshot.resolve()), "script_sha256": digest(script),
                "limits": "No already-confused state belief model. New Confusion within the simulated turn is native. Seeds and precomputed speed tie are resampled; no exact enumeration."}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    bootstrap = destination / "bootstrap-clone.lua"
    bootstrap.write_text("JEV_ENGINE_CLONE=" + lua(config) + "\ndofile(" + json.dumps(str(script)) + ")\n")
    print(json.dumps({"clone_bootstrap": str(bootstrap), "jobs": len(jobs), "engine": binding.model_dump()}, indent=2))


def collect(args):
    directory = args.directory.resolve()
    manifest = json.loads((directory / "manifest.json").read_bytes())
    config = manifest["config"]
    if (directory / "failure.txt").exists():
        raise ValueError("Clone stopped: " + (directory / "failure.txt").read_text()[:400])
    if int((directory / "complete.txt").read_text().strip()) != len(config["jobs"]):
        raise ValueError("Not every planned complete turn finished")
    if digest(directory / "source.ss0") != manifest["context"]["snapshot_sha256"]:
        raise ValueError("Copied engine source state changed")
    if digest(directory / "engine-clone.lua") != manifest["script_sha256"]:
        raise ValueError("Clone instrumentation changed")
    samples = []
    native_reference = []
    for index, job in enumerate(config["jobs"], 1):
        path = directory / f"sample-{index:04d}.json"
        raw = json.loads(path.read_bytes())
        if any(raw[key] != job[key] for key in ("seed", "self_slot", "opponent_slot")) or raw["job"] != index:
            raise ValueError("Sample does not match prepared job")
        if raw["termination"] not in ("next_turn", "outcome") or raw["complete_turn"] is not True:
            raise ValueError("Sample is not a complete native turn")
        if raw["termination"] == "next_turn" and raw["turn_after"] != raw["turn_before"] + 1:
            raise ValueError("Sample skipped or failed to complete a turn")
        if not 1 <= raw["frames"] <= config["frame_deadline"]:
            raise ValueError("Sample exceeded bounded native turn interval")
        if raw["termination"] == "next_turn" and raw["native_outcome"] != 0:
            raise ValueError("Contradictory next-turn outcome")
        if raw["termination"] == "outcome" and raw.get("end_stats_unchanged") is not True:
            raise ValueError("Terminal sample has no verified guard against post-KO stat/HP level-up changes")
        if raw["termination"] == "outcome" and (
            raw["native_outcome"] not in (1, 2, 3)
            or (raw["self_hp_after"] != 0 and raw["opponent_hp_after"] != 0)
        ):
            raise ValueError("Outcome lacks a native terminal knockout")
        before = decode_snapshot(bytes.fromhex(manifest["wire_hex"]))
        if raw["turn_before"] != before["turn"]:
            raise ValueError("Sample began from a different turn")
        for side, slot in ((0, job["self_slot"]), (1, job["opponent_slot"])):
            name = ("self", "opponent")[side]
            mon = before["battlers"][side]
            if raw[name + "_hp_before"] != mon["hp"] or raw[name + "_max_hp"] != mon["max_hp"]:
                raise ValueError("Sample before-HP differs from copied public state")
            if raw[name + "_move"] != mon["moves"][slot]:
                raise ValueError("Executed conditional action differs")
        reference = {key: raw[key] for key in ('native_opponent_move', 'native_opponent_slot', 'native_opponent_target')}
        if (not 0 <= reference['native_opponent_slot'] < 4
                or before['battlers'][1]['moves'][reference['native_opponent_slot']] != reference['native_opponent_move']
                or not before['opponent_legal_mask'] & (1 << reference['native_opponent_slot'])):
            raise ValueError("Observed native opponent choice is outside source legal set")
        native_reference.append({'job': index, **reference})
        transcript = directory / f"sample-{index:04d}-trace.csv"
        screenshot = directory / "screenshots" / f"sample-{index:04d}.png"
        evidence = sha256(path.read_bytes() + transcript.read_bytes() + screenshot.read_bytes()).hexdigest()
        sample = EngineSample.model_validate({
            "engine": manifest["engine"], "context": manifest["context"],
            "action_id": "move:" + str(job["self_slot"]), "opponent_action_id": "move:" + str(job["opponent_slot"]),
            "seed": job["seed"], "complete_turn": True, "evidence_sha256": evidence,
            **{key: raw[key] for key in ("self_hp_before", "self_hp_after", "self_max_hp", "opponent_hp_before", "opponent_hp_after", "opponent_max_hp")}})
        samples.append(sample)
    groups = {}
    for sample in samples:
        groups.setdefault((sample.action_id, sample.opponent_action_id), []).append(sample)
    report = {"schema_version": "helix-jev-engine-corpus-v1", "split": manifest["split"],
              "samples": [s.model_dump() for s in samples], "forecasts": [conditional_forecast(values) for values in groups.values()],
              "evidence_inspection": "Screenshots and independent active-session invariance audit must be recorded by the owning operator."}
    output = directory / "engine-corpus.json"
    with output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    reference_path = directory / 'native-opponent-reference.json'
    with reference_path.open('x') as stream:
        json.dump({'schema_version': 'helix-jev-native-opponent-reference-v1',
                   'engine': manifest['engine'], 'source_snapshot_sha256': manifest['context']['snapshot_sha256'],
                   'observations': native_reference,
                   'scope': 'The already-selected source opponent move before any conditional override; restores of one snapshot repeat one observation, not new native-policy samples.',
                   'fair_player_policy_comparison': False,
                   'knowledge_caveat': 'REVA native AI and founder coach have different actors, action sets and knowledge. No same-state native player policy was executed. Never send this hidden choice to Jev.'}, stream, indent=2)
        stream.write('\n')
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--build-dir", type=Path, required=True)
    prep.add_argument("--snapshot", type=Path, required=True)
    prep.add_argument("--wire-hex", required=True)
    prep.add_argument("--output-dir", type=Path, required=True)
    prep.add_argument("--encounter", required=True)
    prep.add_argument("--family", required=True)
    prep.add_argument("--split", choices=("development", "evaluation"), default="development")
    prep.add_argument("--opponent-slots", type=int, nargs="+", choices=range(4),
                      help="Explicit conditional opposing slots; default is every legal slot")
    prep.add_argument("--samples-per-pair", type=int, choices=range(1, 17), default=2)
    prep.add_argument("--seed-base", type=int, default=20260921)
    prep.add_argument("--emulator-version", default="mGBA 0.10.5")
    col = sub.add_parser("collect")
    col.add_argument("directory", type=Path)
    args = parser.parse_args()
    prepare(args) if args.command == "prepare" else collect(args)


if __name__ == "__main__":
    main()
