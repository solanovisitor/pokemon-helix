"""Convert the once-authored back artwork to Lumifin's immutable GBA palette.

This is a mechanical format conversion, not image generation. The source is
preserved, and the existing front portrait and its palette are never changed.
uv run --no-project --with pillow==11.3.0 scripts/convert-lumifin-back.py
"""
from hashlib import sha256
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT / "assets/identity/lineage/52e2b3deffe5fb017a34a2d1"


def main():
    source = ASSET / "back-source.png"
    front = Image.open(ASSET / "front-64x64.png")
    colors = front.getpalette()[:48]
    palette = [tuple(colors[i:i + 3]) for i in range(0, 48, 3)]
    image = Image.open(source).convert("RGBA")
    alpha = image.getchannel("A")
    assert alpha.getextrema()[0] == 0, "Generated source must have transparency"
    bounds = alpha.point(lambda a: 255 if a >= 128 else 0).getbbox()
    assert bounds is not None
    image = image.crop(bounds)
    image.thumbnail((60, 56), Image.Resampling.NEAREST)
    canvas = Image.new("RGBA", (64, 64))
    canvas.paste(image, ((64 - image.width) // 2, 64 - image.height))
    pixels = [0 if p[3] < 128 else min(range(1, 16),
              key=lambda i: sum((p[c] - palette[i][c]) ** 2 for c in range(3)))
              for p in canvas.getdata()]
    result = Image.new("P", (64, 64))
    result.putpalette(colors + [0] * (768 - len(colors)))
    result.putdata(pixels)
    result.info["transparency"] = 0
    output = ROOT / "game/graphics/pokemon/lumifin/back.png"
    result.save(output, bits=4, transparency=0)
    result.save(ASSET / "back-64x64.png", bits=4, transparency=0)
    result.convert("RGBA").resize((512, 512), Image.Resampling.NEAREST).save(ASSET / "back-preview-8x.png")
    provenance = {
        "individual_id": ASSET.name,
        "tool": "built-in imagegen",
        "purpose": "Authored back view for the existing individual; no genome interpretation or battle balance changes.",
        "prompt_file": "back-prompt.txt",
        "source_sha256": sha256(source.read_bytes()).hexdigest(),
        "reference_sha256": sha256((ASSET / "preview-8x.png").read_bytes()).hexdigest(),
        "gba_png_sha256": sha256(output.read_bytes()).hexdigest(),
        "conversion": "Pillow 11.3.0; alpha>=128; nearest fit60x56 bottom-centered; nearest existing front RGB555 palette color; no dithering",
        "front_payload_sha256": "9b4c4947b3eb15d025469d1a5ae4e0b17bdd23f8e1964d199aea613e189eb0b5",
    }
    (ASSET / "back-provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(json.dumps(provenance))


if __name__ == "__main__":
    main()
