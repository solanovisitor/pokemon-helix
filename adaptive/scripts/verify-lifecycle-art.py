"""Read actual mGBA screenshots and compare every visible individual sprite pixel.

Usage: uv run --offline python scripts/verify-lifecycle-art.py RUN/lifecycle-REPORT.json
Only a JSON evidence file is written; source art, screenshots and saves are untouched.
Supports native 240x160 RGB/RGBA PNG screenshots, without additional dependencies.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.lifecycle import DEMO_ART_SHA256, DEMO_GENOTYPE, DEMO_ID, validate_pixels


def decode_screenshot(raw: bytes) -> bytes:
    """Decode only bounded native-size, noninterlaced PNG RGB8/RGBA8 frames."""
    if len(raw) > 1024 * 1024 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("unsupported screenshot format or length")
    position, header, data, ended = 8, None, bytearray(), False
    while position < len(raw):
        if ended or position + 12 > len(raw):
            raise ValueError("invalid PNG framing")
        length = int.from_bytes(raw[position:position + 4], "big")
        kind = raw[position + 4:position + 8]
        end = position + length + 12
        if end > len(raw):
            raise ValueError("truncated PNG chunk")
        content = raw[position + 8:end - 4]
        if zlib.crc32(kind + content) != int.from_bytes(raw[end - 4:end], "big"):
            raise ValueError("PNG checksum mismatch")
        if kind == b"IHDR":
            if header is not None or position != 8 or length != 13:
                raise ValueError("invalid PNG header")
            header = struct.unpack(">IIBBBBB", content)
        elif kind == b"IDAT":
            data.extend(content)
        elif kind == b"IEND":
            if length != 0:
                raise ValueError("invalid PNG end")
            ended = True
        elif kind[:1].isupper() and kind != b"PLTE":
            raise ValueError("unsupported critical PNG chunk")
        position = end
    if not ended or header not in ((240, 160, 8, 2, 0, 0, 0), (240, 160, 8, 6, 0, 0, 0)):
        raise ValueError("expected native 240x160, noninterlaced RGB/RGBA8 screenshot")
    channels = 3 if header[3] == 2 else 4
    stride = 240 * channels
    expected_length = 160 * (stride + 1)
    inflater = zlib.decompressobj()
    decoded = inflater.decompress(bytes(data), expected_length + 1)
    if len(decoded) != expected_length or not inflater.eof or inflater.unused_data:
        raise ValueError("invalid PNG image length")
    rgb = bytearray()
    previous = bytes(stride)
    for y in range(160):
        start = y * (stride + 1)
        filter_type = decoded[start]
        if filter_type > 4:
            raise ValueError("unsupported PNG filter")
        row = bytearray(decoded[start + 1:start + stride + 1])
        for x in range(stride):
            left = row[x - channels] if x >= channels else 0
            up = previous[x]
            upper_left = previous[x - channels] if x >= channels else 0
            p = left + up - upper_left
            distances = (abs(p - left), abs(p - up), abs(p - upper_left))
            paeth = (left, up, upper_left)[distances.index(min(distances))]
            row[x] = (row[x] + (0, left, up, (left + up) // 2, paeth)[filter_type]) & 255
        if channels == 4 and any(row[x] != 255 for x in range(3, stride, 4)):
            raise ValueError("screenshot has nonopaque pixels")
        rgb.extend(row if channels == 3 else bytes(v for x, v in enumerate(row) if x % 4 != 3))
        previous = row
    return bytes(rgb)


def sprite_indices(tiles: bytes) -> list[int]:
    if len(tiles) != 2048:
        raise ValueError("expected 2048 tile bytes")
    result = []
    for y in range(64):
        for x in range(64):
            offset = ((y // 8) * 8 + x // 8) * 32 + (y % 8) * 4 + (x % 8) // 2
            result.append((tiles[offset] >> (4 * (x % 2))) & 15)
    return result


def compare_checkpoint(checkpoint: dict, indices: list[int], colors: list[tuple[int, int, int]]) -> dict:
    state = checkpoint["state"]["individual"]
    if (state.get("valid") is not True or state.get("viewer") is not True
            or state.get("individual_id") != DEMO_ID or state.get("genome") != DEMO_GENOTYPE
            or state.get("asset_sha256") != DEMO_ART_SHA256):
        raise ValueError("screenshot state does not contain the expected visible individual")
    path = Path(checkpoint["screenshot"])
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != checkpoint["screenshot_sha256"]:
        raise ValueError("screenshot changed since state capture")
    rgb = decode_screenshot(raw)
    crop = b"".join(rgb[((8 + y) * 240 + 88) * 3:((8 + y) * 240 + 152) * 3] for y in range(64))
    visible = [position for position, index in enumerate(indices) if index]
    actual = [tuple(crop[position * 3:position * 3 + 3]) for position in visible]
    # GBA palette values are five-bit channels. Both usual emulator expansion
    # choices are checked exactly, never using a visual similarity tolerance.
    mappings = {
        "left_shift_3": lambda value: value << 3,
        "bit_replication": lambda value: (value << 3) | (value >> 2),
    }
    counts = {}
    chosen = None
    for name, expand in mappings.items():
        expected = [tuple(expand(value) for value in colors[indices[position]]) for position in visible]
        count = sum(a == b for a, b in zip(actual, expected))
        counts[name] = count
        if count == len(visible):
            chosen = name
    return {
        "checkpoint": checkpoint["name"], "screenshot": str(path),
        "screenshot_sha256": sha256(raw).hexdigest(), "state_identity_matches": True,
        "crop": {"x": 88, "y": 8, "width": 64, "height": 64},
        "crop_rgb_sha256": sha256(crop).hexdigest(),
        "visible_rgb_sha256": sha256(bytes(channel for pixel in actual for channel in pixel)).hexdigest(),
        "visible_pixels": len(visible), "transparent_source_pixels": indices.count(0),
        "palette_pixel_counts": {str(index): count for index, count in sorted(Counter(indices).items()) if index},
        "exact_matches_by_rgb555_expansion": counts, "matched_expansion": chosen,
        "status": "passed" if chosen else "failed",
    }


def verify(report_path: Path) -> dict:
    report_raw = report_path.read_bytes()
    report = json.loads(report_raw)
    folder = ROOT / "assets/identity/lineage" / DEMO_ID
    tiles = (folder / "front-64x64.4bpp").read_bytes()
    palette = (folder / "front-64x64.gbapal").read_bytes()
    payload = tiles + palette
    if sha256(payload).hexdigest() != DEMO_ART_SHA256:
        raise ValueError("generated sprite payload changed")
    validate_pixels((folder / "front-64x64.png").read_bytes(), payload)
    colors = [tuple((value >> shift) & 31 for shift in (0, 5, 10))
              for value in struct.unpack("<16H", palette)]
    indices = sprite_indices(tiles)
    checkpoints = [checkpoint for checkpoint in report["checkpoints"]
                   if checkpoint.get("state", {}).get("individual", {}).get("viewer")]
    if not checkpoints:
        raise ValueError("no visible individual checkpoints to verify")
    comparisons = [compare_checkpoint(checkpoint, indices, colors) for checkpoint in checkpoints]
    identical_crops = len({comparison["crop_rgb_sha256"] for comparison in comparisons}) == 1
    identical_visible = len({comparison["visible_rgb_sha256"] for comparison in comparisons}) == 1
    return {
        "schema_version": 1, "suite": "individual-lifecycle-exact-pixels",
        "status": "passed" if all(c["status"] == "passed" for c in comparisons) and identical_visible else "failed",
        "report": str(report_path.resolve()), "report_sha256": sha256(report_raw).hexdigest(),
        "input_run_status": report.get("status"), "rom_sha256": report.get("rom_sha256"),
        "individual_id": DEMO_ID, "genotype_hex": DEMO_GENOTYPE, "payload_sha256": DEMO_ART_SHA256,
        "method": "Read-only comparison of every nontransparent source sprite pixel at native GBA coordinates; exact RGB555 expansion, no tolerance.",
        "all_visible_pixel_hashes_identical": identical_visible,
        "all_full_crop_hashes_identical": identical_crops,
        "full_crop_note": "Includes background behind transparent source pixels; sprite-only equality is checked separately.",
        "comparisons": comparisons,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(args.report)
    output = args.output or args.report.with_name(args.report.stem + "-pixels.json")
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"status": result["status"], "screenshots": len(result["comparisons"]),
                      "visible_pixels_per_screenshot": result["comparisons"][0]["visible_pixels"],
                      "identical_crops": result["all_full_crop_hashes_identical"], "evidence": str(output.resolve())}))
    if result["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
