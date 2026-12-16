"""Separate bounded AUR1 artwork transport; no inference or model commands."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
import re
import zlib

from companion.protocol import ProtocolError
from genetics.lifecycle import ArtCache, CacheCorrupt, CacheMiss, IdentityMismatch, CachedIndividual

PROTOCOL = "AUR1"
MAX_REQUEST = 320
MAX_WIRE = 4608
STATUSES = {"OK", "MISS", "CORRUPT", "MISMATCH", "ERROR"}


@dataclass(frozen=True)
class ArtRequest:
    session: str
    epoch: int
    request: int
    operation: int
    individual_id: str
    genotype_hex: str
    art_sha256: str

    @property
    def key(self) -> tuple[str, int, int]:
        return self.session, self.epoch, self.request

    def identity(self) -> str:
        return "|".join(map(str, (self.session, self.epoch, self.request, self.operation,
                                  self.individual_id, self.genotype_hex, self.art_sha256)))

    def wire(self, kind: str = "REQ") -> bytes:
        return f"{PROTOCOL}|{kind}|{self.identity()}\n".encode("ascii")


def parse_request(line: bytes) -> tuple[str, ArtRequest]:
    if not line.endswith(b"\n") or len(line) > MAX_REQUEST:
        raise ProtocolError("invalid art framing")
    try:
        fields = line[:-1].decode("ascii").split("|")
    except UnicodeError as exc:
        raise ProtocolError("non-ASCII art frame") from exc
    if len(fields) != 9 or fields[0] != PROTOCOL or fields[1] not in {"REQ", "CANCEL"}:
        raise ProtocolError("invalid art envelope")
    session, epoch, request, operation, individual, genotype, art = fields[2:]
    if not re.fullmatch(r"[a-f0-9]{16,64}-[0-9]{1,10}", session):
        raise ProtocolError("invalid art session")
    if any(not re.fullmatch(r"[1-9][0-9]{0,9}", value) for value in (epoch, request)):
        raise ProtocolError("invalid art sequence")
    if (not 1 <= int(epoch) <= 0xFFFFFFFF or not 1 <= int(request) <= 0xFFFFFFFF
            or operation not in {"1", "2"}):
        raise ProtocolError("unsupported art operation")
    if any(not re.fullmatch(r"[a-f0-9]{%d}" % length, value)
           for value, length in ((individual, 24), (genotype, 32), (art, 64))):
        raise ProtocolError("invalid art identity")
    return fields[1], ArtRequest(session, int(epoch), int(request), int(operation), individual, genotype, art)


def response_wire(request: ArtRequest, result: CachedIndividual | None = None, *, status: str = "ERROR") -> bytes:
    if result is not None:
        if (result.individual_id, result.genotype_hex, result.art_sha256) != (
                request.individual_id, request.genotype_hex, request.art_sha256):
            raise ProtocolError("art response identity mismatch")
        if (len(result.payload) != 2080 or sha256(result.payload).hexdigest() != result.art_sha256
                or zlib.crc32(result.payload) != result.payload_crc32):
            raise ProtocolError("invalid art response payload")
        status, checksum, payload = "OK", f"{result.payload_crc32:08x}", result.payload.hex()
    else:
        if status not in STATUSES - {"OK"}:
            raise ProtocolError("unsupported art status")
        checksum, payload = "00000000", ""
    wire = f"{PROTOCOL}|{status}|{request.identity()}|{checksum}|{payload}\n".encode("ascii")
    if len(wire) > MAX_WIRE:
        raise ProtocolError("art response exceeded bound")
    return wire


class LifecycleService:
    """Lookup on a worker; cancellation and stale identities suppress publication."""
    def __init__(self, cache: ArtCache, *, log=None, timeout: float = 3.0):
        self.cache = cache
        self.log = log or (lambda *args, **kwargs: None)
        self.timeout = timeout
        self.clients = 0
        self.worker = asyncio.Semaphore(1)
        self.workers: set[asyncio.Task] = set()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, first_line: bytes) -> None:
        if self.clients >= 4:
            writer.close()
            await writer.wait_closed()
            return
        self.clients += 1
        current = None
        task = None
        session_base = None
        generation, highest, epoch = -1, 0, 0
        seen = OrderedDict()

        async def lookup(request, active):
            async with self.worker:
                if not active():
                    raise ProtocolError("art request expired")
                return await asyncio.to_thread(self.cache.load, request.individual_id,
                                               request.genotype_hex, request.art_sha256)

        async def resolve(request):
            status = "ERROR"
            result = None
            expired = False
            try:
                if len(self.workers) >= 4:
                    raise ProtocolError("art cache busy")
                worker = asyncio.create_task(lookup(request, lambda: not expired and current == request))
                self.workers.add(worker)
                def finished(done):
                    self.workers.discard(done)
                    if not done.cancelled():
                        done.exception()
                worker.add_done_callback(finished)
                result = await asyncio.wait_for(asyncio.shield(worker), self.timeout)
            except asyncio.CancelledError:
                expired = True
                return
            except CacheMiss:
                expired = True
                status = "MISS"
            except CacheCorrupt:
                expired = True
                status = "CORRUPT"
            except IdentityMismatch:
                expired = True
                status = "MISMATCH"
            except Exception:
                expired = True
                status = "ERROR"
            if current != request or writer.is_closing():
                return
            wire = response_wire(request, result, status=status)
            seen[request.key] = (request, wire)
            try:
                writer.write(wire)
                await writer.drain()
            except ConnectionError:
                return
            self.log("art_response", epoch=request.epoch, request=request.request,
                     individual_id=request.individual_id, status="OK" if result else status,
                     art_sha256=request.art_sha256)

        try:
            line = first_line
            while line:
                kind, request = parse_request(line)
                if kind == "CANCEL":
                    if current == request:
                        current = None
                        if task:
                            task.cancel()
                        seen[request.key] = (request, None)
                        self.log("art_cancelled", request=request.request)
                elif request.key in seen:
                    previous, wire = seen[request.key]
                    if previous != request:
                        raise ProtocolError("art identity reused with changed state")
                    if wire is not None and current == request:
                        writer.write(wire)
                        await writer.drain()
                else:
                    base, counter = request.session.rsplit("-", 1)
                    counter = int(counter)
                    if (session_base is not None and base != session_base or counter < generation
                            or counter == generation and (request.epoch != epoch or request.request <= highest)):
                        raise ProtocolError("stale art request")
                    session_base, generation, highest, epoch = base, counter, request.request, request.epoch
                    if task and not task.done():
                        task.cancel()
                    current = request
                    seen[request.key] = (request, None)
                    if len(seen) > 64:
                        seen.popitem(last=False)
                    task = asyncio.create_task(resolve(request))
                line = await reader.readline()
        except (ProtocolError, ValueError, ConnectionError):
            self.log("art_peer_rejected")
        finally:
            current = None
            if task:
                task.cancel()
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            self.clients -= 1
