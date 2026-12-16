"""Compare every visible approved RIPPLE pixel against a native mGBA screenshot.

uv run python scripts/verify-roster-art.py --run RUN --screenshot NAME \
    --view front --variant edited --x 16 --y 40 [--flip]

NAME is a roster-report checkpoint name or screenshot basename. A matching
journaled capture is also supported; current state.json is never paired with an
older screenshot. Writes JSON evidence only. Does not edit images, ROM or saves.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.rom_snapshot import validate_deployment
from genetics.roster import gba_asset, verify_package


def module_at(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

PIXELS = module_at("lifecycle_pixels", Path(__file__).with_name("verify-lifecycle-art.py"))
ROSTER = module_at("roster_e2e", Path(__file__).with_name("run-roster-e2e.py"))


def compare_pixels(screen: bytes, indices: list[int], colors: list[tuple[int, int, int]],
                   x: int, y: int, flip: bool = False) -> dict:
    """Exact RGB555 expansion at each nontransparent source pixel; no tolerance."""
    if len(screen) != 240 * 160 * 3 or len(indices) != 4096 or len(colors) != 16:
        raise ValueError("native screenshot, 64x64 indices and 16-color palette required")
    if not 0 <= x <= 176 or not 0 <= y <= 96:
        raise ValueError("complete sprite must fit in the native screenshot")
    visible = [(position, index) for position, index in enumerate(indices) if index]
    if not visible or any(not 0 <= index < 16 for index in indices):
        raise ValueError("sprite has no visible pixels or an invalid palette index")
    actual = []
    for position, _ in visible:
        column = position % 64
        offset = ((y + position // 64) * 240 + x + (63 - column if flip else column)) * 3
        actual.append(tuple(screen[offset:offset + 3]))
    counts = {}
    for name, expand in {"left_shift_3": lambda value: value << 3,
                         "bit_replication": lambda value: (value << 3) | (value >> 2)}.items():
        expected = [tuple(expand(channel) for channel in colors[index]) for _, index in visible]
        counts[name] = sum(left == right for left, right in zip(actual, expected))
    matched = next((name for name, count in counts.items() if count == len(visible)), None)
    return {"status": "passed" if matched else "failed", "visible_pixels": len(visible),
            "transparent_source_pixels": indices.count(0), "matched_expansion": matched,
            "exact_matches_by_rgb555_expansion": counts,
            "visible_rgb_sha256": sha256(bytes(channel for pixel in actual for channel in pixel)).hexdigest(),
            "palette_pixel_counts": {str(index): count for index, count in sorted(Counter(indices).items()) if index},
            "crop": {"x": x, "y": y, "width": 64, "height": 64, "horizontal_flip": flip}}


def capture_evidence(run: Path, name: str) -> tuple[dict, dict]:
    """Resolve one captured frame through immutable checkpoint hash or input log."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.png)?", name):
        raise ValueError("screenshot must be a checkpoint name or plain screenshot basename")
    requested = name.removesuffix(".png")
    reports = []
    for report_path in sorted(run.glob("*report.json")):
        report_raw = report_path.read_bytes()
        report = json.loads(report_raw)
        for checkpoint in report.get("checkpoints", []):
            if checkpoint.get("name") == requested or Path(checkpoint.get("screenshot", "")).stem == requested:
                reports.append((checkpoint, {"source": str(report_path), "sha256": sha256(report_raw).hexdigest(),
                                             "rom_sha256": report.get("rom_sha256"), "kind": "hashed_checkpoint"}))
    if reports:
        if len(reports) != 1:
            raise ValueError("ambiguous screenshot checkpoint; use its unique screenshot basename")
        return reports[0]
    journal = run / "inputs.jsonl"
    raw = journal.read_bytes()
    found = []
    for line in raw.splitlines():
        entry = json.loads(line)
        command = entry.get("command", "").split("|")
        if len(command) == 4 and command[1:3] == ["capture", requested]:
            state = entry.get("state", {})
            if state.get("command") != int(command[0]) or state.get("busy") is not False:
                raise ValueError("capture journal does not contain completed matching observation")
            found.append({"name": requested, "screenshot": str(run / "screenshots" / (requested + ".png")),
                          "state": state})
    if len(found) != 1:
        raise ValueError("one matching journaled screenshot/state capture is required")
    return found[0], {"source": str(journal), "sha256": sha256(raw).hexdigest(), "kind": "journaled_capture",
                      "note": "Screenshot hash first recorded during this verification; capture journal binds the state."}


def approved_art(deployment: dict, variant: str, view: str) -> tuple[bytes, dict, Path]:
    key = variant + "_package_sha256"
    expected_hash = deployment["artifacts"][key]
    candidates = []
    for manifest_path in (ROOT / "assets/identity/roster/packages").glob("*/manifest.json"):
        raw_manifest = json.loads(manifest_path.read_bytes())
        if raw_manifest.get("package_sha256") == expected_hash:
            candidates.append(manifest_path.parent)
    if len(candidates) != 1:
        raise ValueError("deployment must resolve one reviewed artwork package")
    package = candidates[0]
    manifest = verify_package(package)
    if (manifest["individual_id"] != deployment["child"]["individual_id"]
            or manifest["parents"] != deployment["child"]["parents"]
            or manifest["profile_id"] != deployment["artifacts"][variant + "_profile_id"]):
        raise ValueError("reviewed package profile or lineage differs from deployment")
    if variant == "edited" and manifest["revision_id"] != deployment["child"]["germline_revision_id"]:
        raise ValueError("edited artwork package differs from reviewed revision")
    if variant == "base" and (manifest["revision_id"] is not None
                              or manifest["genotype"]["packed_hex"] != deployment["child"]["genotype_hex"]):
        raise ValueError("base package no longer matches inherited genotype")
    approved = ROOT / "assets/identity/roster" / manifest["individual_id"] / variant
    sprite_path = approved / (view + ".png")
    sprite = sprite_path.read_bytes()
    conversion = json.loads((approved / "conversion.json").read_bytes())
    game_folder = ROOT / "game/graphics/pokemon" / ("lumifin_child" + ("_edited" if variant == "edited" else ""))
    if (sprite != (package / (view + ".png")).read_bytes()
            or sprite != (game_folder / (view + ".png")).read_bytes()
            or sha256(sprite).hexdigest() != conversion["files"][view + ".png"]
            or conversion["source_sha256"] != manifest["source_art_sha256"]):
        raise ValueError("approved PNG, conversion, compiled source and reviewed package differ")
    return sprite, manifest, package


def verify(run: Path, screenshot_name: str, view: str, variant: str, x: int, y: int, flip=False) -> dict:
    if view not in ("front", "back") or variant not in ("base", "edited"):
        raise ValueError("unsupported artwork view or variant")
    run = run.resolve()
    checkpoint, evidence = capture_evidence(run, screenshot_name)
    path = Path(checkpoint["screenshot"]).resolve()
    if not path.is_relative_to(run / "screenshots"):
        raise ValueError("screenshot must belong to this isolated run")
    raw_screen = path.read_bytes()
    screen_hash = sha256(raw_screen).hexdigest()
    if "screenshot_sha256" in checkpoint and screen_hash != checkpoint["screenshot_sha256"]:
        raise ValueError("screenshot changed since checkpoint")
    screen = PIXELS.decode_screenshot(raw_screen)
    build = json.loads((run / "build.json").read_bytes())
    launch = json.loads((run / "run.json").read_bytes())
    rom = (run / "emerald-hack.gba").read_bytes()
    rom_hash = sha256(rom).hexdigest()
    if (rom_hash != build["rom_sha256"] or launch["rom_sha256"] != rom_hash
            or evidence.get("rom_sha256", rom_hash) != rom_hash):
        raise ValueError("run ROM, launch, build and captured report identities differ")
    def rom_bytes(symbol, count):
        offset = build["symbols"][symbol] - 0x08000000
        if not 0 <= offset <= len(rom) - count:
            raise ValueError("build symbol does not resolve within this ROM")
        return rom[offset:offset + count]
    descriptor = list(struct.unpack("<8I", rom_bytes("gAuroraRosterDescriptor", 32)))
    layout = struct.unpack("<8I", rom_bytes("gAuroraRosterSaveLayout", 32))
    deployment_path = ROOT / "assets/identity/roster/deployment.json"
    deployment_raw = deployment_path.read_bytes()
    deployment = json.loads(deployment_raw)
    validate_deployment(deployment)
    if descriptor != deployment["roster_descriptor"] or layout[6] != deployment["manifest_crc32"]:
        raise ValueError("ROM roster descriptor or deployment CRC differs from reviewed deployment")
    state = checkpoint["state"]
    roster = state.get("roster") or {}
    if roster.get("valid") is not True or roster.get("descriptor") != descriptor or roster.get("expected_manifest_crc") != layout[6]:
        raise ValueError("snapshot descriptor differs from compiled ROM")
    decoded = ROSTER.decode_extension(roster["raw"], layout[6])
    phenotype = int(variant == "edited")
    if (not decoded["issued"] or decoded["phenotype_revision"] != phenotype
            or any(roster.get(key) != value for key, value in decoded.items())):
        raise ValueError("saved child revision does not match requested artwork variant")
    original = deployment["original"]
    original_raw = bytes.fromhex(roster["original_raw"])
    if len(original_raw) != 76:
        raise ValueError("original saved registry must remain 76 bytes")
    magic, version, flags, identity, genome, art, payload_crc, record_crc = struct.unpack("<IHH12s16s32sII", original_raw)
    if (magic != 0x31495541 or version != 1 or flags != 3 or record_crc != zlib.crc32(original_raw[:72])
            or identity.hex() != original["individual_id"] or genome.hex() != original["genotype_hex"]
            or art.hex() != original["art_sha256"] or payload_crc != original["payload_crc32"]):
        raise ValueError("original saved identity/art registry does not match reviewed deployment")
    companion = state.get("companion") or {}
    candidates = [(area, mon) for area in ("party", "boxed") for mon in companion.get(area, [])
                  if mon.get("species") in descriptor[:2] or mon.get("personality") == descriptor[2]]
    originals = [mon for area in ("party", "boxed") for mon in companion.get(area, [])
                 if mon.get("species") == original["species"] and mon.get("personality") == original["personality"]]
    if len(candidates) != 1 or len(originals) != 1 or originals[0].get("checksum_valid") is not True:
        raise ValueError("exactly one original and child native identity are required")
    area, child = candidates[0]
    if (child.get("species") != descriptor[phenotype] or child.get("personality") != descriptor[2]
            or child.get("checksum_valid") is not True or child.get("ot_id") != originals[0].get("ot_id")):
        raise ValueError("native child identity/checksum differs from compiled roster")
    if view == "back":
        if (area != "party" or child.get("slot") != companion.get("active_party_slot")
                or (state.get("callback2", 0) & ~1) != (build["symbols"]["BattleMainCB2"] & ~1)):
            raise ValueError("back view requires the child as the actual active battler")
    sprite, package_manifest, package = approved_art(deployment, variant, view)
    tiles, palette = gba_asset(sprite, width=64, height=64)
    palette_symbol = "gMonPalette_LumifinChild" + ("Edited" if variant == "edited" else "")
    if palette != rom_bytes(palette_symbol, 32):
        raise ValueError("compiled ROM palette differs from approved artwork")
    colors = [tuple((word >> shift) & 31 for shift in (0, 5, 10)) for word in struct.unpack("<16H", palette)]
    indices = PIXELS.sprite_indices(tiles)
    result = compare_pixels(screen, indices, colors, x, y, flip)
    control_x = x + 1 if x < 176 else x - 1
    negative = compare_pixels(screen, indices, colors, control_x, y, flip)
    result.update(schema_version=1, suite="roster-exact-art-pixels", run=str(run),
                  rom_sha256=rom_hash, capture_evidence=evidence, screenshot=str(path), screenshot_sha256=screen_hash,
                  screenshot_state_frame=state.get("frame"), view=view, variant=variant,
                  individual_id=deployment["child"]["individual_id"], native_child=child,
                  saved_phenotype_revision=decoded["phenotype_revision"], saved_genotype_revision=decoded["genotype_revision"],
                  deployment_sha256=sha256(deployment_raw).hexdigest(), manifest_crc32=layout[6],
                  package=str(package), package_sha256=package_manifest["package_sha256"],
                  expression_profile_id=package_manifest["profile_id"], sprite_sha256=sha256(sprite).hexdigest(),
                  palette_sha256=sha256(palette).hexdigest(), one_pixel_negative_control=negative,
                  method="Every visible approved source pixel compared to the native screenshot with exact RGB555 expansion; no scaling, modification or tolerance.",
                  scope="Artwork and matching saved/native identity in this frame; battle victory, PC transfer and reload require separate state evidence.")
    if negative["status"] != "failed":
        result["status"] = "failed"
        result["error"] = "One-pixel offset negative control unexpectedly matched"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--screenshot", required=True)
    parser.add_argument("--view", choices=("front", "back"), required=True)
    parser.add_argument("--variant", choices=("base", "edited"), required=True)
    parser.add_argument("--x", type=int, required=True)
    parser.add_argument("--y", type=int, required=True)
    parser.add_argument("--flip", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(args.run, args.screenshot, args.view, args.variant, args.x, args.y, args.flip)
    output = args.output or args.run / f"art-{args.screenshot.removesuffix('.png')}-{args.variant}-{args.view}.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"status": result["status"], "visible_pixels": result["visible_pixels"],
                      "matched_expansion": result["matched_expansion"], "evidence": str(output.resolve())}))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
