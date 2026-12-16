"""Convert retained model sprite sheets to GBA formats without authoring pixels.

Two views, front left/back right, actual transparency, nearest resampling,
an adaptive shared RGB555 palette, and the compiled icon palette. Originals
are never changed. Inspect the decoded outputs before package acceptance.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path

from PIL import Image

spec = importlib.util.spec_from_file_location("roster_conversion", Path(__file__).with_name("convert-roster-art.py"))
conversion = importlib.util.module_from_spec(spec)
spec.loader.exec_module(conversion)


def convert(source_path: Path, output: Path) -> dict:
    source = Image.open(source_path).convert("RGBA")
    if source.getchannel("A").getextrema()[0] != 0:
        raise ValueError("Source requires actual transparency; request a corrected model output")
    width, height = source.size
    views = [conversion.fit(source.crop(box), (64, 64), (60, 56)) for box in
             ((0, 0, width // 2, height), (width // 2, 0, width, height))]
    visible = [pixel[:3] for view in views for pixel in view.getdata() if pixel[3] >= 128]
    strip = Image.new("RGB", (len(visible), 1))
    strip.putdata(visible)
    quantized = strip.quantize(colors=15, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette()[:45]
    colors = [(248, 0, 248)] + [conversion.rgb555(palette[i:i+3]) for i in range(0,45,3)]
    output.mkdir(parents=True, exist_ok=True)
    blobs = {}
    for role, view in zip(("front", "back"), views):
        native = conversion.indexed(view, colors)
        import io
        buffer = io.BytesIO()
        native.save(buffer, format="PNG", bits=4, transparency=0)
        blobs[role + ".png"] = buffer.getvalue()
        native.convert("RGBA").resize((512,512),Image.Resampling.NEAREST).save(output / (role+"-preview.png"))
    blobs["normal.pal"] = ("JASC-PAL\n0100\n16\n" + "\n".join(" ".join(map(str,c)) for c in colors)+"\n").encode()
    reference = Image.open(conversion.ROOT / "game/graphics/pokemon/lumifin/icon.png")
    palette = reference.getpalette()[:48]
    icon_colors = [conversion.rgb555(palette[i:i+3]) for i in range(0,48,3)]
    icon = Image.new("RGBA", (32,64))
    frame = conversion.fit(views[0],(32,32),(30,28))
    icon.paste(frame,(0,0)); icon.paste(frame,(0,32))
    buffer = io.BytesIO()
    conversion.indexed(icon,icon_colors).save(buffer,format="PNG",bits=4,transparency=0)
    blobs["icon.png"] = buffer.getvalue()
    for name, blob in blobs.items():
        target=output/name
        if target.exists() and target.read_bytes()!=blob:
            raise ValueError("Refusing to replace previously converted art; use a new output directory")
        target.write_bytes(blob)
    report={"source_sha256":sha256(source_path.read_bytes()).hexdigest(),
            "source_dimensions":list(source.size),"files":{n:sha256(b).hexdigest() for n,b in blobs.items()},
            "conversion":"Pillow11.3.0; split midpoint; alpha>=128; nearest fit60x56; shared adaptive15 RGB555 palette; no dithering; existing global icon palette3",
            "icon_palette_index":3}
    (output/"conversion.json").write_text(json.dumps(report,indent=2)+"\n")
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    print(json.dumps(convert(args.source,args.output)))
