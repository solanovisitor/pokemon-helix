"""Open only the hash-verified upstream baseline, preserving its existing save."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

from hack_common import BASELINE, ROOT, preserve_baseline, verified_copy


def main() -> None:
    app = Path(os.environ.get("MGBA_APP", "/Applications/mGBA.app"))
    if not app.joinpath("Contents/MacOS/mGBA").is_file():
        raise RuntimeError(f"mGBA missing at {app}; install with brew install --cask mgba-app.")
    manifest = preserve_baseline()
    rom = ROOT / ".local/play/emerald-baseline.gba"
    verified_copy(BASELINE / "pokeemerald.gba", rom, manifest["artifacts"]["pokeemerald.gba"]["sha256"])
    print(f"Opening verified baseline {rom}\nSaves remain in {rom.parent}", flush=True)
    subprocess.run(["open", "-a", str(app), str(rom)], check=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from error
