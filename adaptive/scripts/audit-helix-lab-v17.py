#!/usr/bin/env python3
"""Independent, read-only predecessor and compiled-ABI audit; no playability claim."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "36f5cf6271c382d4dc161ba040dd1dd3bc8b2a7f"
PINS = {
    "artifacts/helix-care/acceptance-v14.json": "6fdd506c7e5f485a865659341379dde504fde247ebe5b2451a7075ab5d61b6c0",
    "artifacts/helix-quest-native/verification-v15c.json": "ff8e60e7c8b171bd948e72fc65d325734d6743d795e9e2aad440925d3e12cbe2",
    "artifacts/helix-world-dna/verification-v16b.json": "69daec717decf37d33208cc19b52b23968d773ec30606a633a43221302eb974b",
    "artifacts/helix-world-dna/build-v16b/pokeemerald.gba": "fcb9df4c711745ed056185132d95f723594180aefa0543bc8b321bfbbd7d3b61",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_path(value):
    path = (ROOT / value).resolve()
    require(path.is_relative_to(ROOT), "audit inputs must be inside this repository")
    require(".local" not in path.relative_to(ROOT).parts, "private/local directories are outside this audit")
    return path


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_file(record):
    path = safe_path(record["path"])
    require(re.fullmatch(r"[0-9a-f]{64}", record["sha256"]) is not None, "malformed SHA-256")
    actual = digest(path)
    require(actual == record["sha256"], "changed artifact: " + str(path))
    if "bytes" in record:
        require(path.stat().st_size == record["bytes"], "changed artifact size: " + str(path))
    return {"path": str(path.relative_to(ROOT)), "sha256": actual, "bytes": path.stat().st_size}


class RomSymbols:
    """Small ELF32 reader independent of the build/evidence verifier helpers."""

    def __init__(self, build):
        self.rom = (build / "pokeemerald.gba").read_bytes()
        elf = (build / "pokeemerald.elf").read_bytes()
        require(elf[:7] == b"\x7fELF\x01\x01\x01", "expected little-endian ELF32")
        offset = struct.unpack_from("<I", elf, 32)[0]
        entry_size, count = struct.unpack_from("<HH", elf, 46)
        require(entry_size == 40 and offset + count * entry_size <= len(elf), "bad ELF section table")
        sections = [struct.unpack_from("<10I", elf, offset + i * entry_size) for i in range(count)]
        self.symbols = {}
        self.sections = sections
        for section in sections:
            if section[1] != 2:
                continue
            strings = sections[section[6]]
            names = elf[strings[4]:strings[4] + strings[5]]
            require(section[9] == 16, "bad ELF symbol layout")
            for at in range(section[4], section[4] + section[5], 16):
                name_at, address, size, info, _, shndx = struct.unpack_from("<IIIBBH", elf, at)
                if name_at and shndx and info >> 4:
                    name = names[name_at:names.index(b"\0", name_at)].decode("ascii")
                    self.symbols[name] = (address, size)

    def symbol(self, name):
        require(name in self.symbols, "missing compiled symbol: " + name)
        address, size = self.symbols[name]
        offset = address - 0x08000000
        require(0 <= offset <= len(self.rom) - size and size > 0, "symbol is not ROM data: " + name)
        return self.rom[offset:offset + size]

    def budget(self):
        result = {}
        for name, base, capacity in (("ewram", 0x02000000, 262144), ("iwram", 0x03000000, 32768), ("rom", 0x08000000, 33554432)):
            ends = [s[3] + s[5] - base for s in self.sections if s[2] & 2 and base <= s[3] < base + capacity]
            high = max(ends, default=0)
            require(high <= capacity, name + " allocation exceeds capacity")
            result[name] = {"linked_high_water_bytes": high, "capacity_bytes": capacity, "remaining_bytes": capacity - high}
        return result


def predecessor_audit():
    checked = [checked_file({"path": path, "sha256": sha}) for path, sha in PINS.items()]
    old = json.loads(safe_path("artifacts/helix-world-dna/verification-v16b.json").read_text())
    require((old["status"], old["accepted_default"], old["coral"]) == ("verified_candidate_not_accepted", "v14", "blocked"), "predecessor status changed")
    for path, sha in old["checked_predecessor_pins"].items():
        checked.append(checked_file({"path": path, "sha256": sha}))
    for field in ("rom", "elf", "build_record", "compiled_audit", "preservation"):
        checked.append(checked_file(old[field]))
    totals = {"checkpoints": 0, "ordinary_save_continue_pairs": 0, "ordinary_commands": 0}
    for route in old["native_runs"]:
        for field in ("independent_verification", "visual_review", "raw_report", "seed", "final_save"):
            checked.append(checked_file(route[field]))
        raw = json.loads(safe_path(route["raw_report"]["path"]).read_text())
        verification = json.loads(safe_path(route["independent_verification"]["path"]).read_text())
        require(verification["passed"] is True, "historical verifier did not pass")
        require(raw["rom_sha256"] == verification["rom_sha256"] == old["rom"]["sha256"], "historical evidence belongs to another ROM")
        require(len(raw["checkpoints"]) == verification["checkpoints"] == route["checkpoints"], "historical checkpoint count mismatch")
        require(len(raw["ordinary_saves"]) == len(verification["ordinary_saves"]) == route["ordinary_save_continue_pairs"], "historical ordinary-save count mismatch")
        for raw_save, verified_save in zip(raw["ordinary_saves"], verification["ordinary_saves"]):
            require((raw_save["label"], raw_save["sha256"]) == (verified_save["label"], verified_save["sha256"]), "ordinary-save identity mismatch")
            checked.append(checked_file(raw_save))
        require(verification["commands"] == route["ordinary_commands"], "historical command count mismatch")
        for key in totals:
            totals[key] += route[key]
    require(all(old["totals"][key] == total for key, total in totals.items()), "historical totals do not sum")
    return {"checked_files": checked, "v16b_recorded_totals_reconciled": totals,
            "scope": "Rehash and reconcile retained evidence, not replay or a new visual review."}


def preservation_audit(manifest):
    expected = json.loads(manifest.read_text())
    require(isinstance(expected, dict) and expected, "empty/invalid protected manifest")
    changed = []
    for path, sha in expected.items():
        require(isinstance(path, str) and isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha), "malformed protected entry")
        resolved = safe_path(path)
        if not resolved.is_file() or digest(resolved) != sha:
            changed.append(path)
    require(not changed, "protected files changed/missing: " + repr(changed))
    return {"manifest": str(manifest.relative_to(ROOT)), "manifest_sha256": digest(manifest), "checked": len(expected), "unchanged": len(expected)}


def compiled_audit(build):
    manifest = json.loads((build / "build.json").read_text())
    require(manifest["exit_code"] == 0 and manifest["game_revision"] == UPSTREAM, "candidate build not successful/pinned")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        checked_file({"path": str(build / name), "sha256": manifest[key]})
    prior_dir = ROOT / "artifacts/helix-world-dna/build-v16b"
    prior, candidate = RomSymbols(prior_dir), RomSymbols(build)
    old_audit = json.loads((ROOT / "artifacts/helix-world-dna/compiled-audit-final-v16b.json").read_text())
    names = set(old_audit["unchanged_identity_receipts"]) | {
        "gHelixUniversalSaveLayout", "gHelixUniversalDescriptor", "gHelixExpansionSaveLayout",
        "gHelixExpansionDescriptor", "gPokemonBirthDateDescriptor",
    }
    preserved = {}
    for name in sorted(names):
        original, current = prior.symbol(name), candidate.symbol(name)
        require(original == current, "compiled immutable identity/save contract changed: " + name)
        preserved[name] = {"bytes": len(current), "sha256": hashlib.sha256(current).hexdigest()}
    layout = struct.unpack("<16I", candidate.symbol("gHelixUniversalSaveLayout"))
    require(layout[:8] == (4, 1472, 36, 32, 24, 1476, 80, 100), "universal save/mon ABI changed")
    require(layout[8:14] == (14, 30, 6, 156, 278, 279), "universal scope changed")
    require(struct.unpack("<8I", candidate.symbol("gHelixUniversalDescriptor")) == (1, 3, 1, 96, 96, 2, 16, 40), "DNA codec/capacity changed")
    result = {"rom_sha256": manifest["rom_sha256"], "elf_sha256": manifest["elf_sha256"],
              "source_identity_sha256": manifest["source_identity_sha256"], "preserved_symbols": preserved,
              "save_block3_used": 1476, "save_block3_capacity": 1624, "save_block3_remaining": 148,
              "linked_memory": candidate.budget()}
    if "gHelixLabItemsSaveLayout" in candidate.symbols:
        lab_layout = struct.unpack("<4I", candidate.symbol("gHelixLabItemsSaveLayout"))
        require(lab_layout == (4720, 0x40, 2, 2), "unknown lab save allocation")
        require(struct.unpack("<8H", candidate.symbol("gHelixLabItemsDescriptor")) == (1, 0x7000, 0xff00, 0x40, 16, 2, 874, 875), "unknown lab item contract")
        mailbox_address, mailbox_size = candidate.symbols["gHelixLabMailbox"]
        require(mailbox_size == 92 and 0x02000000 <= mailbox_address <= 0x02040000 - 92, "unknown typed lab mailbox allocation")
        descriptor_present = "gHelixLabBridgeDescriptor" in candidate.symbols
        if descriptor_present:
            require(struct.unpack("<6I", candidate.symbol("gHelixLabBridgeDescriptor")) == (1, 92, 8, 76, 84, 600), "unknown typed lab mailbox contract")
        result["lab_save_layout"] = list(lab_layout)
        result["lab_flags_bytes"] = 2
        result["lab_mailbox_bytes"] = 92
        result["lab_mailbox_address"] = mailbox_address
        result["lab_bridge_descriptor_retained_by_linker"] = descriptor_present
    require(candidate.symbol("gHelixCrossAdmissionReleased") == bytes(4), "CORAL admission is no longer blocked")
    sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
    projection = helper("audit-helix-world-dna-build")
    result["current_source_projection"] = projection.source_projection(manifest)
    expressions = {"ball_price": "gItemsInfo[1].price", "great_price": "gItemsInfo[2].price", "ultra_price": "gItemsInfo[3].price",
                   "reader_price": "gItemsInfo[874].price", "medium_price": "gItemsInfo[875].price",
                   "reader_pocket": "gItemsInfo[874].pocket", "medium_pocket": "gItemsInfo[875].pocket",
                   "reader_importance": "gItemsInfo[874].importance", "medium_importance": "gItemsInfo[875].importance"}
    command = [str(projection.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(build / "pokeemerald.elf")]
    for key, expression in expressions.items():
        command += ["-ex", f'printf "{key}=%u\\n", (unsigned int)({expression})']
    values = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", subprocess.check_output(command, text=True, timeout=30), re.M)}
    require(values == dict(ball_price=400, great_price=600, ultra_price=800, reader_price=0, medium_price=0,
                           reader_pocket=4, medium_pocket=0, reader_importance=1, medium_importance=1), "compiled Ball/lab item configuration differs")
    result["compiled_item_configuration"] = values
    result["verified_current_packages"] = {}
    for key, verifier in (("helix_package", projection.verify_genesis_package), ("adventure_package", projection.verify_package)):
        path = safe_path(manifest[key])
        package = verifier(path)
        require(package["package_sha256"] == manifest[key + "_sha256"], "current package differs from built package: " + key)
        result["verified_current_packages"][key] = {"path": str(path.relative_to(ROOT)),
            "package_sha256": package["package_sha256"], "manifest_sha256": digest(path / "manifest.json"), "files": len(package["files"])}
    return result


def helper(name):
    """Reuse old read-only sector/capture decoders, not old acceptance decisions."""
    spec = importlib.util.spec_from_file_location("independent_" + name.replace("-", "_"), ROOT / "scripts" / (name + ".py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def inventory_layout(native):
    fields = {}
    for pocket in ("items", "keyItems", "pokeBalls", "TMsHMs", "berries"):
        fields[pocket + "_offset"] = "&((struct SaveBlock1*)0)->bag." + pocket
        fields[pocket + "_size"] = "sizeof(((struct SaveBlock1*)0)->bag." + pocket + ")"
    for field in ("money", "coins", "pcItems", "flags", "vars"):
        fields[field + "_offset"] = "&((struct SaveBlock1*)0)->" + field
        fields[field + "_size"] = "sizeof(((struct SaveBlock1*)0)->" + field + ")"
    command = [str(native.evidence.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(native.elf_path)]
    for name, expression in fields.items():
        command += ["-ex", f'printf "{name}=%u\\n", (unsigned int)({expression})']
    output = subprocess.check_output(command, text=True, timeout=30)
    values = {key: int(value) for key, value in re.findall(r"^(\w+)=(\d+)$", output, re.M)}
    require(values.keys() == fields.keys(), "missing exact ELF inventory geometry")
    return values


def saved_inventory(native, saved, layout):
    key = struct.unpack_from("<I", saved["block2"], native.geometry["encryption_key"])[0]
    block, pockets = saved["block1"], {}
    for pocket in ("items", "keyItems", "pokeBalls", "TMsHMs", "berries"):
        start, size = layout[pocket + "_offset"], layout[pocket + "_size"]
        require(size % 4 == 0, "unknown item slot geometry")
        entries = {}
        for at in range(start, start + size, 4):
            item, encrypted = struct.unpack_from("<HH", block, at)
            quantity = encrypted ^ (key & 0xffff)
            if item:
                require(0 < quantity <= 999, "invalid nonempty encrypted inventory quantity")
                entries[str(item)] = entries.get(str(item), 0) + quantity
        pockets[pocket] = entries
    return {"pockets": pockets,
            "money": struct.unpack_from("<I", block, layout["money_offset"])[0] ^ key,
            "coins": struct.unpack_from("<H", block, layout["coins_offset"])[0] ^ (key & 0xffff),
            "pc_items_sha256": hashlib.sha256(block[layout["pcItems_offset"]:layout["pcItems_offset"] + layout["pcItems_size"]]).hexdigest()}


def lab_receipt(raw):
    require(type(raw) is int and 0 <= raw <= 65535, "lab receipt is not u16")
    if raw in (0, 0x7001, 0x7003):
        return {"raw": raw, "stage": {0: 0, 0x7001: 1, 0x7003: 2}[raw], "condition": 0, "prediction": 0, "recipe": 0}
    condition, prediction, recipe = (raw >> 2) & 3, (raw >> 4) & 3, ((raw >> 7) & 1) + 1
    require(condition in (1, 2) and prediction in (1, 2)
            and raw == 0x7043 | condition << 2 | prediction << 4 | (recipe - 1) << 7,
            "invalid completed lab receipt")
    return {"raw": raw, "stage": 3, "condition": condition, "prediction": prediction, "recipe": recipe}


def immutable_snapshot(state):
    result = {key: state[key] for key in ("quest", "motivation")}
    result.update({key: state[key]["raw"] for key in
                   ("helix", "helixCross", "adventure", "combat", "helixRegion", "helixQuest", "helixExpansion", "helixUniversal")})
    result["roster"] = {key: state["roster"][key] for key in ("raw", "original_raw")}
    companion = state["companion"]
    result["trainer"] = companion["trainer_id"]
    result["investigation"] = companion["investigation"]
    result["mons"] = {area: companion[area] for area in ("party", "boxed")}
    return result


def normalized_mon(mon, order):
    raw = bytes.fromhex(mon["raw_box"])
    pid, ot = struct.unpack_from("<II", raw)
    plain = bytearray(b"".join(struct.pack("<I", word ^ pid ^ ot) for word in struct.unpack("<12I", raw[32:80])))
    require(sum(struct.unpack("<24H", plain)) & 0xffff == struct.unpack_from("<H", raw, 28)[0], "saved mon checksum")
    friendship_at = order[pid % 24] * 12 + 9
    friendship = plain[friendship_at]
    plain[friendship_at] = 0
    normalized = raw[:28] + b"\0\0" + raw[30:32] + plain
    return normalized.hex(), friendship


def run_audit(directory, build_dir):
    """Audit native inputs/captures and decode ALL retained ordinary saves."""
    require(build_dir is not None, "--run requires --build for exact ROM/ELF")
    coral = helper("verify-helix-coral-evidence")
    universal = helper("verify-helix-universal-evidence")
    from genetics.universal_native import decode_save_slot
    report_path = directory / "lab-items-report.json"
    report = json.loads(report_path.read_text())
    run = json.loads((directory / "run.json").read_text())
    build = json.loads((build_dir / "build.json").read_text())
    require(report["suite"] == "helix-lab-items-v1" and report["status"] == "passed-state-assertions", "incomplete lab route")
    require(report["rom_sha256"] == run["rom_sha256"] == build["rom_sha256"], "route ROM mismatch")
    require(report["elf_sha256"] == build["elf_sha256"] and report["source_identity_sha256"] == build["source_identity_sha256"], "route source/ELF mismatch")
    require(run["mode"] == "fixture", "unexpected live route")
    coral.birth.stopped_processes(run)
    seed = checked_file(report["seed"])
    require(report["seed"] == json.loads((directory / "seed.json").read_text()), "copied seed record mismatch")
    seed_pins = {
        "artifacts/e2e/20260921T132855390172Z/emerald-hack.sav": "74460366edd75f07237c266c57be306ee1f02f42af4e0ba19de16293ca73bce5",
        "artifacts/e2e/20260921T134235768220Z/emerald-hack.sav": "adbaced7e7735cbe2b75132fa6e646ac1dfca2a999c58b16ab5d13df747e2a5c",
    }
    require(seed_pins.get(seed["path"]) == seed["sha256"], "route did not copy a verified v16b garden seed")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)
    require(len(indexed.get("lab-seed-loaded", [])) == 1, "missing unique seed capture")
    first = indexed["lab-seed-loaded"][0]["state"]
    invariant = immutable_snapshot(first)
    recipe = first["helix"]["recipe"]
    require(recipe in (1, 2) and first["helixLab"]["raw"] == 0, "bad lab starting founder/stage")
    expected_final = 0x7043 | report["condition"] << 2 | report["prediction"] << 4 | (recipe - 1) << 7
    transitions, previous_stage = [], 0
    for checkpoint in report["checkpoints"]:
        state = checkpoint["state"]
        require(immutable_snapshot(state) == invariant, "checkpoint changed preexisting identity/history: " + checkpoint["name"])
        require(state["helixCrossAdmissionReleased"] == 0, "CORAL admission changed")
        receipt = lab_receipt(state["helixLab"]["raw"])
        require(previous_stage <= receipt["stage"] <= previous_stage + 1, "lab progress skipped or regressed")
        if receipt["stage"] != previous_stage:
            transitions.append({"checkpoint": checkpoint["name"], **receipt})
            previous_stage = receipt["stage"]
        require(receipt["stage"] != 3 or receipt["raw"] == expected_final, "saved condition/prediction/founder differs")
    require([entry["stage"] for entry in transitions] == [1, 2, 3], "route lacks all three irreversible stages")
    require(any(c["name"].startswith("lab-result") and c["state"]["helixLab"]["bridge_result"] == 1 for c in report["checkpoints"]), "no captured native verified-result application")
    require(immutable_snapshot(report["final_state"]) == invariant and report["final_state"]["helixLab"]["raw"] == expected_final, "final route mismatch")
    for label in ("lab-kit-declined", "lab-cancel-condition", "lab-cancel-prediction", "lab-cancel-confirm", "lab-offline-refused", "lab-replay-offline", "lab-ada-remembers"):
        require(any(name.startswith(label) for name in indexed), "missing route branch capture: " + label)
    native = coral.NativeSave(build)
    require(native.layout("gHelixLabItemsSaveLayout", 4) == (4720, 0x40, 2, 2), "lab flags changed")
    inventory_geometry = inventory_layout(native)
    require(inventory_geometry["flags_offset"] == 4720, "flags ABI disagrees with lab")
    order = native.read("sSubstructOffsets", 96)
    geometry = native.geometry
    sizes = [geometry["save_block_2"]]
    for key, count in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(3968, geometry[key] - i * 3968)) for i in range(count))

    def saved_facts(path):
        saved, legacy = coral.saved_snapshot(native, path, first)
        exact = decode_save_slot(path.read_bytes(), saved["slot"], tuple(sizes))
        mons = universal.saved_native_mons(native, path, saved)
        collection = {(mon["area"], mon["box"], mon["slot"]): normalized_mon(mon, order) for mon in mons}
        block = saved["block1"]
        legacy_facts = {key: legacy[key] for key in ("helix", "helixCross", "adventure", "combat", "roster", "quest", "motivation")}
        legacy_facts["investigation"] = legacy["companion"]["investigation"]
        legacy_facts["old_field_flags"] = block[4720:4728].hex()
        legacy_facts["care"] = block[inventory_geometry["vars_offset"] + 0xff * 2:inventory_geometry["vars_offset"] + 0x100 * 2].hex()
        legacy_facts["save_block3_used"] = exact["save_block_3_hex"][:1476 * 2]
        return {"saved": saved, "legacy": legacy_facts, "collection": collection,
                "inventory": saved_inventory(native, saved, inventory_geometry),
                "lab": lab_receipt(struct.unpack_from("<H", block, 4728)[0]),
                "slot": exact["slot"], "counter": exact["counter"], "companion": legacy["companion"]}

    baseline = saved_facts(safe_path(report["seed"]["path"]))
    require(baseline["lab"]["raw"] == 0, "seed already has new lab receipt")
    require(baseline["companion"]["party"] == [{k: v for k, v in m.items() if k != "universal_tag"} for m in first["companion"]["party"]], "seed party differs from boot observation")
    expected_labels = ["lab-kit-offline", "lab-ready-offline", "lab-cancelled-offline", "lab-unavailable-offline", "lab-result-offline", "lab-final-offline"]
    require([s["label"] for s in report["ordinary_saves"]] == expected_labels, "missing/reordered ordinary saves")
    decoded = []
    for entry, expected_raw in zip(report["ordinary_saves"], [0x7001, 0x7003, 0x7003, 0x7003, expected_final, expected_final]):
        retained = checked_file(entry)
        path = safe_path(entry["path"])
        require(path.is_relative_to(directory / "save-checkpoints"), "save checkpoint outside run")
        current = saved_facts(path)
        require(current["legacy"] == baseline["legacy"], "ordinary save changed old receipts/identity registry")
        require(current["collection"].keys() == baseline["collection"].keys(), "ordinary save added/lost/moved an individual")
        friendships = []
        for position, (normalized, friendship) in current["collection"].items():
            original, original_friendship = baseline["collection"][position]
            require(normalized == original and friendship >= original_friendship, "ordinary save altered an individual beyond walking friendship")
            friendships.append({"position": list(position), "before": original_friendship, "after": friendship})
        require(current["lab"]["raw"] == expected_raw == entry["lab_raw"], "ordinary saved lab receipt mismatch")
        expected_inventory = json.loads(json.dumps(baseline["inventory"]))
        for pocket, item, extra in (("keyItems", "874", 1), ("items", "875", int(current["lab"]["stage"] < 3))):
            original = expected_inventory["pockets"][pocket].get(item, 0)
            if original + extra:
                expected_inventory["pockets"][pocket][item] = original + extra
        require(current["inventory"] == expected_inventory, "ordinary saved Bag/money/coins/PC differs from atomic lab transaction")
        label = entry["label"]
        require(len(indexed.get(label, [])) == len(indexed.get(label + "-saved", [])) == 1, "missing ordinary Save/Continue captures")
        before, after = indexed[label + "-saved"][0], indexed[label][0]
        require(before["input_index"] < after["input_index"], "Continue precedes Save")
        between = commands[before["input_index"] + 1:after["input_index"]]
        require(any(c[1] == "disconnect" for c in between) and any(c[1] == "reset" for c in between)
                and all(c[1] not in ("connect", "settingsconnect") for c in between), "Continue not proven offline after reset")
        for checkpoint in (before, after):
            require(checkpoint["state"]["helixLab"]["raw"] == expected_raw
                    and [checkpoint["state"][k] for k in ("group", "map", "x", "y")] == entry["location"], "save/reload location or receipt mismatch")
        decoded.append({**retained, "label": label, "slot": current["slot"], "counter": current["counter"],
                        "lab": current["lab"], "inventory": current["inventory"], "friendships": friendships})
    final = directory / "emerald-hack.sav"
    require(digest(final) == decoded[-1]["sha256"], "final save differs from final ordinary checkpoint")
    from genetics.lab_simulation import canonical, verify_result
    journal = directory / "lab-jobs.sqlite3"
    with sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True) as database:
        rows = database.execute("SELECT key,context,result,cancelled FROM jobs").fetchall()
    require(len(rows) == 1, "these two menu-cancel routes should compute exactly one host job each")
    key, context, serialized, cancelled = rows[0]
    require(isinstance(context, str) and re.fullmatch("[0-9a-f]{152}", context)
            and isinstance(serialized, str) and len(serialized) <= 1536 and cancelled == 0, "invalid retained host calculation")
    session, job_id = key.rsplit(":", 1)
    raw = bytes.fromhex(context)
    require(re.fullmatch(r"[0-9a-f]{32,48}-[0-9]{1,10}", session) and job_id == raw[:8].hex(), "journal identity/context mismatch")
    require(struct.unpack_from("<6H", raw, 8) == (1, 0x7003, report["condition"], report["prediction"], recipe, 0), "journal condition/prediction differs from played route")
    require(raw[36:68].hex() == build["helix_native_mapping"][recipe - 1]["individual_id"], "journal binds another individual")
    expected_save_key = struct.pack("<I", first["companion"]["trainer_id"]) + bytes.fromhex(first["helixUniversal"]["raw"])[12:24]
    require(raw[20:36] == expected_save_key and struct.unpack_from("<I", raw, 68)[0] == zlib.crc32(bytes.fromhex(first["helix"]["raw"]))
            and struct.unpack_from("<I", raw, 72)[0] == zlib.crc32(raw[:72]), "journal save/genesis binding or context CRC differs")
    result = json.loads(serialized)
    bindings = {"request_id": hashlib.sha256(session.encode() + raw[:8]).hexdigest(),
                "save_lineage": raw[20:36].hex(), "individual_id": raw[36:68].hex(),
                "snapshot_sha256": hashlib.sha256(raw).hexdigest(), "quest_revision": 0x7003}
    verify_result(result, "sheltered" if report["condition"] == 1 else "exposed", "stable" if report["prediction"] == 1 else "sensitive", bindings)
    require(canonical(result).decode() == serialized, "journal result is not canonical")
    require(any(bytes.fromhex(c["state"]["helixLab"]["mailbox"])[8:84] == raw and c["state"]["helixLab"]["bridge_result"] == 1
                for c in report["checkpoints"]), "host calculation lacks matching captured native application context")
    return {"directory": str(directory.relative_to(ROOT)), "passed": True, "report_sha256": digest(report_path),
            "input_sha256": digest(directory / "inputs.jsonl"), "run_sha256": digest(directory / "run.json"),
            "rom_sha256": build["rom_sha256"], "seed": seed, "recipe": recipe, "language": report["language"],
            "condition": report["condition"], "prediction": report["prediction"], "checkpoints": len(report["checkpoints"]),
            "ordinary_commands": len(commands), "transitions": transitions, "ordinary_saves": decoded,
            "final_save": {"path": str(final.relative_to(ROOT)), "sha256": digest(final)},
            "host_journal": {"path": str(journal.relative_to(ROOT)), "sha256": digest(journal), "rows": len(rows),
                "result_sha256": result["result_sha256"], "model": result["model"], "prediction_match": result["prediction_match"],
                "note": "Complete model result, not a host claim of native delivery/save ACK; captured native context and ordinary save checked separately."},
            "scope": "Read-only native evidence, all five encrypted Bag pockets, money, coins, PC items, full mon boxes except nondecreasing walking friendship, old receipts, SB3, ordinary Save/Continue. Screenshots are hash-bound; visual review is separate."}


def mart_audit(directory, build_dir):
    """Bind the separate no-purchase shop supplement without inventing live quantities."""
    require(build_dir is not None, "--mart requires --build")
    coral = helper("verify-helix-coral-evidence")
    path = directory / "mart-review-report.json"
    report = json.loads(path.read_text())
    build = json.loads((build_dir / "build.json").read_text())
    run = json.loads((directory / "run.json").read_text())
    coral.birth.stopped_processes(run)
    require(report["status"] == "passed-state-assertions" and report["suite"] == "helix-basic-ball-mart-review-v1", "incomplete Mart supplement")
    require(report["rom_sha256"] == run["rom_sha256"] == build["rom_sha256"] and report["elf_sha256"] == build["elf_sha256"], "Mart ROM/ELF mismatch")
    require(report["numeric_live_inventory_proof"] is False, "unsupported live numeric inventory claim")
    inputs, commands, captures = coral.birth.read_inputs(directory)
    indexed = coral.bind_checkpoints(directory, report, captures)
    first = indexed["mart-review-start"][0]["state"]
    invariant = immutable_snapshot(first)
    for entry in report["checkpoints"]:
        require(immutable_snapshot(entry["state"]) == invariant and entry["state"]["helixCrossAdmissionReleased"] == 0, "Mart changed preexisting individual/history")
        require(entry["state"]["helixLab"]["raw"] == first["helixLab"]["raw"], "Mart changed lab receipt")
    require(immutable_snapshot(report["final_state"]) == invariant, "Mart final identity/history mismatch")
    preview, cancelled = (indexed[label][0] for label in ("mart-poke-ball-400-price-preview", "mart-no-purchase-return"))
    require(preview["input_index"] < cancelled["input_index"], "Mart cancellation order differs")
    require(any(task & ~1 == build["symbols"]["Task_BuyMenu"] & ~1 for task in preview["state"]["tasks"]), "Mart preview lacks native Buy task")
    presses = [command[2] for command in commands[preview["input_index"] + 1:cancelled["input_index"]] if command[1] == "press"]
    require(presses and set(presses) == {"B"}, "Mart preview was not cancelled solely with B")
    final = directory / "emerald-hack.sav"
    require(report["save_file_before_sha256"] == report["save_file_after_sha256"] == digest(final), "Mart supplement changed ordinary save")
    require(report["compiled_basic_ball_price"] == 400, "Mart price claim differs from compiled audit")
    return {"passed": True, "directory": str(directory.relative_to(ROOT)), "rom_sha256": build["rom_sha256"],
            "report_sha256": digest(path), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "checkpoints": len(report["checkpoints"]), "unique_png_sha256": len({c["screenshot_sha256"] for c in report["checkpoints"]}),
            "ordinary_commands_entire_shared_run": len(commands), "cancel_press_keys": presses,
            "ordinary_save_unchanged_sha256": digest(final), "numeric_live_inventory_proof": False,
            "scope": "Sixteen supplemental Mart captures hash-bound to normal input; only B after Buy preview, no saved mutation. Price/money/live quantity pixels require separate visual review. Do not add shared-run command count again to the lab total."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--protected", type=Path)
    parser.add_argument("--run", type=Path, action="append", default=[])
    parser.add_argument("--mart", type=Path)
    args = parser.parse_args()
    output = safe_path(args.output)
    require(not output.exists(), "refusing to overwrite retained audit output")
    revision = subprocess.check_output(["git", "-C", str(ROOT / "game"), "rev-parse", "HEAD"], text=True).strip()
    require(revision == UPSTREAM, "upstream revision changed")
    require(re.search(r"^HELIX_BUILD_DIR\s*\?=\s*artifacts/helix-care/build-v14\s*$", (ROOT / "Makefile").read_text(), re.M), "v14 default changed")
    report = {"schema_version": 1, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
              "status": "independent_artifact_audit_passed", "accepted_default": "v14", "candidate_promoted": False,
              "game_revision": revision, "predecessors": predecessor_audit(),
              "limitations": ["This audit does not run mGBA or claim gameplay/visual verification.",
                              "Historical evidence remains limited to its exact old ROMs.",
                              "CRC detects accidental corruption, not authenticated global ownership."]}
    if args.protected:
        report["preservation"] = preservation_audit(safe_path(args.protected))
    if args.build:
        report["candidate_compiled"] = compiled_audit(safe_path(args.build))
    if args.run:
        report["native_runs"] = [run_audit(safe_path(directory), safe_path(args.build) if args.build else None) for directory in args.run]
    if args.mart:
        report["mart_supplement"] = mart_audit(safe_path(args.mart), safe_path(args.build) if args.build else None)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({"status": report["status"], "output": str(output), "accepted_default": "v14"}))


if __name__ == "__main__":
    main()
