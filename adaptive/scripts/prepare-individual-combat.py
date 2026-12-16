"""Prepare a bounded playable combat slice from already accepted family outputs.

No inference, save edits, artwork rerolls or replacement of retained packages.
The mutable progress ledger lives in a new copied store beside the new package.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventures import AdventureStore
from genetics.adventure_package import verify_package
from genetics.battle_profiles import derive_battle_profile
from genetics.individual_package import export_individual_package
from genetics.progression_ledger import ProgressionLedger


def copy_store(source: Path, target: Path):
    if target.resolve().is_relative_to(source.resolve()):
        raise ValueError("Use a separate copied store")
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".helix-store-copy-", dir=target.parent) as temporary:
        stage = Path(temporary) / "store"
        shutil.copytree(source, stage)
        # SQLite online backup includes committed WAL pages without modifying
        # source content; copied sidecars cannot attach to the fresh image.
        for database in source.rglob("*.sqlite3"):
            destination = stage / database.relative_to(source)
            destination.unlink(missing_ok=True)
            for suffix in ("-wal", "-shm"):
                Path(str(destination) + suffix).unlink(missing_ok=True)
            with sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True) as src, sqlite3.connect(destination) as dst:
                src.backup(dst)
        stage.rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--copied-store", type=Path, required=True)
    parser.add_argument("--wild-art", type=Path, required=True)
    parser.add_argument("--wild-name", default="REED")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-note", required=True)
    args = parser.parse_args()
    base = verify_package(args.base)
    copy_store(args.store, args.copied_store)
    store = AdventureStore.open(args.copied_store)
    ledger = ProgressionLedger(store)
    try:
        if store.manifest["adventure_id"] != base["adventure_id"]:
            raise ValueError("copied store and predecessor adventure differ")
        first, child = [store.individual(m["individual_id"]) for m in base["native_mapping"]]
        wild = store.individual(next(identity for identity in child["parents"] if identity != first["id"]))
        profiles = {}
        for person in (first, child, wild):
            record = store.accepted(person["id"], "profile")
            raw = store.object_bytes(record)
            profiles[person["id"]] = derive_battle_profile(person, json.loads(raw), expression_sha256=sha256(raw).hexdigest())
        ledger.prepare_encounter("north-pool-wild-parent-v1", wild["id"], battle_profile=profiles[wild["id"]])
        ledger.prepare_birth(child["intent_id"])
        events = ledger.export_manifest(encounter_intents=["north-pool-wild-parent-v1"], birth_intents=[child["intent_id"]])
        result = export_individual_package(args.base, args.output, wild_art=args.wild_art,
            wild_name=args.wild_name, ledger=events, profiles=profiles, review_note=args.review_note)
        print(json.dumps({"package": str(args.output.resolve()), "package_sha256": result["package_sha256"],
                          "resident_capacity": result["resident_capacity"], "ledger_sha256": events["manifest_sha256"]}, indent=2))
    finally:
        ledger.close()
        store.close()


if __name__ == "__main__":
    main()
