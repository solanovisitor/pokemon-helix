"""Verify the adaptive source inventory and synthetic native export.

Only explicit versioned paths are read. No runtime store, credential, accepted
package or fetched engine checkout is inspected. Reports paths, not file data.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ADAPTIVE = ROOT / "adaptive"


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def main():
    bootstrap = module("public_bootstrap", ROOT / "scripts/bootstrap-game.py")
    manifest = bootstrap.load_json(ADAPTIVE / "SOURCE_MANIFEST.json")
    tracked = subprocess.check_output(["git", "ls-files", "-z", "adaptive/"], cwd=ROOT).decode().split("\0")
    actual = {name.removeprefix("adaptive/") for name in tracked
              if name and name != "adaptive/SOURCE_MANIFEST.json"}
    if actual != set(manifest["files"]):
        raise ValueError("Adaptive source inventory differs from versioned paths")
    for name, expected in manifest["files"].items():
        path = bootstrap.safe(ADAPTIVE, name)
        if not path.is_file() or bootstrap.digest(path) != expected:
            raise ValueError("Adaptive source digest mismatch: " + name)
        if any(part in {"game", ".local", ".venv", "artifacts", "__pycache__"}
               for part in Path(name).parts):
            raise ValueError("Runtime material in adaptive inventory: " + name)
    bundle = ADAPTIVE / "native-source"
    native = bootstrap.verify_bundle(bundle)
    if native["bootstrap_sha256"] != bootstrap.digest(ROOT / "scripts/bootstrap-game.py"):
        raise ValueError("Adaptive bootstrap implementation changed")
    fixtures = module("public_fixtures", ROOT / "scripts/check-public-native-fixtures.py")
    fixtures.OVERLAY = bundle / "overlay"
    fixtures.HEADER = fixtures.OVERLAY / "include/constants/helix_public_fixture.h"
    fixtures.check_disabled_packages()
    fixtures.check_source_bindings()
    fixtures.check_placeholder_art()
    if fixtures.HEADER.read_text() != fixtures.render():
        raise ValueError("Adaptive public identities/art binding changed")
    if (ADAPTIVE / "game_agents/public_lore.py").read_bytes() != (ROOT / "game_agents/public_lore.py").read_bytes():
        raise ValueError("Adaptive output policy must use the reviewed synthetic public policy")
    print(f"Adaptive boundary OK: {len(actual)} source files, {len(native['result_files'])} native inputs.")


if __name__ == "__main__":
    main()
