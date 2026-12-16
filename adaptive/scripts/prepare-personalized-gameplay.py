"""Reconstruct the exact candidate11 source in a fresh, isolated candidate.

This command does not select a default ROM, modify a save, or enable inference.
The retained archive, not the dirty game checkout, is the source of truth.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hack_common

BASE = ROOT / "artifacts/helix-expansion/candidate-11"
UPSTREAM = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
SOURCE = "61f1bafe6e14e7c9fd69b8665f316d251ce756cc77a4ac95bd3dfcd70c697dde"
ROM = "234ebd335a2a9fde04d7b7b40e4923c16d565b7ce1db4d6d6e7a3c1bc56585d4"
ELF = "657a4aaed55cb6661bb4e0b745c5f61388e65526dc51d7c23810b4638bccce82"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(output: Path) -> dict:
    output = output.resolve()
    if not output.is_relative_to(ROOT / "artifacts/plan004") or output.exists():
        raise ValueError("Use a fresh candidate directory inside artifacts/plan004")
    manifest = json.loads((BASE / "source/manifest.json").read_bytes())
    if manifest["source_identity_sha256"] != SOURCE:
        raise ValueError("Candidate11 source identity differs")
    for path, expected in [(BASE / "build/pokeemerald.gba", ROM),
                           (BASE / "build/pokeemerald.elf", ELF),
                           (BASE / "source/game.patch", manifest["tracked_patch_sha256"])]:
        if digest(path) != expected:
            raise ValueError("Retained predecessor changed: " + str(path))
    for name, expected in manifest["untracked_files"].items():
        if digest(BASE / "source/untracked" / name) != expected:
            raise ValueError("Frozen native source changed: " + name)
    output.mkdir(parents=True)
    game = output / "game"
    subprocess.run(["git", "worktree", "add", "--detach", str(game), UPSTREAM],
                   cwd=ROOT / "game", check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "apply", "--binary", "-"], cwd=game,
                   input=(BASE / "source/game.patch").read_bytes(), check=True)
    for name in manifest["untracked_files"]:
        target = game / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BASE / "source/untracked" / name, target)
    previous = hack_common.GAME
    try:
        hack_common.GAME = game
        if hack_common.source_identity()["source_identity_sha256"] != SOURCE:
            raise ValueError("Reconstruction does not match candidate11")
    finally:
        hack_common.GAME = previous
    retained = json.loads((BASE / "retained-generated-assets.json").read_bytes())
    for name, expected in retained.items():
        source = BASE / name
        if digest(source) != expected:
            raise ValueError("Frozen generated build input changed: " + name)
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    (output / "retained-generated-assets.json").write_text(json.dumps(retained, indent=2) + "\n")
    (output / "assets").symlink_to(ROOT / "assets", target_is_directory=True)
    record = {"schema": "helix-personalized-source-v1", "upstream": UPSTREAM,
              "predecessor_source_sha256": SOURCE, "predecessor_rom_sha256": ROM,
              "predecessor_elf_sha256": ELF, "native_files": len(manifest["untracked_files"]),
              "candidate": str(output.relative_to(ROOT)), "default_changed": False,
              "compiled": False, "gameplay_verified": False, "live_calls": 0}
    (output / "predecessor.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    print(json.dumps(prepare(parser.parse_args().output), indent=2))
