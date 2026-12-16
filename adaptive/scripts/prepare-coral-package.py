#!/usr/bin/env python3
"""Append accepted CORAL to a verified Helix v1 package using a copied store.

This does not generate genetics, expression or art, and never admits a child or
awards XP. Native artwork must already have been converted and visually reviewed.
"""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.adventures import AdventureStore
from genetics.genesis_package import SUCCESSOR_ROLES, export_genesis_package
from genetics.progression_ledger import ProgressionLedger


def prepare(selection_path, predecessor, child_art, output, copied_store, review_note):
    selection = json.loads(Path(selection_path).read_bytes())
    source, copied_store = Path(selection["store"]).resolve(), Path(copied_store).resolve()
    if copied_store == source or copied_store.is_relative_to(source):
        raise ValueError("prepare CORAL only in a separate copied store")
    if not copied_store.exists():
        copied_store.mkdir(parents=True)
        shutil.copy2(source / "manifest.json", copied_store / "manifest.json")
        shutil.copytree(source / "objects", copied_store / "objects")
        with sqlite3.connect(f"file:{source / 'adventure.sqlite3'}?mode=ro", uri=True) as src, sqlite3.connect(copied_store / "adventure.sqlite3") as dst:
            src.backup(dst)
    store = AdventureStore.open(copied_store)
    ledger = ProgressionLedger(store)
    try:
        selected = {role: selection["individuals"][role] for role in SUCCESSOR_ROLES}
        child = store.individual(selected["later_child"])
        ledger.prepare_birth(child["intent_id"])
        events = ledger.export_manifest(encounter_intents=[], birth_intents=[child["intent_id"]])
        art = {role: Path(predecessor) / f"slot-{i + 1}" for i, role in enumerate(SUCCESSOR_ROLES[:3])}
        art["later_child"] = Path(child_art)
        return export_genesis_package(store, output, selected=selected, art_directories=art,
            review_note=review_note, predecessor=predecessor, ledger=events)
    finally:
        ledger.close()
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=Path("artifacts/helix-genesis/selection.json"))
    parser.add_argument("--predecessor", type=Path, default=Path("artifacts/helix-genesis/package"))
    parser.add_argument("--child-art", type=Path, default=Path("artifacts/helix-coral/art-v11/later_child"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/helix-coral/package-v11"))
    parser.add_argument("--copied-store", type=Path, default=Path("artifacts/helix-coral/store-v11"))
    parser.add_argument("--review-note", required=True)
    args = parser.parse_args()
    result = prepare(args.selection, args.predecessor, args.child_art, args.output, args.copied_store, args.review_note)
    print(json.dumps({"package_sha256": result["package_sha256"], "predecessor_sha256": result["predecessor_sha256"],
        "residents": result["native_mapping"], "directory": str(args.output.resolve())}, indent=2))
