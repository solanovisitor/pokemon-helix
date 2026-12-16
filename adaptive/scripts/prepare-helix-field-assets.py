"""Validate the retained generated field kit with the existing agent visual tool.

No inference, key discovery or save access. Native Bag installation is explicit;
building admission is a separate tileset operation. Originals are retained.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game_agents.visual_asset_tool import VisualAssetConfig, VisualAssetRuntime, build_visual_asset_tool
from genetics.adventure_package import publish
from genetics.roster import decode_png, gba_asset

SOURCES = ROOT / "assets/helix/field-kit/v3"
OUTPUT = ROOT / "artifacts/helix-field-assets"
BRIEFS = {
    "trainer-bag": ("trainer_bag", "An oversized charcoal technical backpack with silver clasps, asymmetric utility pockets and a plain chalk tab; six pocket views with no logos or emblems."),
    "research-post": ("building", "A contemporary field research post with a graphite slab roof, pale concrete, smoked glass and restrained cyan light, without logos or emblems."),
}


def retain_json(path: Path, value: dict) -> None:
    publish(path, (json.dumps(value, indent=2, sort_keys=True) + "\n").encode())


def prepare() -> dict:
    results = {}
    for name, (asset_type, brief) in BRIEFS.items():
        source = SOURCES / f"{name}-source.png"
        prompt = (SOURCES / f"{name}-prompt.txt").read_text().strip()
        runtime = VisualAssetRuntime(
            OUTPUT / "visual-cache",
            config=VisualAssetConfig(mode="imported", model="host-supplied-image"),
            imported_image=source.read_bytes(),
            # Public tool prose excludes slash/path syntax. Retain the exact
            # generation prompt separately, with its hash in provenance.json.
            import_provenance={"source": "built_in_imagegen", "prompt": prompt.replace("/", " or "), "model": None},
        )
        tool = build_visual_asset_tool(runtime)
        result = tool.invoke({"asset_type": asset_type, "prompts": [brief]})
        if result["status"] != "ready":
            raise ValueError(f"Visual tool rejected {name}: {result}")
        cached = OUTPUT / "visual-cache" / result["request_id"]
        native = SOURCES / name
        for filename in ("source.png", "asset.png", "asset.4bpp", "palette.gbapal", "manifest.json"):
            publish(native / filename, (cached / filename).read_bytes())
        stable_result = {**result, "cache_hit": False}
        retain_json(native / "tool-result.json", stable_result)
        results[name] = {"asset_id": result["asset_id"], "request_id": result["request_id"],
                         "source_sha256": sha256(source.read_bytes()).hexdigest(),
                         "generation_prompt_sha256": sha256((SOURCES / f"{name}-prompt.txt").read_bytes()).hexdigest(),
                         "path": str(native.relative_to(ROOT))}
        print(f"{name}: validated through generate_visual_asset; {native}")
    retain_json(SOURCES / "provenance.json", {
        "generation": "built-in image_gen tool", "model_identifier": None,
        "assets": results, "reference_images": [],
        "direction": "User-requested2026 avant-garde technical fashion, no logos or DNA emblems",
        "tool_provenance_normalization": "Slash punctuation expanded to or; exact original prompts retained alongside source PNGs",
        "upstream_revision": "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f",
        "conversion": "Existing VisualAssetRuntime imported mode through its StructuredTool",
        "native_admission": "Separate explicit Bag and research-post integration; technical ready alone is not admission",
    })
    return results


def install_bag(game: Path) -> None:
    game = game.resolve()
    if game == ROOT / "game":
        raise ValueError("Use an explicit isolated game copy; the shared checkout is protected")
    native = SOURCES / "trainer-bag"
    raw = (native / "asset.png").read_bytes()
    tiles, palette = gba_asset(raw, width=64, height=384)
    if (tiles != (native / "asset.4bpp").read_bytes()
            or palette != (native / "palette.gbapal").read_bytes()
            or len(tiles) != 0x3000 or len(palette) != 32):
        raise ValueError("Bag PNG, six native frames and palette differ")
    if len({tiles[i:i + 2048] for i in range(0, len(tiles), 2048)}) != 6:
        raise ValueError("Six distinct Bag pocket views are required")
    _, _, _, _, chunks, _ = decode_png(raw)
    colors = list(zip(*(iter(chunks[b"PLTE"]),) * 3))
    pal = ("JASC-PAL\n0100\n16\n" + "\n".join(" ".join(map(str, rgb)) for rgb in colors) + "\n").encode()
    installed = {"game/graphics/bag/bag_male.png": raw,
                 "game/graphics/bag/bag_female.png": raw,
                 "game/graphics/bag/bag.pal": pal}
    backup = OUTPUT / "pre-restyle"
    prior = backup / "bag-originals.json"
    if not prior.exists():
        originals = {}
        for relative in installed:
            content = (game / Path(relative).relative_to("game")).read_bytes()
            publish(backup / relative, content)
            originals[relative] = sha256(content).hexdigest()
        retain_json(prior, originals)
    originals = json.loads(prior.read_text())
    for relative, content in installed.items():
        current = (game / Path(relative).relative_to("game")).read_bytes()
        if current != content and sha256(current).hexdigest() != originals[relative]:
            raise ValueError(f"Bag source changed after backup: {relative}")
    for relative, content in installed.items():
        (game / Path(relative).relative_to("game")).write_bytes(content)
    retain_json(OUTPUT / "bag-integration.json", {
        "asset_manifest_sha256": sha256((native / "manifest.json").read_bytes()).hexdigest(),
        "installed": {relative: sha256(content).hexdigest() for relative, content in installed.items()},
        "originals": originals, "native_size": [64, 384], "frame_bytes": 2048,
        "game_directory": str(game),
        "frames": ["closed", "items", "key_items", "poke_balls", "tm_hm", "berries"],
        "both_trainer_presentations": "same field-research backpack",
        "item_behavior": "unchanged", "save_format": "unchanged",
    })
    print("Installed Bag art for both trainer presentations; six original frame indices retained.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-bag", action="store_true", help="Install verified Bag PNG/palette after retaining originals")
    parser.add_argument("--game", type=Path, help="Explicit isolated game checkout for Bag installation")
    args = parser.parse_args()
    if args.install_bag and args.game is None:
        parser.error("--install-bag requires --game with an isolated checkout")
    prepare()
    if args.install_bag:
        install_bag(args.game)
