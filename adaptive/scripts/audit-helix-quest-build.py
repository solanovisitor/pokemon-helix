#!/usr/bin/env python3
"""Read-only compiled quest audit against accepted v14; never playability proof."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from hack_common import TOOLCHAIN


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--previous", type=Path, default=ROOT / "artifacts/helix-care/build-v14")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    checks = module("quest_compiled_checks", "verify-helix-quest-evidence.py")
    require, digest = checks.require, checks.digest
    require(not args.output.exists(), "Quest audit output already exists")
    require(digest(checks.SEED_ACCEPTANCE) == checks.SEED_ACCEPTANCE_SHA256,
            "Accepted v14 predecessor record changed")
    accepted = checks.read_json(checks.SEED_ACCEPTANCE)
    before = checks.read_json(args.previous / "build.json")
    for key in ("rom_sha256", "elf_sha256", "source_identity_sha256"):
        require(before[key] == accepted[key], "Quest audit predecessor must be accepted v14: " + key)
    preserved_path = args.output.with_name(args.output.stem + "-preserved-v14.json")
    require(not preserved_path.exists(), "Preservation output already exists")
    subprocess.run([sys.executable, str(ROOT / "scripts/audit-helix-utility-build.py"),
                    "--build", str(args.build.resolve()), "--previous", str(args.previous.resolve()),
                    "--region-package", str(ROOT / "artifacts/helix-utility/package-v4"),
                    "--output", str(preserved_path.resolve())], cwd=ROOT, check=True)
    retained = checks.read_json(preserved_path)
    require(retained["status"] == "passed_compiled_audit", "Preserved-content audit failed")
    build = checks.read_json(args.build / "build.json")
    native = checks.coral.NativeSave(build)
    old_native = checks.coral.NativeSave(before)
    layout, descriptor = checks.native_contract(native)
    for symbol, size in (("gHelixCareDescriptor", 14), ("gHelixRegionSaveLayout", 16),
                         ("gHelixUtilityDescriptor", 10)):
        require(native.read(symbol, size) == old_native.read(symbol, size),
                "Existing v14 receipt descriptor changed: " + symbol)
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex",
               "file " + str((args.build / "pokeemerald.elf").resolve())]
    command += ["-ex", 'printf "struct_bytes=%u\\n", (unsigned int)sizeof(struct HelixQuestView)']
    for field in checks.VIEW_FIELDS:
        command += ["-ex", f'printf "{field}=%u\\n", (unsigned int)&((struct HelixQuestView*)0)->{field}']
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    offsets = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
    struct_bytes = offsets.pop("struct_bytes", None)
    require(offsets == {field: index * 2 for index, field in enumerate(checks.VIEW_FIELDS)},
            "Compiled quest observation offsets differ")
    require(struct_bytes == native.elf.symbols["gHelixQuestView"]["size"]
            and struct_bytes >= 2 * len(checks.VIEW_FIELDS), "Compiled quest view allocation differs")
    sources = ("game/include/helix_quest.h", "game/src/helix_quest.c",
               "game/data/scripts/helix_quest.inc", "game/data/scripts/helix_region.inc",
               "game/data/event_scripts.s", "game/data/specials.inc")
    inventory = {name: digest(ROOT / name) for name in sources}
    preflight = ROOT / "artifacts/helix-quest-native/preflight-preservation.json"
    protected = checks.read_json(preflight)
    differences = [name for name, expected in protected["files"].items()
                   if not (ROOT / name).is_file() or digest(ROOT / name) != expected]
    require(not differences, "Preflight protected files changed: " + str(differences[:8]))
    report = {"schema_version": 1, "status": "passed_compiled_audit",
              "checked_at_utc": datetime.now(timezone.utc).isoformat(),
              "build": str(args.build.resolve()), "previous_build": str(args.previous.resolve()),
              "source_acceptance_sha256": checks.SEED_ACCEPTANCE_SHA256,
              **{key: build[key] for key in ("rom_sha256", "elf_sha256", "source_identity_sha256",
                                            "helix_package_sha256", "game_revision")},
              "preserved_v14_audit": {"path": str(preserved_path.resolve()), "sha256": digest(preserved_path)},
              "preflight": {"path": str(preflight), "sha256": digest(preflight),
                            "unchanged": len(protected["files"]), "total": len(protected["files"])},
              "native_quest_pin": {"quest_id": "helix-wayward-sign-v1", "revision": 1,
                  "save_layout": list(layout), "descriptor": list(descriptor),
                  "view_offsets": offsets, "view_struct_bytes": struct_bytes,
                  "source_inventory": inventory,
                  "source_inventory_sha256": sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()},
              "save_geometry_matches_v14": True, "care_descriptor_unchanged": True,
              "compiled_maps": retained["compiled_maps"], "coral_locked": retained["coral_locked"],
              "linked_memory_budget": retained["linked_memory_budget"],
              "scope": "Compiled candidate only; no native player, visual, or ordinary Save/Continue acceptance."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({"status": report["status"], "output": str(args.output),
                      "rom_sha256": build["rom_sha256"], "protected_files": len(protected["files"])}))


if __name__ == "__main__":
    main()
