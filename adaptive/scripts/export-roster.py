"""Export one completed child and explicitly reviewed game sprites without inference."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.breeding import BreedingError, BreedingStore
from genetics.roster import export_completed, verify_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path)
    parser.add_argument("--roster", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export")
    export.add_argument("request_key")
    for name in ("front", "back", "icon"):
        export.add_argument("--" + name, type=Path, required=True)
    export.add_argument("--name", required=True)
    export.add_argument("--review", required=True)
    export.add_argument("--revision")
    verify = sub.add_parser("verify")
    verify.add_argument("package", type=Path)
    args = parser.parse_args()
    if args.command == "verify":
        result = verify_package(args.package)
    else:
        if args.store is None or args.roster is None:
            parser.error("export requires --store and --roster")
        result = export_completed(BreedingStore(args.store), args.request_key, args.roster,
                                  front=args.front, back=args.back, icon=args.icon,
                                  display_name=args.name, review_note=args.review, revision_id=args.revision)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (BreedingError, ValueError, OSError, KeyError, TypeError) as error:
        print("Roster operation failed: " + str(error), file=sys.stderr)
        raise SystemExit(1)
