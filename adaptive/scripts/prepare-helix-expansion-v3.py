#!/usr/bin/env python3
"""Freeze a new text revision; preserve candidate11 and all earlier inputs."""
from pathlib import Path
import argparse
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents import expansion_pipeline_v3 as pipeline


def publish(path, value):
    raw = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()
    pipeline.require(not path.exists() or path.read_bytes() == raw,
                     "Immutable published input changed: " + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(raw)


def prepare(attempt, preflight):
    pipeline.require(re.fullmatch(r"r6[a-z0-9-]{0,12}", attempt), "Bounded r6 attempt required")
    preflight = Path(preflight).resolve()
    pipeline.require(preflight.is_relative_to(ROOT) and preflight.is_file(),
                     "New retained preservation snapshot required")
    original, original_caps, prior = pipeline.source_contracts()
    overrides = []
    for before, after, target in pipeline.OVERRIDES:
        pipeline.verify_text_only((ROOT / before).read_text(), (ROOT / after).read_text(), target)
        overrides.append({"source": pipeline.pin(before), "replacement": pipeline.pin(after), "target": target})
    derivation_path = "data/expansions/training-clarity-" + attempt + ".json"
    derivation = {
        "schema": "helix-training-text-derivation-v1",
        "source_manifest": pipeline.pin(pipeline.SOURCE_MANIFEST),
        "source_manifest_sha256": pipeline.SOURCE_MANIFEST_SHA256,
        "source_build": pipeline.pin(pipeline.SOURCE_BUILD),
        "source_rom_sha256": pipeline.SOURCE_ROM, "source_elf_sha256": pipeline.SOURCE_ELF,
        "preserved_definitions": prior["content_definitions"], "overrides": overrides,
    }
    # Only this new input is written before validation; any refusal remains an
    # explicit retained attempt. Earlier manifests/definitions are never edited.
    publish(ROOT / derivation_path, derivation)
    caps_raw = original_caps.model_dump(mode="json")
    caps_raw["audit"] = pipeline.pin(str(preflight.relative_to(ROOT)))
    caps = pipeline.Capabilities.model_validate_json(pipeline.canonical(caps_raw))
    manifest_raw = original.model_dump(mode="json")
    manifest_raw["expansion_id"] = "helix:tactical-03-" + attempt
    additions = [*pipeline.ADAPTER_FILES, *(item[1] for item in pipeline.OVERRIDES), derivation_path]
    files = {item["path"]: item for item in manifest_raw["files"]}
    for name in additions:
        pipeline.require(name not in files, "New text input collides with frozen source")
        files[name] = pipeline.pin(name)
    manifest_raw["files"] = [files[name] for name in sorted(files)]
    manifest = pipeline.ExpansionManifest.model_validate_json(pipeline.canonical(manifest_raw))
    old_catalog = {key: value for key, value in pipeline.load_catalog(ROOT / pipeline.SOURCE_CATALOG).items()
                   if type(value) is pipeline.legacy.ExpansionManifest}
    validation = pipeline.validate_manifest(manifest, caps, old_catalog)
    partition = ROOT / ("data/expansions/catalog-" + attempt)
    caps_path = ROOT / ("data/expansions/capabilities-" + attempt + ".json")
    retained = [path for path in sorted((ROOT / pipeline.SOURCE_CATALOG).glob("*.json"))
                if path.name != "tactical-03.json"]
    for source in retained:
        target = partition / source.name
        pipeline.require(not target.exists() or target.read_bytes() == source.read_bytes(),
                         "Retained predecessor manifest changed")
    publish(caps_path, caps.model_dump(mode="json"))
    partition.mkdir(parents=True, exist_ok=True)
    for source in retained:
        target = partition / source.name
        if not target.exists():
            target.write_bytes(source.read_bytes())
    publish(partition / "tactical-03.json", manifest.model_dump(mode="json"))
    return {"expansion_id": manifest.expansion_id, "manifest_sha256": manifest.sha256,
        "capabilities_sha256": caps.sha256, "catalog": str(partition.relative_to(ROOT)),
        "capabilities": str(caps_path.relative_to(ROOT)),
        "source_derivation": pipeline.source_derivation(validation),
        "predecessor": manifest.predecessor.model_dump(mode="json"),
        "content_definitions": validation["content_definitions"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt", default="r6a")
    parser.add_argument("--preflight", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(prepare(args.attempt, args.preflight), indent=2))


if __name__ == "__main__":
    main()
