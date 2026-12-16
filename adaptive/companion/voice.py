"""Opt-in, bounded host voice turns. No emulator callback, private logging or retry."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from functools import partial
import io
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlparse
from urllib.request import Request as HttpRequest, build_opener, HTTPRedirectHandler
import uuid
import wave

from .protocol import ProtocolError, Request, CHARMAP, encode_text

MAX_CAPTURE_SECONDS = 3
MAX_AUDIO_BYTES = 96044  # 3 seconds, PCM16 mono 16kHz + canonical WAV header.
MAX_SPEECH_BYTES = 512000


def checked_audio(data: bytes) -> bytes:
    if not isinstance(data, bytes) or not 44 < len(data) <= MAX_AUDIO_BYTES:
        raise ProtocolError("invalid voice recording size")
    try:
        with wave.open(io.BytesIO(data)) as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), audio.getcomptype()) != (1, 2, 16000, "NONE"):
                raise ProtocolError("voice recording must be PCM16 mono 16kHz WAV")
            frames = audio.getnframes()
            if not 1 <= frames <= MAX_CAPTURE_SECONDS * 16000 or len(audio.readframes(frames)) != frames * 2:
                raise ProtocolError("invalid voice recording duration")
    except (wave.Error, EOFError) as exc:
        raise ProtocolError("invalid voice recording") from exc
    return data


def checked_utterance(text: str) -> str:
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 400:
        raise ProtocolError("invalid transcription")
    if any(ord(char) < 32 and char not in "\n\t" for char in text):
        raise ProtocolError("invalid transcription characters")
    return " ".join(text.split())


def spoken_text(text: str) -> str:
    """Speak exactly the ROM's normalized/truncated glyphs, including its ellipsis."""
    inverse = {value: key for key, value in CHARMAP.items()}
    return "".join(" " if byte in {0xFB, 0xFE} else inverse[byte] for byte in encode_text(text))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProtocolError("voice provider redirect refused")


def post(url: str, body: bytes, headers: dict, timeout: float, limit: int) -> bytes:
    # Redirects could forward private audio or credentials to an unreviewed host.
    with build_opener(NoRedirect).open(HttpRequest(url, data=body, headers=headers), timeout=timeout) as response:
        content = response.read(limit + 1)
    if not content or len(content) > limit:
        raise ProtocolError("invalid voice provider response size")
    return content


class VoiceProviders:
    """Proposed isolated Voa HTTP adapter, disabled until its contract is confirmed."""
    def __init__(self, *, stt_url: str, stt_token: str, tts_key: str, voice_id: str,
                 retention_reviewed: bool, contract: str, model: str = "eleven_multilingual_v2"):
        parsed = urlparse(stt_url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or not parsed.path.endswith("/helix/transcribe")):
            raise ProtocolError("configure an isolated HTTPS /helix/transcribe endpoint")
        if not retention_reviewed or contract != "helix-wav-json-v1":
            raise ProtocolError("voice needs reviewed retention and explicit isolated endpoint contract")
        if not stt_token or not tts_key or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", voice_id):
            raise ProtocolError("voice credentials and an explicit character voice are required")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", model):
            raise ProtocolError("invalid voice model")
        self.stt_url, self.stt_token, self.tts_key = stt_url, stt_token, tts_key
        self.voice_id, self.model = voice_id, model
        self.inflight: set[asyncio.Task] = set()

    async def _run(self, function):
        if self.inflight:
            raise ProtocolError("voice provider busy")
        # Shield keeps a cancelled urllib worker counted until its real timeout.
        task = asyncio.create_task(asyncio.to_thread(function))
        self.inflight.add(task)
        def finished(done):
            self.inflight.discard(done)
            if not done.cancelled():
                done.exception()
        task.add_done_callback(finished)
        return await asyncio.shield(task)

    async def transcribe(self, audio: bytes) -> str:
        payload = checked_audio(audio)
        def run():
            result = json.loads(post(self.stt_url, payload,
                {"Authorization": "Bearer " + self.stt_token, "Content-Type": "audio/wav",
                 "X-Helix-Contract": "helix-wav-json-v1"}, 2.0, 4096))
            if not isinstance(result, dict) or set(result) != {"text", "final"} or result["final"] is not True:
                raise ProtocolError("invalid final transcription")
            return checked_utterance(result["text"])
        return await self._run(run)

    async def synthesize(self, text: str) -> bytes:
        body = json.dumps({"text": spoken_text(text), "model_id": self.model}).encode()
        return await self._run(partial(post,
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}?output_format=mp3_44100_128",
            body, {"xi-api-key": self.tts_key, "Content-Type": "application/json"}, 4.0, MAX_SPEECH_BYTES))


async def mac_playback(audio: bytes) -> None:
    """afplay needs a file; private mode-0600 temporary output is deleted on every exit."""
    if not isinstance(audio, bytes) or not 1 <= len(audio) <= MAX_SPEECH_BYTES:
        raise ProtocolError("invalid speech audio")
    fd, filename = tempfile.mkstemp(prefix="helix-voice-", suffix=".mp3")
    process = None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(audio)
        process = await asyncio.create_subprocess_exec("/usr/bin/afplay", filename,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(process.wait(), 15)
        if process.returncode:
            raise ProtocolError("Mac audio playback failed")
    finally:
        try:
            if process and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        finally:
            Path(filename).unlink(missing_ok=True)


@dataclass
class VoiceTurn:
    request: Request
    token: str
    input: asyncio.Future
    started: float = field(default_factory=time.monotonic)
    phase: str = "waiting"
    text: str = ""
    acknowledged: bool = False
    audio_task: asyncio.Task | None = None


class VoiceController:
    def __init__(self, providers, *, playback=mac_playback, log=lambda *args, **kwargs: None,
                 max_turns: int = 3, input_timeout: float = 4.0):
        if not 1 <= max_turns <= 20 or not 0 < input_timeout <= 4:
            raise ProtocolError("voice bounds invalid")
        self.providers, self.playback, self.log = providers, playback, log
        self.max_turns, self.input_timeout = max_turns, input_timeout
        self.used = 0
        self.current: VoiceTurn | None = None

    def begin(self, request: Request) -> None:
        self.cancel()
        self.current = VoiceTurn(request, uuid.uuid4().hex, asyncio.get_running_loop().create_future())

    def state(self) -> dict:
        turn = self.current
        return {"active": turn is not None, "phase": turn.phase if turn else "idle",
                "turn": turn.token if turn else None, "npc": turn.request.npc if turn else None,
                "remaining": max(0, self.max_turns - self.used), "text": turn.text if turn else ""}

    def submit(self, token: str, *, audio: bytes | None = None, text: str | None = None) -> None:
        turn = self.current
        if not turn or token != turn.token or turn.phase != "waiting" or turn.input.done():
            raise ProtocolError("voice turn expired")
        if self.used >= self.max_turns or (audio is None) == (text is None):
            raise ProtocolError("voice turn limit or invalid input")
        value = checked_audio(audio) if audio is not None else checked_utterance(text)
        self.used += 1
        turn.phase = "transcribing" if audio is not None else "dialogue"
        turn.input.set_result(value)

    async def utterance(self, request: Request) -> str:
        turn = self.current
        if not turn or turn.request != request:
            return ""
        try:
            value = await asyncio.wait_for(asyncio.shield(turn.input), self.input_timeout)
            if isinstance(value, bytes):
                value = await asyncio.wait_for(self.providers.transcribe(value), 2.2)
            if self.current is not turn:
                raise asyncio.CancelledError
            turn.phase = "dialogue"
            return checked_utterance(value)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if self.current is turn:
                turn.phase = "text_fallback"
                self.log("voice_input_fallback", kind=type(error).__name__)
            return ""

    def prepared(self, request: Request, text: str, *, spoken: bool) -> None:
        turn = self.current
        if turn and turn.request == request:
            turn.text = spoken_text(text)
            turn.phase = "awaiting_rom" if spoken else "text_only"

    def acknowledge(self, request: Request) -> None:
        turn = self.current
        if not turn or turn.request != request or turn.phase != "awaiting_rom" or turn.acknowledged:
            return
        turn.acknowledged = True
        turn.audio_task = asyncio.create_task(self._speak(turn))

    async def _speak(self, turn: VoiceTurn):
        try:
            turn.phase = "synthesizing"
            audio = await asyncio.wait_for(self.providers.synthesize(turn.text), 4.5)
            if self.current is not turn:
                return
            turn.phase = "playing"
            self.log("voice_playback_started", npc=turn.request.npc, request=turn.request.request,
                     elapsed_ms=round((time.monotonic() - turn.started) * 1000))
            await self.playback(audio)
            if self.current is turn:
                turn.phase = "complete"
                self.log("voice_playback_completed", npc=turn.request.npc, request=turn.request.request,
                         elapsed_ms=round((time.monotonic() - turn.started) * 1000))
        except asyncio.CancelledError:
            return
        except Exception as error:
            if self.current is turn:
                turn.phase = "text_only"
                self.log("voice_audio_fallback", kind=type(error).__name__)

    def cancel(self, request: Request | None = None) -> None:
        turn = self.current
        if not turn or (request is not None and turn.request != request):
            return
        self.current = None
        if not turn.input.done():
            turn.input.cancel()
        if turn.audio_task:
            turn.audio_task.cancel()
        turn.text = ""
        self.log("voice_cancelled", npc=turn.request.npc, request=turn.request.request)


class FixtureVoiceProviders:
    """Offline transport exercise, explicitly not speech recognition or character speech."""
    async def transcribe(self, audio: bytes) -> str:
        checked_audio(audio)
        return "Tell me about this place."

    async def synthesize(self, text: str) -> bytes:
        import math
        import struct
        data = io.BytesIO()
        with wave.open(data, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(b"".join(struct.pack("<h", int(1500 * math.sin(i * 2 * math.pi * 440 / 16000)))
                                        for i in range(2400)))
        return data.getvalue()
