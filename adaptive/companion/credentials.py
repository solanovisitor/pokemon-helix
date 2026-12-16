"""Optional, exact-item Helix BYOK storage. No provider calls or implicit lookup.

The macOS helper must be built explicitly. Its stdout is a private captured pipe;
only resolve() may return a credential, in memory, to a selected live adapter.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Protocol

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HELPER = ROOT / ".local/helix-tools/helix-keychain"
HELPER_IDENTIFIER = "org.pokemon-helix.local.keychain-helper"
PROVIDERS = ("openrouter", "elevenlabs")
STATES = ("present", "absent", "unavailable")


class CredentialError(RuntimeError):
    """Fixed messages only; never include a key, backend output or OS error."""


class CredentialBackend(Protocol):
    def request(self, operation: str, namespace: str, provider: str, *, key: str | None = None) -> dict: ...


def _key(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 4096 or any(not 33 <= ord(c) <= 126 for c in value):
        raise CredentialError("Enter a nonempty provider key with at most 4096 printable characters and no whitespace.")
    return value


def _object(pairs):
    value = {}
    for name, field in pairs:
        if name in value:
            raise CredentialError("Credential storage is unavailable.")
        value[name] = field
    return value


class MacOSKeychainBackend:
    def __init__(self, helper: str | Path = DEFAULT_HELPER):
        self.helper = Path(helper)

    def request(self, operation: str, namespace: str, provider: str, *, key: str | None = None) -> dict:
        if sys.platform != "darwin" or not self.helper.is_file() or not os.access(self.helper, os.X_OK):
            return {"state": "unavailable"}
        payload = {"version": 1, "operation": operation, "namespace": namespace, "provider": provider}
        if key is not None:
            payload["key"] = key
        try:
            # No shell, secret argv, inherited provider keys, DYLD injection or stderr forwarding.
            result = subprocess.run([str(self.helper)], input=json.dumps(payload).encode(),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False,
                env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"})
            if result.returncode or len(result.stdout) > 32768:
                return {"state": "unavailable"}
            return json.loads(result.stdout, object_pairs_hook=_object)
        except (OSError, ValueError, CredentialError, subprocess.SubprocessError):
            # Timeout output and all raw OS/helper messages can contain credentials.
            return {"state": "unavailable"}


class CredentialStore:
    """Only two exact names under a path-derived namespace, never a vault search.

    The namespace path is an identity input, not a file to open/create. Moving a
    play directory selects a different namespace; no keys are copied implicitly.
    """
    def __init__(self, path_namespace: str | Path, *, backend: CredentialBackend | None = None,
                 helper: str | Path = DEFAULT_HELPER):
        path = Path(path_namespace).absolute().resolve(strict=False)
        self.namespace = hashlib.sha256(b"pokemon-helix-local-byok-v1\0" + os.fsencode(path)).hexdigest()
        self.backend = backend if backend is not None else MacOSKeychainBackend(helper)

    def _request(self, operation: str, provider: str, *, key: str | None = None) -> dict:
        if provider not in PROVIDERS:
            raise CredentialError("Unsupported credential provider.")
        try:
            result = self.backend.request(operation, self.namespace, provider, key=key)
            if not isinstance(result, dict) or result.get("state") not in STATES:
                raise ValueError
            fields = {"state", "key"} if operation == "resolve" and result["state"] == "present" else {"state"}
            if set(result) != fields:
                raise ValueError
            if "key" in result:
                _key(result["key"])
            return result
        except Exception:
            raise CredentialError("Credential storage is unavailable; no fallback credential was selected.") from None

    def status(self) -> dict[str, str]:
        result = {}
        for provider in PROVIDERS:
            try:
                result[provider] = self._request("status", provider)["state"]
            except CredentialError:
                result[provider] = "unavailable"
        return result

    def set(self, provider: str, key: str) -> str:
        result = self._request("set", provider, key=_key(key))
        if result["state"] != "present":
            raise CredentialError("Could not store the provider key. Refresh its state before retrying.")
        return "present"

    def remove(self, provider: str) -> str:
        result = self._request("remove", provider)
        if result["state"] != "absent":
            raise CredentialError("Could not remove the provider key. Refresh its state before retrying.")
        return "absent"

    def resolve(self, provider: str) -> str:
        result = self._request("resolve", provider)
        if result["state"] != "present":
            raise CredentialError("The selected provider key is not available for this explicit operation.")
        return result["key"]


def resolve_runtime_key(settings, provider: str, *, environ=None, store: CredentialStore | None = None) -> str:
    """Read only for an explicit, consented live adapter; supplied env wins.

    This neither tests a provider nor starts an operation. Callers must also gate
    cached live adapters after a credential change in the current runtime.
    """
    names = {"openrouter": "OPENROUTER_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
    if provider not in names:
        raise CredentialError("Unsupported credential provider.")
    settings.require_runtime(mode="openrouter" if provider == "openrouter" else "fixture",
                             voice_mode="live" if provider == "elevenlabs" else "off")
    environ = os.environ if environ is None else environ
    explicit = environ.get(names[provider], "")
    if explicit:
        return _key(explicit)
    selected = store if store is not None else CredentialStore(settings.path.parent)
    return selected.resolve(provider)


def build_helper(output: str | Path = DEFAULT_HELPER) -> Path:
    """Explicit developer setup only; never invoked by store construction or status."""
    if sys.platform != "darwin":
        raise CredentialError("The dedicated Keychain helper requires macOS.")
    output = Path(output).absolute()
    temporary = None
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(prefix=".helix-keychain-", dir=output.parent)
        os.close(fd)
        temporary = Path(temporary_name)
        result = subprocess.run(["/usr/bin/xcrun", "swiftc", str(ROOT / "scripts/helix-keychain.swift"),
            "-framework", "Security", "-framework", "Foundation", "-o", str(temporary)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=False,
            env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"})
        if result.returncode:
            raise CredentialError("Keychain helper compilation failed; the previous helper was preserved.")
        signed = subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--identifier", HELPER_IDENTIFIER, str(temporary)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False,
            env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"})
        if signed.returncode:
            raise CredentialError("Keychain helper signing failed; the previous helper was preserved.")
        temporary.chmod(0o700)
        os.replace(temporary, output)
        return output
    except (OSError, subprocess.SubprocessError):
        raise CredentialError("Keychain helper compilation is unavailable; the previous helper was preserved.") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Explicitly build the optional macOS Helix Keychain helper; no vault items are accessed.")
    parser.add_argument("--build-helper", action="store_true", required=True)
    args = parser.parse_args()
    try:
        if args.build_helper:
            build_helper()
            print("Optional Helix Keychain helper built. No provider key was read or stored.")
    except CredentialError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
