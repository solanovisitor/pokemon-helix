#!/usr/bin/env python3
"""Explicit compatibility projection for the immutable r4 encounter decoder.

This is not a native route report. Only the suite discriminator and the already
installed pre-encounter save label are aliased. Every observation, save path,
hash and diagnostic remains byte-for-byte equivalent as decoded JSON. The
original report remains the authoritative gameplay record.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

SCHEMA = "helix-training-encounter-compatibility-v1"
META = "training_encounter_compatibility"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pin(path):
    path = Path(path).resolve()
    return {"path": str(path), "sha256": sha256(path.read_bytes()).hexdigest()}


def projected(source, source_pin, before_save):
    require(source.get("suite") == "helix-tactical-training-v1"
            and source.get("status") == "passed-state-assertions-for-listed-stages"
            and "injure" in source.get("completed_stages", []),
            "Exact completed native training encounter report required")
    require(META not in source, "Nested compatibility projection refused")
    require(source.get("language") in (0, 1), "Unsupported report language")
    language = "pt" if source["language"] else "en"
    old_label = f"expansion-{language}-trial-5"
    new_label = f"expansion-{language}-field-installed"
    before_save = str(Path(before_save).resolve())
    matches = [i for i, saved in enumerate(source.get("ordinary_saves", []))
               if str(Path(saved["path"]).resolve()) == before_save]
    require(len(matches) == 1, "Pre-encounter ordinary save absent or duplicated")
    index = matches[0]
    saved = source["ordinary_saves"][index]
    require(saved["label"] == old_label and saved.get("expansion_receipt", [0, 0])[1] in (0xB5, 0xB6),
            "Alias needs an already installed and used field device")
    require(saved["sha256"] == pin(before_save)["sha256"], "Pre-encounter save changed")
    require(any(s.get("label") == f"expansion-{language}-natural-hp-pp-loss"
                for s in source["ordinary_saves"]), "Completed ordinary encounter save missing")
    require(any(c.get("name") == "expansion-natural-wild-run" for c in source.get("checkpoints", [])),
            "Native encounter observation missing")
    result = deepcopy(source)
    result["suite"] = "helix-content-expansion-v1"
    result["ordinary_saves"][index]["label"] = new_label
    result[META] = {"schema": SCHEMA, "source_report": source_pin,
        "aliases": [{"path": "/suite", "before": source["suite"], "after": result["suite"]},
                    {"path": f"/ordinary_saves/{index}/label", "before": old_label, "after": new_label}],
        "before_save": pin(before_save),
        "scope": "Compatibility projection only, not an original playthrough. All observations, states, save paths and hashes are unchanged. Independent r4 decoder still checks actual party/registry/resources and exact-ROM encounter eligibility."}
    return result


def verify(path):
    path = Path(path).resolve()
    result = json.loads(path.read_bytes())
    metadata = result.get(META, {})
    require(metadata.get("schema") == SCHEMA, "Unrecognized compatibility projection")
    source_pin = metadata["source_report"]
    source_path = Path(source_pin["path"]).resolve()
    require(source_path != path and source_path.parent == path.parent,
            "Projection must retain the original report in its isolated session")
    require(pin(source_path) == source_pin, "Source report changed; projection is stale")
    source = json.loads(source_path.read_bytes())
    expected = projected(source, source_pin, metadata["before_save"]["path"])
    require(result == expected, "Projection differs outside its exact declared aliases")
    return {"schema": SCHEMA, "passed": True, "source_report": source_pin,
            "projection": pin(path), "aliases": metadata["aliases"],
            "generator": pin(__file__), "scope": metadata["scope"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("create", "verify"))
    parser.add_argument("--projection", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--before-save", type=Path)
    parser.add_argument("--proof", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "create":
        require(args.source is not None and args.before_save is not None, "Source and pre-encounter save required")
        require(args.source.resolve().parent == args.projection.resolve().parent,
                "Projection must stay beside original report")
        source_pin = pin(args.source)
        result = projected(json.loads(args.source.read_bytes()), source_pin, args.before_save)
        with args.projection.open("x") as stream:
            stream.write(json.dumps(result, indent=2) + "\n")
    proof = verify(args.projection)
    with args.proof.open("x") as stream:
        stream.write(json.dumps(proof, indent=2) + "\n")
    print(json.dumps(proof, sort_keys=True))


if __name__ == "__main__":
    main()
