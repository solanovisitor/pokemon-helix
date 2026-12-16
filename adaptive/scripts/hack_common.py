"""Shared local build identity and toolchain helpers (stdlib only)."""

from __future__ import annotations

from hashlib import file_digest, sha256
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
GAME = ROOT / "game"
UPSTREAM_REVISION = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
TOOLCHAIN_NAME = "arm-gnu-toolchain-14.3.rel1-darwin-arm64-arm-none-eabi"
TOOLCHAIN = ROOT / ".local/toolchains" / TOOLCHAIN_NAME
ARCHIVE = ROOT / ".local/toolchains/downloads" / f"{TOOLCHAIN_NAME}.tar.xz"
ARCHIVE_SHA256 = "30f4d08b219190a37cded6aa796f4549504902c53cfc3c7e044a8490b6eba1f7"
BASELINE = ROOT / ".local/baseline"
ARTIFACTS = ROOT / "artifacts/hack"
PLAY = ROOT / ".local/hack"


def output(*args: str, cwd: Path | None = None, env: dict | None = None) -> str:
    return subprocess.check_output(args, cwd=cwd, env=env, text=True).strip()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, value: object) -> None:
    serialized = json.dumps(value, indent=2, sort_keys=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(serialized)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def verified_copy(source: Path, target: Path, expected_sha: str) -> None:
    if not source.is_file() or digest(source) != expected_sha:
        raise RuntimeError(f"Artifact identity mismatch: {source}")
    if target.is_file() and digest(target) == expected_sha:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        shutil.copy2(source, temporary)
        if digest(temporary) != expected_sha:
            raise RuntimeError(f"Artifact changed while copying: {source}")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def preserve_baseline() -> dict:
    """Retain the recorded baseline before game/ output is replaced by a hack."""
    # A failed later baseline build must not invalidate the retained, verified ROM.
    for manifest_path in (BASELINE / "build.json", ROOT / "artifacts/baseline/build.json"):
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text())
            if (manifest.get("game_revision") != UPSTREAM_REVISION
                    or manifest.get("exit_code") != 0 or manifest.get("source_clean") is not True):
                continue
            sources = []
            for filename in ("pokeemerald.gba", "pokeemerald.elf"):
                expected = manifest["artifacts"][filename]["sha256"]
                target = BASELINE / filename
                candidates = [target, GAME / filename]
                if filename.endswith(".gba"):
                    candidates.append(ROOT / ".local/play/emerald-baseline.gba")
                source = next((path for path in candidates if path.is_file() and digest(path) == expected), None)
                if source is None:
                    break
                sources.append((source, target, expected))
            if len(sources) != 2:
                continue
        except (KeyError, ValueError, TypeError):
            continue
        for source, target, expected in sources:
            verified_copy(source, target, expected)
        write_json(BASELINE / "build.json", manifest)
        return manifest
    raise RuntimeError("No successful clean baseline manifest with matching ROM and ELF was found. No artifacts were replaced. Restore the retained artifacts or build pristine upstream in a separate checkout.")


def build_environment() -> dict[str, str]:
    for executable in ("git", "make", "cc", "c++", "pkg-config"):
        if not shutil.which(executable):
            raise RuntimeError(f"Missing {executable}; see docs/baseline.md.")
    if subprocess.run(["pkg-config", "--exists", "libpng"]).returncode:
        raise RuntimeError("Missing libpng; install Homebrew libpng/pkgconf.")
    if not GAME.joinpath(".git").exists():
        raise RuntimeError("Missing game checkout; run git submodule update --init game.")
    if not ARCHIVE.is_file() or not TOOLCHAIN.joinpath("bin/arm-none-eabi-gcc").is_file():
        raise RuntimeError("Missing retained local ARM toolchain; see docs/baseline.md.")
    if digest(ARCHIVE) != ARCHIVE_SHA256:
        raise RuntimeError("Compiler archive SHA256 mismatch; see docs/baseline.md.")
    env = os.environ.copy()
    for key in ("MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "CFLAGS", "CPPFLAGS", "LDFLAGS", "CC", "CXX",
                "DEBUG", "RELEASE", "TEST", "LTO", "COMPARE", "NODEP", "SETUP_PREREQS", "O_LEVEL",
                "BUILD", "GAME_VERSION", "TITLE", "GAME_CODE", "BUILD_NAME", "MAP_VERSION", "FILE_NAME"):
        env.pop(key, None)
    env["PATH"] = str(TOOLCHAIN / "bin") + os.pathsep + env["PATH"]
    return env


def source_identity() -> dict:
    revision = output("git", "rev-parse", "HEAD", cwd=GAME)
    patch = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--"], cwd=GAME)
    untracked = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=GAME)
    files = {name: digest(GAME / name) for name in sorted(untracked.decode().split("\0")) if name and (GAME / name).is_file()}
    identity = {"game_revision": revision, "tracked_patch_sha256": sha256(patch).hexdigest(), "untracked_files": files}
    identity["source_identity_sha256"] = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    identity["source_dirty"] = bool(patch or files)
    return identity
