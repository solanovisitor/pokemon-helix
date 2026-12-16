"""Bounded local setup transport. Preferences are not online authentication."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
import json
import re
import secrets
import time

from .protocol import ProtocolError
from .settings import SettingsError, SettingsStore, _unique_object
from .settings_panel import PAGE
from .setup_devices import TIMEZONES, copied_key, timezone_index


@dataclass(frozen=True)
class SetupRequest:
    session: str
    request: int
    operation: int
    argument: int
    revision: int


def parse_setup(line: bytes) -> SetupRequest:
    if len(line) > 256 or not line.endswith(b"\n") or b"\r" in line:
        raise ProtocolError("invalid setup framing")
    try:
        parts = line[:-1].decode("ascii").split("|")
        if len(parts) != 7 or parts[:2] != ["HLS1", "REQ"]:
            raise ValueError
        if not re.fullmatch(r"[A-Za-z0-9-]{16,96}", parts[2]):
            raise ValueError
        base, generation = parts[2].rsplit("-", 1)
        if not base or not re.fullmatch(r"0|[1-9][0-9]{0,9}", generation) or int(generation) > 0xffffffff:
            raise ValueError
        if any(not re.fullmatch(r"0|[1-9][0-9]{0,9}", value) for value in parts[3:]):
            raise ValueError
        request, operation, argument, revision = map(int, parts[3:])
        if not 1 <= request <= 0xffffffff or not 0 <= revision < 0xffffffff:
            raise ValueError
        maximum = len(TIMEZONES) - 1 if operation == 10 else 1 if operation in (2, 3, 8, 11, 13, 14) else 0
        if not 1 <= operation <= 14 or not 0 <= argument <= maximum:
            raise ValueError
        return SetupRequest(parts[2], request, operation, argument, revision)
    except (UnicodeError, ValueError):
        raise ProtocolError("invalid setup request") from None


class SettingsService:
    def __init__(self, settings: SettingsStore, *, mode="fixture", voice_mode="off", voice=None,
                 credentials=None, microphone=None, clipboard_loader=None):
        self.settings, self.mode, self.voice_mode, self.voice = settings, mode, voice_mode, voice
        if credentials is None:
            from .credentials import CredentialStore
            credentials = CredentialStore(settings.path.parent)
        self.credentials = credentials
        self.credentials_changed = False
        self.credential_status = {"openrouter": "not_checked", "elevenlabs": "not_checked"}
        self.credential_lock = asyncio.Lock()
        if microphone is None:
            from .device_permissions import MicrophonePermission
            microphone = MicrophonePermission()
        self.microphone = microphone
        self.microphone_task = None
        self.closed = False
        self.clipboard_loader = clipboard_loader or copied_key
        self.server = None
        self.port = 0
        self.token = secrets.token_hex(24)
        self.clients = 0
        # High-water marks survive reconnect and cache eviction: old actions never replay.
        self.highest: dict[str, int] = {}
        self.generations: dict[str, int] = {}
        self.seen: OrderedDict[tuple[str, int], tuple[SetupRequest, asyncio.Task]] = OrderedDict()
        self.permission = ("permission_required", 0.0, -1)
        self.permission_sequences: dict[str, int] = {}

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    async def start(self, *, device_panel=False):
        self.closed = False
        # The normal player flow is entirely native. HTTP remains an explicit
        # developer inspection surface, never a required configuration step.
        if device_panel and self.server is None:
            self.server = await asyncio.start_server(self.handle_http, "127.0.0.1", 0, limit=8192)
            self.port = self.server.sockets[0].getsockname()[1]

    async def close(self):
        self.closed = True
        self.permission = ("permission_required", 0.0, -1)
        if hasattr(self.microphone, "cancel"):
            self.microphone.cancel()
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None
        tasks = [task for _, task in self.seen.values() if not task.done()]
        if self.microphone_task and not self.microphone_task.done():
            tasks.append(self.microphone_task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def snapshot(self):
        snapshot = self.settings.snapshot()
        observed = snapshot["observed"]
        observed["providers"] = dict(self.credential_status)
        status, expires, revision = self.permission
        if (observed["microphone"] != "disabled" and expires > time.monotonic()
                and revision == snapshot["revision"]):
            observed["microphone"] = status
        return snapshot

    def require_provider_config(self):
        if self.credentials_changed and (self.mode == "openrouter" or self.voice_mode == "live"):
            raise SettingsError("Provider keys changed. Restart the explicit live session to use the new configuration.")

    def check_microphone(self, *, request=False, generation=None):
        snapshot = self.settings.snapshot()
        if snapshot["observed"]["microphone"] == "disabled":
            return False
        if self.microphone_task and not self.microphone_task.done():
            return True
        revision = snapshot["revision"]
        def call_if_current():
            # The executor may have queued this callback before off/reset/close.
            # Recheck at worker entry, before launching any permission helper.
            latest = self.settings.snapshot()
            if (self.closed or latest["revision"] != revision
                    or latest["observed"]["microphone"] == "disabled"
                    or generation is not None and self.generations.get(generation[0]) != generation[1]):
                return "permission_required"
            return self.microphone.request() if request else self.microphone.status()
        async def observe():
            try:
                result = await asyncio.to_thread(call_if_current)
                if result not in ("permission_required", "observed", "denied", "unavailable"):
                    result = "unavailable"
            except Exception:
                result = "unavailable"
            try:
                current = self.settings.snapshot()
                if (current["revision"] == revision and current["observed"]["microphone"] != "disabled"
                        and (generation is None or self.generations.get(generation[0]) == generation[1])):
                    self.permission = (result, time.monotonic() + 15, revision)
                    if result in ("denied", "unavailable") and self.voice:
                        self.voice.cancel()
            except SettingsError:
                pass
        self.microphone_task = asyncio.create_task(observe())
        return True

    async def credential_action(self, data):
        if self.credential_lock.locked():
            raise ProtocolError("credential operation pending")
        async with self.credential_lock:
            if data["revision"] != self.settings.snapshot()["revision"]:
                raise ProtocolError("settings revision changed")
            action = data.get("action")
            if action == "status" and set(data) == {"revision", "action"}:
                pass
            elif action in ("set", "remove") and set(data) == ({"revision", "action", "provider", "key"}
                    if action == "set" else {"revision", "action", "provider"}):
                if data["provider"] not in ("openrouter", "elevenlabs"):
                    raise ProtocolError("unsupported provider")
                # A timed-out key operation may still complete in the OS. Invalidate
                # live use before dispatch, including uncertain/failed replacements.
                self.credentials_changed = True
                if self.voice:
                    self.voice.cancel()
                if action == "set":
                    await asyncio.to_thread(self.credentials.set, data["provider"], data["key"])
                else:
                    await asyncio.to_thread(self.credentials.remove, data["provider"])
            else:
                raise ProtocolError("unsupported credential action")
            states = await asyncio.to_thread(self.credentials.status)
            if (not isinstance(states, dict) or set(states) != set(self.credential_status)
                    or any(value not in ("present", "absent", "unavailable") for value in states.values())):
                raise ProtocolError("invalid credential state")
            self.credential_status = dict(states)
            return {"providers": dict(states), "restart_required": self.credentials_changed}

    def update(self, changes, revision):
        before = self.settings.snapshot()
        after = self.settings.update(changes, expected_revision=revision)
        if after["revision"] != before["revision"]:
            self.permission = ("permission_required", 0.0, -1)
            if hasattr(self.microphone, "cancel"):
                self.microphone.cancel()
            if self.microphone_task and not self.microphone_task.done():
                self.microphone_task.cancel()
            # Cancels pending speech immediately on any new preference revision.
            if self.voice:
                self.voice.cancel()
        return after

    def response(self, request, result):
        try:
            snapshot = self.snapshot()
            prefs, observed = snapshot["preferences"], snapshot["observed"]
            clock = observed["timezone"]
            values = [snapshot["revision"], int(prefs["connectivity"] == "ask"), 0,
                      {"disabled": 0, "permission_required": 1, "observed": 2,
                       "denied": 3, "unavailable": 4}[observed["microphone"]],
                      1 if clock["source"] == "manual" else 2 if clock["source"] == "fallback" else 0,
                      clock["utc_offset_minutes"], clock["local_minutes"], result,
                      int(self.mode == "openrouter") | (2 if self.voice is not None else 0),
                      int(prefs.get("language", "en-US") == "pt-BR"), int(prefs["voice_enabled"]),
                      timezone_index(prefs), *({"not_checked": 0, "absent": 1, "present": 2, "unavailable": 3}[self.credential_status[p]]
                                              for p in ("openrouter", "elevenlabs"))]
        except (SettingsError, OSError):
            values = [0, 0, 0, 0, 0, 0, 65535, 1, 0, 0, 0, 0, 0, 0]
        return (f"HLS1|OK|{request.session}|{request.request}|" + "|".join(map(str, values)) + "\n").encode()

    async def apply(self, request):
        result = 0
        base, generation = request.session.rsplit("-", 1)
        def current():
            return self.generations.get(base) == int(generation)
        # A reset QUERY can arrive while this task is still queued. Revalidate
        # at dispatch, not only when the line was parsed. Completed effects are
        # never rolled back; queued effects from an expired generation are inert.
        if not current():
            return self.response(request, 1)
        try:
            if request.operation in (2, 3, 6, 8, 10, 11):
                if request.operation == 2:
                    changes = {"connectivity": "ask" if request.argument else "offline"}
                elif request.operation == 3:
                    changes = ({"voice_enabled": True, "microphone": "ask"} if request.argument
                               else {"microphone": "disabled"})
                elif request.operation == 8:
                    changes = {"language": "pt-BR" if request.argument else "en-US"}
                elif request.operation == 10:
                    changes = {"timezone": {"mode": "manual", "iana": TIMEZONES[request.argument]}
                               if request.argument else {"mode": "auto", "iana": None}}
                elif request.operation == 11:
                    changes = {"voice_enabled": bool(request.argument)}
                else:
                    changes = {"timezone": {"mode": "auto", "iana": None}}
                try:
                    self.update(changes, request.revision)
                except SettingsError:
                    result = 3 if self.settings.snapshot()["revision"] != request.revision else 1
            elif request.operation == 4:
                result = 1  # No account backend. The ROM shows its local information screen.
            elif request.operation == 5:
                result = 2 if self.check_microphone(request=True, generation=(base, int(generation))) else 1
            elif request.operation in (9, 12):
                await self.credential_action({"revision": request.revision, "action": "status"})
            elif request.operation in (13, 14):
                if self.settings.snapshot()["revision"] != request.revision:
                    return self.response(request, 3)
                if self.credential_lock.locked():
                    return self.response(request, 1)
                data = {"revision": request.revision, "action": "set" if request.operation == 13 else "remove",
                        "provider": "elevenlabs" if request.argument else "openrouter"}
                if request.operation == 13:
                    data["key"] = await self.clipboard_loader()
                if not current():
                    return self.response(request, 1)
                await self.credential_action(data)
            elif request.operation == 1 and self.permission[1] < time.monotonic() + 5:
                self.check_microphone(generation=(base, int(generation)))
        except Exception:
            result = 1
        return self.response(request, result)

    async def process(self, line):
        request = parse_setup(line)
        base, generation = request.session.rsplit("-", 1)
        generation = int(generation)
        if generation < self.generations.get(base, 0):
            raise ProtocolError("expired setup generation")
        key = (request.session, request.request)
        previous = self.seen.get(key)
        if previous is not None:
            if previous[0] != request:
                raise ProtocolError("setup identity reused")
            return await asyncio.shield(previous[1])
        if request.request <= self.highest.get(request.session, 0):
            raise ProtocolError("expired setup request")
        if request.session not in self.highest and len(self.highest) >= 64:
            raise ProtocolError("setup session limit")
        if len(self.seen) >= 64:
            completed = next((key for key, (_, task) in self.seen.items() if task.done()), None)
            if completed is None:
                raise ProtocolError("setup busy")
            self.seen.pop(completed)
        if generation > self.generations.get(base, generation):
            self.permission = ("permission_required", 0.0, -1)
            if hasattr(self.microphone, "cancel"):
                self.microphone.cancel()
            if self.microphone_task and not self.microphone_task.done():
                self.microphone_task.cancel()
        self.highest[request.session] = request.request
        self.generations[base] = generation
        # Store task before awaiting: reconnect/concurrent duplicate shares one side effect.
        task = asyncio.create_task(self.apply(request))
        self.seen[key] = (request, task)
        return await asyncio.shield(task)

    async def handle(self, reader, writer, first_line):
        line = first_line
        while line:
            writer.write(await self.process(line))
            await writer.drain()
            line = await reader.readline()

    async def handle_http(self, reader, writer):
        if self.clients >= 4:
            writer.close()
            await writer.wait_closed()
            return
        self.clients += 1
        code, content_type, body = 400, "application/json", b'{"error":"Settings unavailable. Refresh and try again."}'
        try:
            header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
            if len(header) > 8192:
                raise ProtocolError("header too large")
            lines = header.decode("ascii").split("\r\n")
            method, path, version = lines[0].split(" ")
            headers = {}
            for line in lines[1:]:
                if not line:
                    continue
                key, value = line.split(":", 1)
                key = key.lower()
                if key in headers or not re.fullmatch(r"[a-z0-9-]+", key):
                    raise ProtocolError("invalid header")
                headers[key] = value.strip()
            if (headers.get("host") != f"127.0.0.1:{self.port}"
                    or headers.get("origin", self.url) != self.url
                    or headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")):
                raise ProtocolError("local panel origin required")
            if version != "HTTP/1.1" or "transfer-encoding" in headers:
                raise ProtocolError("invalid HTTP framing")
            length_text = headers.get("content-length", "0")
            if not re.fullmatch(r"0|[1-9][0-9]{0,3}", length_text) or int(length_text) > 8192:
                raise ProtocolError("body too large")
            length = int(length_text)
            if method == "GET" and path == "/" and length == 0:
                body = PAGE.replace("__TOKEN__", self.token).encode()
                content_type = "text/html; charset=utf-8"
            else:
                if not secrets.compare_digest(headers.get("x-helix-token", ""), self.token):
                    raise ProtocolError("panel token required")
                if method == "GET" and path == "/state" and length == 0:
                    result = self.snapshot()
                elif method == "POST" and path in ("/settings", "/permission", "/credentials"):
                    if headers.get("content-type") != "application/json":
                        raise ProtocolError("JSON required")
                    data = json.loads(await asyncio.wait_for(reader.readexactly(length), 2), object_pairs_hook=_unique_object)
                    if not isinstance(data, dict) or type(data.get("revision")) is not int:
                        raise ProtocolError("revision required")
                    if path == "/credentials":
                        result = await self.credential_action(data)
                    elif path == "/settings" and set(data) == {"revision", "changes"}:
                        result = self.update(data["changes"], data["revision"])
                    elif path == "/permission" and set(data) == {"revision", "status", "panel", "sequence"}:
                        snapshot = self.settings.snapshot()
                        if (data["revision"] != snapshot["revision"]
                                or snapshot["observed"]["microphone"] == "disabled"
                                or data["status"] not in ("observed", "denied", "unavailable", "permission_required")
                                or not isinstance(data["panel"], str) or not re.fullmatch(r"[a-f0-9]{32}", data["panel"])
                                or type(data["sequence"]) is not int or not 1 <= data["sequence"] <= 0xffffffff
                                or data["sequence"] <= self.permission_sequences.get(data["panel"], 0)
                                or data["panel"] not in self.permission_sequences and len(self.permission_sequences) >= 64):
                            raise ProtocolError("permission observation expired")
                        self.permission_sequences[data["panel"]] = data["sequence"]
                        self.permission = (data["status"], time.monotonic() + 15, data["revision"])
                        result = self.snapshot()
                    else:
                        raise ProtocolError("unsupported settings operation")
                else:
                    raise ProtocolError("unsupported panel operation")
                body = json.dumps(result, ensure_ascii=True).encode()
            code = 200
        except Exception:
            pass  # Never reflect tokens, profile text, arbitrary errors or provider output.
        try:
            policy = "default-src 'none'; script-src 'nonce-" + self.token + "'; style-src 'nonce-" + self.token + "'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            writer.write((f"HTTP/1.1 {code} {'OK' if code == 200 else 'Bad Request'}\r\n"
                          f"Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
                          f"Content-Security-Policy: {policy}\r\n"
                          "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                          "X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n").encode() + body)
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            self.clients -= 1
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
