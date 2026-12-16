#!/usr/bin/env python3
"""Read-only exact-ROM StudyProgress/save audit; visual acceptance stays separate."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from functools import cache
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
UPSTREAM = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
RETAINED_GENERATED = {
    "game/graphics/helix_generated_title/night.8bpp": "5bddf3b501d7a55e95ff1b31efd248f501990f9f3032ed47acdfe728831ce5bf",
    "game/graphics/helix_generated_title/night.bin": "1ddb8034276e44ca05fce9f5fe298ab3bd6edb41c5da1d065b6ebeee2bc15c58",
    "game/graphics/helix_generated_title/night.gbapal": "7f7c1b3c748a692cc299c796c921449db6d9850fb76dc2c63d9d1ab7184e1ac6",
    "game/graphics/helix_title_sprite_frames/frames.8bpp": "b10061eeff698a0ed5519b5dbd6f69acdf86b5c9f326698127327fc231925b2c",
    "game/src/data/pokemon/teachable_learnsets.h": "46f887399c541b27afce31c7c315151618720ae9afaeba9d34deeda82b30888c",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_path(value, *, root=ROOT):
    root = Path(root).resolve()
    path = (root / value).resolve()
    require(path.is_relative_to(root) and ".local" not in path.relative_to(root).parts,
            "audit paths must stay inside the repository and outside private local data")
    return path


def checked_file(path, expected, *, root=ROOT):
    require(type(expected) is str and re.fullmatch(r"[0-9a-f]{64}", expected), "invalid SHA-256")
    path = safe_path(path, root=root)
    require(path.is_file() and digest(path) == expected, "retained file missing or changed: " + str(path))
    return {"path": str(path.relative_to(Path(root).resolve())), "sha256": expected,
            "bytes": path.stat().st_size}


@cache
def helper(name):
    spec = importlib.util.spec_from_file_location("science_audit_" + name.replace("-", "_"),
                                                 ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def science_record(raw, edition):
    """Independent decoder: no imports from native package, runner or C codec."""
    require(type(raw) is bytes and len(raw) == 64, "science record must have exactly 64 bytes")
    require(type(edition) is int and 0 < edition <= 65535, "invalid expected catalog edition")
    if raw == bytes(64):
        return {"status": "legacy_zero", "raw": raw.hex(), "stages": [0] * 6,
                "hypotheses": [0] * 6, "conclusions": [0] * 6, "receipts": [0] * 6,
                "seen": 0, "evidence": 0, "completed": 0,
                "exhibition": {"location": 0, "card": 0, "receipt": 0}}
    magic, schema, saved_edition, crc = struct.unpack_from("<IHHI", raw)
    require((magic, schema) == (0x31534348, 1), "unknown science schema; preserve the original")
    require(crc == zlib.crc32(raw[:8] + bytes(4) + raw[12:]), "science CRC mismatch")
    require(saved_edition == edition, "science catalog edition mismatch; preserve the original")
    seen, evidence, completed, location = raw[12:16]
    hypotheses, conclusions = list(raw[16:22]), list(raw[22:28])
    receipts = list(struct.unpack_from("<6H", raw, 28))
    exhibition_receipt, card = struct.unpack_from("<HB", raw, 40)
    require(not any(raw[43:]), "nonzero science reserved bytes")
    require(0 < seen < 64 and not evidence & ~seen and not completed & ~evidence,
            "invalid science stage masks")
    stages = []
    for index in range(6):
        bit = 1 << index
        h, c, receipt = hypotheses[index], conclusions[index], receipts[index]
        require(h in (0, 1, 2, 3) and (not h or seen & bit), "invalid or unseen hypothesis")
        require(not evidence & bit or h, "evidence without an initial hypothesis")
        if completed & bit:
            require(c in (1, 2, 3) and receipt, "completion without a conclusion/receipt")
        else:
            require(c == receipt == 0, "conclusion/receipt without completion")
        stages.append(4 if completed & bit else 3 if evidence & bit else 2 if h else 1 if seen & bit else 0)
    actual_receipts = sorted(receipt for receipt in receipts if receipt)
    require(actual_receipts == list(range(1, completed.bit_count() + 1)), "duplicate or noncontiguous completion receipts")
    require((location == card == exhibition_receipt == 0)
            or (location in (1, 2) and 1 <= card <= 6 and completed & (1 << (card - 1)) and exhibition_receipt),
            "invalid exhibition state or incomplete card")
    return {"status": "saved_v1", "raw": raw.hex(), "edition": saved_edition, "crc32": crc,
            "seen": seen, "evidence": evidence, "completed": completed, "stages": stages,
            "hypotheses": hypotheses, "conclusions": conclusions, "receipts": receipts,
            "exhibition": {"location": location, "card": card, "receipt": exhibition_receipt}}


def captured_science(state, edition):
    view = state.get("science", {})
    raw = view.get("raw")
    require(type(raw) is str and re.fullmatch(r"[0-9a-f]{128}", raw), "missing or malformed captured science bytes")
    require(type(view.get("pending")) is int and view["pending"] in (0, 1), "invalid captured draft flag")
    return science_record(bytes.fromhex(raw), edition)


def compiled_science(reader, binding):
    require(type(binding) is dict and type(binding.get("edition")) is int, "missing retained science binding")
    edition = binding["edition"]
    require(0 < edition <= 65535, "invalid retained edition")
    layout = struct.unpack("<6H", reader.symbol("gHelixScienceSaveLayout"))
    require(layout == (1, 1484, 64, 1548, edition, 1), "compiled science save allocation changed")
    descriptor = struct.unpack("<8H", reader.symbol("gHelixScienceStudyDescriptor"))
    require(binding["recommended_conclusion"] == "genus_only", "unsupported compiled study recommendation")
    require(descriptor == (1, edition, 1, binding["sequence_length"], binding["identity_bp"],
                           binding["query_coverage_bp"], 2, 0), "compiled study facts differ from retained binding")
    require(reader.symbol("gHelixSciencePackageHash").hex() == binding["package_sha256"],
            "compiled public study package hash mismatch")
    return {"save_layout": list(layout), "study_descriptor": list(descriptor), "binding": binding,
            "save_capacity": 1624, "save_remaining": 76}


def retained_sources(manifest, *, root=ROOT):
    snapshot = safe_path(manifest["science_source_snapshot"], root=root)
    source_path = snapshot / "manifest.json"
    source = json.loads(source_path.read_text())
    projection = {key: source[key] for key in ("game_revision", "tracked_patch_sha256", "untracked_files")}
    identity = hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest()
    require(identity == source["source_identity_sha256"] == manifest["source_identity_sha256"],
            "retained source identity differs from compiled build")
    checked_file(snapshot / "game.patch", source["tracked_patch_sha256"], root=root)
    require(type(source["untracked_files"]) is dict and source["untracked_files"], "missing retained source closure")
    for name, sha in source["untracked_files"].items():
        require(type(name) is str and not Path(name).is_absolute() and ".." not in Path(name).parts,
                "unsafe retained source path")
        checked_file(snapshot / "untracked" / name, sha, root=root)
    checked_file(snapshot / "untracked/include/helix_science_content.h", manifest["science"]["header_sha256"], root=root)
    return {"manifest": checked_file(source_path, digest(source_path), root=root),
            "source_identity_sha256": identity, "untracked_files_checked": len(source["untracked_files"]),
            "current_game_checkout_consulted": False}


def retained_generated_assets(candidate, *, root=ROOT):
    """Close ignored authored/generated inputs that Git source identity omits."""
    candidate = safe_path(candidate, root=root)
    path = candidate / "retained-generated-assets.json"
    inventory = json.loads(path.read_text())
    require(type(inventory) is dict and inventory, "missing retained generated input inventory")
    require(all(inventory.get(name) == expected for name, expected in RETAINED_GENERATED.items()),
            "required retained title/learnset input is missing or has another pinned hash")
    files = []
    for name, expected in sorted(inventory.items()):
        require(type(name) is str and not Path(name).is_absolute() and ".." not in Path(name).parts
                and name.startswith("game/"), "unsafe retained generated input path")
        artifact = safe_path(candidate / name, root=root)
        require(artifact.is_relative_to(candidate), "generated input escapes isolated candidate")
        files.append(checked_file(artifact, expected, root=root))
    return {"manifest": checked_file(path, digest(path), root=root), "files": files,
            "scope": "Exact ignored generated inputs retained inside this candidate, including the preexisting teachable learnset header."}


def parse_teachable_symbols(output):
    """Read nm -S array ranges, including local `r` symbols omitted by old readers."""
    result = {}
    for line in output.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([a-zA-Z])\s+(\S+)", line.strip())
        if not match:
            require(not line.rstrip().endswith("TeachableLearnset"), "nm omitted a teachable symbol size/type")
            continue
        address, size, kind, name = match.groups()
        if not name.endswith("TeachableLearnset") or kind not in ("r", "R"):
            continue
        require(name not in result, "duplicate teachable array symbol: " + name)
        address, size = int(address, 16), int(size, 16)
        require(address % 2 == 0 and size >= 2 and size % 2 == 0, "invalid teachable array range: " + name)
        result[name] = (address, size)
    require(result, "no compiled teachable learnset arrays")
    return result


def compare_teachable_arrays(before_rom, before_symbols, after_rom, after_symbols):
    require(before_symbols.keys() == after_symbols.keys(), "compiled teachable learnset inventory changed")
    require(before_symbols, "empty teachable learnset comparison")
    checked = {}
    for name in sorted(before_symbols):
        payloads = []
        for rom, symbols in ((before_rom, before_symbols), (after_rom, after_symbols)):
            address, size = symbols[name]
            offset = address - 0x08000000
            require(0 <= offset <= len(rom) - size and size > 0, "teachable array outside exact ROM: " + name)
            payloads.append(rom[offset:offset + size])
        require(payloads[0] == payloads[1], "compiled teachable learnset changed: " + name)
        checked[name] = {"bytes": len(payloads[1]), "sha256": hashlib.sha256(payloads[1]).hexdigest()}
    return {"array_count": len(checked), "total_bytes": sum(entry["bytes"] for entry in checked.values()),
            "unchanged_arrays": checked,
            "scope": "All V19j and candidate read-only ELF arrays ending TeachableLearnset have the same inventory, sizes and exact ROM bytes; addresses may relocate."}


def teachable_review(previous_build, current_build):
    from hack_common import TOOLCHAIN
    symbols = []
    for build in (previous_build, current_build):
        result = subprocess.run([str(TOOLCHAIN / "bin/arm-none-eabi-nm"), "-S", "--defined-only", str(build / "pokeemerald.elf")],
                                capture_output=True, text=True, check=True, timeout=30)
        symbols.append(parse_teachable_symbols(result.stdout))
    return compare_teachable_arrays((previous_build / "pokeemerald.gba").read_bytes(), symbols[0],
                                    (current_build / "pokeemerald.gba").read_bytes(), symbols[1])


def compiled_review(build):
    old = helper("audit-helix-offline-v18")
    manifest_path = build / "build.json"
    manifest = json.loads(manifest_path.read_text())
    require(manifest["exit_code"] == 0 and manifest["game_revision"] == UPSTREAM, "unsuccessful or unpinned science build")
    files = [checked_file(build / name, manifest[key]) for name, key in
             (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256"))]
    binding_path = build.parent / "science-binding.json"
    binding = json.loads(binding_path.read_text())
    require(binding == manifest["science"], "retained candidate science binding differs from build record")
    reader = old.OLD.RomSymbols(build)
    science = compiled_science(reader, binding)
    require(reader.symbol("gHelixCrossAdmissionReleased") == bytes(4), "CORAL no longer blocked")
    expressions = {name: f"sizeof(struct {name})" for name in ("SaveBlock1", "SaveBlock2", "SaveBlock3", "Pokemon", "BoxPokemon")}
    expressions |= {"science": "&((struct SaveBlock3*)0)->helixScience", "science_bytes": "sizeof(struct HelixScienceProgress)",
                    "language": "&((struct SaveBlock3*)0)->helixLanguage", "interview": "&((struct SaveBlock3*)0)->helixInterview",
                    "sector_tail": "&((struct SaveSector*)0)->saveBlock3Chunk", "tail_bytes": "sizeof(((struct SaveSector*)0)->saveBlock3Chunk)"}
    geometry = old.dwarf(build, expressions)
    require(geometry == dict(SaveBlock1=15568, SaveBlock2=3884, SaveBlock3=1548, Pokemon=100, BoxPokemon=80,
                            science=1484, science_bytes=64, language=1476, interview=1480, sector_tail=3968, tail_bytes=116),
            "compiled DWARF save geometry differs")
    # Every existing registry/receipt allocation remains fixed, except explicit total-size cells.
    previous_build = ROOT / "artifacts/helix-quest-v19/build-v19j"
    previous_manifest = json.loads((previous_build / "build.json").read_text())
    require(manifest["base_rom_sha256"] == previous_manifest["rom_sha256"], "candidate uses another predecessor")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        checked_file(previous_build / name, previous_manifest[key])
    prior = old.OLD.RomSymbols(previous_build)
    retained = []
    for name in sorted(prior.symbols):
        if not name.startswith(("gHelix", "gAurora", "gPokemonBirthDate")) or not any(
                key in name for key in ("SaveLayout", "Descriptor", "AdmissionReleased")):
            continue
        before, after = prior.symbol(name), reader.symbol(name)
        if name == "gHelixUniversalSaveLayout":
            left, right = list(struct.unpack("<16I", before)), list(struct.unpack("<16I", after))
            require((left[5], right[5]) == (1484, 1548), "unexpected registry total save size")
            right[5] = left[5]
            require(left == right, "registry allocation changed beyond appended total size")
        elif name in ("gHelixPreferencesSaveLayout", "gHelixInterviewSaveLayout"):
            left, right = list(struct.unpack("<4H", before)), list(struct.unpack("<4H", after))
            require((left[3], right[3]) == (1484, 1548), "unexpected preference/interview total save size")
            right[3] = left[3]
            require(left == right, "preference/interview allocation changed")
        else:
            require(before == after, "compiled predecessor contract changed: " + name)
        retained.append(name)
    return {"build_record": checked_file(manifest_path, digest(manifest_path)), "artifacts": files,
            "science_binding": checked_file(binding_path, digest(binding_path)), "science": science,
            "sources": retained_sources(manifest), "geometry": geometry, "retained_contracts": retained,
            "generated_inputs": retained_generated_assets(build.parent),
            "teachable_learnsets": teachable_review(previous_build, build),
            "linked_memory": reader.budget()}, manifest


def predecessor_tail(before, after):
    require(type(before) is bytes and type(after) is bytes and len(before) == len(after) == 1624,
            "incomplete reconstructed sector tails")
    require(before[:1476] == after[:1476], "science changed predecessor registry/identity prefix")
    old, v19 = helper("audit-helix-offline-v18"), helper("audit-helix-quest-v19")
    return {"unchanged_prefix_bytes": 1476,
            "prefix_sha256": hashlib.sha256(after[:1476]).hexdigest(),
            "language": old.preference(after[1476:1480]), "interview": v19.interview_record(after[1480:1484]),
            "changed_predecessor_byte_offsets": [i for i in range(1476, 1484) if before[i] != after[i]]}


def save_review(build, manifest, seed, paths):
    from genetics.universal_native import decode_save_slot
    old, coral = helper("audit-helix-offline-v18"), helper("verify-helix-coral-evidence")
    predecessor = old.save_review(build, manifest, seed, paths)
    native = coral.NativeSave(manifest)
    geometry = native.geometry
    sizes = [geometry["save_block_2"]]
    for key, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(3968, geometry[key] - i * 3968)) for i in range(count))
    edition = manifest["science"]["edition"]

    def facts(path, selected):
        exact = decode_save_slot(path.read_bytes(), selected["slot"], tuple(sizes))
        require(exact["counter"] == selected["counter"], "independent ordinary save selection differs")
        tail = bytes.fromhex(exact["save_block_3_hex"])
        return tail, {"path": str(path.relative_to(ROOT)), "sha256": digest(path), "slot": exact["slot"],
                      "counter": exact["counter"], "science": science_record(tail[1484:1548], edition)}

    original, initial = facts(seed, predecessor["seed"])
    initial["predecessor"] = predecessor_tail(original, original)
    decoded = []
    for path, prior in zip(paths, predecessor["saves"], strict=True):
        tail, current = facts(path, prior)
        current["predecessor"] = predecessor_tail(original, tail)
        current["lab"] = prior["lab"]
        decoded.append(current)
    return {"seed": initial, "saves": decoded, "predecessor_checks": predecessor}


def science_flow(points, commands, seed_raw, saved_labels, edition):
    previous, saved_raw, changes = None, seed_raw, []
    for point in points:
        decoded = captured_science(point["state"], edition)
        raw = decoded["raw"]
        if previous is None:
            require(raw == seed_raw, "first science observation differs from copied seed")
        else:
            between = commands[previous["input_index"] + 1:point["input_index"] + 1]
            reset = any(command[1] == "reset" for command in between)
            if reset:
                require(raw == saved_raw, "reset did not restore saved science branch")
            if raw != previous["state"]["science"]["raw"]:
                if not reset:
                    presses = [command[2] for command in between if command[1] == "press" and command[2] != "NONE"]
                    require(previous["name"] == "record-confirmation" and previous["state"]["science"]["pending"] == 1
                            and presses and presses[0] == "A",
                            "science changed without ordinary captured confirmation")
                    before = captured_science(previous["state"], edition)
                    require((decoded["seen"], decoded["evidence"], decoded["completed"]) == (1, 1, 1)
                            and decoded["hypotheses"][0] == 1 and decoded["receipts"][0] == 1,
                            "native first case wrote unexpected progress")
                    if before["status"] != "legacy_zero":
                        require(before["hypotheses"] == decoded["hypotheses"] and before["receipts"] == decoded["receipts"],
                                "revision changed original hypothesis or first-completion receipt")
                    require(decoded["exhibition"] == before["exhibition"], "first investigation installed an exhibition")
                changes.append({"checkpoint": point["name"], "raw": raw,
                                "origin": "ordinary_reset" if reset else "native_confirmation"})
        if point["name"] in saved_labels:
            require(raw == saved_labels[point["name"]], "science capture differs from independently decoded ordinary save")
            saved_raw = raw
        previous = point
    require(previous is not None, "missing science checkpoints")
    return {"changes": changes}


def first_case_branches(indexed, entries, decoded):
    labels = ["science-cancelled-legacy", "science-first-note", "science-revised-note",
              "science-idempotent-replay", "science-and-assay", "science-final"]
    require([entry["label"] for entry in entries] == labels, "incomplete or reordered first-investigation save matrix")
    require(decoded[0]["science"]["status"] == "legacy_zero", "initial cancellation wrote a science record")
    first, revised = decoded[1]["science"], decoded[2]["science"]
    require(first["hypotheses"][0] == revised["hypotheses"][0] == 1
            and first["conclusions"][0] == 2 and revised["conclusions"][0] == 3
            and first["receipts"][0] == revised["receipts"][0] == 1, "first note/revision do not preserve distinct choices")
    require(all(value["science"]["raw"] == revised["raw"] for value in decoded[3:]),
            "idempotent replay or retained assay changed science progress")
    for name in ("study-cancel-book", "study-cancel-hypothesis", "study-cancel-conclusion", "study-cancel-confirmation"):
        require(indexed.get(name), "missing native science cancellation: " + name)
        require(all(point["state"]["science"]["pending"] == 0 for point in indexed[name]), "cancelled draft remained active")
    for name in ("notebook-without-medium", "science-coral-blocked-locked-unchanged", "science-identity-retained-sheet-closed"):
        require(indexed.get(name), "missing science regression checkpoint: " + name)
    return {"save_matrix": labels, "first_conclusion": 2, "revised_conclusion": 3,
            "original_hypothesis": 1, "completion_receipt": 1, "exhibition_implemented": False}


def run_review(directory, build, manifest):
    old, coral = helper("audit-helix-offline-v18"), helper("verify-helix-coral-evidence")
    report_path = directory / "science-report.json"
    report, run = json.loads(report_path.read_text()), json.loads((directory / "run.json").read_text())
    require(report.get("suite") == "helix-science-v20" and report.get("status") == "passed-state-assertions",
            "incomplete science route")
    require(run.get("native_offline") is True and run.get("mode") == "fixture" and report.get("host_bridge_loaded") is False,
            "science route is not native offline")
    require(report["rom_sha256"] == run["rom_sha256"] == manifest["rom_sha256"]
            and report["elf_sha256"] == manifest["elf_sha256"]
            and report["source_identity_sha256"] == manifest["source_identity_sha256"], "science route belongs to another build")
    checked_file(directory / "emerald-hack.gba", manifest["rom_sha256"])
    require(set(run.get("processes", {})) == {"emulator"}, "offline route started another process")
    require(run.get("stopped_at_utc") and coral.birth.aware_time(run["stopped_at_utc"])
            >= coral.birth.aware_time(run["started_at_utc"]), "science run is not recorded stopped")
    process = run["processes"]["emulator"]
    require(type(process.get("pid")) is int and process["pid"] > 0 and process.get("identity"), "missing emulator process identity")
    running = subprocess.run(["ps", "-p", str(process["pid"]), "-o", "lstart=", "-o", "command="], capture_output=True, text=True, timeout=10)
    require(running.returncode in (0, 1) and (running.stdout.strip() if running.returncode == 0 else None) != process["identity"],
            "owned emulator is still running")
    bootstrap = (directory / "bridge-bootstrap.lua").read_text()
    require("BRIDGE_CONFIG" not in bootstrap and all(name not in bootstrap for name in
            ("bridge/bridge.lua", "bridge/individual.lua", "bridge/settings.lua", "bridge/lab.lua")), "offline run loaded host bridge")
    require(report["seed"] == json.loads((directory / "seed.json").read_text()), "science seed record mismatch")
    seed = checked_file(report["seed"]["path"], report["seed"]["sha256"])
    _, commands, captures = coral.birth.read_inputs(directory)
    require(all(command[1] in ("press", "capture", "release", "reset", "disconnect", "settingsdisconnect") for command in commands),
            "science route used nonordinary input")
    indexed = coral.bind_checkpoints(directory, report, captures)
    points = sorted((p for group in indexed.values() for p in group), key=lambda p: p["input_index"])
    require(points[0]["name"] == "lab-seed-loaded", "missing initial science seed capture")
    baseline = old.OLD.immutable_snapshot(points[0]["state"])
    for point in points:
        state = point["state"]
        require(old.OLD.immutable_snapshot(state) == baseline and state["helixCrossAdmissionReleased"] == 0,
                "science checkpoint changed legacy identity/history")
        require(state["helixLab"]["bridge_result"] == 0 and not any(bytes.fromhex(state["helixLab"]["mailbox"])),
                "host assay mailbox used during science route")
        old.OLD.lab_receipt(state["helixLab"]["raw"])
    entries = report["ordinary_saves"]
    require(entries, "science route has no ordinary saves")
    require(report.get("language") in (0, 1) and all(entry.get("language") == report["language"] for entry in entries),
            "ordinary science saves changed the selected run language")
    paths = []
    for entry in entries:
        path = safe_path(entry["path"])
        require(path.is_relative_to(directory / "save-checkpoints"), "science save outside run checkpoints")
        checked_file(path, entry["sha256"])
        paths.append(path)
    saved = save_review(build, manifest, safe_path(seed["path"]), paths)
    saved_labels = {}
    for entry, decoded in zip(entries, saved["saves"], strict=True):
        label = entry["label"]
        require(len(indexed.get(label, [])) == len(indexed.get(label + "-saved", [])) == 1,
                "missing unique ordinary science Save/Continue captures")
        before, after = indexed[label + "-saved"][0], indexed[label][0]
        require(before["input_index"] < after["input_index"]
                and any(c[1] == "reset" for c in commands[before["input_index"] + 1:after["input_index"]]),
                "science Continue lacks preceding ordinary Save/reset")
        require(decoded["science"]["raw"] == entry["science_raw"]
                and decoded["predecessor"]["interview"]["raw"] == entry["interview_raw"]
                and decoded["predecessor"]["language"]["language"] == entry["language"]
                and decoded["lab"]["raw"] == entry["lab_raw"], "ordinary science save differs from reported bytes")
        for point in (before, after):
            state = point["state"]
            require(state["science"]["raw"] == entry["science_raw"] and state["science"]["pending"] == 0
                    and state["helixInterview"]["raw"] == entry["interview_raw"] and state["helixLab"]["raw"] == entry["lab_raw"]
                    and state["settings"]["language"] == entry["language"]
                    and [state[k] for k in ("group", "map", "x", "y")] == entry["location"],
                    "science Save/Continue capture differs from disk")
        saved_labels[label + "-saved"] = decoded["science"]["raw"]
    require(digest(directory / "emerald-hack.sav") == entries[-1]["sha256"], "science final save differs from retained checkpoint")
    flow = science_flow(points, commands, saved["seed"]["science"]["raw"], saved_labels, manifest["science"]["edition"])
    branches = first_case_branches(indexed, entries, saved["saves"])
    return {"directory": str(directory.relative_to(ROOT)), "passed": True,
            "report_sha256": digest(report_path), "run_sha256": digest(directory / "run.json"),
            "inputs_sha256": digest(directory / "inputs.jsonl"), "bootstrap_sha256": digest(directory / "bridge-bootstrap.lua"),
            "commands": len(commands), "checkpoints": len(points),
            "unique_screenshots": len({p["screenshot_sha256"] for p in points}), "ordinary_saves": saved,
            "science_flow": flow, "branches": branches, "visual_review": "separate inspected-image evidence required"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--run", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build, output = safe_path(args.build), safe_path(args.output)
    require(not output.exists(), "audit output already exists; use a new report path")
    compiled, manifest = compiled_review(build)
    report = {"schema": "helix.science-independent-audit.v1", "created_at": datetime.now(timezone.utc).isoformat(),
              "passed": True, "reviewer_sha256": digest(Path(__file__)), "compiled": compiled,
              "runs": [run_review(safe_path(path), build, manifest) for path in args.run],
              "scope": "Read-only compiled bindings, ordinary captured inputs and independently decoded saves. No visual, scientific-domain or physical-handheld acceptance claim."}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({"passed": True, "output": str(output), "sha256": digest(output)}))


if __name__ == "__main__":
    main()
