"""Build the offline science candidate from the frozen V19j source in isolation.

The active game checkout, accepted builds and saves are never compilation inputs
that this command mutates. A new destination is required for each candidate.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import hack_common

UPSTREAM = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
BASE_MANIFEST_SHA = "646c23f38dcc51ce61cb2d0882c50b903cd2b00e97be9fdcae44852a45025136"
BASE = ROOT / "artifacts/helix-quest-v19/source-v19j"
MAKE_VERSION = "GNU Make 4.4.1"


def resolve_make(override: str | None = None) -> dict:
    """Resolve and fingerprint the exact make used by this isolated build.

    macOS' bundled make can spend minutes searching the inherited graph. Pin
    GNU Make independently of the caller's PATH; $(MAKE) then uses this same
    absolute executable for recursive invocations.
    """
    candidates = [override] if override else [
        shutil.which("gmake"),
        "/opt/homebrew/opt/make/libexec/gnubin/make",
        "/usr/local/opt/make/libexec/gnubin/make",
        shutil.which("make"),
    ]
    diagnostics = []
    examined = set()
    for candidate in candidates:
        if not candidate:
            continue
        found = shutil.which(candidate)
        if not found:
            diagnostics.append(f"{candidate}: not executable")
            continue
        executable = Path(found).resolve()
        if executable in examined:
            continue
        examined.add(executable)
        result = subprocess.run([str(executable), "--version"], check=True,
                                text=True, capture_output=True, timeout=10)
        version = result.stdout.splitlines()[0] if result.stdout else ""
        if version != MAKE_VERSION:
            diagnostics.append(f"{executable}: {version or 'no version'}")
            continue
        return {"path": str(executable), "version": version,
                "sha256": hack_common.digest(executable),
                "version_output": result.stdout.strip()}
    raise ValueError(f"This candidate requires exactly {MAKE_VERSION}. "
                     "Install the pinned GNU Make or pass --make /path/to/make. "
                     + "; ".join(diagnostics))


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError(f"Frozen base integration anchor differs: {path}: {old!r}")
    path.write_text(text.replace(old, new))


def integrate(game: Path) -> None:
    for path in sorted((ROOT / "science/native").glob("*")):
        destination = {".h": "include", ".c": "src", ".inc": "data/scripts"}.get(path.suffix)
        if destination:
            shutil.copyfile(path, game / destination / path.name)
    replace_once(game / "include/global.h", '#include "helix_universal_types.h"',
                 '#include "helix_universal_types.h"\n#include "helix_science_save.h"')
    replace_once(game / "include/global.h", "    } helixInterview;",
                 "    } helixInterview;\n    // V20: separate versioned science record; old offsets stay fixed.\n"
                 "    struct HelixScienceProgress helixScience;")
    specials = ("GetHelixScienceState", "BufferHelixScienceText", "ShowHelixScienceMenu",
                "BeginHelixScience", "CommitHelixScienceChoice", "ClearHelixSciencePreview", "SelectHelixScienceCase",
                "GetHelixExhibitionState", "ShowHelixExhibitionMenu", "BufferHelixExhibitionText",
                "BeginHelixExhibition", "ChooseHelixExhibition", "CommitHelixExhibition", "ClearHelixExhibition",
                "ProjectHelixExhibition", "ReadHelixExhibition")
    with (game / "data/specials.inc").open("a") as stream:
        stream.write("\n" + "".join(f"\tdef_special {name}\n" for name in specials))
    with (game / "data/event_scripts.s").open("a") as stream:
        stream.write('\n\t.include "data/scripts/helix_science.inc"\n\t.include "data/scripts/helix_exhibition.inc"\n')
    replace_once(game / "data/maps/HelixResearchPost/map.json",
                 '"script": "HelixInterview_EventScript_Mira"',
                 '"script": "HelixScience_EventScript_Mira"')


    village_path = game / "data/maps/HelixFieldVillage/map.json"
    village = json.loads(village_path.read_bytes())
    assert len(village["object_events"]) == 4
    assert village["object_events"][3]["script"] == "HelixInterview_EventScript_Ada"
    village["object_events"][3]["script"] = "HelixExhibition_EventScript_Ada"
    for x,y,flag in ((21,9,"28"),(11,19,"29")):
        village["object_events"].append({"graphics_id":"OBJ_EVENT_GFX_HELIX_EXHIBITION",
            "x":x,"y":y,"elevation":3,"movement_type":"MOVEMENT_TYPE_FACE_DOWN",
            "movement_range_x":0,"movement_range_y":0,"trainer_type":"TRAINER_TYPE_NONE",
            "trainer_sight_or_berry_tree_id":"0","script":"HelixExhibition_EventScript_Panel","flag":flag})
    village_path.write_text(json.dumps(village,indent=2)+"\n")
    replace_once(game / "data/maps/HelixFieldVillage/scripts.inc", "\tcall HelixRegion_ApplyUtilityLayout",
                 "\tcall HelixRegion_ApplyUtilityLayout\n\tspecial ProjectHelixExhibition")
    replace_once(game / "include/constants/event_objects.h", "    OBJ_EVENT_GFX_SIGNAL_BEACON,",
                 "    OBJ_EVENT_GFX_SIGNAL_BEACON,\n    OBJ_EVENT_GFX_HELIX_EXHIBITION,")
    replace_once(game / "include/constants/event_objects.h", "#define OBJ_EVENT_PAL_TAG_SIGNAL_BEACON           0x8005",
                 "#define OBJ_EVENT_PAL_TAG_SIGNAL_BEACON           0x8005\n#define OBJ_EVENT_PAL_TAG_HELIX_EXHIBITION        0x8006")
    with (game / "src/data/object_events/object_event_graphics.h").open("a") as stream:
        stream.write('\n#include "helix_exhibition_pixels.h"\n')
    with (game / "src/data/object_events/object_event_graphics_info.h").open("a") as stream:
        stream.write('\n#include "helix_exhibition_graphics.h"\n')
    pointers = game / "src/data/object_events/object_event_graphics_info_pointers.h"
    replace_once(pointers, "extern const struct ObjectEventGraphicsInfo gObjectEventGraphicsInfo_SignalBeacon;",
                 "extern const struct ObjectEventGraphicsInfo gObjectEventGraphicsInfo_SignalBeacon;\nextern const struct ObjectEventGraphicsInfo gObjectEventGraphicsInfo_HelixExhibition[6];")
    replace_once(pointers, "    [OBJ_EVENT_GFX_SIGNAL_BEACON] = &gObjectEventGraphicsInfo_SignalBeacon,",
                 "    [OBJ_EVENT_GFX_SIGNAL_BEACON] = &gObjectEventGraphicsInfo_SignalBeacon,\n    [OBJ_EVENT_GFX_HELIX_EXHIBITION] = &gObjectEventGraphicsInfo_HelixExhibition[0],")
    movement = game / "src/event_object_movement.c"
    replace_once(movement, '#include "global.h"', '#include "global.h"\n#include "helix_exhibition.h"')
    replace_once(movement, "    {gObjectEventPal_SignalBeacon,         OBJ_EVENT_PAL_TAG_SIGNAL_BEACON},",
                 "    {gObjectEventPal_SignalBeacon,         OBJ_EVENT_PAL_TAG_SIGNAL_BEACON},\n    {gHelixExhibitionPalette,              OBJ_EVENT_PAL_TAG_HELIX_EXHIBITION},")
    replace_once(movement, "    if (graphicsId == OBJ_EVENT_GFX_BARD)",
                 "    if (graphicsId == OBJ_EVENT_GFX_HELIX_EXHIBITION)\n        return &gObjectEventGraphicsInfo_HelixExhibition[HelixExhibitionGraphicsIndex()];\n\n    if (graphicsId == OBJ_EVENT_GFX_BARD)")


def restore_generated_assets(destination: Path) -> None:
    from helix_generated_title_assets import verify_assets
    from helix_title_sprite_assets import verify_assets as verify_motion
    generated = {}
    for report in (verify_assets(ROOT), verify_motion(ROOT)):
        for name, expected in report["files"].items():
            if name.startswith(("game/graphics/helix_generated_title/", "game/graphics/helix_title_sprite_frames/")):
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
                if hack_common.digest(target) != expected:
                    raise ValueError("Retained native title bytes changed")
                generated[name] = expected
    # The retained upstream generator cannot resolve the authored LUMIFIN alias.
    # Reuse and pin the exact earlier generated learnsets instead of regenerating
    # unrelated gameplay tables. The compiled auditor compares every such array.
    name = "game/src/data/pokemon/teachable_learnsets.h"
    expected = "46f887399c541b27afce31c7c315151618720ae9afaeba9d34deeda82b30888c"
    if hack_common.digest(ROOT / name) != expected:
        raise ValueError("Retained teachable learnsets changed")
    shutil.copyfile(ROOT / name, destination / name)
    generated[name] = expected
    hack_common.write_json(destination / "retained-generated-assets.json", generated)


def build(destination: Path, *, make_executable: str | None = None) -> None:
    make_tool = resolve_make(make_executable)
    destination = destination.resolve()
    if destination.exists():
        raise ValueError("Use a new candidate directory; earlier sources/evidence are immutable")
    if not destination.is_relative_to(ROOT / "artifacts/helix-science-v21"):
        raise ValueError("Science builds belong under artifacts/helix-science-v21")
    manifest_bytes = (BASE / "manifest.json").read_bytes()
    if sha256(manifest_bytes).hexdigest() != BASE_MANIFEST_SHA:
        raise ValueError("Frozen V19j source manifest changed")
    manifest = json.loads(manifest_bytes)
    patch = (BASE / "game.patch").read_bytes()
    if sha256(patch).hexdigest() != manifest["tracked_patch_sha256"]:
        raise ValueError("Frozen V19j patch changed")
    destination.mkdir(parents=True)
    game = destination / "game"
    subprocess.run(["git", "worktree", "add", "--detach", str(game), UPSTREAM],
                   cwd=ROOT / "game", check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "apply", "--binary", "-"], input=patch, cwd=game, check=True)
    for name, record in manifest["untracked_files"].items():
        source = BASE / "untracked" / name
        if sha256(source.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"Frozen source changed: {name}")
        target = game / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    hack_common.GAME = game
    if hack_common.source_identity()["source_identity_sha256"] != manifest["source_identity_sha256"]:
        raise ValueError("Reconstructed tree differs from the exact V19j source")
    # These authored native title binaries have no PNG rebuild rule; upstream
    # ignores their suffixes, so the source patch alone cannot retain them.
    restore_generated_assets(destination)
    # Asset verifiers resolve assets relative to this isolated game's parent.
    (destination / "assets").symlink_to(ROOT / "assets", target_is_directory=True)
    integrate(game)
    from science.native_package import generate_arc_header
    package = destination / "study"
    shutil.copytree(ROOT / "data/science/barcode-v2", package)
    binding = generate_arc_header(package, game / "include/helix_science_content.h")
    hack_common.GAME = game
    identity = hack_common.source_identity()
    snapshot = destination / "source"
    snapshot.mkdir()
    (snapshot / "game.patch").write_bytes(subprocess.check_output(["git", "diff", "--binary", "HEAD"], cwd=game))
    for name in identity["untracked_files"]:
        target = snapshot / "untracked" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(game / name, target)
    hack_common.write_json(snapshot / "manifest.json", identity)
    hack_common.write_json(destination / "science-binding.json", binding)
    compile_candidate(destination, binding, identity, make_tool)


def compile_candidate(destination: Path, binding: dict, identity: dict, make_tool: dict) -> None:
    # Retain the preflight proof even if compilation fails before build.json is
    # completed. This lives outside the immutable native source snapshot.
    hack_common.write_json(destination / "build/make-toolchain.json", make_tool)
    spec = importlib.util.spec_from_file_location("science_build_hack", ROOT / "scripts/build-hack.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    sys.argv = [str(ROOT / "scripts/build-hack.py"), "--output-dir", str(destination / "build")]
    original_run = subprocess.run
    def run_with_retained_inputs(command, *args, **kwargs):
        if isinstance(command, list) and command and command[0] == "make" and kwargs.get("cwd") == destination / "game":
            command[0] = make_tool["path"]
            # The inherited Makefile accidentally includes JSON names with
            # trailing commas. Suppress their pointless implicit-rule search,
            # and preserve the explicitly verified generated learnset input.
            command.extend("--assume-old=" + name for name in (
                "src/data/pokemon/teachable_learnsets.h",
                "tools/learnset_helpers/build/all_tutors.json,",
                "tools/learnset_helpers/build/all_teaching_types.json,"))
            print("Pinned build inputs:", command[-3:], flush=True)
        return original_run(command, *args, **kwargs)
    subprocess.run = run_with_retained_inputs
    try:
        builder.main()
    finally:
        subprocess.run = original_run
    output = destination / "build/build.json"
    report = json.loads(output.read_bytes())
    if report["source_identity_sha256"] != identity["source_identity_sha256"]:
        raise ValueError("Isolated source changed during compilation")
    predecessor = json.loads((ROOT / "artifacts/helix-quest-v19/build-v19j/build.json").read_bytes())
    for key in ("helix_package_sha256", "helix_package", "helix_native_mapping",
                "adventure_package_sha256", "adventure_id", "adventure_package", "native_mapping", "compiled_variant"):
        report[key] = predecessor[key]
    report["science"] = binding
    report["base_rom_sha256"] = predecessor["rom_sha256"]
    report["science_source_snapshot"] = str(destination / "source")
    report["make_toolchain"] = make_tool
    hack_common.write_json(output, report)
    print(f"Science candidate: {output.parent}")


def resume(destination: Path, *, make_executable: str | None = None) -> None:
    make_tool = resolve_make(make_executable)
    destination = destination.resolve()
    if not destination.is_relative_to(ROOT / "artifacts/helix-science-v21"):
        raise ValueError("Unexpected candidate location")
    previous = destination / "build/build.json"
    if not previous.is_file() or json.loads(previous.read_bytes())["exit_code"] == 0:
        raise ValueError("Only a failed, never accepted build can resume")
    hack_common.GAME = destination / "game"
    identity = json.loads((destination / "source/manifest.json").read_bytes())
    if hack_common.source_identity() != identity:
        raise ValueError("Failed candidate source changed; use a new candidate instead")
    binding = json.loads((destination / "science-binding.json").read_bytes())
    from science.native_package import generate_arc_header
    generated = destination / "revalidated-header.h"
    if generate_arc_header(destination / "study", generated) != binding:
        raise ValueError("Failed candidate study binding changed")
    diagnostics = destination / "diagnostics"
    diagnostics.mkdir(exist_ok=True)
    old_sha = hack_common.digest(previous)
    shutil.copyfile(previous, diagnostics / (old_sha + "-build.json"))
    shutil.copyfile(destination / "build/build.log", diagnostics / (old_sha + "-build.log"))
    restore_generated_assets(destination)
    compile_candidate(destination, binding, identity, make_tool)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--resume-failed", action="store_true", help="Retry identical failed sources after restoring verified generated assets")
    parser.add_argument("--make", dest="make_executable", help="Explicit GNU Make 4.4.1 executable; otherwise resolve gmake/Homebrew")
    args = parser.parse_args()
    (resume if args.resume_failed else build)(args.destination, make_executable=args.make_executable)
