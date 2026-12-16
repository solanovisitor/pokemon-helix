#!/usr/bin/env python3
"""Read-only compiled care audit and an explicit new native activity pin.

Reuses the unchanged utility audit against v13 for retained geometry/artwork.
The old region package binds geography; this new ROM/source pin binds the care
scripts. Neither report establishes mGBA playability or visual acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from hack_common import TOOLCHAIN


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


checks = module("care_compiled_evidence", "verify-helix-care-evidence.py")
require, digest = checks.require, checks.digest
VIEW_FIELDS = ("raw", "state", "phase", "inspection", "recipe", "utility", "care")


def view_geometry(struct_bytes, allocation_bytes, offsets):
    """Seven u16 fields occupy 14 bytes; the compiled ARM type rounds to 16."""
    payload_bytes = len(VIEW_FIELDS) * 2
    padded_bytes = (payload_bytes + 3) & ~3
    require(offsets == {field: index * 2 for index, field in enumerate(VIEW_FIELDS)},
            "Care view changed an existing observation offset")
    require(type(struct_bytes) is int and type(allocation_bytes) is int
            and struct_bytes == allocation_bytes == padded_bytes,
            "Care view differs from its compiled ARM structure/allocation alignment")
    return {"payload_bytes": payload_bytes, "struct_bytes": struct_bytes,
            "elf_allocation_bytes": allocation_bytes, "tail_padding_bytes": struct_bytes - payload_bytes,
            "alignment_bytes": 4, "offsets": offsets}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--previous", type=Path, default=ROOT / "artifacts/helix-utility/build-v13")
    parser.add_argument("--region-package", type=Path, default=ROOT / "artifacts/helix-utility/package-v4")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "Compiled care audit output already exists")
    base_output = args.output.with_name(args.output.stem + "-preserved-v13.json")
    require(not base_output.exists(), "Compiled preservation audit output already exists")
    require(digest(checks.SEED_ACCEPTANCE) == checks.SEED_ACCEPTANCE_SHA256,
            "Accepted v13 predecessor record changed")
    previous = json.loads((args.previous / "build.json").read_bytes())
    require(previous["rom_sha256"] == "43c3c0d093f6dca2bc6d05cea3d4de4b0d74c0ef85086da994c2d471d7521433"
            and previous["elf_sha256"] == "be39fdfa31c4b6617cca803d4d0146e20a2dcf527eec7d8befdc2d12565803a9",
            "Care audit must compare the accepted v13 ROM/ELF")
    build_path = args.build.resolve()
    build = json.loads((build_path / "build.json").read_bytes())
    native = checks.coral.NativeSave(build)
    descriptor = struct.unpack("<7H", native.read("gHelixCareDescriptor", 14))
    require(descriptor == checks.DESCRIPTOR, "Compiled care descriptor differs")
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(build_path / "pokeemerald.elf")]
    command += ["-ex", 'printf "struct_bytes=%u\\n", (unsigned int)sizeof(struct HelixRegionView)']
    for field in VIEW_FIELDS:
        command += ["-ex", f'printf "{field}=%u\\n", (unsigned int)&((struct HelixRegionView*)0)->{field}']
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    offsets = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
    struct_bytes = offsets.pop("struct_bytes", None)
    geometry = view_geometry(struct_bytes, native.elf.symbols["gHelixRegionView"]["size"], offsets)
    # The legacy audit checks current compiled source projection and unchanged
    # map/package inputs without rebuilding, installing or changing any save.
    subprocess.run([sys.executable, str(ROOT / "scripts/audit-helix-utility-build.py"),
                    "--build", str(build_path), "--previous", str(args.previous.resolve()),
                    "--region-package", str(args.region_package.resolve()), "--output", str(base_output.resolve())],
                   check=True, cwd=ROOT)
    retained = json.loads(base_output.read_bytes())
    require(retained["status"] == "passed_compiled_audit"
            and retained["rom_sha256"] == build["rom_sha256"]
            and retained["elf_sha256"] == build["elf_sha256"], "Retained compiled audit differs")
    require(retained["region_package_sha256"] == "719aca9d6d78f3e4bdbdd349759d5215b893518721facd8e582dbcfeffa92c51",
            "Care changed its fixed region geography dependency")
    source_names = ("include/helix_region.h", "src/helix_region.c", "data/scripts/helix_region.inc",
                    "data/maps/HelixFieldVillage/scripts.inc", "data/maps/HelixShelterTrail/scripts.inc",
                    "data/maps/HelixResearchPost/scripts.inc")
    inventory = {"game/" + path: digest(ROOT / "game" / path) for path in source_names}
    activity_pin = {"schema_version": 1, "activity_id": "helix-first-watering-v1",
                    "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
                    "source_identity_sha256": build["source_identity_sha256"],
                    "individual_package_sha256": build["helix_package_sha256"],
                    "region_package_sha256": retained["region_package_sha256"],
                    "compiled_care_descriptor": list(descriptor), "native_view_offsets": offsets,
                    "native_view_geometry": geometry,
                    "source_inventory": inventory,
                    "source_inventory_sha256": sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest(),
                    "region_dependency_scope": "unchanged v4 geography/layout/event bindings; new care behavior is bound by this exact compiled ROM/source identity",
                    "release_status": "compiled-candidate-awaiting-exact-ROM-native-and-visual-acceptance"}
    report = {"schema_version": 1, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
              "status": "passed_compiled_audit", "build": str(build_path),
              "previous_build": str(args.previous.resolve()), "rom_sha256": build["rom_sha256"],
              "elf_sha256": build["elf_sha256"], "source_identity_sha256": build["source_identity_sha256"],
              "preserved_v13_audit": {"path": str(base_output.resolve()), "sha256": digest(base_output)},
              "legacy_report_note": "The reused auditor's save_geometry_matches_v12c key is historical; its explicit previous_build in this invocation is accepted v13.",
              "save_geometry_matches_v13": True, "coral_locked": retained["coral_locked"],
              "native_activity_pin": activity_pin, "compiled_maps": retained["compiled_maps"],
              "linked_memory_budget": retained["linked_memory_budget"],
              "limitations": ["Compiled evidence is not native player acceptance, playability, visual review or offline continuation.",
                              "Region package v4 is an unchanged geography dependency, not validation of the new care scripts.",
                              "The public V13SaveAdapter and host release gate remain limited to their accepted v13 contract."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({"status": report["status"], "output": str(args.output),
                      "activity_id": activity_pin["activity_id"], "rom_sha256": build["rom_sha256"]}))


if __name__ == "__main__":
    main()
