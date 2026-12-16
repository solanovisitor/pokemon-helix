"""Read-only exact comparison of Lumifin's native battle back sprite.

uv run --offline --with pillow==11.3.0 python scripts/verify-companion-art.py RUN/companion-report.json
Only a JSON evidence file is written; source images, screenshots and ROM stay unchanged.
Defaults to the first named stationary battle checkpoint at native coordinates (40,48).
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.lifecycle import DEMO_ART_SHA256, DEMO_GENOTYPE, DEMO_ID

SPEC = importlib.util.spec_from_file_location("lifecycle_pixels", ROOT / "scripts/verify-lifecycle-art.py")
LIFECYCLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LIFECYCLE)


def verify(report_path: Path, checkpoint_name: str, x: int, y: int, occurrence: int = 0) -> dict:
    if not 0 <= x <= 176 or not 0 <= y <= 96:
        raise ValueError("complete 64x64 sprite must fit inside the native screenshot")
    report_raw = report_path.read_bytes()
    report = json.loads(report_raw)
    matches = [checkpoint for checkpoint in report["checkpoints"] if checkpoint["name"] == checkpoint_name]
    if not 0 <= occurrence < len(matches):
        raise ValueError("requested named battle checkpoint occurrence is unavailable")
    checkpoint = matches[occurrence]
    screenshot = Path(checkpoint["screenshot"])
    screen_raw = screenshot.read_bytes()
    if sha256(screen_raw).hexdigest() != checkpoint["screenshot_sha256"]:
        raise ValueError("battle screenshot changed since state capture")
    screen = LIFECYCLE.decode_screenshot(screen_raw)

    build = json.loads((report_path.parent / "build.json").read_bytes())
    rom = (report_path.parent / "emerald-hack.gba").read_bytes()
    if sha256(rom).hexdigest() != report["rom_sha256"] or build["rom_sha256"] != report["rom_sha256"]:
        raise ValueError("run ROM, build and checkpoint report differ")
    layout_offset = build["symbols"]["gAuroraCompanionLayout"] - 0x08000000
    expected_species, expected_personality = struct.unpack_from("<II", rom, layout_offset)
    state = checkpoint["state"]
    registry = state["individual"]
    companion = state["companion"]
    active = next((mon for mon in companion["party"] if mon["slot"] == companion["active_party_slot"]), None)
    if (registry.get("valid") is not True or registry.get("individual_id") != DEMO_ID
            or registry.get("genome") != DEMO_GENOTYPE or registry.get("asset_sha256") != DEMO_ART_SHA256
            or active is None or active["checksum_valid"] is not True
            or active["species"] != expected_species or active["personality"] != expected_personality):
        raise ValueError("native active battler and saved individual do not match")

    asset_folder = ROOT / "assets/identity/lineage" / DEMO_ID
    provenance = json.loads((asset_folder / "back-provenance.json").read_bytes())
    sprite_path = ROOT / "game/graphics/pokemon/lumifin/back.png"
    sprite_raw = sprite_path.read_bytes()
    if (sha256(sprite_raw).hexdigest() != provenance["gba_png_sha256"]
            or sprite_raw != (asset_folder / "back-64x64.png").read_bytes()
            or sha256((asset_folder / "back-source.png").read_bytes()).hexdigest() != provenance["source_sha256"]):
        raise ValueError("back artwork no longer matches its preserved provenance")
    front_payload = (asset_folder / "front-64x64.4bpp").read_bytes() + (asset_folder / "front-64x64.gbapal").read_bytes()
    if sha256(front_payload).hexdigest() != DEMO_ART_SHA256:
        raise ValueError("original front artwork payload changed")

    palette_path = ROOT / "game/graphics/pokemon/lumifin/normal.pal"
    palette_raw = palette_path.read_bytes()
    lines = palette_raw.decode("ascii").splitlines()
    if lines[:3] != ["JASC-PAL", "0100", "16"] or len(lines) != 19:
        raise ValueError("unexpected shared GBA palette format")
    palette = [tuple(map(int, line.split())) for line in lines[3:]]
    if any(len(color) != 3 or any(not 0 <= channel <= 248 or channel & 7 for channel in color) for color in palette):
        raise ValueError("shared palette must be aligned to RGB555")
    with Image.open(sprite_path) as sprite:
        if sprite.mode != "P" or sprite.size != (64, 64) or sprite.info.get("transparency") != 0:
            raise ValueError("expected indexed 64x64 artwork with index-zero transparency")
        if sprite.getpalette()[:48] != [channel for color in palette for channel in color]:
            raise ValueError("source sprite and shared battle palette differ")
        indices = list(sprite.getdata())
    visible = [(position, index) for position, index in enumerate(indices) if index]
    actual = [tuple(screen[((y + position // 64) * 240 + x + position % 64) * 3:
                           ((y + position // 64) * 240 + x + position % 64) * 3 + 3]) for position, _ in visible]
    counts = {}
    for name, expand in {
        "left_shift_3": lambda value: value << 3,
        "bit_replication": lambda value: (value << 3) | (value >> 2),
    }.items():
        expected = [tuple(expand(channel >> 3) for channel in palette[index]) for _, index in visible]
        counts[name] = sum(a == b for a, b in zip(actual, expected))
    matched = next((name for name, count in counts.items() if count == len(visible)), None)
    return {
        "schema_version": 1, "suite": "companion-battle-exact-back-pixels", "status": "passed" if matched else "failed",
        "report": str(report_path.resolve()), "report_sha256": sha256(report_raw).hexdigest(),
        "input_run_status": report.get("status"), "checkpoint": checkpoint_name,
        "checkpoint_occurrence": occurrence, "rom_sha256": report["rom_sha256"],
        "screenshot": str(screenshot), "screenshot_sha256": sha256(screen_raw).hexdigest(),
        "individual_id": DEMO_ID, "genotype_hex": DEMO_GENOTYPE, "state_identity_matches": True,
        "native_battler": active, "sprite": str(sprite_path), "sprite_sha256": sha256(sprite_raw).hexdigest(),
        "palette": str(palette_path), "palette_sha256": sha256(palette_raw).hexdigest(),
        "preserved_front_payload_sha256": DEMO_ART_SHA256,
        "crop": {"x": x, "y": y, "width": 64, "height": 64},
        "visible_pixels": len(visible), "transparent_source_pixels": indices.count(0),
        "palette_pixel_counts": {str(index): count for index, count in sorted(Counter(indices).items()) if index},
        "exact_matches_by_rgb555_expansion": counts, "matched_expansion": matched,
        "visible_rgb_sha256": sha256(bytes(channel for pixel in actual for channel in pixel)).hexdigest(),
        "method": "Every nontransparent source pixel compared at native coordinates using exact RGB555 expansion; no scaling, repainting or similarity tolerance.",
        "scope": "Back-sprite rendering and matching active native identity at this checkpoint; this alone does not prove battle victory, storage or reload.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--checkpoint", default="lumifin-back-and-authored-moves")
    parser.add_argument("--occurrence", type=int, default=0, help="zero-based occurrence when a checkpoint name repeats")
    parser.add_argument("--x", type=int, default=40)
    parser.add_argument("--y", type=int, default=48)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(args.report, args.checkpoint, args.x, args.y, args.occurrence)
    output = args.output or args.report.with_name("battle-art-pixels.json")
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"status": result["status"], "visible_pixels": result["visible_pixels"],
                      "matched_expansion": result["matched_expansion"], "evidence": str(output.resolve())}))
    if result["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
