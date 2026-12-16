#!/usr/bin/env python3
"""Reserve the first authored laboratory slice, without inference or admission."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.adventures import AdventureStore, _write_once, validate_family
from genetics.genesis import synthetic_contribution
from genetics.primers import PrimerDefinition, ReferenceBinding, baseline_for_primer, canonical
from genetics.reference import load_reference


def prepare(output: Path) -> dict:
    path = output / "store"
    if (path / "manifest.json").exists():
        store = AdventureStore.open(path)
    else:
        reference = ReferenceBinding.from_legacy_reference(load_reference())
        definitions = [
            ("helix-ancient-archoshell-v1", "Ancient Archoshell", "Extinct plated swimmer, compact body, broad ancient dorsal armor and luminous sensory pits; fictional ancient sample, not a living parent."),
            ("helix-tide-amphibian-v1", "Tide amphibian", "Small rounded amphibious tidal animal with broad swimming feet, a blunt expressive face and a compact fin tail."),
            ("helix-reed-amphibian-v1", "Reed amphibian", "Long slender amphibious reed animal with a flexible swimming tail, delicate lateral gills and alert expressive eyes."),
        ]
        primers = [PrimerDefinition(key, 1, label, baseline_for_primer(key), reference.reference_id, text,
            ("Original GBA-readable silhouette; visible anatomy and distinct markings, never a palette swap.",), "helix-aquatic-prototype-v1")
            for key, label, text in definitions]
        store = AdventureStore.create(path, primers=primers, reference=reference)
    sample = {"sample_id": "archoshell-ancient-sample-001", "primer_id": "helix-ancient-archoshell-v1", "primer_version": 1,
              "provenance": "Authored fictional ancient laboratory sample from an extinct plated swimmer; represented by a frozen virtual primer, not recovered real DNA.",
              "age_class": "extinct-millennia"}
    try:
        tide = store.reserve_founder("lab-donor-tide", "helix-tide-amphibian-v1")
        reed = store.reserve_founder("lab-donor-reed", "helix-reed-amphibian-v1")
        contribution = synthetic_contribution("ACGT" * 48, local_salt="71" * 32, synthetic_fixture=True)
        first = store.reserve_genesis("lab-genesis-tide", ancient_sample=sample, donor_id=tide["id"])
        second = store.reserve_genesis("lab-genesis-reed", ancient_sample=sample, donor_id=reed["id"], contribution=contribution)
        child = store.reserve_offspring("lab-later-cross", first["id"], reed["id"])
        validate_family(store.manifest, store.list_individuals())
        result = {"schema_version": 1, "store": str(path.resolve()), "adventure_id": store.manifest["adventure_id"],
                  "ancient_sample": sample, "individuals": {"donor_one": tide["id"], "donor_two": reed["id"], "founder_one": first["id"], "founder_two": second["id"], "rival": reed["id"], "later_child": child["id"]},
                  "contribution_mode": "synthetic_fixture_in_founder_two_only", "status": "reserved_requires_actual_profiles_art_and_native_acceptance"}
        _write_once(output / "selection.json", canonical(result) + b"\n")
        return result
    finally:
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/helix-genesis"))
    print(json.dumps(prepare(parser.parse_args().output), indent=2))
