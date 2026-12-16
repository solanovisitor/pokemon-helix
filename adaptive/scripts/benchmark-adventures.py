#!/usr/bin/env python3
"""Offline metadata/diversity measurements, explicitly not reviewed playable art."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import resource
import statistics
import sys
import tempfile
import time
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from genetics.adventures import AdventureStore, MutationPolicy, inherit_genome
from genetics.primers import LOCI, PrimerCatalog, ReferenceBinding, VirtualGenome, canonical, fixture_primer
from genetics.reference import load_reference
from game_agents.adventure_story import generate_story


def percentile(values, p):
    return sorted(values)[min(len(values) - 1, int((len(values) - 1) * p))]


def catalog_measurement(directory: Path, count: int, reference: ReferenceBinding) -> dict:
    directory.mkdir()
    tracemalloc.start()
    catalog = PrimerCatalog(directory / "catalog.sqlite3")
    catalog.register_reference(reference)
    started = time.perf_counter()
    catalog.put_many(fixture_primer(index) for index in range(count))
    import_seconds = time.perf_counter() - started
    imported_count = catalog.count()
    cursor, pages, items, page_ms = None, 0, 0, []
    while True:
        start = time.perf_counter()
        page = catalog.page(limit=100, after=cursor)
        page_ms.append((time.perf_counter() - start) * 1000)
        items += len(page["items"])
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    point_ms = []
    for i in range(100):
        start = time.perf_counter()
        catalog.get(fixture_primer((i * 7919) % count).primer_id)
        point_ms.append((time.perf_counter() - start) * 1000)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    plan = catalog.db.execute("EXPLAIN QUERY PLAN SELECT payload FROM primers WHERE (primer_id,version)>(?,?) ORDER BY primer_id,version LIMIT 100",
                              (fixture_primer(count // 2).primer_id, 1)).fetchall()
    reference_rows = catalog.db.execute("SELECT count(*) FROM shared_references").fetchone()[0]
    unique_baselines = catalog.db.execute("SELECT count(DISTINCT baseline_sha256) FROM primers").fetchone()[0]
    catalog.close()
    assert imported_count == items == unique_baselines == count
    assert reference_rows == 1
    assert any("INDEX" in row[-1] for row in plan)
    return {"definitions": count, "kind": "deterministic_metadata_fixtures_not_reviewed_playable_creatures",
            "shared_reference_rows": reference_rows, "unique_baseline_genomes": unique_baselines,
            "storage_bytes": (directory / "catalog.sqlite3").stat().st_size,
            "python_tracemalloc_peak_bytes": peak, "import_seconds": import_seconds,
            "page_size": 100, "pages": pages, "page_latency_ms_p50": statistics.median(page_ms),
            "page_latency_ms_p95": percentile(page_ms, .95), "point_latency_ms_p50": statistics.median(point_ms),
            "point_latency_ms_p95": percentile(point_ms, .95), "query_plan": [row[-1] for row in plan],
            "images_loaded": 0, "model_requests": 0}


def diversity_measurement(directory: Path, count: int, reference: ReferenceBinding) -> dict:
    directory.mkdir()
    ids, genomes, stories = Counter(), Counter(), Counter()
    mutation_counts, changed_founders, related_genomes = [], 0, Counter()
    started = time.perf_counter()
    for index in range(count):
        seed = hashlib.sha256(f"aurora-fixture-adventure:{index}".encode()).hexdigest()
        primer = fixture_primer(index % 100)
        store = AdventureStore.create(directory / str(index), primers=[primer], reference=reference, fixture_seed=seed)
        first = store.reserve_founder("founder-a", primer.primer_id)
        second = store.reserve_founder("founder-b", primer.primer_id)
        children = [store.reserve_offspring(f"child-{child}", first["id"], second["id"]) for child in range(4)]
        grandchild = store.reserve_offspring("related-mating", children[0]["id"], children[1]["id"])
        for individual in (first, second, *children, grandchild):
            ids[individual["id"]] += 1
            genomes[individual["genome_sha256"]] += 1
            mutation_counts.append(len(individual["mutations"]))
        changed_founders += sum(individual["genome_sha256"] != primer.baseline.sha256 for individual in (first, second))
        related_genomes[grandchild["genome_sha256"]] += 1
        store.close()
        reopened = AdventureStore.open(directory / str(index))
        assert reopened.reserve_offspring("child-0", first["id"], second["id"]) == children[0]
        reopened.close()
        graph = generate_story(bytes.fromhex(seed), primer_id=primer.primer_id)
        stories[graph.structure_fingerprint()] += 1
    homozygote = VirtualGenome((tuple([0] * LOCI), tuple([0] * LOCI)))
    homozygous = Counter()
    for index in range(count * 10):
        seed = hashlib.sha256(f"aurora-homozygous:{index}".encode()).hexdigest()
        genome, changes, _ = inherit_genome(homozygote, homozygote, seed=seed, intent_id="related-birth", policy=MutationPolicy())
        assert len(changes) >= 16
        homozygous[genome.sha256] += 1
    collisions = lambda values: sum(count - 1 for count in values.values())
    assert collisions(ids) == collisions(genomes) == collisions(homozygous) == 0
    return {"fixture_adventures": count, "primers_exercised": min(count, 100), "reserved_individuals": sum(ids.values()),
            "identity_duplicates": collisions(ids), "canonical_genome_duplicates": collisions(genomes),
            "founders_different_from_baseline": changed_founders, "related_sibling_matings": sum(related_genomes.values()),
            "related_mating_genome_duplicates": collisions(related_genomes), "minimum_recorded_changes": min(mutation_counts),
            "homozygous_parent_trials": sum(homozygous.values()), "homozygous_genome_duplicates": collisions(homozygous),
            "story_structure_counts": dict(stories), "unique_story_structures": len(stories),
            "expression_duplicates": None, "decoded_final_gba_pixel_duplicates": None,
            "unmeasured_layers": "No expression or images generated in this metadata/diversity benchmark; use prepared-package and emulator evidence.",
            "seconds": time.perf_counter() - started,
            "claim": "No observed genome collisions in this sample, not proof of global uniqueness. Two finite story grammars intentionally repeat."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/adventure-foundation/scale-report.json"))
    parser.add_argument("--adventures", type=int, default=200)
    args = parser.parse_args()
    if not 1 <= args.adventures <= 10000:
        parser.error("--adventures must be 1..10000")
    reference = ReferenceBinding.from_legacy_reference(load_reference())
    with tempfile.TemporaryDirectory(prefix="aurora-scale-") as temporary:
        root = Path(temporary)
        catalog = [catalog_measurement(root / f"catalog-{size}", size, reference) for size in (1000, 10000)]
        diversity = diversity_measurement(root / "diversity", args.adventures, reference)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = {"schema_version": 1, "python": platform.python_version(), "platform": platform.platform(),
              "catalog": catalog, "diversity": diversity,
              "process_peak_rss_bytes": rss if sys.platform == "darwin" else rss * 1024,
              "resident_native_capacity_claim": 2, "catalog_size_is_not_native_capacity": True}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(json.dumps(report, indent=2, sort_keys=True).encode() + b"\n")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
