"""Deterministic native admission for one reviewed 64x64 research-post image.

Generation and visual approval are separate. The fixed entrance retains Emerald's
original two door metatiles and animation; no geometry, events or saves change.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import zlib

from genetics.roster import decode_png, gba_asset

MAP = "data/layouts/HelixShelterTrail/map.bin"
BASE = "data/tilesets/secondary/petalburg"
NATIVE = "data/tilesets/secondary/helix_field"
FIRST_TILE = 512 + 160
FIRST_METATILE = 0x290
PALETTE = 12
DOOR = 0x29D
FOOTPRINT = (10, 1, 4, 4)
PRESERVED_DOOR = {(1, 2), (1, 3)}
ORIGINAL = ((0x26C, 0x26D, 0x26D, 0x26E),
            (0x274, 0x275, 0x275, 0x276),
            (0x27C, 0x27F, 0x27D, 0x27E),
            (0x284, 0x287, 0x28F, 0x286))
ORIGINAL_MAP_SHA256 = "7fdb7377d2224225bb22b717ef9680f8664f43998dd4384f3bb74e39244c8fa3"


def validate_map(raw):
    """Accept the retained map or this exact visual override, never new geometry."""
    if len(raw) != 24 * 32 * 2:
        raise ValueError("Shelter trail geometry changed")
    original = bytearray(raw)
    for y in range(4):
        for x in range(4):
            offset = 2 * ((1 + y) * 24 + 10 + x)
            block = struct.unpack_from("<H", raw, offset)[0]
            old = ORIGINAL[y][x]
            if block & 1023 not in (old, FIRST_METATILE + y * 4 + x):
                raise ValueError("Research post source footprint changed")
            struct.pack_into("<H", original, offset, (block & ~1023) | old)
    if sha256(original).hexdigest() != ORIGINAL_MAP_SHA256:
        raise ValueError("Shelter trail collision/elevation or surrounding map changed")


def png(width, height, rows, *, palette=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 4 if palette else 8, 3 if palette else 6, 0, 0, 0))
    if palette:
        data += chunk(b"PLTE", palette) + chunk(b"tRNS", b"\0")
    return data + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + bytes(row) for row in rows))) + chunk(b"IEND", b"")


def indexed(raw):
    width, height, bits, color, chunks, rows = decode_png(raw)
    if bits != 4 or color != 3:
        raise ValueError("Native tile input requires four-bit indexed pixels")
    return width, height, chunks[b"PLTE"], [[n for byte in row for n in (byte >> 4, byte & 15)][:width] for row in rows]


def packed(rows):
    return [bytes(row[x] << 4 | row[x + 1] for x in range(0, len(row), 2)) for row in rows]


def palette_text(raw):
    colors = struct.unpack("<16H", raw)
    return ("JASC-PAL\n0100\n16\n" + "\n".join(" ".join(str(((v >> shift) & 31) << 3) for shift in (0, 5, 10)) for v in colors) + "\n").encode()


def _palette(raw):
    lines = raw.decode().splitlines()
    if lines[:3] != ["JASC-PAL", "0100", "16"]:
        raise ValueError("Expected sixteen-color native palette")
    return [tuple(map(int, line.split())) for line in lines[3:19]]


def convert(asset: Path, game: Path) -> tuple[dict[str, bytes], dict]:
    """Return native candidate bytes without modifying game or source artwork."""
    asset, game = Path(asset), Path(game)
    image = (asset / "asset.png").read_bytes()
    tiles, palette = gba_asset(image, width=64, height=64)
    if tiles != (asset / "asset.4bpp").read_bytes() or palette != (asset / "palette.gbapal").read_bytes():
        raise ValueError("Validated building PNG differs from its native bytes")
    _, _, colors, pixels = indexed(image)
    source_tiles = (game / BASE / "tiles.png").read_bytes()
    width, height, _, original_pixels = indexed(source_tiles)
    if (width, height) != (128, 80):
        raise ValueError("Original Petalburg tile geometry changed")
    # Tile 159 is upstream padding. Keep all 160 source slots, then append 64.
    tile_rows = original_pixels + [[0] * 128 for _ in range(32)]
    for tile in range(64):
        tx, ty = tile % 8 * 8, tile // 8 * 8
        ox, oy = tile % 16 * 8, 80 + tile // 16 * 8
        for dy in range(8):
            tile_rows[oy + dy][ox:ox + 8] = pixels[ty + dy][tx:tx + 8]
    original_meta = (game / BASE / "metatiles.bin").read_bytes()
    original_attributes = (game / BASE / "metatile_attributes.bin").read_bytes()
    if (len(original_meta), len(original_attributes)) != (144 * 16, 144 * 2):
        raise ValueError("Original Petalburg metatile count changed")
    native_meta, attributes = bytearray(original_meta), bytearray(original_attributes)
    current_map = (game / MAP).read_bytes()
    validate_map(current_map)
    map_bytes = bytearray(current_map)
    changed = []
    for y in range(4):
        for x in range(4):
            slot, old = y * 4 + x, ORIGINAL[y][x]
            offset = 2 * ((1 + y) * 24 + 10 + x)
            block = struct.unpack_from("<H", current_map, offset)[0]
            old_data = original_meta[(old - 512) * 16:(old - 511) * 16]
            if (x, y) in PRESERVED_DOOR:
                new_data = old_data
            else:
                start = FIRST_TILE + y * 16 + x * 2
                # Existing grass below genuine alpha prevents old facade pixels
                # leaking through the new art. Original attributes keep whether
                # the image is above or below the trainer sprite.
                refs = [0x2002, 0x2003, 0x2003, 0x2002]
                refs += [(PALETTE << 12) | value for value in (start, start + 1, start + 8, start + 9)]
                new_data = struct.pack("<8H", *refs)
            native_meta.extend(new_data)
            attributes.extend(original_attributes[(old - 512) * 2:(old - 511) * 2])
            struct.pack_into("<H", map_bytes, offset, (block & ~1023) | (FIRST_METATILE + slot))
            changed.append({"x": 10 + x, "y": 1 + y, "before": old, "after": FIRST_METATILE + slot,
                            "native_door_preserved": (x, y) in PRESERVED_DOOR})
    blobs = {NATIVE + "/tiles.png": png(128, 112, packed(tile_rows), palette=colors),
             NATIVE + "/metatiles.bin": bytes(native_meta),
             NATIVE + "/metatile_attributes.bin": bytes(attributes), MAP: bytes(map_bytes)}
    palettes = {}
    for slot in range(16):
        raw = palette_text(palette) if slot == PALETTE else (game / BASE / f"palettes/{slot:02}.pal").read_bytes()
        blobs[NATIVE + f"/palettes/{slot:02}.pal"] = raw
        palettes[slot] = _palette(raw)
    # Exact native composite preview, including retained ground/door layers.
    _, _, _, primary = indexed((game / "data/tilesets/primary/general/tiles.png").read_bytes())
    for slot in range(6):
        palettes[slot] = _palette((game / f"data/tilesets/primary/general/palettes/{slot:02}.pal").read_bytes())
    preview = [[[0, 0, 0, 0] for _ in range(64)] for _ in range(64)]
    for y in range(4):
        for x in range(4):
            refs = struct.unpack_from("<8H", native_meta, (144 + y * 4 + x) * 16)
            for layer in range(2):
                for part in range(4):
                    ref = refs[layer * 4 + part]
                    tile = ref & 1023
                    sheet, index = (primary, tile) if tile < 512 else (tile_rows, tile - 512)
                    for dy in range(8):
                        for dx in range(8):
                            sx, sy = (7 - dx if ref & 1024 else dx), (7 - dy if ref & 2048 else dy)
                            pixel = sheet[index // 16 * 8 + sy][index % 16 * 8 + sx]
                            if pixel:
                                preview[y * 16 + part // 2 * 8 + dy][x * 16 + part % 2 * 8 + dx] = [*palettes[ref >> 12][pixel], 255]
    preview_png = png(64, 64, [bytes(c for pixel in row for c in pixel) for row in preview])
    input_files = [BASE + "/" + name for name in ("tiles.png", "metatiles.bin", "metatile_attributes.bin")]
    input_files += [BASE + f"/palettes/{slot:02}.pal" for slot in range(16)]
    input_files += ["data/tilesets/primary/general/tiles.png"]
    input_files += [f"data/tilesets/primary/general/palettes/{slot:02}.pal" for slot in range(6)]
    report = {"schema_version": 1, "asset_sha256": sha256(image).hexdigest(),
              "converter_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
              "retained_map_sha256": ORIGINAL_MAP_SHA256,
              "retained_native_inputs": {name: sha256((game / name).read_bytes()).hexdigest() for name in input_files},
              "map": "HelixShelterTrail", "footprint": list(FOOTPRINT), "palette_slot": PALETTE,
              "source_art_modified": False, "native_door_animation": "retained_oldale_16x32",
              "changed_map_cells": changed, "collision_elevation_attributes": "preserved",
              "gameplay_acceptance": "requires_compiled_mgba_evidence",
              "files": {name: sha256(raw).hexdigest() for name, raw in blobs.items()}}
    return {**blobs, "building-integrated.png": preview_png}, report


def publish(asset, game, output, *, install=False):
    game = Path(game).resolve()
    root = Path(__file__).resolve().parents[1]
    if install and game == root / "game":
        raise ValueError("Native admission requires an explicit isolated game copy; shared game is protected")
    blobs, report = convert(Path(asset), Path(game))
    output = Path(output)
    if output.exists():
        raise ValueError("Use a new immutable building package directory")
    patch = (root / "assets/helix/native_field_hooks.patch").read_bytes()
    patch_needed = False
    if install:
        command = ["git", "apply", "--check", "-"]
        check = subprocess.run(command, cwd=game, input=patch, capture_output=True)
        if check.returncode == 0:
            patch_needed = True
        else:
            reverse = subprocess.run(["git", "apply", "--reverse", "--check", "-"], cwd=game, input=patch, capture_output=True)
            if reverse.returncode != 0:
                raise ValueError("Isolated game hooks differ; review native_field_hooks.patch before admission")
        report["native_hooks_sha256"] = sha256(patch).hexdigest()
    output.mkdir(parents=True)
    for name, raw in blobs.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    (output / "manifest.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if install:
        if patch_needed:
            subprocess.run(["git", "apply", "-"], cwd=game, input=patch, check=True)
        for name, raw in blobs.items():
            if name.startswith("data/"):
                target = Path(game) / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
    return report
