"""Explicit live vision/text profiles for the four registered experimental individuals."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.expression import ExpressionProfile, generate_expression, save_expression


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--role", choices=("parent_a", "parent_b", "child_a", "child_b"))
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("selected_key", ROOT / "scripts/play-live-from-env.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    key = module.read_openrouter_key(args.env_file)
    experiment = json.loads((ROOT / "assets/identity/lineage/working-experiment.json").read_text())
    manifest = json.loads((ROOT / "assets/identity/lineage/manifest.json").read_text())
    renders = {render["individual_id"]: render for render in manifest["renders"]}

    def profile_path(identity):
        return ROOT / "assets/identity/lineage" / identity / "expression.json"

    def image_ref(identity):
        render = renders[identity]
        if render["status"] not in {"completed", "indexed_candidate_not_integrated"}:
            raise ValueError("A required individual image has not been generated")
        field = "source_image"
        path = ROOT / render[field]
        if path.stat().st_size > 2 * 1024 * 1024:
            field = "game_candidate_image"
            path = ROOT / render[field]
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        if checksum != render[field + "_sha256"]:
            raise ValueError("A registered individual image changed")
        return {"individual_id": identity, "asset_path": str(path), "asset_sha256": checksum}

    def generate(job):
        identity = job["individual_id"]
        path = profile_path(identity)
        if path.exists():
            profile = ExpressionProfile.model_validate_json(path.read_text())
            if profile.individual_id != identity or profile.provenance.genome_sha256 != job["context"]["individual"]["genome_sha256"]:
                raise ValueError("Existing profile belongs to another individual/genome")
            print(f"Retained existing profile: {identity}", flush=True)
            return
        parents = job["context"]["individual"]["parents"] or []
        options = {
            "parent_profiles": [ExpressionProfile.model_validate_json(profile_path(parent).read_text()) for parent in parents],
            "parent_images": [image_ref(parent) for parent in parents],
        }
        if not parents:
            options["individual_image"] = image_ref(identity)
        profile = generate_expression(job, key=key, model=args.model, timeout=30, **options)
        save_expression(profile, path)
        print(json.dumps({"individual_id": identity, "mode": profile.provenance.mode, "profile": str(path)}), flush=True)

    # Parents must finish before child profiles; siblings may run independently.
    jobs = experiment["generation_requests"]
    for group in (jobs[:2], jobs[2:]):
        selected = [job for job in group if args.role is None or job["role"] == args.role]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(generate, selected))


if __name__ == "__main__":
    main()
