"""Write a reproducible local comparison; no model API or emulator needed."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from genetics.engine import run_experiment
from genetics.models import SpeciesConfig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20260920)
    parser.add_argument("--generations", type=int, default=10)
    parser.add_argument("--population", type=int, default=64)
    parser.add_argument("--reference", choices=("real", "authored"), default="real")
    parser.add_argument("--output", type=Path, default=Path("artifacts/genetics/experiment.json"))
    args = parser.parse_args()
    if args.reference == "real":
        from genetics.reference import load_reference
        species = SpeciesConfig.from_reference(load_reference())
    else:
        species = SpeciesConfig()
    report = run_experiment(species=species, seed=args.seed, generations=args.generations, population_size=args.population)
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if args.output.exists() and args.output.read_text() != serialized:
        parser.error("output already exists with different data or generated art; choose a new output path")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(serialized)
    print(json.dumps({"report": str(args.output.resolve()), "individuals": len(report["individuals"]),
                      "generation_requests": [{"id": value["individual_id"], "role": value["role"]} for value in report["generation_requests"]]},
                     ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
