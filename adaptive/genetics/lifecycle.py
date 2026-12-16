"""Immutable, offline import and lookup of a generated individual's GBA artwork.

The cache never invokes inference or converts artwork. Import verifies existing
indexed pixels against their GBA bytes, then publishes an identity binding last.
Serving is read-only: missing/corrupt data cannot trigger replacement generation.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import zlib

from genetics.expression import ExpressionProfile
from genetics.models import Genotype

DEMO_ID = "52e2b3deffe5fb017a34a2d1"
DEMO_GENOTYPE = "8e56e44bb3cf7b482f8200a0933caa5d"
DEMO_ART_SHA256 = "9b4c4947b3eb15d025469d1a5ae4e0b17bdd23f8e1964d199aea613e189eb0b5"
PAYLOAD_SIZE = 2080
MAX_OBJECT = 2 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]


class CacheError(ValueError):
    """Bounded, non-sensitive error safe to expose as a status."""


class CacheMiss(CacheError):
    pass


class CacheCorrupt(CacheError):
    pass


class IdentityMismatch(CacheError):
    pass


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _hex(value: object, length: int) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{%d}" % length, value):
        raise CacheCorrupt("invalid identity or checksum")
    return value


def _read(path: Path, limit: int = MAX_OBJECT) -> bytes:
    try:
        with path.open("rb") as source:
            raw = source.read(limit + 1)
    except OSError as exc:
        raise CacheCorrupt("cache/source object unavailable") from exc
    if not 1 <= len(raw) <= limit:
        raise CacheCorrupt("invalid object length")
    return raw


def _json(raw: bytes) -> dict:
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise CacheCorrupt("invalid JSON object") from exc
    if not isinstance(value, dict):
        raise CacheCorrupt("JSON object required")
    return value


def _publish(path: Path, raw: bytes) -> None:
    """Atomic create-only publication; a conflicting/corrupt file is never repaired."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(name, path)
        except FileExistsError:
            if _read(path) != raw:
                raise IdentityMismatch("existing immutable object differs")
    finally:
        os.unlink(name)


def validate_pixels(png: bytes, payload: bytes) -> None:
    """Decode only our bounded 64x64, indexed-4 PNG and compare exact GBA tiles."""
    if len(payload) != PAYLOAD_SIZE or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise CacheCorrupt("invalid GBA image size or PNG")
    chunks: dict[bytes, bytes] = {}
    compressed = bytearray()
    position = 8
    while position < len(png):
        if position + 12 > len(png):
            raise CacheCorrupt("truncated PNG")
        length = int.from_bytes(png[position:position + 4], "big")
        kind = png[position + 4:position + 8]
        end = position + 12 + length
        if end > len(png):
            raise CacheCorrupt("truncated PNG chunk")
        data = png[position + 8:end - 4]
        if zlib.crc32(kind + data) != int.from_bytes(png[end - 4:end], "big"):
            raise CacheCorrupt("PNG checksum changed")
        if kind == b"IDAT":
            compressed.extend(data)
        elif kind in {b"IHDR", b"PLTE", b"tRNS", b"IEND"}:
            if kind in chunks:
                raise CacheCorrupt("duplicate PNG chunk")
            chunks[kind] = data
        elif kind[:1].isupper():
            raise CacheCorrupt("unsupported PNG chunk")
        position = end
    if (chunks.get(b"IHDR") != struct.pack(">IIBBBBB", 64, 64, 4, 3, 0, 0, 0)
            or chunks.get(b"tRNS") != b"\0" or chunks.get(b"IEND") != b""
            or len(chunks.get(b"PLTE", b"")) != 48):
        raise CacheCorrupt("unsupported indexed PNG format")
    inflater = zlib.decompressobj()
    try:
        scanlines = inflater.decompress(bytes(compressed), 2113)
    except zlib.error as exc:
        raise CacheCorrupt("invalid compressed PNG") from exc
    if len(scanlines) != 2112 or not inflater.eof or inflater.unused_data:
        raise CacheCorrupt("invalid PNG scanline length")
    rows = []
    previous = bytes(32)
    for y in range(64):
        filter_type = scanlines[y * 33]
        if filter_type > 4:
            raise CacheCorrupt("unsupported PNG filter")
        row = bytearray(scanlines[y * 33 + 1:(y + 1) * 33])
        for x in range(32):
            left, up, upper_left = row[x - 1] if x else 0, previous[x], previous[x - 1] if x else 0
            p = left + up - upper_left
            distances = (abs(p - left), abs(p - up), abs(p - upper_left))
            paeth = (left, up, upper_left)[distances.index(min(distances))]
            predictor = (0, left, up, (left + up) // 2, paeth)[filter_type]
            row[x] = (row[x] + predictor) & 255
        rows.append([nibble for value in row for nibble in (value >> 4, value & 15)])
        previous = row
    tiles = bytes(rows[y][x] | rows[y][x + 1] << 4
                  for ty in range(0, 64, 8) for tx in range(0, 64, 8)
                  for y in range(ty, ty + 8) for x in range(tx, tx + 8, 2))
    colors = chunks[b"PLTE"]
    if any(channel & 7 for channel in colors):
        raise CacheCorrupt("palette is not RGB555 aligned")
    palette = b"".join(struct.pack("<H", (colors[i] >> 3) | ((colors[i + 1] >> 3) << 5)
                                   | ((colors[i + 2] >> 3) << 10)) for i in range(0, 48, 3))
    if tiles + palette != payload or not any(0 in row for row in rows):
        raise CacheCorrupt("indexed image and GBA payload differ")


@dataclass(frozen=True)
class CachedIndividual:
    individual_id: str
    genotype_hex: str
    art_sha256: str
    payload_crc32: int
    payload: bytes
    binding_sha256: str


class ArtCache:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def load(self, individual_id: str, genotype_hex: str | None = None,
             art_sha256: str | None = None) -> CachedIndividual:
        _hex(individual_id, 24)
        path = self.path / "individuals" / (individual_id + ".json")
        if not path.exists():
            raise CacheMiss("individual is absent")
        try:
            record = _json(_read(path, 16384))
            binding = _hex(record.pop("binding_sha256"), 64)
            fields = {"schema_version", "individual_id", "genotype_hex", "genome_sha256", "art_sha256",
                      "payload_crc32", "profile_id", "context_sha256", "prompt_sha256", "objects"}
            if set(record) != fields or type(record["schema_version"]) is not int or record["schema_version"] != 1:
                raise CacheCorrupt("unsupported cache schema")
            if sha256(canonical(record)).hexdigest() != binding or record["individual_id"] != individual_id:
                raise CacheCorrupt("identity binding changed")
            genotype = bytes.fromhex(_hex(record["genotype_hex"], 32))
            if sha256(genotype).hexdigest() != _hex(record["genome_sha256"], 64):
                raise CacheCorrupt("genotype checksum changed")
            objects = record["objects"]
            if not isinstance(objects, dict) or set(objects) != {"payload", "source", "indexed", "profile", "provenance"}:
                raise CacheCorrupt("invalid object manifest")
            blobs = {}
            for role, digest in objects.items():
                _hex(digest, 64)
                raw = _read(self.path / "objects" / (digest + ".blob"))
                if sha256(raw).hexdigest() != digest:
                    raise CacheCorrupt("cached object checksum changed")
                blobs[role] = raw
            payload = blobs["payload"]
            if (len(payload) != PAYLOAD_SIZE or objects["payload"] != record["art_sha256"]
                    or type(record["payload_crc32"]) is not int or zlib.crc32(payload) != record["payload_crc32"]):
                raise CacheCorrupt("sprite payload changed")
            profile = ExpressionProfile.model_validate_json(blobs["profile"])
            if (profile.individual_id != individual_id or profile.profile_id != record["profile_id"]
                    or profile.provenance.genome_sha256 != record["genome_sha256"]
                    or profile.provenance.context_sha256 != record["context_sha256"]):
                raise CacheCorrupt("expression identity changed")
            provenance = _json(blobs["provenance"])
            if (provenance["render"]["individual_id"] != individual_id
                    or provenance["render"]["source_image_sha256"] != objects["source"]
                    or provenance["render"]["game_candidate_image_sha256"] != objects["indexed"]
                    or provenance["render"]["prompt_sha256"] != record["prompt_sha256"]):
                raise CacheCorrupt("art provenance changed")
            validate_pixels(blobs["indexed"], payload)
            if (genotype_hex is not None and genotype_hex != record["genotype_hex"]
                    or art_sha256 is not None and art_sha256 != record["art_sha256"]):
                raise IdentityMismatch("saved identity does not match cached art")
            return CachedIndividual(individual_id, genotype.hex(), record["art_sha256"],
                                    record["payload_crc32"], payload, binding)
        except CacheError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise CacheCorrupt("invalid identity binding") from exc


def import_candidate(root: Path | str, cache_path: Path | str, individual_id: str = DEMO_ID) -> CachedIndividual:
    """Explicitly cache a reviewed candidate; identical replay is safe and offline."""
    root, cache = Path(root), ArtCache(cache_path)
    _hex(individual_id, 24)
    lineage = root / "assets/identity/lineage"
    report = _json(_read(lineage / "working-experiment.json"))
    manifest = _json(_read(lineage / "manifest.json"))
    conversion = _json(_read(lineage / "conversion-report.json"))
    try:
        def one(values, key):
            selected = [v for v in values if v[key] == individual_id]
            if len(selected) != 1:
                raise CacheCorrupt("individual must have one immutable source")
            return selected[0]
        render = one(manifest["renders"], "individual_id")
        job = one(report["generation_requests"], "individual_id")
        individual = one(report["individuals"], "id")
        converted = one(conversion["assets"], "individual_id")
        folder = lineage / individual_id
        source = _read(folder / "source.png")
        indexed = _read(folder / "front-64x64.png")
        payload = _read(folder / "front-64x64.4bpp", 2048) + _read(folder / "front-64x64.gbapal", 32)
        profile_bytes = _read(folder / "expression.json", 16000)
        profile = ExpressionProfile.model_validate_json(profile_bytes)
        genotype = Genotype.from_dict(individual["genotype"]).pack()
        context_hash = sha256(canonical(job["context"])).hexdigest()
        prepared = _json(_read(folder / "request.json", 262144))
        if (job["status"] != "completed" or job["context"]["individual"] != individual
                or job["prepared_request"] != prepared
                or _read(folder / "prompt.txt", 262144) != prepared["prompt"].encode()
                or context_hash != job["context_sha256"] or context_hash != render["context_sha256"]
                or sha256(genotype).hexdigest() != individual["genome_sha256"]
                or render["genome_sha256"] != individual["genome_sha256"]
                or individual["alleles"] != [list(h) for h in Genotype.from_dict(individual["genotype"]).haplotypes]
                or sha256(source).hexdigest() != render["source_image_sha256"]
                or sha256(indexed).hexdigest() != render["game_candidate_image_sha256"]
                or converted["source_sha256"] != render["source_image_sha256"]
                or converted["image_sha256"] != render["game_candidate_image_sha256"]
                or profile.individual_id != individual_id or profile.profile_id != render["expression_profile_id"]
                or profile.provenance.genome_sha256 != individual["genome_sha256"]
                or profile.provenance.context_sha256 != context_hash
                or sha256(canonical(profile.model_dump(mode="json"))).hexdigest() != render["expression_profile_sha256"]
                or sha256(prepared["prompt"].encode()).hexdigest() != render["prompt_sha256"]):
            raise CacheCorrupt("candidate provenance does not match its identity")
        validate_pixels(indexed, payload)
        blobs = {"source": source, "indexed": indexed, "payload": payload, "profile": profile_bytes,
                 "provenance": canonical({"render": render, "context": job["context"],
                                          "request": prepared, "conversion": converted, "result": job["result"]})}
        record = {"schema_version": 1, "individual_id": individual_id, "genotype_hex": genotype.hex(),
                  "genome_sha256": individual["genome_sha256"], "art_sha256": sha256(payload).hexdigest(),
                  "payload_crc32": zlib.crc32(payload), "profile_id": profile.profile_id,
                  "context_sha256": context_hash, "prompt_sha256": render["prompt_sha256"],
                  "objects": {role: sha256(raw).hexdigest() for role, raw in blobs.items()}}
        record["binding_sha256"] = sha256(canonical(record)).hexdigest()
        binding_path = cache.path / "individuals" / (individual_id + ".json")
        if binding_path.exists():
            existing = cache.load(individual_id, genotype.hex(), record["art_sha256"])
            if existing.binding_sha256 != record["binding_sha256"]:
                raise IdentityMismatch("individual already has different provenance")
            return existing
        for role, raw in blobs.items():
            _publish(cache.path / "objects" / (record["objects"][role] + ".blob"), raw)
        _publish(binding_path, canonical(record) + b"\n")
        return cache.load(individual_id, genotype.hex(), record["art_sha256"])
    except CacheError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise CacheCorrupt("invalid candidate manifest") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--individual", default=DEMO_ID)
    args = parser.parse_args()
    result = import_candidate(args.root, args.cache, args.individual)
    print(json.dumps({"individual_id": result.individual_id, "genotype_hex": result.genotype_hex,
                      "art_sha256": result.art_sha256, "payload_crc32": f"{result.payload_crc32:08x}",
                      "cache": str(args.cache.resolve())}, sort_keys=True))


if __name__ == "__main__":
    main()
