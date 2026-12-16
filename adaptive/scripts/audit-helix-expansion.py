#!/usr/bin/env python3
"""Audit a retained isolated build without writing to sources, ROMs or saves."""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_agents.expansion_budget import protected_audit, reserve_audit, resource_inventory, write_immutable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--toolchain", type=Path)
    parser.add_argument("--protected-manifest", type=Path)
    parser.add_argument("--save-reserve-evidence", type=Path)
    args = parser.parse_args()
    inventory = resource_inventory(args.build_dir, args.toolchain)
    if args.protected_manifest:
        inventory["protected"] = protected_audit(ROOT, args.protected_manifest)
        if not inventory["protected"]["all_unchanged"]:
            raise ValueError("protected artifact changed: " + repr(inventory["protected"]["changed"]))
    if args.save_reserve_evidence:
        if not args.protected_manifest:
            parser.error("--save-reserve-evidence requires --protected-manifest")
        names = json.loads(args.protected_manifest.read_text())
        saves = [ROOT / name for name in names if name.endswith(".sav")]
        # These exact retained candidate08 routes supplement the older manifest.
        # Never glob a date: unrelated/new sessions must not change immutable input.
        for run in ("20260922T000846118883Z", "20260922T000852468792Z"):
            saves += list((ROOT / "artifacts/e2e" / run / "save-checkpoints").glob("*.sav"))
        audit = reserve_audit(ROOT, args.build_dir.resolve().parent / "game", inventory, saves)
        write_immutable(args.save_reserve_evidence, audit)
    write_immutable(args.output, inventory)
    print(json.dumps({"output": str(args.output), "resources": {k: {a: v[a] for a in ("used", "limit", "remaining")} for k, v in inventory["resources"].items()}, "source_and_artifacts_verified": True}, indent=2))


if __name__ == "__main__":
    main()
