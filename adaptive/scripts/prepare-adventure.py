"""Explicit resumable preparation of immutable adventures; no model calls or saves.

Create mints a production CSPRNG seed unless --fixture-seed is supplied. Inputs
exports the exact context and actual parent images for external generation.
Acceptance requires explicit model/tool/prompt provenance. Export freezes a
reviewed two-slot native selection and its complete pedigree for build-adventure.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from genetics.adventures import AdventureStore
from genetics.adventure_package import export_package, publish
from genetics.primers import PrimerDefinition, ReferenceBinding, canonical, digest
from genetics.reference import load_reference
from game_agents.adventure_story import generate_story


def read_json(path):
    return json.loads(Path(path).read_bytes())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Explicitly mint an adventure and reserve two founders plus one child")
    create.add_argument("directory", type=Path)
    create.add_argument("--primer", type=Path, required=True, help="Versioned PrimerDefinition JSON; never a native species number")
    create.add_argument("--reference", type=Path, help="ReferenceBinding JSON; defaults to the pinned shared zebrafish fragment")
    create.add_argument("--fixture-seed", help="Explicit 64-hex deterministic test seed; marks all output as fixture")
    create.add_argument("--signal-score", type=int, default=8, help="Bounded grammar-conditioning signal score, 0..15")
    inputs = commands.add_parser("inputs", help="Export immutable full genotype/reference/primer context and actual parents")
    inputs.add_argument("directory", type=Path)
    inputs.add_argument("individual_id")
    inputs.add_argument("output", type=Path)
    inputs.add_argument("--role", choices=("profile", "source-art"), default="profile", help="Use a separate retained input directory per generation stage")
    profile = commands.add_parser("accept-profile", help="Accept a reviewed ExpressionBody and explicit provenance once")
    profile.add_argument("directory", type=Path)
    profile.add_argument("individual_id")
    profile.add_argument("--body", type=Path, required=True)
    profile.add_argument("--provenance", type=Path, required=True)
    art = commands.add_parser("accept-art", help="Accept actual external source image bytes bound to the retained profile")
    art.add_argument("directory", type=Path)
    art.add_argument("individual_id")
    art.add_argument("--image", type=Path, required=True)
    art.add_argument("--provenance", type=Path, required=True)
    story = commands.add_parser("accept-story", help="Freeze the seeded causal grammar using the accepted child's signal expression")
    story.add_argument("directory", type=Path)
    story.add_argument("individual_id", help="Accepted inherited child to condition this prepared adventure")
    export = commands.add_parser("export", help="Freeze two reviewed native slots plus every pedigree input")
    export.add_argument("directory", type=Path)
    export.add_argument("output", type=Path)
    export.add_argument("--selections", type=Path, required=True,
                        help="JSON list of two {individual_id,name,art_directory} entries; paths relative to this file")
    export.add_argument("--review-note", required=True, help="Concrete visual review of final GBA pixels, 16..4096 characters")
    status = commands.add_parser("status", help="Read retained identities and accepted output states without regeneration")
    status.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.command == "create":
        primer = PrimerDefinition.from_dict(read_json(args.primer))
        reference = ReferenceBinding.from_dict(read_json(args.reference)) if args.reference else ReferenceBinding.from_legacy_reference(load_reference())
        # Validate the requested grammar input before committing a new seed.
        generate_story(bytes(32), primer_id=primer.primer_id, signal_score=args.signal_score)
        store = AdventureStore.create(args.directory, primers=[primer], reference=reference, fixture_seed=args.fixture_seed)
        try:
            first = store.reserve_founder("founder-first", primer.primer_id, primer.version)
            second = store.reserve_founder("founder-second", primer.primer_id, primer.version)
            child = store.reserve_offspring("nursery-child", first["id"], second["id"])
            graph = generate_story(bytes.fromhex(store.manifest["seed"]), primer_id=primer.primer_id,
                                   signal_score=args.signal_score)
            publish(args.directory / "story-candidate.json", canonical(graph.model_dump(mode="json")) + b"\n")
            publish(args.directory / "family.json", canonical([first, second, child]) + b"\n")
            result = {"adventure_id": store.manifest["adventure_id"], "creation_mode": store.manifest["creation_mode"],
                      "compiled_variant": graph.compiled_variant,
                      "individuals": [{"intent_id": person["intent_id"], "individual_id": person["id"]} for person in (first, second, child)]}
        finally:
            store.close()
    elif args.command == "export":
        selections = read_json(args.selections)
        for selection in selections:
            directory = Path(selection["art_directory"])
            if not directory.is_absolute():
                selection["art_directory"] = str((args.selections.parent / directory).resolve())
        result = export_package(args.directory, args.output, selections, args.review_note)
    else:
        store = AdventureStore.open(args.directory)
        try:
            if args.command == "inputs":
                context = store.generation_context(args.individual_id)
                publish(args.output / "context.json", canonical(context) + b"\n")
                parents = []
                for parent in context["parents"]:
                    accepted = store.accepted(parent["individual_id"], "source-art")
                    name = f"parent-{parent['individual_id']}.png"
                    publish(args.output / name, store.object_bytes(accepted))
                    parents.append({"individual_id": parent["individual_id"], "path": name, "sha256": accepted["sha256"]})
                profile = store.accepted(args.individual_id, "profile") if args.role == "source-art" else None
                if args.role == "source-art" and profile is None:
                    raise ValueError("accept the profile before preparing source-art inputs")
                if profile:
                    publish(args.output / "accepted-profile.json", store.object_bytes(profile))
                result = {"individual_id": args.individual_id, "role": args.role, "context_sha256": digest(context), "parent_images": parents,
                          "accepted_profile_sha256": profile["sha256"] if profile else None,
                          "generation": "external invocation is explicit; no model has been called",
                          "provenance_required": ["mode", "model", "external_tool when external_model", "prompt_sha256", "context_sha256 for profile"]}
                publish(args.output / "inputs.json", canonical(result) + b"\n")
            elif args.command == "accept-story":
                individual = store.individual(args.individual_id)
                profile = store.accepted(args.individual_id, "profile")
                if not individual["parents"] or profile is None or len(individual["primer_ancestry"]) != 1:
                    raise ValueError("story acceptance requires an accepted same-primer offspring profile")
                expression = json.loads(store.object_bytes(profile))["expression"]
                score = expression["scores"]["aurora_sensitivity"] * 15 // 100
                graph = generate_story(bytes.fromhex(store.manifest["seed"]),
                                       primer_id=individual["primer_ancestry"][0]["primer_id"], signal_score=score)
                result = store.accept_story(graph.model_dump(mode="json"),
                                            {"mode": "authored_grammar", "generator": graph.generator_version,
                                             "individual_id": args.individual_id, "profile_sha256": profile["sha256"]})
            elif args.command == "accept-profile":
                result = store.accept_profile(args.individual_id, read_json(args.body), read_json(args.provenance))
            elif args.command == "accept-art":
                result = store.accept_asset(args.individual_id, "source-art", args.image.read_bytes(), read_json(args.provenance))
            elif args.command == "status":
                result = {"adventure_id": store.manifest["adventure_id"], "creation_mode": store.manifest["creation_mode"],
                          "story": store.retained_story(),
                          "individuals": [{"individual_id": person["id"], "intent_id": person["intent_id"],
                                           "profile": store.accepted(person["id"], "profile"),
                                           "source-art": store.accepted(person["id"], "source-art")}
                                          for person in store.list_individuals()]}
        finally:
            store.close()
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
