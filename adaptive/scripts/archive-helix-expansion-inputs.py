#!/usr/bin/env python3
"""Archive an immutable manifest closure before changing any source input.

Copies exact manifest/capability/source bytes, including legacy dependencies.
ROMs, ELFs and saves stay in their protected build/evidence directories. A
hash mismatch aborts; this tool never fixes pins or accepts divergent bytes.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game_agents.expansion_pipeline import FilePin, canonical, read_json, require, verify_file
from game_agents.expansion_pipeline_v2 import read_manifest, load_catalog


def file_pin(path: Path) -> dict:
    path = path.resolve()
    require(path.is_relative_to(ROOT) and path.is_file(), "Archive input must remain inside workspace")
    return {"path": str(path.relative_to(ROOT)), "sha256": sha256(path.read_bytes()).hexdigest()}


def collect(manifest_path: Path, capabilities_path: Path, catalog_path: Path) -> dict:
    manifest = read_manifest(manifest_path)
    catalog = load_catalog(catalog_path)
    require(catalog.get(manifest.expansion_id) is not None
            and catalog[manifest.expansion_id].sha256 == manifest.sha256,
            "Exact target manifest absent from catalog")
    paths = {}
    for path in sorted(catalog_path.glob("*.json")):
        item = read_manifest(path)
        require(item.expansion_id not in paths, "Duplicate catalog identity")
        paths[item.expansion_id] = path
    inputs, closure, visiting, done = {}, [], set(), set()

    def add(pin, purpose):
        pin = FilePin.model_validate(pin)
        actual = verify_file(pin, ROOT)
        prior = inputs.get(pin.path)
        require(prior is None or prior["sha256"] == pin.sha256, "Conflicting source pins: " + pin.path)
        if prior is None:
            inputs[pin.path] = {"sha256": pin.sha256, "bytes": actual.stat().st_size, "purposes": [purpose]}
        elif purpose not in prior["purposes"]:
            prior["purposes"].append(purpose)

    def visit(item):
        require(item.expansion_id not in visiting, "Cyclic closure")
        if item.expansion_id in done:
            return
        visiting.add(item.expansion_id)
        for dependency in (*item.dependencies, *((item.predecessor,) if item.predecessor else ())):
            previous = catalog.get(dependency.expansion_id)
            require(previous is not None and previous.sha256 == dependency.manifest_sha256,
                    "Exact dependency absent or changed")
            visit(previous)
        visiting.remove(item.expansion_id)
        done.add(item.expansion_id)
        add(file_pin(paths[item.expansion_id]), "manifest")
        for pin in item.files:
            add(pin, "source")
        for content in item.contents:
            add(content.definition, "definition")
        if item.migration:
            add(item.migration.evidence, "migration-evidence")
        if getattr(item, "predecessor_build", None):
            add(item.predecessor_build.receipt, "predecessor-build-receipt")
        closure.append({"expansion_id": item.expansion_id, "manifest_sha256": item.sha256})

    visit(manifest)

    def capabilities(path):
        raw = read_json(path)
        add(file_pin(path), "capabilities")
        add(raw["audit"], "capability-audit")
        for handler in raw["handlers"]:
            add(handler["source"], "handler")
        if "predecessor_capabilities" in raw:
            predecessor = FilePin.model_validate(raw["predecessor_capabilities"])
            add(predecessor, "predecessor-capabilities")
            capabilities(verify_file(predecessor, ROOT))

    capabilities(capabilities_path)
    add(file_pin(Path(__file__)), "archive-tool")
    return {"schema": "helix-expansion-source-archive-v1", "expansion_id": manifest.expansion_id,
        "manifest_sha256": manifest.sha256, "manifest": file_pin(manifest_path),
        "capabilities": file_pin(capabilities_path), "closure": closure,
        "files": {name: {**value, "purposes": sorted(value["purposes"]), "archive_path": "files/" + name}
                  for name, value in sorted(inputs.items())},
        "scope": "Exact source/manifests/capabilities only. Protected ROM/ELF/save bytes remain in their original retained directories.",
        "native_build_or_gameplay_claim": False}


def archive(manifest_path: Path, capabilities_path: Path, catalog_path: Path, output: Path) -> Path:
    output = output.resolve()
    require(output.is_relative_to(ROOT / "artifacts") and output != ROOT / "artifacts",
            "Archive output must be a new directory beneath artifacts")
    record = collect(manifest_path, capabilities_path, catalog_path)
    raw_record = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode()
    record_path = output / "source-archive.json"
    require(not record_path.exists() or record_path.read_bytes() == raw_record, "Immutable archive identity differs")
    # Preflight every destination and every source before publishing any file.
    for name, value in record["files"].items():
        destination = output / value["archive_path"]
        require(not destination.exists() or (destination.is_file()
                and sha256(destination.read_bytes()).hexdigest() == value["sha256"]),
                "Immutable archived source differs: " + name)
    for name, value in record["files"].items():
        source = ROOT / name
        data = source.read_bytes()
        require(len(data) == value["bytes"] and sha256(data).hexdigest() == value["sha256"],
                "Source changed during archival: " + name)
        destination = output / value["archive_path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with destination.open("xb") as stream:
                stream.write(data)
        require(sha256(destination.read_bytes()).hexdigest() == value["sha256"], "Archive copy failed: " + name)
    # Recheck the live sources before marking the snapshot complete.
    require(collect(manifest_path, capabilities_path, catalog_path) == record, "Inputs changed during source snapshot")
    if not record_path.exists():
        with record_path.open("xb") as stream:
            stream.write(raw_record)
    return record_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--capabilities", type=Path)
    parser.add_argument("--catalog", type=Path)
    args = parser.parse_args(argv)
    manifest = args.manifest.resolve()
    catalog = args.catalog.resolve() if args.catalog else manifest.parent
    cap = args.capabilities
    if cap is None:
        require(catalog.name.startswith("catalog-"), "--capabilities required for nonstandard catalog path")
        cap = catalog.parent / ("capabilities-" + catalog.name.removeprefix("catalog-") + ".json")
    record = archive(manifest, cap.resolve(), catalog, args.output)
    print(json.dumps({"status": "archived", "archive": str(record.relative_to(ROOT)),
        "sha256": sha256(record.read_bytes()).hexdigest(), "source_files": len(read_json(record)["files"])}, indent=2))


if __name__ == "__main__":
    main()
