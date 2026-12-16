"""Read-only identity and ROM checks for the separately retained Helix title."""
from hashlib import sha256
import json
from pathlib import Path
import struct

TITLE = Path("assets/helix/title")
GRAPHICS = Path("game/graphics/helix_title")
HEADER = Path("game/src/data/helix_title_lights.h")
FILES = (GRAPHICS / "night.8bpp", GRAPHICS / "night.bin", GRAPHICS / "night.gbapal",
         HEADER, TITLE / "gba-preview.png", TITLE / "native-composition-preview.png", TITLE / "source-provenance.json")
DESCRIPTOR = (1, 240, 160, 601, 38464, 2048, 512, 15)
SYMBOLS = ("gHelixTitleDescriptor", "gHelixTitleSourceHash", "gHelixTitleWordmark",
           "gHelixTitleTiles", "gHelixTitleMap", "gHelixTitlePalette")
WORDMARK = (
    17, 17, 17, 31, 17, 17, 17,  # H
    31, 16, 16, 30, 16, 16, 31,  # E
    16, 16, 16, 16, 16, 16, 31,  # L
    31, 4, 4, 4, 4, 4, 31,      # I
    17, 17, 10, 4, 10, 17, 17,  # X
)
COMPOSITION = {"opaque_panels": [[40, 16, 184, 73], [160, 112, 80, 48]],
               "wordmark": "HELIX", "wordmark_origin": [62, 40], "wordmark_scale": 4,
               "preserves_scene": "Approved concept landscape; creature is illustrative, not NAUTIL or a saved individual",
               "native_text": [["POKéMON", 120, 21], ["NOITE AURORA", 120, 74],
                               ["START: JOGAR", 196, 116],
                               ["SELECT", 196, 130], ["CREDITOS", 196, 140]]}


def require(value, message):
    if not value:
        raise ValueError(message)


def verify_assets(root):
    root = Path(root)
    path = root / TITLE / "conversion.json"
    report = json.loads(path.read_bytes())
    require(report["schema_version"] == 1 and report["brand"] == "Pokémon Helix"
            and report["direction"] == "Noite Aurora" and report["descriptor"] == list(DESCRIPTOR)
            and report["native_composition"] == COMPOSITION, "title conversion contract differs")
    require(report["source"] == str(TITLE / "source.png"), "unexpected title source path")
    require(sha256((root / report["source"]).read_bytes()).hexdigest() == report["source_sha256"], "title source changed")
    require(set(report["files"]) == {str(p) for p in FILES}, "title asset inventory differs")
    for name, expected in report["files"].items():
        require(sha256((root / name).read_bytes()).hexdigest() == expected, "title asset changed: " + name)
    provenance = json.loads((root / TITLE / "source-provenance.json").read_bytes())
    require(provenance["source_sha256"] == report["source_sha256"] and isinstance(provenance["prompt"], str)
            and bool(provenance["prompt"].strip()), "title source provenance differs")
    tiles = (root / GRAPHICS / "night.8bpp").read_bytes()
    tilemap = (root / GRAPHICS / "night.bin").read_bytes()
    palette = (root / GRAPHICS / "night.gbapal").read_bytes()
    require((len(tiles), len(tilemap), len(palette)) == DESCRIPTOR[4:7]
            and tiles[:64] == bytes(64) and max(tiles) < 224, "title exceeds tile/palette budget")
    mapped = struct.unpack("<1024H", tilemap)
    require(max(mapped) < 601 and all(mapped[y * 32 + x] == (1 + y * 30 + x if x < 30 and y < 20 else 0)
            for y in range(32) for x in range(32)), "title tilemap exceeds the visible 240x160 canvas")
    require(palette[448:] == bytes(64) and all(color < 0x8000 for color in struct.unpack("<256H", palette)),
            "title occupies reserved native text colors or invalid RGB555 bits")
    indices = report["light_palette_indices"]
    require(len(indices) <= 4 and len(set(indices)) == len(indices) and all(type(i) is int and 1 <= i < 224 for i in indices),
            "title animated colors overlap backdrop/text")
    return {**report, "conversion_sha256": sha256(path.read_bytes()).hexdigest()}


def verify_compiled(root, symbols, rom):
    """A legacy build has no Helix symbols; never relabel its historical title."""
    if not any(name in symbols for name in SYMBOLS):
        return None
    require(all(name in symbols for name in SYMBOLS), "incomplete native Helix title symbols")
    report = verify_assets(root)
    contents = {
        "gHelixTitleDescriptor": struct.pack("<8I", *DESCRIPTOR),
        "gHelixTitleSourceHash": bytes.fromhex(report["source_sha256"]),
        "gHelixTitleWordmark": bytes(WORDMARK),
        "gHelixTitleTiles": (Path(root) / GRAPHICS / "night.8bpp").read_bytes(),
        "gHelixTitleMap": (Path(root) / GRAPHICS / "night.bin").read_bytes(),
        "gHelixTitlePalette": (Path(root) / GRAPHICS / "night.gbapal").read_bytes(),
    }
    for symbol, expected in contents.items():
        offset = symbols[symbol] - 0x08000000
        require(offset >= 0 and rom[offset:offset + len(expected)] == expected, "compiled title differs: " + symbol)
    return {"brand": report["brand"], "direction": report["direction"], "source": report["source"],
            "source_sha256": report["source_sha256"], "conversion_sha256": report["conversion_sha256"],
            "asset_sha256": report["files"], "compiled_byte_identity": "passed",
            "native_visual_review": "required separately; conversion and compilation are insufficient"}


def verify_build_manifest(root, build, elf_symbols, rom):
    """Distinguish an actual historical title from a new title missing its proof."""
    present = any(name in elf_symbols for name in SYMBOLS)
    if not present:
        require("presentation" not in build and not any(name in build["symbols"] for name in SYMBOLS),
                "historical ROM cannot claim a new Helix presentation")
        return None
    require(all(name in elf_symbols and build["symbols"].get(name) == elf_symbols[name]["address"] for name in SYMBOLS),
            "Helix title symbols differ from retained ELF")
    title = verify_compiled(root, build["symbols"], rom)
    require(build.get("presentation") == title, "Helix title descriptor requires its exact presentation manifest")
    return title
