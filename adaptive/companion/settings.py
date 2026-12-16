"""Local host preferences, separate from trainer profiles, accounts and ROM saves.

Reading absent preferences is a read-only migration for older play directories.
Selecting online access never establishes connectivity or starts a provider.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class SettingsError(RuntimeError):
    """Safe, fixed diagnostics: never include arbitrary configuration contents."""


def checked_timezone(value: object) -> str:
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_+/-]{1,100}", value)
            or value.startswith("/") or ".." in value.split("/")):
        raise SettingsError("Select a valid IANA timezone, for example America/Sao_Paulo.")
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise SettingsError("Select an installed IANA timezone, for example America/Sao_Paulo.") from None
    return value


def detected_timezone(*, environ=None, localtime: Path = Path("/etc/localtime")) -> tuple[str, str]:
    """Use only named OS timezone sources; a fixed UTC offset is not an IANA zone."""
    environ = os.environ if environ is None else environ
    candidate = environ.get("TZ", "")
    if candidate:
        try:
            return checked_timezone(candidate.removeprefix(":")), "environment"
        except SettingsError:
            pass
    try:
        resolved = str(localtime.resolve(strict=True))
        if "/zoneinfo/" in resolved:
            return checked_timezone(resolved.split("/zoneinfo/", 1)[1]), "system"
    except (OSError, SettingsError):
        pass
    return "UTC", "fallback"


def defaults() -> dict:
    return {"connectivity": "offline", "account": "local", "voice_enabled": False,
            "microphone": "disabled", "timezone": {"mode": "auto", "iana": None}, "language": "en-US"}


def checked_preferences(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != set(defaults()):
        raise SettingsError("Unsupported settings fields; profiles and credentials do not belong here.")
    if value["connectivity"] not in ("offline", "ask") or value["account"] != "local":
        raise SettingsError("Select offline or ask; online accounts have no configured backend.")
    if type(value["voice_enabled"]) is not bool or value["microphone"] not in ("disabled", "ask"):
        raise SettingsError("Voice consent must be boolean; microphone permission is disabled or ask.")
    if value["language"] not in ("en-US", "pt-BR"):
        raise SettingsError("Select English (en-US) or Brazilian Portuguese (pt-BR).")
    clock = value["timezone"]
    if not isinstance(clock, dict) or set(clock) != {"mode", "iana"}:
        raise SettingsError("Timezone needs mode and IANA selection.")
    if clock["mode"] == "manual":
        checked_timezone(clock["iana"])
    elif clock["mode"] != "auto" or clock["iana"] is not None:
        raise SettingsError("Automatic timezone must not contain a manual selection.")
    # Rebuild dictionaries so caller mutations cannot mutate a previously read record.
    return {**value, "timezone": dict(clock)}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SettingsError("Duplicate settings fields are not supported.")
        result[key] = value
    return result


class SettingsStore:
    """Small versioned JSON with atomic, revision-checked local writes.

    No network checks, credential/profile discovery, OS permission manipulation,
    native save reads/writes, account authentication, or clock changes occur here.
    """
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if self.path.suffix != ".json":
            raise SettingsError("Settings must use a separate .json file, never a game save or database.")

    def _read(self) -> tuple[dict, bool]:
        if self.path.is_symlink():
            raise SettingsError("Settings symlinks are not supported.")
        if not self.path.exists():
            return {"schema_version": 1, "revision": 0, "preferences": defaults()}, False
        try:
            if not self.path.is_file() or self.path.stat().st_size > 8192:
                raise SettingsError("Settings must be a regular JSON file no larger than 8 KiB.")
            with self.path.open("r", encoding="utf-8") as source:
                value = json.loads(source.read(8193), object_pairs_hook=_unique_object)
            if not isinstance(value, dict) or set(value) != {"schema_version", "revision", "preferences"}:
                raise SettingsError("Unsupported settings record; existing content was preserved.")
            if type(value["schema_version"]) is not int or value["schema_version"] != 1:
                raise SettingsError("Unsupported settings version; existing content was preserved.")
            if type(value["revision"]) is not int or not 1 <= value["revision"] < 0xffffffff:
                raise SettingsError("Invalid settings revision; existing content was preserved.")
            preferences = value["preferences"]
            # Earlier local settings predate the language choice. Migrate in
            # memory only; no revision bump, disk write or save change on read.
            if isinstance(preferences, dict) and "language" not in preferences:
                preferences = {**preferences, "language": "en-US"}
            value["preferences"] = checked_preferences(preferences)
            return value, True
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
            raise SettingsError("Cannot read valid settings; existing content was preserved.") from None

    def snapshot(self, *, now: datetime | None = None) -> dict:
        record, persisted = self._read()
        prefs = record["preferences"]
        clock = prefs["timezone"]
        name, source = ((clock["iana"], "manual") if clock["mode"] == "manual" else detected_timezone())
        now = datetime.now(timezone.utc) if now is None else now
        if now.tzinfo is None or now.utcoffset() is None:
            raise SettingsError("Timezone display requires an aware datetime.")
        local = now.astimezone(ZoneInfo(name))
        offset = int(local.utcoffset().total_seconds() // 60)
        return {**record, "persisted": persisted, "observed": {
            "connection": "offline" if prefs["connectivity"] == "offline" else "not_checked",
            "online_account": "backend_unconfigured",
            "microphone": "permission_required" if prefs["voice_enabled"] and prefs["microphone"] == "ask" else "disabled",
            "timezone": {"iana": name, "source": source, "utc_offset_minutes": offset,
                         "local_minutes": local.hour * 60 + local.minute},
        }}

    @contextmanager
    def _lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(self.path.name + ".lock")
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError:
            raise SettingsError("Cannot lock local settings.") from None
        try:
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def update(self, changes: dict, *, expected_revision: int) -> dict:
        if not isinstance(changes, dict) or not changes or set(changes) - set(defaults()):
            raise SettingsError("Select at least one supported host preference.")
        if type(expected_revision) is not int or not 0 <= expected_revision < 0xfffffffe:
            raise SettingsError("A current settings revision is required.")
        # Validate changes before creating even the parent/lock file.
        checked_preferences({**defaults(), **changes})
        with self._lock():
            current, _ = self._read()
            if current["revision"] != expected_revision:
                raise SettingsError("Settings changed; refresh before applying this choice.")
            prefs = checked_preferences({**current["preferences"], **changes})
            if prefs == current["preferences"] and current["revision"]:
                return self.snapshot()
            record = {"schema_version": 1, "revision": expected_revision + 1, "preferences": prefs}
            content = json.dumps(record, indent=2, ensure_ascii=True, sort_keys=True) + "\n"
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent,
                        prefix=".helix-settings-", suffix=".tmp", delete=False, encoding="utf-8") as target:
                    temporary = Path(target.name)
                    os.fchmod(target.fileno(), 0o600)
                    target.write(content)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(temporary, self.path)
                directory = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except OSError:
                raise SettingsError("Could not persist settings; refresh before retrying.") from None
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return self.snapshot()

    def require_runtime(self, *, mode: str = "fixture", voice_mode: str = "off") -> dict:
        """Explicit launch is still required; saved consent never selects a live mode."""
        if mode not in ("fixture", "openrouter") or voice_mode not in ("off", "fixture", "live"):
            raise SettingsError("Unsupported runtime mode.")
        snapshot = self.snapshot()
        prefs = snapshot["preferences"]
        if (mode == "openrouter" or voice_mode == "live") and prefs["connectivity"] != "ask":
            raise SettingsError("Internet is off. Use game-setup.py to choose connectivity ask before an explicit live launch.")
        if voice_mode != "off" and not prefs["voice_enabled"]:
            raise SettingsError("Voice is off. Use game-setup.py to enable voice before an explicit voice launch.")
        return snapshot

    def dialogue_language(self, explicit: str | None = None) -> str:
        selected = explicit if explicit is not None else self.snapshot()["preferences"]["language"]
        if selected not in ("en", "en-US", "pt-BR"):
            raise SettingsError("Unsupported dialogue language.")
        return "en" if selected in ("en", "en-US") else "pt-BR"


class ConsentVoiceProviders:
    """Check current consent before and after each optional voice provider call."""
    def __init__(self, settings: SettingsStore, provider, *, mode: str, provider_gate=None):
        if mode not in ("fixture", "live"):
            raise SettingsError("Voice providers require an explicitly selected fixture or live mode.")
        self.settings, self.provider, self.mode = settings, provider, mode
        self.provider_gate = provider_gate

    def _allowed(self, *, microphone: bool = False) -> int:
        if self.mode == "live" and self.provider_gate is not None:
            self.provider_gate()
        snapshot = self.settings.require_runtime(voice_mode=self.mode)
        if microphone and snapshot["preferences"]["microphone"] != "ask":
            raise SettingsError("Microphone is off. Choose ask and grant permission on the device before recording.")
        return snapshot["revision"]

    async def transcribe(self, audio: bytes) -> str:
        revision = self._allowed(microphone=True)
        text = await self.provider.transcribe(audio)
        if self._allowed(microphone=True) != revision:
            raise SettingsError("Voice settings changed during transcription; discarded the result.")
        return text

    async def synthesize(self, text: str) -> bytes:
        revision = self._allowed()
        audio = await self.provider.synthesize(text)
        if self._allowed() != revision:
            raise SettingsError("Voice settings changed during synthesis; discarded the result.")
        return audio
