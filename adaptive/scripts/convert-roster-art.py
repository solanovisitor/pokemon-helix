"""Mechanical conversion of a reviewed two-view sprite sheet to native GBA files.

Sources and accepted identities are retained. This never generates artwork.
uv run --no-project --with pillow==11.3.0 scripts/convert-roster-art.py SOURCE OUT
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def rgb555(color):
    return tuple((c >> 3) << 3 for c in color)


def fit(image, size, maximum):
    bounds = image.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()
    if bounds is None:
        raise ValueError("Empty sprite")
    image = image.crop(bounds)
    image.thumbnail(maximum, Image.Resampling.NEAREST)
    result = Image.new("RGBA", size)
    result.paste(image, ((size[0] - image.width) // 2, size[1] - image.height))
    return result


def indexed(image, colors):
    pixels = [0 if p[3] < 128 else min(range(1, 16),
              key=lambda i: sum((p[c] - colors[i][c]) ** 2 for c in range(3)))
              for p in image.getdata()]
    result = Image.new("P", image.size)
    flat = [component for color in colors for component in color]
    result.putpalette(flat + [0] * (768 - len(flat)))
    result.putdata(pixels)
    result.info["transparency"] = 0
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source = Image.open(args.source).convert("RGBA")
    if source.getchannel("A").getextrema()[0] != 0:
        raise ValueError("Reviewed source must retain actual transparency")
    width, height = source.size
    views = [fit(source.crop(box), (64, 64), (60, 56)) for box in
             ((0, 0, width // 2, height), (width // 2, 0, width, height))]
    # A reviewed shared palette explicitly retains the rare lavender edit marks.
    # Median cut alone discarded those small accents among the dark body colors.
    colors = [(248, 0, 248), (8, 8, 56), (24, 32, 88), (48, 56, 112),
              (56, 72, 144), (80, 104, 168), (104, 128, 192), (144, 168, 208),
              (152, 232, 192), (208, 176, 224), (232, 200, 240), (248, 248, 184),
              (240, 240, 168), (192, 216, 192), (248, 248, 240), (80, 184, 176)]
    args.output.mkdir(parents=True, exist_ok=True)
    for name, view in zip(("front", "back"), views):
        native = indexed(view, colors)
        native.save(args.output / (name + ".png"), bits=4, transparency=0)
        native.convert("RGBA").resize((512, 512), Image.Resampling.NEAREST).save(args.output / (name + "-preview.png"))
    (args.output / "normal.pal").write_text("JASC-PAL\n0100\n16\n" +
        "\n".join(" ".join(map(str, color)) for color in colors) + "\n")
    icon_reference = Image.open(ROOT / "game/graphics/pokemon/lumifin/icon.png")
    icon_palette = icon_reference.getpalette()[:48]
    icon_colors = [rgb555(icon_palette[i:i+3]) for i in range(0, 48, 3)]
    icon_frame = fit(views[0], (32, 32), (30, 28))
    icon_sheet = Image.new("RGBA", (32, 64))
    icon_sheet.paste(icon_frame, (0, 0))
    icon_sheet.paste(icon_frame, (0, 32))
    indexed(icon_sheet, icon_colors).save(args.output / "icon.png", bits=4, transparency=0)
    files = {name: sha256((args.output / name).read_bytes()).hexdigest()
             for name in ("front.png", "back.png", "icon.png", "normal.pal")}
    report = {"source_sha256": sha256(args.source.read_bytes()).hexdigest(),
              "source_dimensions": list(source.size), "files": files,
              "conversion": "Pillow11.3.0; split sheet at midpoint; alpha>=128; nearest fit60x56 bottom-centered; reviewed fixed15color RGB555 palette preserving lavender accents; no dithering; icon mapped to existing global palette3", "icon_palette_index": 3}
    (args.output / "conversion.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
