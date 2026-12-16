"""Explicit offline breeding queue and bounded opt-in expression worker."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.breeding import BreedingError, BreedingStore, read_json
from genetics.expression import ExpressionProfile


def import_lineage(store: BreedingStore, identity: str, root: Path) -> dict:
    """Copy a reviewed, manifest-bound candidate without touching the source family."""
    lineage = root / "assets/identity/lineage"
    # The experiment is larger than the single-job interchange bound.
    report_path = lineage / "working-experiment.json"
    with report_path.open("rb") as source:
        raw = source.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise BreedingError("lineage report exceeds 2 MiB")
    report = json.loads(raw)
    manifest = read_json(lineage / "manifest.json")
    jobs = [j for j in report["generation_requests"] if j["individual_id"] == identity]
    renders = [r for r in manifest["renders"] if r["individual_id"] == identity]
    if len(jobs) != 1 or len(renders) != 1 or jobs[0]["status"] != "completed":
        raise BreedingError("individual requires one completed lineage rendering")
    job, render = jobs[0], renders[0]
    profile = ExpressionProfile.model_validate(read_json(lineage / identity / "expression.json"))
    if (job["context_sha256"] != render["context_sha256"]
            or render.get("expression_profile_id") not in (None, profile.profile_id)
            or profile.provenance.context_sha256 != job["context_sha256"]):
        raise BreedingError("lineage profile and rendering provenance disagree")
    # Founder art predates expression profiles. Those later profiles are bound
    # to the exact original image through their own visual provenance instead.
    if (profile.provenance.individual_image is not None
            and profile.provenance.individual_image.asset_sha256 not in
            (render["source_image_sha256"], render["game_candidate_image_sha256"])):
        raise BreedingError("profile was interpreted from different individual pixels")
    # Source art can exceed vision-input bounds; use the already reviewed indexed
    # candidate, preserving its exact manifest checksum and actual parent pixels.
    image = (root / render["game_candidate_image"]).resolve()
    if not image.is_relative_to(lineage.resolve()):
        raise BreedingError("lineage candidate must remain within its asset directory")
    saved = store.register_parent(job["context"], profile, image,
                                  image_sha256=render["game_candidate_image_sha256"])
    return {"registered_individual": saved, "source": "reviewed_lineage_candidate"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True, help="local durable queue directory")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("import-lineage", help="copy one existing saved profile and artwork")
    command.add_argument("individual")
    command.add_argument("--root", type=Path, default=ROOT)
    command = commands.add_parser("enqueue", help="inherit and save one child without network access")
    command.add_argument("request_key")
    command.add_argument("parent_a")
    command.add_argument("parent_b")
    command.add_argument("--seed", type=int, required=True)
    command.add_argument("--revision-a")
    command.add_argument("--revision-b")
    for name in ("status", "inspect", "recover-expression"):
        command = commands.add_parser(name)
        command.add_argument("request_key")
    command = commands.add_parser("work-expression", help="process one request; fixture is the default")
    command.add_argument("request_key")
    command.add_argument("--live", action="store_true", help="make one paid OpenRouter vision/text request")
    command.add_argument("--model", help="required with --live; key comes only from OPENROUTER_API_KEY")
    command.add_argument("--timeout", type=float, default=20)
    command = commands.add_parser("start-external-expression", help="reserve model authoring in an explicitly named external tool")
    command.add_argument("request_key")
    command.add_argument("--model", required=True)
    command.add_argument("--tool", required=True)
    command = commands.add_parser("accept-external-expression", help="accept that model's authored ExpressionBody JSON")
    command.add_argument("request_key")
    command.add_argument("--attempt", required=True)
    command.add_argument("--body", type=Path, required=True)
    command = commands.add_parser("start-art", help="reserve one external image invocation and print its inputs")
    command.add_argument("request_key")
    command.add_argument("--model", required=True)
    command.add_argument("--tool", required=True)
    command = commands.add_parser("accept-art", help="persist the result of the reserved image invocation once")
    command.add_argument("request_key")
    command.add_argument("--attempt", required=True)
    command.add_argument("--image", type=Path, required=True)
    command = commands.add_parser("retry-unknown", help="operator-audited retry after inspecting an unknown outcome")
    command.add_argument("request_key")
    command.add_argument("--attempt", required=True)
    command.add_argument("--confirm-worker-stopped", action="store_true")
    command.add_argument("--confirm-no-usable-result", action="store_true")
    command.add_argument("--reason", required=True)
    args = parser.parse_args()
    store = BreedingStore(args.store)
    if args.command == "import-lineage":
        result = import_lineage(store, args.individual, args.root)
    elif args.command == "enqueue":
        result = store.enqueue(args.request_key, [args.parent_a, args.parent_b], seed=args.seed,
                               parent_revisions=[args.revision_a, args.revision_b] if args.revision_a or args.revision_b else None)
    elif args.command == "status":
        result = store.status(args.request_key)
    elif args.command == "inspect":
        result = store.inspect(args.request_key)
    elif args.command == "work-expression":
        if not args.live and args.model:
            parser.error("--model requires the explicit --live flag")
        result = store.work_expression(args.request_key, mode="openrouter" if args.live else "fixture",
                                       key=os.environ.get("OPENROUTER_API_KEY") if args.live else None,
                                       model=args.model, timeout=args.timeout)
    elif args.command == "recover-expression":
        result = store.recover_expression(args.request_key)
    elif args.command == "start-external-expression":
        result = store.start_external_expression(args.request_key, model=args.model, tool=args.tool)
    elif args.command == "accept-external-expression":
        result = store.accept_external_expression(args.request_key, attempt_token=args.attempt, body=read_json(args.body))
    elif args.command == "start-art":
        result = store.start_art(args.request_key, model=args.model, tool=args.tool)
    elif args.command == "accept-art":
        result = store.accept_art(args.request_key, attempt_token=args.attempt, image_path=args.image)
    elif args.command == "retry-unknown":
        result = store.retry_unknown(args.request_key, attempt_token=args.attempt,
                                     confirm_worker_stopped=args.confirm_worker_stopped,
                                     confirm_no_usable_result=args.confirm_no_usable_result, reason=args.reason)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except BreedingError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    except (ValueError, OSError, KeyError, TypeError):
        # Keys, provider strings, input JSON and full paths never enter diagnostics.
        print("Breeding operation failed. Inspect the local request status and audit; no automatic retry was made.", file=sys.stderr)
        raise SystemExit(1)
