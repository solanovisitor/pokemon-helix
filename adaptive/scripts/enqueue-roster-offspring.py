"""Select a mature ROM child from a read-only local snapshot and enqueue host breeding."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.breeding import BreedingError, BreedingStore, read_json
from genetics.rom_snapshot import enqueue_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("store", "snapshot", "deployment"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--mate", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--key", required=True)
    args = parser.parse_args()
    result = enqueue_snapshot(BreedingStore(args.store), read_json(args.snapshot), read_json(args.deployment),
                              mate_id=args.mate, seed=args.seed, request_key=args.key)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (BreedingError, ValueError, OSError, KeyError, TypeError):
        print("Snapshot selection failed validation; no ROM state or save was changed.", file=sys.stderr)
        raise SystemExit(1)
