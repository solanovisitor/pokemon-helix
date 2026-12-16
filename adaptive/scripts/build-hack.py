"""Build the authored game and retain its exact source and symbol identities."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import shlex
import subprocess
import sys
import zlib
from pathlib import Path

from hack_common import ARTIFACTS, GAME, TOOLCHAIN, build_environment, digest, output, preserve_baseline, source_identity, verified_copy, write_json
from helix_generated_title_assets import verify_compiled as verify_generated_title


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--language", choices=("en", "pt-BR"), default="en")
    parser.add_argument("--output-dir", type=Path, default=ARTIFACTS,
                        help="Separate build output for an immutable adventure package")
    args = parser.parse_args()
    artifacts = args.output_dir.resolve()
    env = build_environment()
    preserve_baseline()
    before = source_identity()
    try:
        jobs = int(os.environ.get("HACK_JOBS", "8"))
    except ValueError as error:
        raise RuntimeError("HACK_JOBS must be a positive integer") from error
    if jobs < 1:
        raise RuntimeError("HACK_JOBS must be a positive integer")
    command = ["make", f"-j{jobs}", f"TOOLCHAIN={TOOLCHAIN}", "DINFO=1",
               f"AURORA_LANGUAGE_PT_BR={int(args.language == 'pt-BR')}"]
    artifacts.mkdir(parents=True, exist_ok=True)
    previous = artifacts / "build.json"
    if previous.exists() and json.loads(previous.read_text()).get("language", "en") != args.language:
        args.clean = True  # Make does not track changes to preprocessor flags.
    report = {**before, "started_at_utc": datetime.now(timezone.utc).isoformat(), "command": command,
              "language": args.language,
              "clean_build": args.clean, "compiler_version": output("arm-none-eabi-gcc", "--version", env=env).splitlines()[0],
              "artifacts": {}}
    log_path = artifacts / "build.log"
    print(f"Building authored game; log: {log_path}", flush=True)
    with log_path.open("a") as log:
        log.write(f"\n{report['started_at_utc']} {shlex.join(command)}\n")
        log.flush()
        result = 0
        if args.clean:
            result = subprocess.run(["make", "clean", f"TOOLCHAIN={TOOLCHAIN}"], cwd=GAME, env=env, stdout=log, stderr=log).returncode
        if result == 0:
            result = subprocess.run(command, cwd=GAME, env=env, stdout=log, stderr=log).returncode
    report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["exit_code"] = result
    after = source_identity()
    if after != before:
        report["exit_code"] = result = 1
        report["validation_error"] = "Game source changed during build; rerun after edits finish."
    if result == 0:
        sections = output("arm-none-eabi-readelf", "-S", str(GAME / "pokeemerald.elf"), env=env)
        report["elf_debug_info"] = ".debug_info" in sections
        report["elf_symbol_table"] = ".symtab" in sections
        if not report["elf_debug_info"] or not report["elf_symbol_table"]:
            report["exit_code"] = result = 1
            report["validation_error"] = "ELF is missing debug information or its symbol table."
        else:
            symbols = {}
            nm = output("arm-none-eabi-nm", "--defined-only", "--numeric-sort", str(GAME / "pokeemerald.elf"), env=env)
            for line in nm.splitlines():
                fields = line.split(maxsplit=2)
                if len(fields) == 3:
                    symbols[fields[2]] = int(fields[0], 16)
            report["symbols"] = symbols
            try:
                title = verify_generated_title(GAME.parent, symbols, (GAME / "pokeemerald.gba").read_bytes())
                if title is not None:
                    report["generated_presentation"] = title
            except (ValueError, KeyError, OSError) as error:
                report["exit_code"] = 1
                report["validation_error"] = str(error)
                write_json(artifacts / "build.json", report)
                raise RuntimeError("Generated title does not match its retained source and native assets.") from error
            for filename in ("pokeemerald.gba", "pokeemerald.elf"):
                source = GAME / filename
                target = artifacts / filename
                sha = digest(source)
                verified_copy(source, target, sha)
                report["artifacts"][filename] = {"path": str(target), "sha256": sha, "bytes": target.stat().st_size}
                report["rom_sha256" if filename.endswith(".gba") else "elf_sha256"] = sha
                if filename.endswith(".gba"):
                    report["rom_crc32"] = f"{zlib.crc32(target.read_bytes()):08x}"
    write_json(artifacts / "build.json", report)
    if result:
        print("\n".join(log_path.read_text().splitlines()[-30:]), file=sys.stderr)
        raise RuntimeError(f"Hack build failed; inspect {artifacts / 'build.json'} and build.log.")
    print(f"Built {artifacts / 'pokeemerald.gba'} with matching ELF and symbols.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, KeyError, json.JSONDecodeError) as error:
        raise SystemExit(str(error)) from error
