#!/usr/bin/env python3
"""Validate/resume a fixture region and export immutable native map inputs.

This command never edits the installed game, invokes providers, admits Pokemon,
or claims that generated maps have been played. --check-native compares the
fixture's exact deterministic output against the currently installed inputs.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.genesis_package import verify_genesis_package
from genetics.region_package import RegionQueue, export_region, require, validate, verify_native, verify_predecessor_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--helix-package", type=Path, default=ROOT / "artifacts/helix-coral/package-v11")
    parser.add_argument("--predecessor-package", type=Path, default=ROOT / "artifacts/helix-region/package-v3")
    parser.add_argument("--max-workers", type=int, default=4)
    parser.add_argument("--check-native", action="store_true")
    args = parser.parse_args()
    raw = args.fixture.read_bytes()
    require(len(raw) <= 1024 * 1024, "Region fixture exceeds 1 MiB")
    fixture = json.loads(raw)
    validate(fixture)
    manifest = verify_genesis_package(args.helix_package)
    require(fixture["package_sha256"] == manifest["package_sha256"], "Region changed accepted resident content")
    predecessor = verify_predecessor_package(args.predecessor_package) if fixture["schema_version"] == 2 else None
    # An explicitly requested installation check is a prerequisite to publishing
    # immutable output, not a post-publication diagnostic.
    native_result = verify_native(fixture, ROOT / "game") if args.check_native else None
    queue = RegionQueue(args.queue, max_workers=args.max_workers)
    try:
        plan = queue.plan_region(fixture)
        completed = queue.run_fixture()
        for identity in plan["job_ids"].values():
            row = queue.db.execute("SELECT * FROM jobs WHERE id=?", (identity,)).fetchone()
            require(row["status"] == "complete", "Region still has unfinished/fenced jobs")
            queue._verify_result(row, row["result_sha256"])
        package = export_region(fixture, args.output)
        result = {"package": str(args.output.resolve()), "package_sha256": package["package_sha256"],
                  "content_sha256": plan["content_sha256"], "planned_jobs": len(plan["job_ids"]),
                  "completed_this_run": completed, "queue": queue.summary(), "mode": "fixture_offline",
                  "inference_requests": 0, "native_installation": "not_performed",
                  "gameplay_acceptance": "requires_separate_compiled_mgba_evidence"}
        if args.check_native:
            result["installed_native_inputs"] = native_result
        if predecessor is not None:
            result["predecessor_verification"] = predecessor
        print(json.dumps(result, indent=2, sort_keys=True))
    finally:
        queue.close()


if __name__ == "__main__":
    main()
