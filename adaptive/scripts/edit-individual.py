"""Preview and accept durable virtual edits; external inference remains explicit."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genetics.breeding import BreedingError, BreedingStore, read_json
from genetics.edits import EditStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("preview")
    command.add_argument("individual")
    command.add_argument("--scope", choices=("somatic", "germline"), required=True)
    for name in ("copy", "locus", "allele"):
        command.add_argument("--" + name, type=int, required=True)
    command.add_argument("--base-revision")
    for name in ("inputs", "inspect", "accept-profile", "start-art", "accept-art"):
        command = commands.add_parser(name)
        command.add_argument("revision")
        if name == "accept-profile":
            command.add_argument("--profile", type=Path, required=True)
        if name == "start-art":
            command.add_argument("--tool", required=True)
            command.add_argument("--model", required=True)
        if name == "accept-art":
            command.add_argument("--attempt", required=True)
            command.add_argument("--image", type=Path, required=True)
    args = parser.parse_args()
    edits = EditStore(BreedingStore(args.store))
    if args.command == "preview":
        result = edits.preview(args.individual, scope=args.scope, copy=args.copy, locus=args.locus, allele=args.allele,
                               base_revision=args.base_revision)
    elif args.command == "accept-profile":
        result = edits.accept_profile(args.revision, read_json(args.profile))
    elif args.command == "start-art":
        result = edits.start_art(args.revision, tool=args.tool, model=args.model)
    elif args.command == "accept-art":
        result = edits.accept_art(args.revision, attempt_token=args.attempt, image_path=args.image)
    else:
        result = getattr(edits, args.command)(args.revision)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (BreedingError, ValueError, OSError, KeyError, TypeError) as error:
        print("Virtual edit failed: " + str(error), file=sys.stderr)
        raise SystemExit(1)
