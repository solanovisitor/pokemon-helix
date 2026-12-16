"""Native macOS microphone permission, separate from capture and provider calls.

Constructing this adapter never builds a helper or accesses a device. Call status()
or request() from a worker; only an explicit player action may call request().
Neither operation records, enumerates devices, sends audio or persists a grant.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HELPER = ROOT / ".local/helix-tools/HelixMicrophone.app"
HELPER_IDENTIFIER = "org.pokemon-helix.local.microphone.v1"
HELPER_EXECUTABLE = "helix-microphone"
STATES = frozenset({"permission_required", "observed", "denied", "unavailable"})
PROCESS_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}


class PermissionHelperError(RuntimeError):
    """Fixed developer-setup errors, without raw subprocess output."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate response field")
        result[key] = value
    return result


class MicrophonePermission:
    def __init__(self, helper: str | Path = DEFAULT_HELPER):
        self.helper = Path(helper)
        self._request_lock = threading.Lock()
        self._process_lock = threading.Lock()
        self._processes: set[subprocess.Popen] = set()
        self._generation = 0

    def _invoke(self, operation: str) -> str:
        with self._process_lock:
            generation = self._generation
        executable = self.helper / "Contents/MacOS" / HELPER_EXECUTABLE
        if sys.platform != "darwin" or not executable.is_file() or not os.access(executable, os.X_OK):
            return "unavailable"
        try:
            # A bare executable without its usage description must never request TCC.
            info = plistlib.loads((self.helper / "Contents/Info.plist").read_bytes())
            if (not isinstance(info, dict) or info.get("CFBundleIdentifier") != HELPER_IDENTIFIER
                    or info.get("CFBundleExecutable") != HELPER_EXECUTABLE
                    or not isinstance(info.get("NSMicrophoneUsageDescription"), str)
                    or not info["NSMicrophoneUsageDescription"].strip()):
                return "unavailable"
            # Register a child under the same lock as cancellation, so close/off
            # cannot miss a process spawned just after its cancellation snapshot.
            with self._process_lock:
                if generation != self._generation:
                    return "unavailable"
                process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=PROCESS_ENV)
                self._processes.add(process)
            try:
                try:
                    stdout, _ = process.communicate(
                        input=json.dumps({"version": 1, "operation": operation}).encode(),
                        timeout=60 if operation == "request" else 3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                    return "unavailable"
            finally:
                # Reap a child even when pipe handling fails. Never leave a
                # permission helper behind after an unavailable result.
                if process.poll() is None:
                    try:
                        process.kill()
                        process.communicate(timeout=2)
                    except (OSError, subprocess.SubprocessError):
                        pass
                with self._process_lock:
                    self._processes.discard(process)
            with self._process_lock:
                if generation != self._generation:
                    return "unavailable"
            if process.returncode or len(stdout) > 512:
                return "unavailable"
            response = json.loads(stdout, object_pairs_hook=_unique_object)
            if (not isinstance(response, dict) or set(response) != {"state"}
                    or not isinstance(response["state"], str) or response["state"] not in STATES):
                return "unavailable"
            return response["state"]
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            # Timeouts/OS errors are uncertain, never evidence of authorization.
            return "unavailable"

    def status(self) -> str:
        """Read the dedicated helper's current authorization; never prompt or capture."""
        return self._invoke("status")

    def cancel(self) -> None:
        """Stop only owned pending helper children and invalidate their results.

        This does not change macOS permission already granted or denied. No
        asynchronous worker must remain waiting for a dismissed game action.
        """
        with self._process_lock:
            self._generation += 1
            for process in tuple(self._processes):
                try:
                    process.kill()
                except OSError:
                    pass  # Already exited; its eventual result is still invalid.

    def request(self) -> str:
        """Prompt only after explicit in-game action. Wait at most 60s in a worker.

        Duplicate simultaneous requests are unavailable rather than launching
        multiple dialogs. The caller must ignore results after consent/session
        changes. A later status() may observe the OS decision; no grant is cached.
        """
        if not self._request_lock.acquire(blocking=False):
            return "unavailable"
        try:
            return self._invoke("request")
        finally:
            self._request_lock.release()


def build_helper(output: str | Path = DEFAULT_HELPER) -> Path:
    """Explicit local-development build/sign only; does not execute the helper.

    Existing bundles are preserved. Select a new output path for a rebuild;
    ad-hoc signatures do not promise retained OS permission across versions.
    """
    if sys.platform != "darwin":
        raise PermissionHelperError("The native microphone helper requires macOS.")
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise PermissionHelperError("The microphone helper already exists. Choose a new output path to preserve it.")
    if output.suffix != ".app":
        raise PermissionHelperError("The microphone helper output must be an app bundle.")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".helix-microphone-", dir=output.parent) as temporary:
            bundle = Path(temporary) / output.name
            executable = bundle / "Contents/MacOS" / HELPER_EXECUTABLE
            executable.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / "scripts/helix-microphone.plist", bundle / "Contents/Info.plist")
            commands = [
                ["/usr/bin/xcrun", "swiftc", str(ROOT / "scripts/helix-microphone.swift"),
                 "-framework", "AVFoundation", "-framework", "Foundation", "-o", str(executable)],
                ["/usr/bin/codesign", "--force", "--sign", "-", "--identifier", HELPER_IDENTIFIER,
                 "--options", "runtime", "--entitlements", str(ROOT / "scripts/helix-microphone-entitlements.plist"), str(bundle)],
                ["/usr/bin/codesign", "--verify", "--strict", str(bundle)],
            ]
            for index, command in enumerate(commands):
                result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=60 if index == 0 else 10, check=False, env=PROCESS_ENV)
                if result.returncode:
                    raise PermissionHelperError("Microphone helper build or signature verification failed; no helper was installed.")
            executable.chmod(0o700)
            # Rename publishes a complete signed bundle; no partially built output.
            bundle.rename(output)
        return output
    except (OSError, subprocess.SubprocessError):
        raise PermissionHelperError("Microphone helper build is unavailable; no permission was requested.") from None


def main():
    parser = argparse.ArgumentParser(description="Explicitly build the local macOS microphone permission helper. No capture or permission request.")
    parser.add_argument("--build-helper", action="store_true", required=True)
    parser.add_argument("--output", type=Path, default=DEFAULT_HELPER)
    args = parser.parse_args()
    try:
        build_helper(args.output)
        print("Native microphone permission helper built and signed for local development. No microphone was accessed or permission requested.")
    except PermissionHelperError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
