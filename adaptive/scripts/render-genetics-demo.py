"""Build a self-contained review of real inheritance, model profiles and saved art."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/genetics/review.html")
    args = parser.parse_args()
    experiment = json.loads((ROOT / "assets/identity/lineage/working-experiment.json").read_text())
    manifest = json.loads((ROOT / "assets/identity/lineage/manifest.json").read_text())
    reference = json.loads((ROOT / "data/genetics/reference.json").read_text())
    from genetics.expression import ExpressionProfile, TRAIT_ANCHORS
    individuals = {value["id"]: value for value in experiment["individuals"]}
    records = []
    for render in manifest["renders"]:
        if render["status"] not in {"completed", "indexed_candidate_not_integrated"}:
            raise ValueError("Generate and register all four individual images first")
        source_key = "game_candidate_image" if render.get("game_candidate_image") else "source_image"
        path = ROOT / render[source_key]
        raw = path.read_bytes()
        expected = render[source_key + "_sha256"]
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("A registered image changed")
        individual = individuals[render["individual_id"]]
        profile = ExpressionProfile.model_validate_json(
            (ROOT / "assets/identity/lineage" / individual["id"] / "expression.json").read_text())
        if profile.individual_id != individual["id"] or profile.provenance.genome_sha256 != individual["genome_sha256"]:
            raise ValueError("Expression profile and inherited individual do not match")
        records.append({"individual": individual, "render": render, "profile": profile.model_dump(mode="json"),
                        "image": "data:image/png;base64," + base64.b64encode(raw).decode()})
    payload = {"records": records, "reference": reference, "anchors": TRAIT_ANCHORS,
               "seed": experiment["seed"], "generations": experiment["generations"],
               "population_size": experiment["population_size"], "history": experiment["history"],
               "total_individuals": len(individuals)}
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    html = (ROOT / "scripts/genetics-demo.html").read_text().replace("/*__DATA__*/", data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html)
    print(args.output.resolve())


if __name__ == "__main__":
    main()
