#!/usr/bin/env python3
"""Prepare lossless contact sheets for human/model visual inspection.

This never modifies emulator screenshots or marks a run as visually accepted.
Use the bundled Pillow interpreter through uv; no project dependency is added.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def prepare(report: Path, output: Path, prior_manifests: list[Path]):
    report_bytes = report.read_bytes()
    data = json.loads(report_bytes)
    excluded = set()
    for prior in prior_manifests:
        excluded.update(item["sha256"] for item in json.loads(prior.read_text())["unique_images"])
    unique = {}
    for index, checkpoint in enumerate(data["checkpoints"], 1):
        path = Path(checkpoint["screenshot"]).resolve()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != checkpoint["screenshot_sha256"]:
            raise ValueError(f"Screenshot hash mismatch: {path}")
        alias = {"checkpoint": index, "name": checkpoint["name"], "path": str(path)}
        if digest not in unique:
            unique[digest] = {"sha256": digest, "representative": alias, "aliases": []}
        unique[digest]["aliases"].append(alias)
    selected = [item for digest, item in unique.items() if digest not in excluded]
    output.mkdir(parents=True, exist_ok=False)
    font = ImageFont.load_default(size=9)
    sheets = []
    for start in range(0, len(selected), 16):
        sheet = Image.new("RGB", (960, 792), "#eeeeee")
        drawing = ImageDraw.Draw(sheet)
        drawing.text((5, 5), f"{report.parent.name} | sheet {start // 16 + 1} | native pixels, no resampling",
                     fill="black", font=font)
        for offset, item in enumerate(selected[start:start + 16]):
            x, y = (offset % 4) * 240, 24 + (offset // 4) * 192
            representative = item["representative"]
            with Image.open(representative["path"]) as original:
                if original.size != (240, 160):
                    raise ValueError(f"Expected native240x160: {representative['path']}")
                sheet.paste(original.convert("RGB"), (x, y))
            label = f"{representative['checkpoint']:03d} {representative['name']}"
            drawing.text((x + 3, y + 162), label[:44], fill="black", font=font)
            drawing.text((x + 3, y + 176), item["sha256"][:16], fill="#444444", font=font)
            item["sheet"] = f"sheet-{start // 16 + 1:02d}.png"
            item["cell"] = offset + 1
        name = output / f"sheet-{start // 16 + 1:02d}.png"
        sheet.save(name)
        sheets.append({"path": str(name.resolve()), "sha256": hashlib.sha256(name.read_bytes()).hexdigest()})
    manifest = {
        "status": "contact_sheets_prepared_visual_inspection_required",
        "report": str(report.resolve()), "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "report_status": data["status"], "rom_sha256": data["rom_sha256"],
        "elf_sha256": data["elf_sha256"], "checkpoint_count": len(data["checkpoints"]),
        "unique_image_count": len(unique), "new_unique_image_count": len(selected),
        "prior_manifests": [str(path.resolve()) for path in prior_manifests],
        "unique_images": selected, "sheets": sheets,
        "method": "SHA-256 deduplication;240x160 originals pasted without resampling;4x4 cells",
        "limitations": "Preparation is not visual inspection, native acceptance, or proof of playability.",
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return {key: manifest[key] for key in ("checkpoint_count", "unique_image_count", "new_unique_image_count", "sheets")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--prior-manifest", type=Path, action="append", default=[])
    args = parser.parse_args()
    print(json.dumps(prepare(args.report, args.output, args.prior_manifest), indent=2))


if __name__ == "__main__":
    main()
