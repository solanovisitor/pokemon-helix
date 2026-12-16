#!/usr/bin/env python3
"""Exercise a retained cross-primer child and XP ledger in an isolated host copy."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.adventures import AdventureStore, _write_once, validate_family
from genetics.primers import canonical, digest
from genetics.progression_ledger import ProgressionLedger


def verify(selection_path: Path, output: Path) -> dict:
    selection = json.loads(selection_path.read_bytes())
    source = Path(selection["store"])
    isolated = output / "store"
    if not isolated.exists():
        isolated.mkdir(parents=True)
        for name in ("manifest.json", "objects"):
            path = source / name
            shutil.copytree(path, isolated / name) if path.is_dir() else shutil.copy2(path, isolated / name)
        with sqlite3.connect(source / "adventure.sqlite3") as src, sqlite3.connect(isolated / "adventure.sqlite3") as dst:
            src.backup(dst)
    store = AdventureStore.open(isolated)
    ledger = ProgressionLedger(store)
    try:
        family = store.list_individuals()
        validate_family(store.manifest, family)
        child = store.individual(selection["individuals"]["later_child"])
        parents = [store.individual(identity) for identity in child["parents"]]
        expected = [selection["individuals"]["founder_one"], selection["individuals"]["donor_two"]]
        if child["parents"] != expected or len(child["primer_ancestry"]) < 3:
            raise ValueError("expected distinct living lineages and explicit ancient ancestry")
        context = store.generation_context(child["id"])
        records = {}
        for person in [*parents, child]:
            records[person["id"]] = {role: store.accepted(person["id"], role) for role in ("profile", "source-art")}
            if any(value is None or value["provenance"]["mode"] == "fixture" for value in records[person["id"]].values()):
                raise ValueError("actual retained model-authored parent/child profiles and art required")
        if [p["image_sha256"] for p in context["parents"]] != [records[p["id"]]["source-art"]["sha256"] for p in parents]:
            raise ValueError("actual parent image conditioning differs")
        before_genomes = {person["id"]: person["genome_sha256"] for person in [*parents, child]}
        current = ledger.db.execute("SELECT count(*) FROM progression").fetchone()[0]
        if not current:
            for person in parents:
                ledger.import_progress(person["id"], xp=125, curve="medium_fast", origin={"mode": "isolated_host_progress_fixture", "not_native_save_xp": True})
        event = ledger.prepare_birth(child["intent_id"])
        first = ledger.complete_birth(child["intent_id"])
        repeated = ledger.complete_birth(child["intent_id"])
        if first != repeated or any(ledger.progress(person["id"])["xp"] != 250 for person in parents):
            raise ValueError("eligible cross did not retain exactly one 125-XP award per parent")
        if any(store.individual(identity)["genome_sha256"] != genome for identity, genome in before_genomes.items()):
            raise ValueError("progression changed inherited DNA")
        result = {"schema_version": 1, "status": "passed_host_only", "store": str(isolated.resolve()), "adventure_id": store.manifest["adventure_id"],
            "child": child, "parent_ids": expected, "accepted": records, "context_sha256": digest(context),
            "parent_profile_sha256": [records[p["id"]]["profile"]["sha256"] for p in parents],
            "parent_image_sha256": [records[p["id"]]["source-art"]["sha256"] for p in parents],
            "event_id": event["event_id"], "receipt": first, "replayed_identically": first == repeated,
            "parent_xp": {p["id"]: ledger.progress(p["id"])["xp"] for p in parents}, "genomes_unchanged": True,
            "limitations": ["Initial XP 125 is an explicitly synthetic host progression fixture; not read from a native save.",
                "Child is retained actual model-authored host content, not a compiled or admitted native resident.",
                "Shared compatibility group is a reversible prototype default, not a final hybrid-fertility or scarcity policy."]}
        _write_once(output / "report.json", canonical(result) + b"\n")
        return result
    finally:
        ledger.close()
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=Path("artifacts/helix-genesis/selection.json"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/helix-genesis/cross-validation"))
    args = parser.parse_args()
    result = verify(args.selection, args.output)
    print(json.dumps({"status": result["status"], "child_id": result["child"]["id"], "event_id": result["event_id"], "parent_xp": result["parent_xp"]}, indent=2))
