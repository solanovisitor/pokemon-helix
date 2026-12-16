"""Report the local authored-game workflow without launching or changing it."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from hack_common import ARTIFACTS, BASELINE, ROOT, TOOLCHAIN, build_environment, digest, output, source_identity


def main() -> int:
    failed = False
    try:
        env = build_environment()
        print(output("arm-none-eabi-gcc", "--version", env=env).splitlines()[0])
        print(f"ARM archive: SHA256 verified; toolchain {TOOLCHAIN}")
        print(f"Python: {sys.version.split()[0]}")
        print(f"libpng: {output('pkg-config', '--modversion', 'libpng')}")
        identity = source_identity()
        print(f"Game revision: {identity['game_revision']} ({'authored changes present' if identity['source_dirty'] else 'clean'})")
        print(f"Source identity: {identity['source_identity_sha256']}")
    except (RuntimeError, OSError) as error:
        print(f"Build prerequisites: {error}")
        failed = True
    app = Path(os.environ.get("MGBA_APP", "/Applications/mGBA.app"))
    executable = app / "Contents/MacOS/mGBA"
    if executable.is_file():
        print(output(str(executable), "--version"))
        print("Lua: desktop scripting; load the generated bootstrap through Tools → Scripting.")
        print("Live TCP/ROM checks: established by make e2e, not this prerequisite check.")
    else:
        print(f"mGBA missing: {executable}")
        failed = True
    if (BASELINE / "build.json").is_file():
        baseline = json.loads((BASELINE / "build.json").read_text())
        retained = all((BASELINE / name).is_file() and digest(BASELINE / name) == artifact["sha256"]
                       for name, artifact in baseline["artifacts"].items())
        print(f"Preserved baseline ROM/ELF: {'SHA256 verified' if retained else 'identity mismatch'}")
        failed |= not retained
    else:
        print("Preserved baseline: not copied yet; build-hack will retain the verified upstream artifacts first.")
    if (ARTIFACTS / "build.json").is_file():
        manifest = json.loads((ARTIFACTS / "build.json").read_text())
        valid = manifest.get("exit_code") == 0 and all(Path(artifact["path"]).is_file() and digest(Path(artifact["path"])) == artifact["sha256"]
                                                        for artifact in manifest.get("artifacts", {}).values())
        print(f"Hack ROM/ELF: {'SHA256 verified' if valid else 'latest build failed or artifacts differ'}")
        if valid:
            print(f"Mailbox: {manifest.get('symbols', {}).get('gAiBridgeMailbox', 'missing')}")
    else:
        print("Hack ROM/ELF: not built; run make build-hack.")
    for name in ("companion/__main__.py", "bridge/bridge.lua"):
        present = (ROOT / name).is_file()
        print(f"{name}: {'present' if present else 'missing'}")
        failed |= not present
    print("Default mode: fixture, no API key. Live mode requires explicit OpenRouter key and model.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
