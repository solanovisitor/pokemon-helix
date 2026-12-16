"""Prepare a separately identified mGBA copy for reproducible macOS UI selection."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import struct
import tempfile

from hack_common import ROOT, digest, write_json

APP_SUFFIX = os.environ.get("MGBA_E2E_APP_SUFFIX", "")
if APP_SUFFIX and not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", APP_SUFFIX):
    raise ValueError("MGBA_E2E_APP_SUFFIX must be a short lowercase app identifier")
BUNDLE_ID = "local.gba-ai-bridge.mgba" + ("." + APP_SUFFIX if APP_SUFFIX else "")
TARGET = ROOT / ".local" / ("mGBA-Hack" + ("-" + APP_SUFFIX if APP_SUFFIX else "") + ".app")


def run(*command: str) -> None:
    subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def unsigned_executable_digest(executable: Path) -> str:
    # Signature bytes change during ad-hoc signing. Compare executable content on
    # temporary copies with signatures removed; neither installed app is modified.
    with tempfile.TemporaryDirectory(prefix="gba-ai-executable-") as temporary:
        architectures = subprocess.check_output(["lipo", "-archs", str(executable)], text=True).split()
        identities = {}
        for architecture in sorted(architectures):
            copy = Path(temporary) / architecture
            if len(architectures) > 1:
                run("lipo", str(executable), "-thin", architecture, "-output", str(copy))
            else:
                shutil.copy2(executable, copy)
            run("codesign", "--remove-signature", str(copy))
            content = bytearray(copy.read_bytes())
            if struct.unpack_from("<I", content)[0] != 0xFEEDFACF:
                raise RuntimeError(f"Unsupported mGBA Mach-O architecture: {architecture}")
            # Removing a signature leaves __LINKEDIT's previous virtual allocation
            # size intact. Ignore that reserved size; all executable/file bytes,
            # segment addresses, and actual section lengths remain compared.
            commands = struct.unpack_from("<I", content, 16)[0]
            offset = 32
            for _ in range(commands):
                command, size = struct.unpack_from("<II", content, offset)
                if command == 0x19 and bytes(content[offset + 8:offset + 24]).rstrip(b"\0") == b"__LINKEDIT":
                    struct.pack_into("<Q", content, offset + 32, 0)
                offset += size
            identities[architecture] = sha256(content).hexdigest()
        return sha256(json.dumps(identities, sort_keys=True).encode()).hexdigest()


def prepare() -> Path:
    source = Path(os.environ.get("MGBA_SOURCE_APP", "/Applications/mGBA.app")).resolve()
    source_executable = source / "Contents/MacOS/mGBA"
    if not source_executable.is_file():
        raise RuntimeError(f"mGBA source missing: {source}; install brew install --cask mgba-app.")
    if source == TARGET.resolve():
        raise RuntimeError("MGBA_SOURCE_APP must point to the original mGBA app, not its project copy.")
    source_sha = digest(source_executable)
    source_content_sha = unsigned_executable_digest(source_executable)
    target_executable = TARGET / "Contents/MacOS/mGBA"
    reused = TARGET.exists()
    if reused:
        with (TARGET / "Contents/Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
        if info.get("CFBundleIdentifier") != BUNDLE_ID or unsigned_executable_digest(target_executable) != source_content_sha:
            raise RuntimeError(f"Existing {TARGET} differs from the original executable or expected app ID. Stop its sessions and move that copy aside before retrying.")
        run("codesign", "--verify", "--deep", "--strict", str(TARGET))
    else:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".mgba-app-", dir=TARGET.parent) as temporary:
            staging = Path(temporary) / TARGET.name
            shutil.copytree(source, staging, symlinks=True)
            info_path = staging / "Contents/Info.plist"
            with info_path.open("rb") as stream:
                info = plistlib.load(stream)
            app_name = "mGBA Hack" + (" " + APP_SUFFIX if APP_SUFFIX else "")
            info.update(CFBundleIdentifier=BUNDLE_ID, CFBundleName=app_name, CFBundleDisplayName=app_name)
            with info_path.open("wb") as stream:
                plistlib.dump(info, stream)
            run("codesign", "--force", "--deep", "--sign", "-", str(staging))
            run("codesign", "--verify", "--deep", "--strict", str(staging))
            if unsigned_executable_digest(staging / "Contents/MacOS/mGBA") != source_content_sha:
                raise RuntimeError("Copied mGBA executable content changed beyond its signature; copy was not installed.")
            staging.rename(TARGET)
    if digest(source_executable) != source_sha:
        raise RuntimeError("Original mGBA executable changed during preparation; retry after the application update finishes.")
    write_json(ROOT / ".local" / ("e2e-app" + ("-" + APP_SUFFIX if APP_SUFFIX else "") + ".json"), {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(), "source_app": str(source),
        "source_executable_sha256": source_sha, "unsigned_executable_sha256": source_content_sha,
        "copied_app": str(TARGET), "copied_executable_sha256": digest(target_executable),
        "bundle_id": BUNDLE_ID, "ad_hoc_signature_verified": True, "reused_existing_copy": reused,
    })
    return TARGET


if __name__ == "__main__":
    try:
        target = prepare()
        print(f"Prepared {target}\nApp identifier: {BUNDLE_ID}\n"
              f"Launch tests with MGBA_APP='{target}' make e2e. Original mGBA was not modified.")
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr.decode(errors="replace").strip()) from error
    except (RuntimeError, OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
