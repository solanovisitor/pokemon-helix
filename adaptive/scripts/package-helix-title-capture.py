#!/usr/bin/env python3
"""Losslessly package 128 real mGBA screenshots; this does not accept their art.

Run with uv run --offline --with pillow==11.3.0 python <this script>
    --run-dir RUN --build-dir BUILD --output-dir NEW_DIRECTORY
The input is title-frames.tsv plus screenshots/title-motion-NNN.png. No image
is painted, resized, cropped, interpolated, quantized or omitted.
"""

from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

from PIL import GifImagePlugin, Image, __version__ as PILLOW_VERSION


ROOT = Path(__file__).resolve().parents[1]
COUNT = 128
STRIDE = 4
FPS = Fraction("59.7275")
SIZE = (240, 160)
# Inclusive bounds, matching the title's protected original composition.
PROTECTED = {
    "full_title": (74, 0, 166, 54),
    "trainer": (94, 96, 113, 124),
}
ANIMATED = {
    "companion": (111, 106, 141, 128),
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_identity(path: Path) -> dict:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest}


def read_json(path: Path) -> tuple[dict, dict]:
    data = path.read_bytes()
    return json.loads(data), {"path": str(path), "bytes": len(data), "sha256": sha_bytes(data)}


def read_capture(run: Path) -> tuple[list[dict], dict]:
    path = run / "title-frames.tsv"
    data = path.read_bytes()
    lines = data.decode("utf-8").splitlines()
    if lines and lines[0] == "index\ttitleframe\tname\thardwareticks":
        lines = lines[1:]
    require(len(lines) == COUNT, f"Expected {COUNT} TSV rows, got {len(lines)}")
    rows = []
    for index, line in enumerate(lines):
        columns = line.split("\t")
        require(len(columns) == 4, f"Row {index}: expected exactly four columns")
        position, frame, name, ticks = columns
        require(int(position) == index, f"Row {index}: indices must be exactly 0..127")
        require(name == f"title-motion-{index:03d}.png", f"Row {index}: unexpected screenshot name")
        frame, ticks = int(frame), int(ticks)
        require(0 <= frame <= 65535 and ticks > 0, f"Row {index}: invalid native frame/hardware tick")
        rows.append({"index": index, "title_frame": frame, "name": name, "hardware_ticks": ticks})
    require(rows[0]["title_frame"] >= 512 and rows[0]["title_frame"] % 512 == 0,
            "Capture must start on a settled 512-frame native cycle boundary")
    bad_native, bad_hardware = [], []
    for prior, row in zip(rows, rows[1:]):
        native_delta = (row["title_frame"] - prior["title_frame"]) % 65536
        hardware_delta = row["hardware_ticks"] - prior["hardware_ticks"]
        if native_delta != STRIDE:
            bad_native.append((row["index"], native_delta))
        if hardware_delta != STRIDE:
            bad_hardware.append((row["index"], hardware_delta))
    require(not bad_native, f"Native cadence failed ({len(bad_native)} intervals): {bad_native[:8]}")
    require(not bad_hardware,
            f"Hardware cadence failed ({len(bad_hardware)} intervals): {bad_hardware[:8]}; no initial exception is allowed")
    return rows, {"path": str(path), "bytes": len(data), "sha256": sha_bytes(data)}


def exact_palette(rgb: Image.Image) -> tuple[Image.Image, int]:
    colors = rgb.getcolors(maxcolors=256)
    require(colors is not None, "A screenshot contains more than 256 RGB colors; lossless GIF refused")
    palette = sorted(color for _, color in colors)
    index = {color: position for position, color in enumerate(palette)}
    indexed = Image.frombytes("P", SIZE, bytes(index[pixel] for pixel in rgb.getdata()))
    channels = [channel for color in palette for channel in color]
    indexed.putpalette(channels + [0] * (768 - len(channels)))
    require(indexed.convert("RGB").tobytes() == rgb.tobytes(), "Exact palette round-trip failed")
    return indexed, len(palette)


def durations_ms() -> list[int]:
    # GIF delays are whole centiseconds. Rounded cumulative boundaries avoid
    # drift; literal 60/70 alternation would incorrectly average only 65 ms.
    interval_cs = STRIDE * 100 / FPS
    boundaries = [int(index * interval_cs + Fraction(1, 2)) for index in range(COUNT + 1)]
    durations = [(end - start) * 10 for start, end in zip(boundaries, boundaries[1:])]
    require(set(durations) == {60, 70}, "Unexpected GIF delay distribution")
    return durations


def make_gif(frames: list[Image.Image], durations: list[int]) -> bytes:
    output = BytesIO()
    # Explicit frame records retain identical adjacent frames. Image.save with
    # save_all may merge them, even with optimization disabled.
    header, _ = GifImagePlugin.getheader(frames[0], info={"loop": 0, "optimize": False})
    for block in header:
        output.write(block)
    for frame, duration in zip(frames, durations):
        for block in GifImagePlugin.getdata(frame, duration=duration, disposal=1,
                                           include_color_table=True, optimize=False):
            output.write(block)
    output.write(b";")
    return output.getvalue()


def changed_pixels(first: bytes, second: bytes) -> set[int]:
    return {offset // 3 for offset in range(0, len(first), 3)
            if first[offset:offset + 3] != second[offset:offset + 3]}


def rectangle_stats(changed: set[int], rectangle: tuple[int, int, int, int]) -> dict:
    left, top, right, bottom = rectangle
    count = sum(left <= pixel % SIZE[0] <= right and top <= pixel // SIZE[0] <= bottom
                for pixel in changed)
    return {"inclusive_bounds": list(rectangle), "distinct_changed_pixels": count, "unchanged": count == 0}


def package(args: argparse.Namespace) -> dict:
    require(PILLOW_VERSION == "11.3.0", f"Use pinned Pillow 11.3.0; found {PILLOW_VERSION}")
    run, build_dir = args.run_dir.resolve(), args.build_dir.resolve()
    output_dir = args.output_dir.absolute()
    require(not output_dir.exists() and not output_dir.is_symlink(), f"Refusing existing output: {output_dir}")
    rows, capture_identity = read_capture(run)
    build, build_identity = read_json(build_dir / "build.json")
    run_build, run_build_identity = read_json(run / "build.json")
    run_metadata, run_identity = read_json(run / "run.json")
    require(build.get("exit_code") == 0, "Build manifest does not record successful compilation")
    identities = {}
    for kind, path in (("rom", run / "emerald-hack.gba"), ("elf", build_dir / "pokeemerald.elf")):
        identity = file_identity(path)
        expected = build.get(f"{kind}_sha256")
        require(expected and identity["sha256"] == expected == run_build.get(f"{kind}_sha256"),
                f"{kind.upper()} identity differs from build/run manifests")
        identities[kind] = identity
    require(run_metadata.get("rom_sha256") == identities["rom"]["sha256"], "Run metadata ROM mismatch")
    built_rom = file_identity(build_dir / "pokeemerald.gba")
    require(built_rom["sha256"] == identities["rom"]["sha256"], "Run ROM differs from retained build ROM")
    presentation = build.get("generated_presentation", {})
    source = file_identity(args.source.resolve())
    require(source["sha256"] == presentation.get("source_sha256"), "Generated source differs from build manifest")
    require(build.get("source_identity_sha256") == run_build.get("source_identity_sha256")
            and bool(build.get("source_identity_sha256")), "Build/run source identities missing or different")

    durations = durations_ms()
    frames, rgb_frames, union = [], [], set()
    for row, duration in zip(rows, durations):
        path = run / "screenshots" / row["name"]
        data = path.read_bytes()
        with Image.open(BytesIO(data)) as original:
            require(original.format == "PNG" and original.size == SIZE,
                    f"{row['name']}: expected a 240x160 PNG")
            require(getattr(original, "n_frames", 1) == 1, f"{row['name']}: animated PNG refused")
            rgba = original.convert("RGBA")
            require(rgba.getchannel("A").getextrema() == (255, 255), f"{row['name']}: transparency refused")
            rgb = original.convert("RGB")
        indexed, color_count = exact_palette(rgb)
        pixels = rgb.tobytes()
        changes = changed_pixels(rgb_frames[0], pixels) if rgb_frames else set()
        prior_changes = changed_pixels(rgb_frames[-1], pixels) if rgb_frames else set()
        union.update(changes)
        row.update({"png_sha256": sha_bytes(data), "rgb_sha256": sha_bytes(pixels),
                    "color_count": color_count, "duration_ms": duration,
                    "changed_pixels_from_first": len(changes),
                    "changed_pixels_from_previous": len(prior_changes)})
        frames.append(indexed)
        rgb_frames.append(pixels)

    gif = make_gif(frames, durations)
    with Image.open(BytesIO(gif)) as decoded:
        require(decoded.n_frames == COUNT, f"GIF has {decoded.n_frames} frames instead of {COUNT}")
        require(decoded.info.get("loop") == 0, "GIF does not loop forever")
        for index, (pixels, duration) in enumerate(zip(rgb_frames, durations)):
            decoded.seek(index)
            require(decoded.size == SIZE and decoded.convert("RGB").tobytes() == pixels,
                    f"Decoded GIF frame {index} differs from original PNG RGB pixels")
            require(decoded.info.get("duration") == duration, f"GIF frame {index} delay differs")
            rows[index]["gif_decoded_rgb_identical"] = True

    protected = {name: rectangle_stats(union, bounds) for name, bounds in PROTECTED.items()}
    animated = {name: rectangle_stats(union, bounds) for name, bounds in ANIMATED.items()}
    bounds = None
    if union:
        bounds = [min(pixel % 240 for pixel in union), min(pixel // 240 for pixel in union),
                  max(pixel % 240 for pixel in union), max(pixel // 240 for pixel in union)]
    expected_duration = COUNT * STRIDE * 1000 / FPS
    report = {
        "schema": 1,
        "purpose": "Lossless format transcode of actual mGBA screenshots; no generated or edited pixels",
        "validation": {"native_and_hardware_cadence": "passed", "gif_pixels_and_delays": "passed",
                       "protected_regions_unchanged": all(region["unchanged"] for region in protected.values())},
        "visual_acceptance": "NOT AUTOMATICALLY ACCEPTED: human inspection of the actual animation is required",
        "run_directory": str(run), "build_directory": str(build_dir),
        "identity": {**identities, "retained_build_rom": built_rom, "generated_source": source,
                     "build_manifest": build_identity, "run_build_manifest": run_build_identity,
                     "run_manifest": run_identity, "capture_manifest": capture_identity,
                     "game_revision": build.get("game_revision"),
                     "compiled_source_identity_sha256": build["source_identity_sha256"],
                     "compiled_title_source_sha256": build.get("untracked_files", {}).get("src/aurora_title.c"),
                     "helix_package_sha256": build.get("helix_package_sha256"),
                     "packager": file_identity(Path(__file__).resolve()), "pillow_version": PILLOW_VERSION},
        "timing": {"native_hz": str(float(FPS)), "sample_stride": STRIDE,
                   "observed_native_intervals": 127, "observed_hardware_intervals": 127,
                   "hardware_delta_min": STRIDE, "hardware_delta_max": STRIDE,
                   "initial_hardware_delta_exception": False, "observed_span_frames": 508,
                   "nominal_loop_frames": 512, "loop_closure_interval_observed": False,
                   "loop_closure_note": "Final four-frame hold assumes the native 512-frame period; no 129th screenshot was captured",
                   "host_wall_clock_speed_measured": False,
                   "duration_rule": "Nearest-centisecond cumulative boundaries for four native frames at 59.7275 Hz",
                   "duration_counts_ms": dict(sorted(Counter(durations).items())),
                   "total_duration_ms": sum(durations), "nominal_duration_ms": float(expected_duration),
                   "rounding_error_ms": float(sum(durations) - expected_duration), "loop": 0},
        "frame_statistics": {"count": COUNT, "width": SIZE[0], "height": SIZE[1],
                             "min_colors": min(row["color_count"] for row in rows),
                             "max_colors": max(row["color_count"] for row in rows),
                             "distinct_rgb_frames": len(set(row["rgb_sha256"] for row in rows)),
                             "distinct_changed_pixels": len(union), "changed_inclusive_bounds": bounds,
                             "maximum_changed_pixels_from_first": max(row["changed_pixels_from_first"] for row in rows),
                             "last_to_first_changed_pixels": len(changed_pixels(rgb_frames[-1], rgb_frames[0])),
                             "protected_regions": protected, "animated_regions": animated},
        "gif": {"filename": "pokemon-helix-title.gif", "bytes": len(gif), "sha256": sha_bytes(gif),
                "encoding": "Full original RGB frames, independent exact palettes, no frame merging"},
        "frames": rows,
    }
    # All input checks and GIF decoding finish before creating anything. mkdir
    # and exclusive file writes also reject another process winning the race.
    output_dir.mkdir(parents=True, exist_ok=False)
    with (output_dir / report["gif"]["filename"]).open("xb") as stream:
        stream.write(gif)
    with (output_dir / "capture-report.json").open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return {"output_directory": str(output_dir), "gif_sha256": sha_bytes(gif),
            "frames": COUNT, "duration_ms": sum(durations), "validation": report["validation"],
            "protected_regions": protected, "animated_regions": animated,
            "visual_acceptance": report["visual_acceptance"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT / "assets/helix/generated-title/source.png")
    args = parser.parse_args()
    try:
        result = package(args)
    except (OSError, ValueError, KeyError) as error:
        print(f"Title capture packaging refused: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
