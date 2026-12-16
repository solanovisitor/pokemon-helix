"""Read-only audit of retained originals and six-way accepted content diversity.

Run with ``uv run python scripts/audit-adventure-diversity.py``. This does not
generate content, change a store, build a ROM, or drive an emulator.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from genetics.adventure_package import decoded_pixels, sprite_diversity, verify_package
from genetics.adventures import AdventureStore, validate_family
from genetics.expression import ExpressionBody
from genetics.primers import LINKAGE_GROUP_SIZE, VirtualGenome, canonical
from game_agents.adventure_story import StoryGraph


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def genome_difference(left: VirtualGenome, right: VirtualGenome) -> int:
    """Count differing alleles, allowing homolog relabeling per chromosome."""
    total = 0
    for start in range(0, 96, LINKAGE_GROUP_SIZE):
        region = range(start, start + LINKAGE_GROUP_SIZE)
        total += min(sum(left.haplotypes[h][i] != right.haplotypes[h ^ swap][i]
                         for h in range(2) for i in region) for swap in (0, 1))
    return total


def audit(root: Path, output: Path) -> dict:
    base = root / "artifacts/adventures"
    original_path = base / "preserved-inputs.json"
    originals = json.loads(original_path.read_bytes())
    retained = []
    for name, expected in sorted(originals.items()):
        path = root / name
        actual = digest(path.read_bytes()) if path.is_file() else None
        retained.append({"path": name, "expected_sha256": expected, "actual_sha256": actual,
                         "unchanged": actual == expected, "bytes": path.stat().st_size if path.is_file() else None})
    preservation = {"inventory": str(original_path.relative_to(root)),
                    "inventory_sha256": digest(original_path.read_bytes()),
                    "count": len(retained), "unchanged": sum(item["unchanged"] for item in retained),
                    "bytes": sum(item["bytes"] or 0 for item in retained), "files": retained}

    conversions = {}
    for directory in sorted((base / "authoring").glob("*/gba")):
        conversion = json.loads((directory / "conversion.json").read_bytes())
        for name, expected in conversion["files"].items():
            if digest((directory / name).read_bytes()) != expected:
                raise ValueError(f"converted asset changed: {directory / name}")
        source = directory.parent / "source.png"
        if digest(source.read_bytes()) != conversion["source_sha256"]:
            raise ValueError(f"converted source changed: {source}")
        if conversion["source_sha256"] in conversions:
            raise ValueError("multiple conversions for the same accepted source")
        conversions[conversion["source_sha256"]] = directory

    records, private = [], {}
    selection = json.loads((base / "selected.json").read_bytes())
    for variant, store_path in sorted(selection.items()):
        store = AdventureStore.open(root / store_path)
        try:
            people = store.list_individuals()
            validate_family(store.manifest, people)
            for person in people:
                profile_record = store.accepted(person["id"], "profile")
                source_record = store.accepted(person["id"], "source-art")
                if profile_record is None or source_record is None:
                    raise ValueError("all six profiles and source images must already be accepted")
                profile = json.loads(store.object_bytes(profile_record))
                source = store.object_bytes(source_record)
                expression = ExpressionBody.model_validate(profile["expression"]).model_dump(mode="json")
                genome = VirtualGenome.from_dict(person["genotype"])
                directory = conversions[digest(source)]
                sprites = {role: (directory / f"{role}.png").read_bytes() for role in ("front", "back", "icon")}
                visible_expression = {key: expression[key] for key in ("scores", "silhouette", "palette", "patterns")}
                row = {"name": directory.parent.name, "individual_id": person["id"], "adventure_id": person["adventure_id"],
                       "generation": person["generation"], "parents": person["parents"], "variant": int(variant),
                       "genome_sha256": genome.sha256, "profile_sha256": profile_record["sha256"],
                       "visible_expression_sha256": digest(canonical(visible_expression)),
                       "score_vector_sha256": digest(canonical(expression["scores"])),
                       "silhouette": expression["silhouette"], "palette": expression["palette"],
                       "source_sha256": source_record["sha256"],
                       "native_directory": str(directory.relative_to(root)),
                       "decoded_native_pixel_sha256": {role: digest(decoded_pixels(raw, role)) for role, raw in sprites.items()},
                       "profile_parent_references": {"profiles": profile["parent_profile_sha256"], "images": profile["parent_image_sha256"]}}
                records.append(row)
                private[person["id"]] = (genome, expression["scores"], sprites)
        finally:
            store.close()

    pairs = []
    for left, right in combinations(records, 2):
        a, sa, ra = private[left["individual_id"]]
        b, sb, rb = private[right["individual_id"]]
        pairs.append({"left": left["name"], "right": right["name"], "cross_adventure": left["adventure_id"] != right["adventure_id"],
                      "different_alleles_of_192": genome_difference(a, b),
                      "different_scores_of_16": sum(sa[key] != sb[key] for key in sa),
                      "mean_absolute_score_difference": sum(abs(sa[key] - sb[key]) for key in sa) / len(sa),
                      "native_pixels": {role: sprite_diversity(ra[role], rb[role], role) for role in ra}})
    stories = []
    for directory in sorted((base / "packages").iterdir()):
        if not (directory / "manifest.json").is_file():
            continue
        manifest = verify_package(directory)
        graph = StoryGraph.model_validate_json((directory / "story.json").read_bytes())
        mapping = manifest["native_mapping"]
        for slot, item in enumerate(mapping, 1):
            original = next(row for row in records if row["individual_id"] == item["individual_id"])
            for role in ("front", "back", "icon"):
                package_pixels = digest(decoded_pixels((directory / f"slot-{slot}/{role}.png").read_bytes(), role))
                if package_pixels != original["decoded_native_pixel_sha256"][role]:
                    raise ValueError("resident package pixels differ from reviewed authoring pixels")
        stories.append({"package": directory.name, "package_sha256": manifest["package_sha256"],
                        "variant": graph.compiled_variant, "title": graph.title,
                        "normalized_structure_sha256": graph.structure_fingerprint(),
                        "normalized_nodes": [{"kind": node.kind, "location": node.location, "requires": sorted(node.requires), "effect": node.effect}
                                             for node in sorted(graph.nodes, key=lambda item: item.node_id)],
                        "resident_individual_ids": [item["individual_id"] for item in mapping]})

    log_path = base / "doctor-audit.log"
    log = log_path.read_text() if log_path.is_file() else ""
    match = re.search(r"^Source identity: ([0-9a-f]{64})$", log, re.MULTILINE)
    build = json.loads((root / "artifacts/hack/build.json").read_bytes())
    doctor = {"log": str(log_path.relative_to(root)), "log_sha256": digest(log.encode()),
              "source_identity_at_doctor": match[1] if match else None,
              "default_build_source_identity": build.get("source_identity_sha256"),
              "default_build_matches_doctor_source": bool(match and match[1] == build.get("source_identity_sha256")),
              "limitations": ["doctor checks prerequisites and stored artifact hashes, not emulator playability",
                              "doctor does not compare the default build source identity with current source",
                              "doctor only reads artifacts/hack/build.json, not separately built adventure packages",
                              "a failed hack artifact check is printed but does not currently affect doctor exit status"]}
    summary = {"individuals": len(records), "pairwise_comparisons": len(pairs),
               "cross_adventure_comparisons": sum(pair["cross_adventure"] for pair in pairs),
               "distinct_genomes": len({row["genome_sha256"] for row in records}),
               "distinct_visible_expressions": len({row["visible_expression_sha256"] for row in records}),
               "distinct_score_vectors": len({row["score_vector_sha256"] for row in records}),
               "distinct_native_pixels": {role: len({row["decoded_native_pixel_sha256"][role] for row in records}) for role in ("front", "back", "icon")},
               "minimum_differing_alleles_of_192": min(pair["different_alleles_of_192"] for pair in pairs),
               "minimum_differing_scores_of_16": min(pair["different_scores_of_16"] for pair in pairs),
               "minimum_changed_visible_fraction": {role: min(pair["native_pixels"][role]["changed_visible_fraction"] for pair in pairs) for role in ("front", "back", "icon")},
               "normalized_story_structures": len({story["normalized_structure_sha256"] for story in stories}),
               "resident_individuals": sum(len(story["resident_individual_ids"]) for story in stories)}
    passed = (preservation["unchanged"] == preservation["count"] == 155
              and summary["individuals"] == summary["distinct_genomes"] == summary["distinct_visible_expressions"] == summary["distinct_score_vectors"] == 6
              and all(count == 6 for count in summary["distinct_native_pixels"].values())
              and summary["normalized_story_structures"] == 2)
    report = {"schema_version": 1, "recorded_at_utc": datetime.now(timezone.utc).isoformat(), "passed": passed,
              "method": "Full family derivation and accepted-object checks; expression ignores IDs, contexts and rationale; genome distance allows chromosome homolog relabeling; native RGBA pixels exclude PNG metadata and transparent palette RGB; story normalization excludes seed, title and prose.",
              "scope": "Six reviewed authoring conversions are compared. Four individuals are resident across two ROM packages; this audit does not claim six simultaneous ROM residents or emulator verification.",
              "preservation": preservation, "summary": summary, "individuals": records, "pairs": pairs, "stories": stories, "doctor": doctor}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/adventures/diversity-preservation-audit.json")
    args = parser.parse_args()
    result = audit(ROOT, args.output)
    print(json.dumps({"passed": result["passed"], "preserved": result["preservation"]["unchanged"], "summary": result["summary"], "report": str(args.output)}, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
