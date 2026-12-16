#!/usr/bin/env python3
"""Read-only independent V19 audit of historical bytes and native evidence.

This tool never starts an emulator, writes a save, or promotes a candidate.
Historical artifacts retain their original paths; evolving host sources are
checked against V18's already retained source snapshot, never resnapshotted.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
PINS = {
    "artifacts/helix-care/acceptance-v14.json": "6fdd506c7e5f485a865659341379dde504fde247ebe5b2451a7075ab5d61b6c0",
    "artifacts/helix-quest-native/verification-v15c.json": "ff8e60e7c8b171bd948e72fc65d325734d6743d795e9e2aad440925d3e12cbe2",
    "artifacts/helix-world-dna/verification-v16b.json": "69daec717decf37d33208cc19b52b23968d773ec30606a633a43221302eb974b",
    "artifacts/helix-lab-v17/verification-v17c.json": "eaa0cd268c6444659d636b8394a0b73beb5fa576d642cc28c3df93f2b2309881",
    "artifacts/helix-offline-v18/verification-v18b.json": "bf6eaade8732183bff68e672099cef059667d4a450a229cf054488e33c44bc69",
    "artifacts/helix-offline-v18/build-v18b/pokeemerald.gba": "2f7349db3ea3e506f88d7664bebd908355063e6e4043c9f5f6e51e63122df1a3",
    "artifacts/helix-offline-v18/build-v18b/pokeemerald.elf": "2ef4dbe86cd73bc8bc06a5b9f78850ca956782d249d5d3cb949c0b0e4dfa72d4",
}
V18_MANIFEST = "artifacts/helix-offline-v18/verification-v18b.json"
V18_SOURCE_SNAPSHOT = "artifacts/helix-offline-v18/source-host-final"
PRE_V19_MANIFEST = "artifacts/helix-quest-v19/pre-v19/manifest.json"
PRE_V19_MANIFEST_SHA256 = "3974bdfe3a29d6259813bc88880a677a3f8e9990c2ce6d365b4e68f3c0b25537"
LATIN_FONTS = ("Normal", "Small", "Short", "Narrow", "SmallNarrow", "Narrower",
               "SmallNarrower", "ShortNarrow", "ShortNarrower")
RETAINED_FONT_SYMBOLS = frozenset(
    {f"gFont{name}Latin{kind}" for name in LATIN_FONTS for kind in ("Glyphs", "GlyphWidths")}
    | {f"gFont{name}Japanese{kind}" for name in ("FRLGFemale", "FRLGMale", "Short")
       for kind in ("Glyphs", "GlyphWidths")}
    | {"gFontNormalJapaneseGlyphs", "gFontSmallJapaneseGlyphs"})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_path(value, root=ROOT):
    root = Path(root).resolve()
    path = (root / value).resolve()
    require(path.is_relative_to(root), "audit paths must remain inside the repository")
    require(".local" not in path.relative_to(root).parts, "local player data is outside this audit")
    return path


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_file(path, expected, *, root=ROOT):
    require(type(expected) is str and re.fullmatch(r"[0-9a-f]{64}", expected), "malformed SHA-256")
    resolved = safe_path(path, root)
    require(resolved.is_file(), "missing retained file: " + str(path))
    actual = digest(resolved)
    require(actual == expected, "retained bytes changed: " + str(path))
    return {"path": str(resolved.relative_to(Path(root).resolve())),
            "sha256": actual, "bytes": resolved.stat().st_size}


def retained_v18_files(bound_files, *, root=ROOT):
    """Check the full V18 closure while permitting current source evolution."""
    require(type(bound_files) is dict and bound_files, "empty or invalid V18 file inventory")
    artifacts, sources = [], []
    for original, expected in sorted(bound_files.items()):
        require(type(original) is str and not Path(original).is_absolute(), "invalid historical relative path")
        # Validate the original before prepending an archive directory: traversal
        # must never turn a mutable source expectation into an artifact check.
        path = safe_path(original, root)
        require(str(path.relative_to(Path(root).resolve())) == original, "noncanonical historical path")
        if original.startswith("artifacts/"):
            artifacts.append(checked_file(original, expected, root=root))
        else:
            retained = str(Path(V18_SOURCE_SNAPSHOT) / original)
            sources.append({"original_path": original, **checked_file(retained, expected, root=root)})
    return {"immutable_artifacts": artifacts, "retained_host_sources": sources,
            "immutable_artifact_count": len(artifacts), "retained_host_source_count": len(sources),
            "current_mutable_sources_required_to_match": False}


def historical_audit(*, root=ROOT):
    pins = [checked_file(path, expected, root=root) for path, expected in PINS.items()]
    manifest = json.loads(safe_path(V18_MANIFEST, root).read_text())
    require((manifest["status"], manifest["accepted_default"], manifest["coral"], manifest["upstream"])
            == ("verified_candidate_not_accepted", "V14", "blocked", UPSTREAM), "historical status/upstream changed")
    require(manifest["physical_rg34xx_tested"] is False, "unexpected historical hardware assertion")
    result = retained_v18_files(manifest["bound_files"], root=root)
    require(result["immutable_artifact_count"] == 1420 and result["retained_host_source_count"] == 441,
            "V18 historical closure differs from the independent initial inventory")
    return {"pins": pins, **result}


def retained_pre_v19_source(relative):
    checked_file(PRE_V19_MANIFEST, PRE_V19_MANIFEST_SHA256)
    manifest = json.loads((ROOT / PRE_V19_MANIFEST).read_text())
    require(manifest["upstream"] == UPSTREAM, "pre-V19 source snapshot uses another upstream")
    selected = [entry for entry in manifest["entries"] if entry["source"] == relative]
    require(len(selected) == 1, "source missing or duplicated in pre-V19 snapshot: " + relative)
    entry = selected[0]
    checked_file(entry["snapshot"], entry["sha256"])
    return safe_path(entry["snapshot"])


def write_new_report(path, report, *, root=ROOT):
    output = safe_path(path, root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return {"path": str(output.relative_to(Path(root).resolve())), "sha256": digest(output)}


def interview_record(raw):
    """Decode the reviewed four-byte intention only, without repair or effects."""
    require(type(raw) is bytes and len(raw) == 4, "interview record must have four bytes")
    if raw == bytes(4):
        return {"status": "legacy_zero", "choice": 0, "intention": "none", "raw": raw.hex()}
    signature, choice, complement = struct.unpack("<HBB", raw)
    require(signature == 0x5101 and choice in (1, 2) and complement == choice ^ 0xFF,
            "unknown or corrupt interview record; preserve without rewriting")
    return {"status": "saved_v1", "choice": choice,
            "intention": "sheltered" if choice == 1 else "exposed", "raw": raw.hex()}


def helper(name):
    sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
    spec = importlib.util.spec_from_file_location("quest_v19_" + name.replace("-", "_"),
                                                 ROOT / "scripts" / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def retained_font_assets(prior, current):
    """V19b composes four accents at render time; original asset bytes stay exact."""
    names = lambda reader: {name for name in reader.symbols
                            if re.fullmatch(r"gFont[A-Za-z]+(?:Latin|Japanese)Glyph(?:s|Widths)", name)}
    require(names(prior) == RETAINED_FONT_SYMBOLS and names(current) == RETAINED_FONT_SYMBOLS,
            "compiled font symbol inventory changed")
    retained = {}
    for name in sorted(RETAINED_FONT_SYMBOLS):
        before, after = prior.symbol(name), current.symbol(name)
        require(before == after, "prior compiled font asset changed: " + name)
        retained[name] = {"bytes": len(after), "sha256": hashlib.sha256(after).hexdigest()}
    helpers = {name for name in ("HelixLatinGlyph", "HelixLatinBaseGlyph") if name in current.symbols}
    require(len(helpers) in (0, 2), "incomplete compiled Latin accent helper")
    return {"unchanged_arrays": retained, "accent_helpers": sorted(helpers),
            "scope": "All 26 retained Latin/Japanese glyph and width arrays are byte-identical. "
                     "Runtime composition and actual rendering require separate source/native/visual checks."}


def compiled_audit(build):
    """Compare exact V18 ROM contracts; only declared total-size cells may grow."""
    old = helper("audit-helix-offline-v18")
    manifest = json.loads((build / "build.json").read_text())
    require(manifest["exit_code"] == 0 and manifest["game_revision"] == UPSTREAM,
            "candidate build is unsuccessful or changes the pinned upstream")
    for filename, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        checked_file(build / filename, manifest[key])
    prior = old.OLD.RomSymbols(ROOT / "artifacts/helix-offline-v18/build-v18b")
    current = old.OLD.RomSymbols(build)
    historical = json.loads((ROOT / "artifacts/helix-offline-v18/independent/audit-all-runs.json").read_text())
    names = set(historical["compiled"]["retained_contracts"])
    names.add("gHelixPreferencesSaveLayout")
    bridge_descriptor = "gHelixLabBridgeDescriptor"
    require((bridge_descriptor in prior.symbols) == (bridge_descriptor in current.symbols),
            "legacy bridge descriptor retention changed")
    if bridge_descriptor in prior.symbols:
        names.add(bridge_descriptor)
    retained = {}
    for name in sorted(names):
        before, after = prior.symbol(name), current.symbol(name)
        if name == "gHelixUniversalSaveLayout":
            left, right = list(struct.unpack("<16I", before)), list(struct.unpack("<16I", after))
            require((left[5], right[5]) == (1480, 1484), "unexpected SaveBlock3 total size")
            right[5] = left[5]
            require(left == right, "universal layout changed beyond total save size")
        elif name == "gHelixPreferencesSaveLayout":
            require(struct.unpack("<4H", before) == (1, 1476, 4, 1480)
                    and struct.unpack("<4H", after) == (1, 1476, 4, 1484),
                    "language allocation changed beyond total save size")
        else:
            require(before == after, "prior compiled contract changed: " + name)
        retained[name] = {"bytes": len(after), "sha256": hashlib.sha256(after).hexdigest()}
    require(struct.unpack("<4H", current.symbol("gHelixInterviewSaveLayout")) == (1, 1480, 4, 1484),
            "interview save allocation is not the declared append-only record")
    require(current.symbol("gHelixCrossAdmissionReleased") == bytes(4), "CORAL no longer blocked")
    expressions = {name: f"sizeof(struct {name})" for name in
                   ("SaveBlock1", "SaveBlock2", "SaveBlock3", "Pokemon", "BoxPokemon", "HelixUniversalStore")}
    expressions |= {"flags": "&((struct SaveBlock1*)0)->flags", "vars": "&((struct SaveBlock1*)0)->vars",
                    "universal": "&((struct SaveBlock3*)0)->helixUniversal",
                    "encryption": "&((struct SaveBlock2*)0)->encryptionKey",
                    "language": "&((struct SaveBlock3*)0)->helixLanguage",
                    "language_bytes": "sizeof(((struct SaveBlock3*)0)->helixLanguage)",
                    "interview": "&((struct SaveBlock3*)0)->helixInterview",
                    "interview_bytes": "sizeof(((struct SaveBlock3*)0)->helixInterview)",
                    "sector_tail": "&((struct SaveSector*)0)->saveBlock3Chunk",
                    "tail_bytes": "sizeof(((struct SaveSector*)0)->saveBlock3Chunk)"}
    geometry = old.dwarf(build, expressions)
    require(geometry == dict(SaveBlock1=15568, SaveBlock2=3884, SaveBlock3=1484, Pokemon=100,
                            BoxPokemon=80, HelixUniversalStore=1472, flags=4720, vars=5020,
                            universal=4, encryption=172, language=1476, language_bytes=4,
                            interview=1480, interview_bytes=4, sector_tail=3968, tail_bytes=116),
            "unexpected compiled save geometry")
    projection = helper("audit-helix-world-dna-build").source_projection(manifest)
    return {"rom_sha256": manifest["rom_sha256"], "elf_sha256": manifest["elf_sha256"],
            "source_projection": projection, "geometry": geometry, "retained_contracts": retained,
            "font_preservation": retained_font_assets(prior, current),
            "SaveBlock3_capacity": 1624, "SaveBlock3_remaining": 140,
            "linked_memory": current.budget(), "map_preservation": map_audit(build)}, manifest


def map_audit(build):
    """Preserve all compiled maps, allowing exactly the ADA/MIRA script swaps."""
    mapping = helper("audit-helix-world-dna-build")
    assets = helper("verify-helix-assets")
    prior = mapping.Reader(ROOT / "artifacts/helix-offline-v18/build-v18b", assets)
    current = mapping.Reader(build, assets)
    groups_path = retained_pre_v19_source("game/data/maps/map_groups.json")
    groups = json.loads(groups_path.read_text())
    require((ROOT / "game/data/maps/map_groups.json").read_bytes() == groups_path.read_bytes(),
            "current map ID inventory changed")
    swaps = {
        "HelixFieldVillage": (20, 14, "HelixLabItems_EventScript_Ada", "HelixInterview_EventScript_Ada"),
        "HelixResearchPost": (4, 5, "HelixLabItems_EventScript_Mira", "HelixInterview_EventScript_Mira"),
    }
    changed, counts, active, inactive = [], [0, 0, 0, 0], 0, 0
    for group_id, group_name in enumerate(groups["group_order"]):
        original_group = prior.u32(prior.elf.symbols["gMapGroups"]["address"] + group_id * 4)
        new_group = current.u32(current.elf.symbols["gMapGroups"]["address"] + group_id * 4)
        if not original_group:
            require(not new_group, "disabled map group became active")
            inactive += len(groups[group_name])
            continue
        for number, name in enumerate(groups[group_name]):
            a, b = mapping.map_header(prior, group_id, number), mapping.map_header(current, group_id, number)
            require(a == prior.elf.symbols[name]["address"] and b == current.elf.symbols[name]["address"],
                    "permanent map ID changed: " + name)
            left, right = prior.read(a, 28), current.read(b, 28)
            mapping.compare_pointer_fields(prior, current, left, right, (0, 4, 8, 12), name)
            la, ea, sa, ca = struct.unpack("<4I", left[:16])
            lb, eb, sb, cb = struct.unpack("<4I", right[:16])
            mapping.compare_layout(prior, current, la, lb, name)
            for index in range(32):
                original_type, new_type = prior.read(sa + index * 5, 1), current.read(sb + index * 5, 1)
                require(original_type == new_type, "map callback kind changed: " + name)
                if original_type == bytes(1):
                    break
                require(mapping.relocated_pointer(prior, current, prior.u32(sa + index * 5 + 1),
                                                   current.u32(sb + index * 5 + 1)), "map callback changed: " + name)
            else:
                raise ValueError("unbounded map callback table: " + name)
            original_counts, new_counts = tuple(prior.read(ea, 4)), tuple(current.read(eb, 4))
            require(original_counts == new_counts, "map event count changed: " + name)
            original_arrays = struct.unpack("<4I", prior.read(ea + 4, 16))
            new_arrays = struct.unpack("<4I", current.read(eb + 4, 16))
            for kind, (stride, pointer_offsets) in enumerate(((24, (16,)), (8, ()), (16, (12,)), (12, (8,)))):
                counts[kind] += original_counts[kind]
                for index in range(original_counts[kind]):
                    before = prior.read(original_arrays[kind] + index * stride, stride)
                    after = current.read(new_arrays[kind] + index * stride, stride)
                    spec = swaps.get(name)
                    if kind == 0 and spec and struct.unpack("<hh", before[4:8]) == spec[:2]:
                        require(before[:16] + before[20:] == after[:16] + after[20:],
                                "interview NPC changed ID/coordinates/appearance/flags")
                        require(struct.unpack("<I", before[16:20])[0] == prior.elf.symbols[spec[2]]["address"]
                                and struct.unpack("<I", after[16:20])[0] == current.elf.symbols[spec[3]]["address"],
                                "interview NPC script replacement differs")
                        changed.append({"map": name, "local_id": before[0], "position": list(spec[:2]),
                                        "before": spec[2], "after": spec[3]})
                    else:
                        mapping.compare_pointer_fields(prior, current, before, after, pointer_offsets,
                                                       name + f" event {kind}/{index}")
            if ca:
                count = prior.u32(ca)
                require(current.u32(cb) == count
                        and prior.read(prior.u32(ca + 4), count * 12) == current.read(current.u32(cb + 4), count * 12),
                        "geographic connection changed: " + name)
            else:
                require(not cb, "new geographic connection: " + name)
            active += 1
    require(len(changed) == 2 and {entry["map"] for entry in changed} == set(swaps),
            "expected exactly the two reviewed NPC script replacements")
    layouts_path = retained_pre_v19_source("game/data/layouts/layouts.json")
    require((ROOT / "game/data/layouts/layouts.json").read_bytes() == layouts_path.read_bytes(), "layout ID inventory changed")
    layouts = json.loads(layouts_path.read_text())["layouts"]
    active_layouts = 0
    for index in range(len(layouts)):
        left = prior.u32(prior.elf.symbols["gMapLayouts"]["address"] + index * 4)
        right = current.u32(current.elf.symbols["gMapLayouts"]["address"] + index * 4)
        if not left:
            require(not right, "disabled layout became active")
            continue
        mapping.compare_layout(prior, current, left, right, f"layout {index + 1}")
        active_layouts += 1
    return {"active_maps": active, "inactive_map_declarations": inactive, "event_counts": counts,
            "layouts": len(layouts), "active_layouts": active_layouts, "script_replacements": changed,
            "scope": "All scalar/event/grid/border/connection bytes and relocated pointer identities; exactly two script target changes."}


def save_review(build, manifest, seed, saves):
    """Decode ordinary sectors and preserve the complete predecessor contract.

    The existing independent V18 reader enforces registry, individual box bytes,
    legacy receipts and exactly one eligible lab consumable. This additional
    layer independently decodes the new tail and freezes the saved language.
    Intention records alone never establish that an observation/assay happened.
    """
    old = helper("audit-helix-offline-v18")
    prior = old.save_review(build, manifest, seed, saves)
    coral = helper("verify-helix-coral-evidence")
    native = coral.NativeSave(manifest)
    geometry = native.geometry
    sizes = [geometry["save_block_2"]]
    for key, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(3968, geometry[key] - index * 3968)) for index in range(count))
    from genetics.universal_native import decode_save_slot

    def facts(path, selected_slot):
        exact = decode_save_slot(path.read_bytes(), selected_slot, tuple(sizes))
        block = bytes.fromhex(exact["save_block_3_hex"])
        return {"path": str(path.relative_to(ROOT)), "sha256": digest(path),
                "slot": exact["slot"], "counter": exact["counter"],
                "predecessor_prefix_sha256": hashlib.sha256(block[:1480]).hexdigest(),
                "language": old.preference(block[1476:1480]), "interview": interview_record(block[1480:1484])}

    initial = facts(seed, prior["seed"]["slot"])
    decoded = []
    for path, existing in zip(saves, prior["saves"], strict=True):
        current = facts(path, existing["slot"])
        require(current["predecessor_prefix_sha256"] == initial["predecessor_prefix_sha256"],
                "saved intention changed the prior 1480-byte registry/language prefix")
        require(current["counter"] == existing["counter"], "independent sector selection differs")
        decoded.append(current)
    return {"predecessor_checks": prior, "seed": initial, "saves": decoded,
            "predecessor_prefix_bytes_unchanged": 1480,
            "scope": "Complete ordinary sectors and saved facts; intention is not an observation or effect receipt."}


def interview_flow_review(points, commands, seed_raw, saved_labels):
    """Check record changes against captured native menus or ordinary reset.

    This binds intent changes to observed button flow; it does not reinterpret
    that intent as scientific evidence. The caller already binds every capture.
    """
    initial = interview_record(bytes.fromhex(seed_raw))
    previous, saved_raw, changes, pending_menus = None, initial["raw"], [], set()
    for point in points:
        state = point["state"]
        view = state["helixInterview"]
        require(type(view["raw"]) is str and re.fullmatch(r"[0-9a-f]{8}", view["raw"]),
                "invalid captured interview bytes")
        decoded = interview_record(bytes.fromhex(view["raw"]))
        require(view["pending"] in (0, 1), "invalid pending question flag")
        if previous is None:
            require(decoded["raw"] == initial["raw"], "first capture differs from actual copied seed plan")
        if view["pending"]:
            require(view["menu"] in (1, 2) and view["choice"] == decoded["choice"],
                    "presented question does not match its native record")
            require(state["helixLab"]["stage"] in (1, 2), "question opened against completed/unknown lab history")
            if view["menu"] == 2:
                require(decoded["choice"] in (1, 2) and state["helixLab"]["stage"] == 2,
                        "MIRA recap lacks a saved intention or consultation")
            pending_menus.add(view["menu"])
        between = commands[previous["input_index"] + 1:point["input_index"] + 1] if previous is not None else []
        reset = any(command[1] == "reset" for command in between)
        if reset:
            require(decoded["raw"] == saved_raw, "reset merged an unsaved intention instead of restoring the saved branch")
        if previous is not None and decoded["raw"] != previous["state"]["helixInterview"]["raw"]:
            if reset:
                origin = "ordinary_reset"
            else:
                before = previous["state"]
                require(before["helixInterview"]["pending"] == 1 and before["helixInterview"]["menu"] == 1,
                        "intention changed without a captured ADA question")
                require(any(command[1:3] == ["press", "A"] for command in between),
                        "intention changed without an ordinary confirmation")
                require(decoded["choice"] in (1, 2) and state["helixLab"]["stage"] == 2
                        and state["helixLab"]["medium"] == before["helixLab"]["medium"]
                        and state["helixLab"]["reader"] == before["helixLab"]["reader"],
                        "intention changed lab inventory or claimed a completed assay")
                origin = "ada_native_choice"
            changes.append({"checkpoint": point["name"], "raw": decoded["raw"], "origin": origin})
        if point["name"] in saved_labels:
            require(decoded["raw"] == saved_labels[point["name"]], "saved capture plan differs from decoded ordinary save")
            saved_raw = decoded["raw"]
        previous = point
    require(previous is not None, "missing native interview captures")
    return {"changes": changes, "pending_menus": sorted(pending_menus)}


def branch_review(indexed, commands, report, manifest):
    """Require the implemented branch matrix, independently of report status."""
    def one(name):
        require(len(indexed.get(name, [])) == 1, "missing or duplicate native branch: " + name)
        return indexed[name][0]

    first = one("lab-seed-loaded")["state"]
    points = [point for group in indexed.values() for point in group]
    for point in points:
        view = point["state"]["helixInterview"]
        if view["pending"]:
            require(manifest["symbols"]["Task_HandleMultichoiceInput"] & ~1
                    in [task & ~1 for task in point["state"]["tasks"]], "pending question has no native input task")
            require((point["state"]["group"], point["state"]["map"]) == (75, 0 if view["menu"] == 1 else 2),
                    "pending question is on the wrong NPC map")
    if first["helixLab"]["raw"] & 0x40:
        for name in ("interview-legacy-result", "interview-legacy-ada", "interview-legacy-retained"):
            one(name)
        require(all(point["state"]["helixLab"]["raw"] == first["helixLab"]["raw"]
                    and point["state"]["helixLab"]["native_result"] == 0
                    and point["state"]["helixInterview"]["raw"] == "00000000"
                    and point["state"]["helixInterview"]["pending"] == 0 for point in points),
                "completed predecessor replay wrote an intention or recalculated")
        return {"route": "completed_predecessor", "new_intention": False, "new_calculation": False}
    require(first["helixLab"]["raw"] == 0x7001 and first["helixInterview"]["raw"] == "00000000",
            "fresh interview route must start from the genuine unconsulted V18 kit")
    asked = one("interview-b-cancel-question")
    waiting = one("interview-b-cancel-still-waiting")
    cancelled = one("interview-b-cancel")
    require(asked["input_index"] < waiting["input_index"] < cancelled["input_index"], "wait/B branch reordered")
    for point in (asked, waiting):
        require(point["state"]["helixInterview"]["pending"] == 1
                and point["state"]["helixInterview"]["raw"] == "00000000"
                and point["state"]["helixLab"]["raw"] == 0x7001, "unanswered question advanced")
    require(waiting["state"]["frame"] > asked["state"]["frame"], "no elapsed native frames while yielding")
    selections = [command[2] for command in commands[waiting["input_index"] + 1:cancelled["input_index"]]
                  if command[1] == "press" and command[2] != "NONE"]
    require(selections and selections[0] == "B", "question exit was not ordinary B")
    for name in ("interview-b-cancel", "interview-maybe-later"):
        state = one(name)["state"]
        require(state["helixInterview"]["raw"] == "00000000" and state["helixInterview"]["pending"] == 0
                and state["helixLab"]["raw"] == 0x7001 and state["helixLab"]["medium"] == 1,
                "cancel/later recorded consultation, intention or cost")
    choice = report["condition"]
    require(choice in (1, 2) and report["prediction"] in (1, 2), "unsupported native branch selection")
    raw = struct.pack("<HBB", 0x5101, choice, choice ^ 0xFF).hex()
    for name in ("interview-plan-kept", "interview-plan-saved", "interview-plan-replay",
                 "interview-unsaved-change-discarded", "interview-after-cancellations"):
        require(one(name)["state"]["helixInterview"]["raw"] == raw, "plan/replay/reset disagrees with saved selection")
    require(one("interview-unsaved-change")["state"]["helixInterview"]["raw"]
            == struct.pack("<HBB", 0x5101, 3 - choice, (3 - choice) ^ 0xFF).hex(), "unsaved alternate plan was not exercised")
    for name in ("interview-cancel-plan", "interview-cancel-prediction", "interview-cancel-confirm", "interview-cancel-pending"):
        require(indexed.get(name), "missing assay cancellation: " + name)
        for point in indexed[name]:
            state = point["state"]
            require(state["helixInterview"]["raw"] == raw and state["helixLab"]["raw"] == 0x7003
                    and state["helixLab"]["medium"] == 1 and state["helixLab"]["reader"] == 1,
                    "cancelled assay changed intention/receipt/inventory")
    require(one("interview-cancel-pending")["state"]["helixLab"]["native_result"] == 2,
            "preparation cancellation lacks its native result")
    require(indexed.get("interview-other-condition")
            and {point["state"]["helixLab"]["condition"] for point in indexed.get("interview-prediction", [])} == {1, 2},
            "explicit compare-again override was not exercised")
    result = one("interview-result")["state"]
    expected = 0x7043 | (choice << 2) | (report["prediction"] << 4) | ((result["helixLab"]["recipe"] - 1) << 7)
    require(result["helixLab"]["raw"] == expected and result["helixLab"]["medium"] == 0
            and result["helixLab"]["reader"] == 1 and result["helixLab"]["native_result"] == 1,
            "final native effect disagrees with explicit plan/prediction/cost")
    for name in ("interview-result-replay", "interview-ada-remembers", "interview-final"):
        state = one(name)["state"]
        require(state["helixLab"]["raw"] == expected and state["helixInterview"]["raw"] == raw,
                "completed result was rewritten on recap/replay")
    return {"route": "fresh_interview", "choice": choice, "prediction": report["prediction"],
            "completed_receipt": expected, "question_yields": True, "b_exit": True,
            "later_exit": True, "unsaved_branch_restored": True, "compare_again_override": True,
            "assay_cancellation_points": ["plan", "prediction", "confirm", "pending"]}


def run_review(directory, build, manifest):
    old = helper("audit-helix-offline-v18")
    coral = helper("verify-helix-coral-evidence")
    report_path = directory / "interview-report.json"
    report = json.loads(report_path.read_text())
    run = json.loads((directory / "run.json").read_text())
    require(report.get("suite") == "helix-quest-v19" and report.get("status") == "passed-state-assertions",
            "incomplete or unsupported V19 native route")
    require(run.get("native_offline") is True and run.get("mode") == "fixture"
            and report.get("host_bridge_loaded") is False, "route is not explicit native offline")
    require(report["rom_sha256"] == run["rom_sha256"] == manifest["rom_sha256"]
            and report["elf_sha256"] == manifest["elf_sha256"]
            and report["source_identity_sha256"] == manifest["source_identity_sha256"],
            "route belongs to a different ROM/ELF/source")
    checked_file(directory / "emerald-hack.gba", manifest["rom_sha256"])
    require(set(run.get("processes", {})) == {"emulator"}, "offline route started another process")
    require(run.get("stopped_at_utc") and coral.birth.aware_time(run["stopped_at_utc"])
            >= coral.birth.aware_time(run["started_at_utc"]), "run is not recorded stopped")
    process = run["processes"]["emulator"]
    require(type(process.get("pid")) is int and process["pid"] > 0
            and type(process.get("identity")) is str and process["identity"], "missing emulator process identity")
    running = subprocess.run(["ps", "-p", str(process["pid"]), "-o", "lstart=", "-o", "command="],
                             capture_output=True, text=True, timeout=10)
    require(running.returncode in (0, 1)
            and (running.stdout.strip() if running.returncode == 0 else None) != process["identity"],
            "owned emulator is still running")
    bootstrap = (directory / "bridge-bootstrap.lua").read_text()
    require("BRIDGE_CONFIG" not in bootstrap and all(value not in bootstrap for value in
            ("bridge/bridge.lua", "bridge/individual.lua", "bridge/settings.lua", "bridge/lab.lua")),
            "host bridge loaded during offline proof")
    for name in ("companion.jsonl", "lab-jobs.sqlite3", "memory.sqlite3", "settings.json", "save-identity.json"):
        require(not (directory / name).exists(), "unexpected host dependency artifact: " + name)
    require(report["seed"] == json.loads((directory / "seed.json").read_text()), "seed record mismatch")
    seed = checked_file(report["seed"]["path"], report["seed"]["sha256"])
    inputs, commands, captures = coral.birth.read_inputs(directory)
    require(all(command[1] in ("press", "capture", "release", "reset", "disconnect", "settingsdisconnect")
                for command in commands), "nonordinary native command in offline proof")
    indexed = coral.bind_checkpoints(directory, report, captures)
    points = sorted((point for group in indexed.values() for point in group), key=lambda point: point["input_index"])
    require(len(indexed.get("lab-seed-loaded", [])) == 1 and points[0]["name"] == "lab-seed-loaded",
            "missing first seed capture")
    baseline = old.OLD.immutable_snapshot(points[0]["state"])
    for point in points:
        state = point["state"]
        require(old.OLD.immutable_snapshot(state) == baseline and state["helixCrossAdmissionReleased"] == 0,
                "native checkpoint changed legacy identity/history")
        require(state["helixLab"]["bridge_result"] == 0 and not any(bytes.fromhex(state["helixLab"]["mailbox"])),
                "host assay mailbox used in native route")
        old.OLD.lab_receipt(state["helixLab"]["raw"])
    entries = report["ordinary_saves"]
    require(entries, "native route has no retained ordinary saves")
    saves = []
    for entry in entries:
        checked_file(entry["path"], entry["sha256"])
        path = safe_path(entry["path"])
        require(path.is_relative_to(directory / "save-checkpoints"), "save checkpoint outside native route")
        saves.append(path)
    saved = save_review(build, manifest, safe_path(seed["path"]), saves)
    saved_labels = {}
    for entry, decoded, predecessor in zip(entries, saved["saves"], saved["predecessor_checks"]["saves"], strict=True):
        label = entry["label"]
        require(len(indexed.get(label, [])) == len(indexed.get(label + "-saved", [])) == 1,
                "missing unique ordinary Save/Continue captures: " + label)
        before, after = indexed[label + "-saved"][0], indexed[label][0]
        require(before["input_index"] < after["input_index"]
                and any(command[1] == "reset" for command in commands[before["input_index"] + 1:after["input_index"]]),
                "ordinary Continue does not follow Save and reset")
        require(decoded["interview"]["raw"] == entry["interview_raw"]
                and decoded["language"]["language"] == entry["language"]
                and predecessor["lab"]["raw"] == entry["lab_raw"], "decoded save differs from recorded claim")
        for point in (before, after):
            state = point["state"]
            require(state["helixInterview"]["raw"] == entry["interview_raw"]
                    and state["helixLab"]["raw"] == entry["lab_raw"]
                    and state["settings"]["language"] == entry["language"]
                    and [state[key] for key in ("group", "map", "x", "y")] == entry["location"],
                    "Save/Continue capture differs from actual ordinary saved facts")
        saved_labels[label + "-saved"] = decoded["interview"]["raw"]
    require(digest(directory / "emerald-hack.sav") == entries[-1]["sha256"],
            "final save differs from the retained final ordinary checkpoint")
    flow = interview_flow_review(points, commands, saved["seed"]["interview"]["raw"], saved_labels)
    branches = branch_review(indexed, commands, report, manifest)
    return {"directory": str(directory.relative_to(ROOT)), "passed": True,
            "report_sha256": digest(report_path), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "run_sha256": digest(directory / "run.json"), "bootstrap_sha256": digest(directory / "bridge-bootstrap.lua"),
            "commands": len(commands), "checkpoints": len(points),
            "unique_screenshots": len({point["screenshot_sha256"] for point in points}),
            "ordinary_saves": saved, "interview_flow": flow, "branch_coverage": branches,
            "scope": "Ordinary buttons, hash-bound capture/state and independent save facts; screenshots require separate visual inspection."}


def main():
    reviewer_sha256 = digest(Path(__file__))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical-only", action="store_true")
    parser.add_argument("--build", type=Path)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--save", action="append", default=[], type=Path)
    parser.add_argument("--run", action="append", default=[], type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(args.historical_only != bool(args.build), "choose historical-only or an explicit candidate build")
    require(bool(args.seed) == bool(args.save) and (not args.seed or args.build),
            "saved evidence requires a build, seed and at least one save")
    require(not args.run or args.build, "native run evidence requires an explicit build")
    require(not safe_path(args.output).exists(), "refuse to overwrite a retained audit")
    result = {"schema": "helix-quest-v19-independent-audit-v1",
              "created_at_utc": datetime.now(timezone.utc).isoformat(), "passed": True,
              "reviewer_source_sha256": reviewer_sha256,
              "accepted_default": "V14", "coral": "blocked", "physical_rg34xx_tested": False,
              "historical_preservation": historical_audit(),
              "scope": "Historical byte preservation only; no V19 native, visual or playability claim."}
    if args.build:
        build = safe_path(args.build)
        result["compiled"], manifest = compiled_audit(build)
        result["scope"] = "Historical bytes and compiled allocation/contracts; no V19 playability or visual claim."
        if args.seed:
            result["ordinary_saves"] = save_review(build, manifest, safe_path(args.seed),
                                                    [safe_path(path) for path in args.save])
        if args.run:
            result["runs"] = [run_review(safe_path(path), build, manifest) for path in args.run]
    require(digest(Path(__file__)) == reviewer_sha256, "auditor source changed during this review")
    print(json.dumps({**write_new_report(args.output, result), "passed": True}))


if __name__ == "__main__":
    main()
