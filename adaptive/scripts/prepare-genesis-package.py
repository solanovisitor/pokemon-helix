#!/usr/bin/env python3
"""Freeze reviewed Helix genesis residents and their complete retained ancestry."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.adventures import AdventureStore
from genetics.genesis_package import ROLES, content_header, export_genesis_package, verify_genesis_package

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=Path("artifacts/helix-genesis/selection.json"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/helix-genesis/package"))
    parser.add_argument("--art-root", type=Path, default=Path("artifacts/helix-genesis/art"))
    parser.add_argument("--review-note", required=True)
    parser.add_argument("--header", type=Path)
    args = parser.parse_args()
    selection = json.loads(args.selection.read_text())
    store = AdventureStore.open(selection["store"])
    try:
        manifest = export_genesis_package(store, args.output, selected={role: selection["individuals"][role] for role in ROLES},
            art_directories={role: args.art_root / role for role in ROLES}, review_note=args.review_note)
        if args.header:
            from genetics.adventure_package import publish
            publish(args.header, content_header(manifest))
        print(json.dumps({"package_sha256": manifest["package_sha256"], "directory": str(args.output.resolve()), "residents": manifest["native_mapping"]}, indent=2))
    finally:
        store.close()
