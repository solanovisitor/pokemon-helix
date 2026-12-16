"""Compile the generated beacon reference into an indexed GBA sprite.

Run: uv run --no-project --with pillow==11.3.0 scripts/convert-beacon.py
This is an offline format conversion; it does not call an image provider.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / "assets/signal-beacon/concept.png"
image = Image.open(source).convert("RGBA")
mask = image.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
image = image.crop(mask.getbbox())
image.thumbnail((14, 24), Image.Resampling.NEAREST)
canvas = Image.new("RGBA", (16, 32), (0, 0, 0, 0))
canvas.paste(image, ((16 - image.width) // 2, 31 - image.height))
opaque = canvas.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
quantized = canvas.convert("RGB").quantize(colors=15, dither=Image.Dither.NONE)
palette = [255, 0, 255] + quantized.getpalette()[:45]
palette = [round(c / 8) * 8 if c < 248 else 248 for c in palette]
output = Image.new("P", (16, 32))
output.putpalette(palette + [0] * (768 - len(palette)))
output.putdata([index + 1 if alpha else 0 for index, alpha in zip(quantized.getdata(), opaque.getdata())])
destination = ROOT / "game/graphics/object_events/pics/misc/signal_beacon.png"
output.save(destination, bits=4, transparency=0)
colors = [" ".join(str(c) for c in palette[n:n+3]) for n in range(0,48,3)]
(ROOT / "game/graphics/object_events/palettes/signal_beacon.pal").write_text("JASC-PAL\n0100\n16\n" + "\n".join(colors) + "\n")
print(f"Created {destination}: 16x32, 4bpp, index 0 transparent, 16 palette entries")
