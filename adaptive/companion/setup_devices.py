"""Device data used only after a native setup action; no emulator frame work."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys

from .settings import SettingsError

TIMEZONES = tuple(json.loads((Path(__file__).resolve().parents[1] / "data/helix_timezones.json").read_text())["zones"])
assert len(TIMEZONES) == 599 and TIMEZONES[:2] == (None, "UTC") and len(set(TIMEZONES)) == len(TIMEZONES)


def timezone_index(preferences):
    if preferences["timezone"]["mode"] == "auto":
        return 0
    try:
        return TIMEZONES.index(preferences["timezone"]["iana"])
    except ValueError:
        return 65535


async def copied_key():
    """Read only on confirmed IMPORT_COPIED_KEY; do not log or retain clipboard."""
    if sys.platform != "darwin":
        raise SettingsError("Device clipboard unavailable.")
    process = await asyncio.create_subprocess_exec("/usr/bin/pbpaste", "-Prefer", "txt",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=8192,
        env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"})
    try:
        try:
            await asyncio.wait_for(process.stdout.readexactly(4097), 2)
        except asyncio.IncompleteReadError as short:
            data = short.partial
        else:
            raise SettingsError("Copied key exceeds the supported length.")
        if await asyncio.wait_for(process.wait(), 2) != 0:
            raise SettingsError("Device clipboard unavailable.")
        try:
            return data.decode("ascii").strip()
        except UnicodeError:
            raise SettingsError("Copy a supported provider key before importing.") from None
    except TimeoutError:
        raise SettingsError("Device clipboard unavailable.") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
