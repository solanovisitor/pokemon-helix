"""Export/review original Aurora data locally; publish only with explicit destination/visibility."""
from __future__ import annotations
import argparse
import inspect
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.batches import export_dataset, verify_dataset, repair_dataset_viewer


def publish(directory: Path, repo: str, *, private: bool) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", repo):
        raise ValueError("an explicit namespace/repository is required")
    manifest = verify_dataset(directory)
    try:
        from huggingface_hub import HfApi
        from huggingface_hub.errors import RepositoryNotFoundError
    except ImportError as error:
        raise ValueError("Publication needs: uv run --with huggingface_hub python scripts/export-adventure-dataset.py ...") from error
    api = HfApi()
    try:
        info = api.repo_info(repo_id=repo, repo_type="dataset")
        if bool(info.private) != private:
            raise ValueError("existing repository visibility differs; no implicit visibility change")
    except RepositoryNotFoundError:
        parameters = inspect.signature(api.create_repo).parameters
        visibility = {"visibility": "private" if private else "public"} if "visibility" in parameters else {"private": private}
        api.create_repo(repo_id=repo, repo_type="dataset", exist_ok=False, **visibility)
    # Exact allowlist derived from locally reviewed manifest. Never upload the
    # AdventureStore directory, ROM package directory, or arbitrary new files.
    allowed = sorted(manifest["files"]) + ["dataset-manifest.json"]
    result = api.upload_folder(repo_id=repo, repo_type="dataset", folder_path=str(directory),
                               allow_patterns=allowed, commit_message="Retain reviewed original Aurora dataset " + manifest["dataset_sha256"][:12])
    info = api.repo_info(repo_id=repo, repo_type="dataset")
    return {"repo": repo, "url": f"https://huggingface.co/datasets/{repo}", "private": bool(info.private),
            "revision": info.sha, "rows": manifest["rows"], "dataset_sha256": manifest["dataset_sha256"],
            "commit_url": str(getattr(result, "commit_url", ""))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adventure", type=Path, action="append", help="Explicit store; repeat for each selected adventure")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--shard-rows", type=int, default=500)
    parser.add_argument("--allow-fixtures", action="store_true")
    parser.add_argument("--gallery", action="store_true", help="Add compact default gallery plus lossless full metadata Parquet (optional datasets dependency)")
    parser.add_argument("--repair-viewer-from", type=Path, help="Stage a viewer repair from a verified public snapshot; preserve original data")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--publish", action="store_true", help="Explicit external write; otherwise stays entirely local")
    parser.add_argument("--repo")
    visibility = parser.add_mutually_exclusive_group(); visibility.add_argument("--private", action="store_true")
    visibility.add_argument("--public", action="store_true")
    args = parser.parse_args()
    if args.publish and (not args.repo or not (args.private or args.public)):
        parser.error("--publish requires an explicit --repo and --private or --public")
    if args.repair_viewer_from:
        if args.adventure or args.verify_only or args.publish:
            parser.error("--repair-viewer-from is local staging only; publish the reviewed output separately")
        manifest = repair_dataset_viewer(args.repair_viewer_from, args.output, gallery=args.gallery)
    elif args.verify_only: manifest = verify_dataset(args.output)
    else:
        if not args.adventure: parser.error("provide selected --adventure stores or --verify-only")
        manifest = export_dataset(args.adventure, args.output, shard_rows=args.shard_rows, allow_fixtures=args.allow_fixtures, gallery=args.gallery)
    result = {"mode": "local_review", "output": str(args.output.resolve()), "rows": manifest["rows"],
              "adventures": manifest["adventures"], "shards": manifest["shards"], "files": len(manifest["files"]) + 1,
              "bytes": sum(entry["bytes"] for entry in manifest["files"].values()), "dataset_sha256": manifest["dataset_sha256"]}
    if args.publish: result = publish(args.output, args.repo, private=args.private)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try: main()
    except (ValueError, OSError, KeyError) as error: raise SystemExit(str(error)) from error
