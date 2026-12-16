"""Prepare a separate proof-only ROM source with four ordinary Pokemon fixtures.

Never edits the accepted checkout, base candidate, saves, or jev/native.
Preparation does not compile; --compile-prepared builds only the sealed proof
source. This command never launches mGBA.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hack_common


def replace(path: Path, before: str, after: str):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f"Exact fixture anchor differs: {path.relative_to(path.parents[1])}: {before[:70]!r}")
    path.write_text(text.replace(before, after, 1))


def integrate(game: Path, catalog: bool = False):
    for name in ("helix_engine_fixture.h", "helix_engine_fixture.c", "helix_engine_fixture.inc"):
        folder = {".h": "include", ".c": "src", ".inc": "data/scripts"}[Path(name).suffix]
        target = game / folder / name
        if target.exists(): raise ValueError("Fixture already installed")
        shutil.copyfile(ROOT / "jev/fixtures" / name, target)
    (game / "include/constants/helix_engine_fixture_config.h").write_text(
        "// Generated exclusively for the separately retained engine proof ROM.\n"
        "#define HELIX_ENGINE_FIXTURE_BUILD 1\n"
        + f"#define HELIX_CATALOG_FIXTURE_BUILD {int(catalog)}\n")
    if catalog:
        event = game / "data/scripts/helix_engine_fixture.inc"
        text = event.read_text().replace("goto_if_ge VAR_RESULT, 4,", "goto_if_ge VAR_RESULT, 8,")
        text = text.replace("addvar VAR_0x8004, 1", "addvar VAR_0x8004, 5")
        text = text.replace("these four fixtures", "these eight fixtures")
        event.write_text(text)
    for name in ("main.c", "battle_setup.c", "battle_main.c", "battle_controller_player.c", "battle_script_commands.c"):
        replace(game / "src" / name, '#include "global.h"',
                '#include "global.h"\n#include "helix_engine_fixture.h"')
    replace(game / "src/main.c", "    InitKeys();", "    InitKeys();\n    HelixEngineFixtureReset();")
    replace(game / "include/constants/opponents.h", "#define TRAINERS_COUNT_EMERALD     857",
            "#define TRAINER_HELIX_ENGINE_FIXTURE 857\n#define TRAINERS_COUNT_EMERALD     858")
    # Trainer data fallback is ordinary; the fixture constructor replaces it only
    # after an explicit fixture event armed this exact isolated encounter.
    with (game / "src/data/trainers.party").open("a") as stream:
        stream.write("\n=== TRAINER_HELIX_ENGINE_FIXTURE ===\nName: TEST\nClass: Pkmn Trainer 1\n"
                     "Pic: Scientist FRLG\nGender: Male\nMusic: Male\nDouble Battle: No\n\n"
                     "Magikarp\nLevel: 5\nIVs: 15 HP / 15 Atk / 15 Def / 15 SpA / 15 SpD / 15 Spe\n")
    replace(game / "src/battle_setup.c", "    if (HelixPractice_CreateTrainerParty(party, trainerNum)) return;",
            "    if (HelixEngineFixtureCreateParty(party, trainerNum)) return;\n"
            "    if (HelixPractice_CreateTrainerParty(party, trainerNum)) return;")
    replace(game / "src/battle_setup.c",
            "TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA || TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_PRACTICE",
            "TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_NOA || TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_PRACTICE || TRAINER_BATTLE_PARAM.opponentA == TRAINER_HELIX_ENGINE_FIXTURE")
    replace(game / "src/battle_script_commands.c", "    if (HelixPractice_IsActive()) return FALSE;",
            "    if (HelixEngineFixtureActive()) return FALSE;\n    if (HelixPractice_IsActive()) return FALSE;")
    replace(game / "src/battle_script_commands.c", "    if (HelixPractice_IsActive() || (HELIX_GENESIS_ENABLED",
            "    if (HelixEngineFixtureActive() || HelixPractice_IsActive() || (HELIX_GENESIS_ENABLED")
    replace(game / "src/battle_controller_player.c", "    HelixDecisionsPublish(battler, 2);",
            "    HelixEngineFixtureObserve(battler);\n    HelixDecisionsPublish(battler, 2);")
    replace(game / "src/battle_main.c", "        HelixPractice_CaptureOutcome();",
            "        HelixEngineFixtureCaptureOutcome();\n        HelixPractice_CaptureOutcome();")
    # Capture a real completed turn after the actual engine counter increment.
    replace(game / "src/battle_main.c", "        gBattleStruct->eventState.arenaTurn++;\n    }",
            "        gBattleStruct->eventState.arenaTurn++;\n    }\n    HelixEngineFixtureFinishTurn();")
    path = game / "data/maps/HelixLaboratory/map.json"
    mapping = json.loads(path.read_bytes()); changed = 0
    for event in mapping["object_events"]:
        if event["script"] == "HelixGenesisLab_Rival":
            event["script"] = "HelixEngineFixture_Event"; changed += 1
    if changed != 1: raise ValueError("Fixture NOA-location anchor differs")
    path.write_text(json.dumps(mapping, indent=2) + "\n")
    with (game / "data/specials.inc").open("a") as stream:
        for name in ("ShowHelixEngineFixtureMenu", "PrepareHelixEngineFixture", "FinishHelixEngineFixture"):
            stream.write("\n\tdef_special " + name)
        stream.write("\n")
    with (game / "data/event_scripts.s").open("a") as stream:
        stream.write('\n\t.include "data/scripts/helix_engine_fixture.inc"\n')


def prepare(base: Path, destination: Path, copy_cache: bool, catalog: bool = False):
    base, destination = base.resolve(), destination.resolve()
    if not any(base.is_relative_to(ROOT / folder) for folder in ("artifacts/helix-jev", "artifacts/helix-expansion")):
        raise ValueError("Base must be a separately retained Jev candidate")
    if destination.exists() or not destination.is_relative_to(ROOT / "artifacts/helix-jev-engine-fixtures"):
        raise ValueError("Use a new directory under artifacts/helix-jev-engine-fixtures/")
    source = base / "source"; manifest = json.loads((source / "manifest.json").read_bytes())
    if not re.fullmatch(r"[0-9a-f]{40}", manifest["game_revision"]):
        raise ValueError("Pinned upstream revision required")
    patch = (source / "game.patch").read_bytes()
    if sha256(patch).hexdigest() != manifest["tracked_patch_sha256"]:
        raise ValueError("Base source patch changed")
    for name, digest in manifest["untracked_files"].items():
        relative = Path(name)
        if relative.is_absolute() or not name or ".." in relative.parts or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid frozen source entry")
        path = source / "untracked" / name
        if not path.resolve().is_relative_to((source / "untracked").resolve()) or hack_common.digest(path) != digest:
            raise ValueError("Base source file changed: " + name)
    destination.mkdir(parents=True); game = destination / "game"
    subprocess.run(["git", "worktree", "add", "--detach", str(game), manifest["game_revision"]],
                   cwd=ROOT / "game", check=True)
    subprocess.run(["git", "apply", "--binary", "-"], input=patch, cwd=game, check=True)
    for name in manifest["untracked_files"]:
        target = game / name; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / "untracked" / name, target)
    hack_common.GAME = game
    if hack_common.source_identity() != manifest: raise ValueError("Frozen base reconstruction differs")
    spec = importlib.util.spec_from_file_location("jev_candidate_builder", ROOT / "scripts/build-helix-jev.py")
    builder = importlib.util.module_from_spec(spec); spec.loader.exec_module(builder)
    builder.base.restore_generated_assets(destination)
    (destination / "assets").symlink_to(ROOT / "assets", target_is_directory=True)
    integrate(game, catalog=catalog)
    if copy_cache: builder.copy_build_cache(destination, base)
    identity = hack_common.source_identity(); snapshot = destination / "source"; snapshot.mkdir()
    (snapshot / "game.patch").write_bytes(subprocess.check_output(["git", "diff", "--binary", "HEAD"], cwd=game))
    for name in identity["untracked_files"]:
        target = snapshot / "untracked" / name; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(game / name, target)
    hack_common.write_json(snapshot / "manifest.json", identity)
    hack_common.write_json(destination / "fixture.json", {
        "schema": "helix-jev-synthetic-engine-fixture-v1", "test_only": True,
        "base_candidate": str(base), "base_source_sha256": manifest["source_identity_sha256"],
        "fixture_source_sha256": identity["source_identity_sha256"], "trainer_id": 857,
        "source_generator_sha256": hack_common.digest(Path(__file__)),
        "cases": (["priority_ko", "priority_tie", "accuracy_drop", "accuracy_floor", "ground_immunity",
                   "later_hit_or_miss", "normal_resistance", "pp_exhaustion"] if catalog
                  else ["neither", "self_faints", "opponent_faints", "both_faint"]),
        "catalog": catalog, "descriptor_case_count": 12 if catalog else 4,
        "claim": "Prepared source only. Actual battle outcomes require this ROM in isolated mGBA.",
        "original_individuals": "Byte-preserved backup; ordinary temporary engine-test individuals only",
        "live_inference": False,
    })
    (destination / "PROOF_ROM_ONLY").write_text("No accepted gameplay or forecast coverage claim.\n")
    print(json.dumps({"fixture": str(destination), "game": str(game), "source": identity["source_identity_sha256"]}, indent=2))


def compile_prepared(destination: Path):
    destination = destination.resolve()
    if not destination.is_relative_to(ROOT / "artifacts/helix-jev-engine-fixtures"):
        raise ValueError("Only isolated proof directories can compile")
    fixture = json.loads((destination / "fixture.json").read_bytes())
    if fixture.get("test_only") is not True or not (destination / "PROOF_ROM_ONLY").is_file():
        raise ValueError("Prepared proof marker required")
    source = json.loads((destination / "source/manifest.json").read_bytes())
    hack_common.GAME = destination / "game"
    if hack_common.source_identity() != source or source["source_identity_sha256"] != fixture["fixture_source_sha256"]:
        raise ValueError("Sealed proof source changed; prepare a new directory")
    output = destination / "build/build.json"
    if output.exists() and json.loads(output.read_bytes()).get("exit_code") == 0:
        raise ValueError("Successful proof builds are immutable; use their retained artifacts")
    spec = importlib.util.spec_from_file_location("fixture_make_tools", ROOT / "scripts/build-helix-science.py")
    make_tools = importlib.util.module_from_spec(spec); spec.loader.exec_module(make_tools)
    make_tool = make_tools.resolve_make()
    hack_common.write_json(destination / "build/make-toolchain.json", make_tool)
    spec = importlib.util.spec_from_file_location("fixture_native_builder", ROOT / "scripts/build-hack.py")
    builder = importlib.util.module_from_spec(spec); spec.loader.exec_module(builder)
    previous_argv = sys.argv
    sys.argv = [str(ROOT / "scripts/build-hack.py"), "--output-dir", str(destination / "build")]
    original_run = subprocess.run
    def pinned(command, *args, **kwargs):
        if isinstance(command, list) and command and command[0] == "make" and kwargs.get("cwd") == destination / "game":
            command[0] = make_tool["path"]
            command.extend("--assume-old=" + name for name in (
                "src/data/pokemon/teachable_learnsets.h", "tools/learnset_helpers/build/all_tutors.json,",
                "tools/learnset_helpers/build/all_teaching_types.json,"))
        return original_run(command, *args, **kwargs)
    subprocess.run = pinned
    try:
        builder.main()
    finally:
        subprocess.run = original_run; sys.argv = previous_argv
    report = json.loads(output.read_bytes())
    if report["source_identity_sha256"] != source["source_identity_sha256"] or hack_common.source_identity() != source:
        raise ValueError("Proof source changed during build")
    base = Path(fixture["base_candidate"])
    predecessor = json.loads((base / "build/build.json").read_bytes())
    for key in ("helix_package_sha256", "helix_package", "helix_native_mapping", "adventure_package_sha256",
                "adventure_id", "adventure_package", "native_mapping", "compiled_variant"):
        report[key] = predecessor[key]
    report.update(engine_fixture=fixture, test_only=True, base_rom_sha256=predecessor["rom_sha256"],
                  fixture_source_snapshot=str(destination / "source"), make_toolchain=make_tool,
                  fixture_compile_script_sha256=hack_common.digest(Path(__file__)))
    hack_common.write_json(output, report)
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-candidate", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--test-only", action="store_true", required=True)
    parser.add_argument("--copy-cache", action="store_true")
    parser.add_argument("--catalog", action="store_true", help="Eight isolated Quick Attack / Mud-Slap native engine cases")
    parser.add_argument("--compile-prepared", action="store_true")
    args = parser.parse_args()
    if args.compile_prepared:
        if args.base_candidate or args.copy_cache or args.catalog: parser.error("Compile uses the already sealed prepared directory")
        compile_prepared(args.output_dir)
    else:
        if not args.base_candidate: parser.error("Preparation requires --base-candidate")
        prepare(args.base_candidate, args.output_dir, args.copy_cache, catalog=args.catalog)
