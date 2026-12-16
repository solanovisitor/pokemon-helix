"""Verify a model-composed title independently of earlier overlay experiments."""
from hashlib import sha256
import json
from pathlib import Path
import struct
from helix_title_sprite_assets import verify_compiled as verify_compiled_sprites

TITLE = Path("assets/helix/generated-title")
GRAPHICS = Path("game/graphics/helix_generated_title")
HEADER = Path("game/src/data/helix_generated_title.h")
DESCRIPTOR = (1, 240, 160, 601, 38464, 2048, 512, 15)
FILES = (GRAPHICS / "night.8bpp", GRAPHICS / "night.bin", GRAPHICS / "night.gbapal",
         HEADER, TITLE / "gba-preview.png", TITLE / "source-provenance.json")
SYMBOLS = ("gHelixGeneratedTitleDescriptor", "gHelixGeneratedTitleSourceHash",
           "gHelixGeneratedTitleTiles", "gHelixGeneratedTitleMap", "gHelixGeneratedTitlePalette")
CONVERSION = "nearest resize; 223-color median-cut; no dither; RGB555; no crop, painted pixels, panels or wordmark overlay"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_assets(root):
    root = Path(root)
    path = root / TITLE / "conversion.json"
    report = json.loads(path.read_bytes())
    require(report["schema_version"] == 1 and report["descriptor"] == list(DESCRIPTOR)
            and report["brand"] == "Pokémon Helix" and report["direction"] == "Noite Aurora"
            and report["conversion"] == CONVERSION, "generated title contract differs")
    require(report["source"] == str(TITLE / "source.png"), "unexpected source path")
    require(sha256((root / report["source"]).read_bytes()).hexdigest() == report["source_sha256"],
            "generated source changed")
    require(set(report["files"]) == {str(p) for p in FILES}, "title file inventory differs")
    for name, digest in report["files"].items():
        require(sha256((root / name).read_bytes()).hexdigest() == digest, "title asset changed: " + name)
    provenance = json.loads((root / TITLE / "source-provenance.json").read_bytes())
    require(provenance.get("source_sha256") == report["source_sha256"]
            and isinstance(provenance.get("prompt"), str) and bool(provenance["prompt"].strip()),
            "exact source provenance missing")
    tiles = (root / GRAPHICS / "night.8bpp").read_bytes()
    mapped = (root / GRAPHICS / "night.bin").read_bytes()
    palette = (root / GRAPHICS / "night.gbapal").read_bytes()
    require((len(tiles), len(mapped), len(palette)) == DESCRIPTOR[4:7]
            and tiles[:64] == bytes(64) and 0 < max(tiles) < 224,
            "title exceeds the reserved VRAM or palette budget")
    tilemap = struct.unpack("<1024H", mapped)
    require(all(tilemap[y * 32 + x] == (1 + y * 30 + x if x < 30 and y < 20 else 0)
                for y in range(32) for x in range(32)), "invalid native tilemap")
    colors = struct.unpack("<256H", palette)
    require(palette[:2] == bytes(2) and palette[448:] == bytes(64) and max(colors) < 0x8000,
            "invalid RGB555 or occupied reserved text colors")
    pixels = b"".join(struct.pack("<H", colors[tiles[tilemap[y // 8 * 32 + x // 8] * 64 + y % 8 * 8 + x % 8]])
                      for y in range(160) for x in range(240))
    require(sha256(pixels).hexdigest() == report["native_rgb555_sha256"], "native image round trip differs")
    lights = report["light_palette_indices"]
    require(1 <= len(lights) <= 4 and len(lights) == len(set(lights))
            and all(type(i) is int and 1 <= i < 224 for i in lights), "invalid light palette indices")
    return {**report, "conversion_sha256": sha256(path.read_bytes()).hexdigest()}


def verify_compiled(root, symbols, rom):
    if not any(name in symbols for name in SYMBOLS):
        return None
    require(all(name in symbols for name in SYMBOLS), "incomplete generated title symbols")
    report = verify_assets(root)
    contents = {
        SYMBOLS[0]: struct.pack("<8I", *DESCRIPTOR),
        SYMBOLS[1]: bytes.fromhex(report["source_sha256"]),
        SYMBOLS[2]: (Path(root) / GRAPHICS / "night.8bpp").read_bytes(),
        SYMBOLS[3]: (Path(root) / GRAPHICS / "night.bin").read_bytes(),
        SYMBOLS[4]: (Path(root) / GRAPHICS / "night.gbapal").read_bytes(),
    }
    for name, expected in contents.items():
        offset = symbols[name] - 0x08000000
        require(offset >= 0 and rom[offset:offset + len(expected)] == expected,
                "compiled generated title differs: " + name)
    result = {"brand": report["brand"], "direction": report["direction"], "source": report["source"],
            "source_sha256": report["source_sha256"], "conversion_sha256": report["conversion_sha256"],
            "asset_sha256": report["files"], "native_rgb555_sha256": report["native_rgb555_sha256"],
            "compiled_byte_identity": "passed",
            "native_visual_review": "required separately; conversion and compilation are insufficient"}
    motion = verify_compiled_sprites(root, symbols, rom)
    if motion is not None:
        result["sprite_motion"] = motion
    return result


def verify_build_manifest(root, build, elf_symbols, rom):
    present = any(name in elf_symbols for name in SYMBOLS)
    if not present:
        require("generated_presentation" not in build
                and not any(name in build["symbols"] for name in SYMBOLS),
                "historical ROM cannot claim generated Helix presentation")
        return None
    require(all(name in elf_symbols and build["symbols"].get(name) == elf_symbols[name]["address"]
                for name in SYMBOLS), "generated title symbols differ from ELF")
    motion_names = ("gHelixTitleSpriteFrames", "gHelixTitleSpriteDescriptor", "gHelixTitleSpriteRegions")
    if any(name in elf_symbols or name in build["symbols"] for name in motion_names):
        require(all(name in elf_symbols and build["symbols"].get(name) == elf_symbols[name]["address"]
                    for name in motion_names), "generated sprite symbols differ from ELF")
    title = verify_compiled(root, build["symbols"], rom)
    require(build.get("generated_presentation") == title, "generated title build proof missing or changed")
    return title
