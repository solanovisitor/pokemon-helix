"""Rehash exactly a recorded file manifest without inspecting file contents.

The output hash manifest retains exactly the input paths, never a refreshed glob.
A separate report records comparison results and the preserved game revision.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PINNED_GAME_REVISION = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expected-count", type=int, required=True)
    args = parser.parse_args()
    before_path = args.before.resolve()
    expected = json.loads(before_path.read_text())
    if not isinstance(expected, dict) or len(expected) != args.expected_count:
        raise ValueError("Protected manifest count differs from expected count")
    protected: dict[str, Path] = {}
    for name, sha256 in expected.items():
        if not isinstance(name, str) or not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("Invalid protected manifest entry")
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError("Protected file must remain inside this repository")
        protected[name] = path
    forbidden = set(protected.values()) | {before_path}
    outputs = [args.after.resolve(), args.report.resolve()]
    if len(set(outputs)) != 2 or any(path in forbidden for path in outputs):
        raise ValueError("Verification outputs must not overwrite the baseline or a protected file")
    actual: dict[str, str | None] = {}
    missing = []
    changed = []
    for name, path in protected.items():
        if not path.is_file():
            actual[name] = None
            missing.append(name)
            continue
        actual[name] = digest(path)
        if actual[name] != expected[name]:
            changed.append(name)
    revision = subprocess.check_output(["git", "-C", str(ROOT / "game"), "rev-parse", "HEAD"], text=True).strip()
    report = {
        "schema_version": 1,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "before_manifest": str(before_path.relative_to(ROOT)),
        "before_manifest_sha256": digest(before_path),
        "after_manifest": str(outputs[0].relative_to(ROOT)),
        "checked_count": len(expected),
        "unchanged_count": len(expected) - len(changed) - len(missing),
        "changed": changed,
        "missing": missing,
        "same_recorded_paths_only": set(actual) == set(expected),
        "game_revision": revision,
        "expected_game_revision": PINNED_GAME_REVISION,
        "game_revision_preserved": revision == PINNED_GAME_REVISION,
        "passed": not changed and not missing and revision == PINNED_GAME_REVISION,
    }
    for path, data in ((outputs[0], actual), (outputs[1], report)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: report[key] for key in ("passed", "checked_count", "unchanged_count", "changed", "missing", "game_revision_preserved")}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
