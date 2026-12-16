"""Build one immutable Helix lab package alongside retained legacy combat content.

Temporary compilation inputs are restored even on failure. Generated ROMs and
saves from previous milestones are never replaced. Serialize all ROM builds.
"""
from __future__ import annotations

import argparse
import fcntl
import json
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventure_package import ASSET_NAMES, verify_package
from genetics.individual_package import art_directory, combat_content_header, verify_compiled_combat
from genetics.genesis_package import verify_genesis_package, content_header
from hack_common import digest, write_json


def verify_artifacts(report: dict, output: Path) -> bytes:
    artifacts = report.get("artifacts", {})
    if set(artifacts) != {"pokeemerald.gba", "pokeemerald.elf"}:
        raise ValueError("Retained build requires its exact ROM and matching ELF")
    for name, artifact in artifacts.items():
        path = Path(artifact["path"])
        if path.is_symlink() or path.resolve() != (output / name).resolve():
            raise ValueError("Retained artifact path differs from selected build directory")
        if not path.is_file() or digest(path) != artifact["sha256"]:
            raise ValueError("Retained compiled artifact was changed")
    return Path(artifacts["pokeemerald.gba"]["path"]).read_bytes()


def verify_compiled(manifest: dict, previous: dict, legacy: Path, report: dict, rom: bytes, *, package: Path | None = None) -> None:
    def compiled(name, expected):
        address = report["symbols"][name] - 0x08000000
        if address < 0 or rom[address:address + len(expected)] != expected:
            raise ValueError(f"Compiled Helix binding differs: {name}")
    mappings = manifest["native_mapping"]
    compiled("gHelixGenesisIds", bytes.fromhex("".join(m["individual_id"] for m in mappings)))
    compiled("gHelixGenesisPackageHash", bytes.fromhex(manifest["package_sha256"]))
    compiled("gHelixGenesisProfileHashes", bytes.fromhex("".join(m["battle_profile_sha256"] for m in mappings)))
    compiled("gHelixGenesisPersonalities", struct.pack(f"<{len(mappings)}I", *(m["personality"] for m in mappings)))
    if manifest.get("schema_version") == 2:
        compiled("gHelixGenesisPredecessorHash", bytes.fromhex(manifest["predecessor_sha256"]))
        if package is None:
            raise ValueError("successor compiled verification requires the selected retained package")
        ledger = json.loads((package / "ledger.json").read_bytes())
        birth = ledger["birth_events"][0]
        compiled("gHelixCrossEventIds", bytes.fromhex(birth["event_id"] + "".join(p["reward_key"] for p in birth["parents"])))
    types = {"TYPE_NORMAL": 1, "TYPE_WATER": 12, "TYPE_ICE": 16, "TYPE_PSYCHIC": 15}
    moves = {"MOVE_TACKLE": 33, "MOVE_WATER_GUN": 55, "MOVE_QUICK_ATTACK": 98,
             "MOVE_CONFUSION": 93, "MOVE_SWIFT": 129, "MOVE_GROWL": 45, "MOVE_HARDEN": 106}
    packed = b""
    for mapping in mappings:
        fields = mapping["battle_fields"]
        packed += struct.pack("<8B4H", *fields["base_stats"], *[types[t] for t in fields["types"]],
                              *[moves[m] for m in fields["moves"]])
    compiled("gHelixGenesisProfiles", packed)
    verify_compiled_combat(previous, legacy, report, rom)


def build(package: Path, legacy: Path, *, output_dir: Path | None = None) -> Path:
    package, legacy = package.resolve(), legacy.resolve()
    manifest = verify_genesis_package(package)
    previous = verify_package(legacy)
    if previous["schema_version"] != 2:
        raise ValueError("Retain the verified three-individual legacy package")
    output = output_dir.resolve() if output_dir else package / "build"
    if (output.is_relative_to(legacy) or output == package
            or (output.is_relative_to(package) and output != package / "build")):
        raise ValueError("Build output must not alter an immutable package inventory")
    lock_dir = ROOT / "artifacts/adventures"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / ".build.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (output / "build.json").is_file():
            prior = json.loads((output / "build.json").read_bytes())
            if prior.get("exit_code") == 0:
                if (prior.get("helix_package_sha256") != manifest["package_sha256"]
                        or prior.get("adventure_package_sha256") != previous["package_sha256"]):
                    raise ValueError("Retained build belongs to different immutable inputs")
                rom = verify_artifacts(prior, output)
                verify_compiled(manifest, previous, legacy, prior, rom, package=package)
                print(f"Reusing retained Helix build: {output}")
                return output
        installed = {
            ROOT / "game/include/constants/aurora_adventure_content.h": combat_content_header(previous, legacy),
            ROOT / "game/include/constants/helix_genesis_content.h": content_header(manifest, package),
        }
        for slot, folder in enumerate(("aurora_family_one", "aurora_family_two", "aurora_family_three"), 1):
            for name in ASSET_NAMES:
                installed[ROOT / "game/graphics/pokemon" / folder / name] = (art_directory(legacy, slot) / name).read_bytes()
        for slot, folder in enumerate(("helix_founder_one", "helix_founder_two", "helix_rival", "helix_child")[:len(manifest["native_mapping"])], 1):
            for name in ASSET_NAMES:
                installed[ROOT / "game/graphics/pokemon" / folder / name] = (package / f"slot-{slot}" / name).read_bytes()
        backups = {p: p.read_bytes() if p.exists() else None for p in installed}
        try:
            for path, raw in installed.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            subprocess.run([sys.executable, str(ROOT / "scripts/build-hack.py"), "--output-dir", str(output)], cwd=ROOT, check=True)
            report = json.loads((output / "build.json").read_bytes())
            report["helix_package"] = str(package)
            rom = verify_artifacts(report, output)
            verify_compiled(manifest, previous, legacy, report, rom, package=package)
            report.update(helix_package_sha256=manifest["package_sha256"], helix_package=str(package),
                          helix_native_mapping=manifest["native_mapping"],
                          adventure_package_sha256=previous["package_sha256"], adventure_id=previous["adventure_id"],
                          adventure_package=str(legacy), native_mapping=previous["native_mapping"],
                          compiled_variant=previous["variant"])
            write_json(output / "build.json", report)
        except BaseException as error:
            if (output / "build.json").is_file():
                failed = json.loads((output / "build.json").read_bytes())
                failed.update(exit_code=1, validation_error=f"Helix build did not complete: {error}")
                write_json(output / "build.json", failed)
            raise
        finally:
            for path, raw in backups.items():
                if raw is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(raw)
    print(f"Built Helix laboratory: {output}")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--legacy-package", type=Path, default=ROOT / "artifacts/individual-combat/package")
    parser.add_argument("--output-dir", type=Path, help="Retain a separate build iteration outside the immutable package")
    args = parser.parse_args()
    build(args.package, args.legacy_package, output_dir=args.output_dir)
