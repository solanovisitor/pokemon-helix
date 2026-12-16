#!/usr/bin/env python3
"""Freeze one explicitly versioned tactical package; never overwrite an attempt."""
from pathlib import Path
import argparse
from hashlib import sha256
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from game_agents.expansion_pipeline_v2 import (
    BRISA_DEFINITION, PROTECT_DEFINITION, DEFINITION_VALUES, NEW_DEFINITIONS,
    LEGACY_DEFINITIONS, ExpansionManifest, Capabilities, FilePin, PREDECESSOR_ID,
    PREDECESSOR_MANIFEST, PREDECESSOR_ROM, PREDECESSOR_ELF, canonical,
    load_catalog, validate_manifest, verify_adapter_pins, require,
)
from game_agents.expansion_pipeline import Capabilities as LegacyCapabilities


def pin(name):
    path = ROOT / name
    return {"path": name, "sha256": sha256(path.read_bytes()).hexdigest()}


def publish(path, value):
    raw = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()
    require(not path.exists() or path.read_bytes() == raw, "Immutable published input changed: " + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt", default="r5")
    parser.add_argument("--preflight", type=Path, required=True)
    args = parser.parse_args(argv)
    require(re.fullmatch(r"r5[a-z0-9-]{0,12}", args.attempt), "Bounded r5 attempt required")
    preflight = args.preflight.resolve()
    require(preflight.is_relative_to(ROOT) and preflight.is_file(), "Retained preservation snapshot required")
    old_path = "data/expansions/capabilities-r4.json"
    old = LegacyCapabilities.read(ROOT / old_path)
    for path, value in DEFINITION_VALUES.items():
        # This command also refuses a changed definition under the published ID.
        require(canonical(json.loads((ROOT / path).read_bytes())) == canonical(value), "Definition contract drift")
    sources = ["game_agents/expansion_pipeline_v2.py", "game_agents/expansion_budget_v2.py", "scripts/helix-expansion-v2.py",
        "scripts/build-helix-expansion-v2.py", "scripts/prepare-helix-expansion-v2.py",
        "scripts/package-content-expansion-evidence.py", *DEFINITION_VALUES]
    for folder in ("expansion/r5/native", "jev/r5/native"):
        sources += [str(p.relative_to(ROOT)) for p in sorted((ROOT / folder).glob("*")) if p.suffix in (".c", ".h", ".inc")]
    sources += [str(p.relative_to(ROOT)) for p in sorted((ROOT / "companion").glob("jev_r5_*.py"))]
    reservation = {"namespace": "profile", "key": "brisa-v2"}
    capability = {"capability_id": "tactical-training", "version": 1}
    handler = {"handler_id": "tactical-training", "version": 1,
               "source": pin("expansion/r5/native/helix_tactical_training.c")}
    caps_raw = old.model_dump(mode="json")
    caps_raw.update(schema_version=2, predecessor_capabilities=pin(old_path),
        audit=pin(str(preflight.relative_to(ROOT))),
        capabilities=caps_raw["capabilities"] + [capability],
        handlers=caps_raw["handlers"] + [handler], available=caps_raw["available"] + [reservation])
    caps = Capabilities.model_validate_json(canonical(caps_raw))
    contents = [
        {"content_id": "helix:brisa-strategy:v2", "definition": pin(NEW_DEFINITIONS["helix:brisa-strategy:v2"]),
         "title": {"en": "BRISA reads the light", "pt": "BRISA observa a luz"}, "references": ["helix:trial-kits:v1"]},
        {"content_id": "helix:protect-training:v1", "definition": pin(NEW_DEFINITIONS["helix:protect-training:v1"]),
         "title": {"en": "Attack or prepare", "pt": "Atacar ou preparar"}, "references": ["helix:brisa-strategy:v2"]},
    ]
    for content in contents:
        content.update(handler_id="tactical-training", handler_version=1)
    manifest = ExpansionManifest.model_validate_json(canonical({
        "schema_version": 2, "expansion_id": "helix:tactical-03-" + args.attempt,
        "kind": "tactical_training", "title": {"en": "BRISA's open practice", "pt": "Treino aberto de BRISA"},
        "base": old.base.model_dump(), "save_layout_sha256": old.save_layout_sha256,
        "predecessor": {"expansion_id": PREDECESSOR_ID, "manifest_sha256": PREDECESSOR_MANIFEST},
        "predecessor_build": {"rom_sha256": PREDECESSOR_ROM, "elf_sha256": PREDECESSOR_ELF,
            "receipt": pin("artifacts/helix-expansion/candidate-08/build.json")},
        "requires": [{"capability_id": "compiled-expansion", "version": 1}, capability],
        "contents": contents, "files": [pin(name) for name in sorted(set(sources))],
        "reservations": [reservation], "resources": [
            {"name": "rom_bytes", "amount": 100000}, {"name": "ewram_bytes", "amount": 4096},
            {"name": "iwram_bytes", "amount": 0}, {"name": "saveblock3_bytes", "amount": 0}],
    }))
    catalog = load_catalog(ROOT / "data/expansions/catalog-r4")
    validation = validate_manifest(manifest, caps, catalog)
    verify_adapter_pins(validation)
    partition = ROOT / ("data/expansions/catalog-" + args.attempt)
    caps_path = ROOT / ("data/expansions/capabilities-" + args.attempt + ".json")
    # Preserve semantic IDs and every original byte; manifests are copied raw.
    for source in sorted((ROOT / "data/expansions/catalog-r4").glob("*.json")):
        target = partition / source.name
        require(not target.exists() or target.read_bytes() == source.read_bytes(), "Retained r4 manifest changed")
    publish(caps_path, caps.model_dump(mode="json"))
    partition.mkdir(parents=True, exist_ok=True)
    for source in sorted((ROOT / "data/expansions/catalog-r4").glob("*.json")):
        target = partition / source.name
        if not target.exists():
            target.write_bytes(source.read_bytes())
    publish(partition / "tactical-03.json", manifest.model_dump(mode="json"))
    print(json.dumps({"expansion_id": manifest.expansion_id, "manifest_sha256": manifest.sha256,
        "capabilities_sha256": caps.sha256, "catalog": str(partition.relative_to(ROOT)),
        "capabilities": str(caps_path.relative_to(ROOT)), "content_definitions": validation["content_definitions"]}, indent=2))


if __name__ == "__main__":
    main()
