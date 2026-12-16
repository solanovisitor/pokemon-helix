"""Prepare one copied native-offline save and add the read-only science observer."""
from pathlib import Path
import argparse
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--emulation-speed", choices=(1, 2), type=int, default=2)
    args = parser.parse_args()
    report = json.loads((args.build_dir / "build.json").read_bytes())
    if "science" not in report:
        raise ValueError("Select an exact science build")
    result = subprocess.check_output([sys.executable, str(ROOT / "scripts/prepare-e2e.py"),
        "--native-offline", "--emulation-speed", str(args.emulation_speed), "--build-dir", str(args.build_dir),
        "--seed", str(args.seed)], text=True)
    run = Path(next(line.split("=", 1)[1] for line in result.splitlines() if line.startswith("E2E_DIR=")))
    symbols = report["symbols"]
    with (run / "bridge-bootstrap.lua").open("a") as stream:
        stream.write("E2E.science={save=%d,layout=%d,view=%d}\n" % (
            symbols["gSaveBlock3Ptr"], symbols["gHelixScienceSaveLayout"], symbols["gHelixScienceView"]))
        if "gHelixExhibitionView" in symbols:
            stream.write("E2E.science.exhibition=%d; E2E.science.objects=%d; E2E.science.object_layout=%d\n" % (
                symbols["gHelixExhibitionView"], symbols["gObjectEvents"], symbols["gHelixExhibitionObjectLayout"]))
        stream.write("dofile(" + json.dumps(str(ROOT / "scripts/science-e2e-observer.lua")) + ")\n")
    print(result)


if __name__ == "__main__":
    main()
