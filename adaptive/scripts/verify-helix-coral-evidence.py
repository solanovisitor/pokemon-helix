"""Bind the CORAL route to native captures, a copied predecessor and ordinary saves.

Read-only local evidence: neither this verifier nor its runner patches emulator
RAM or save files. Screenshots require a separate visual review on this exact ROM.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from genetics.genesis_package import verify_genesis_package
from genetics.genesis_snapshot import profile_bytes, saved_companions
from genetics.primers import digest as object_digest
from hack_common import TOOLCHAIN


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


birth = module("coral_birth_evidence", "verify-helix-birth-evidence.py")
shared = birth.shared
digest, require, read_json = shared.digest, shared.require, birth.read_json


def identity(mon):
    return tuple(mon[key] for key in ("species", "personality", "ot_id"))


def find_individual(state, mapping, *, required=True):
    """Resolve one issued slot by BOTH native identifiers, never by nickname."""
    found = []
    positions = set()
    for area in ("party", "boxed"):
        entries = state["companion"][area]
        require(isinstance(entries, list) and len(entries) <= (6 if area == "party" else 420),
                "Incomplete or unbounded native collection")
        for mon in entries:
            position = (mon.get("box"), mon.get("slot"))
            require(position not in positions, "Duplicate native storage position")
            positions.add(position)
            if mon.get("species") != mapping["species"] and mon.get("personality") != mapping["personality"]:
                continue
            require(identity(mon) == (mapping["species"], mapping["personality"], state["companion"]["trainer_id"])
                    and mon.get("checksum_valid") is True and mon.get("is_egg") is False
                    and mon.get("is_bad_egg") is False, "Corrupt, foreign or mismapped native individual")
            birth.date_pair(mon)
            found.append(mon)
    require(len(found) == (1 if required else 0), "Missing or duplicated native individual")
    return found[0] if found else None


def stable_mon(mon):
    """Facts invariant through party/PC movement, with no battle on this route."""
    return {key: mon[key] for key in ("species", "personality", "ot_id", "checksum_valid",
                                     "experience", "moves", "pp", "is_egg", "is_bad_egg",
                                     "birth_date_raw", "birth_date")}


def unchanged_genesis(before, after, *, migrating=False):
    """Only the explicit predecessor's package bytes and dependent CRC may migrate."""
    left, right = (bytes.fromhex(value["helix"]["raw"]) for value in (before, after))
    require(len(left) == len(right) == 52, "Invalid genesis record size")
    for raw in (left, right):
        require(struct.unpack_from("<I", raw)[0] == 0x31475848 and raw[4] == 1
                and zlib.crc32(raw[:48]) == struct.unpack_from("<I", raw, 48)[0], "Invalid genesis record CRC")
    require(left[:16] == right[:16] if migrating else left == right,
            "Existing founder identity, birth or duel history changed")
    require(birth.legacy_records(before) == birth.legacy_records(after), "Legacy identity records changed")
    require(all(before[key] == after[key] for key in ("quest", "motivation"))
            and before["companion"]["investigation"] == after["companion"]["investigation"],
            "Existing quest history changed")


def reward_delta(before, after):
    require(type(before) is int and type(after) is int and 0 <= before <= 1000000
            and after == min(before + 125, 1000000), "Parent reward is not exactly bounded +125 XP")


def bind_checkpoints(directory, report, captures):
    directory = directory.resolve()
    checkpoints = report.get("checkpoints")
    require(isinstance(checkpoints, list) and 0 < len(checkpoints) <= 1500, "Missing or excessive CORAL captures")
    indexed, previous, used = {}, -1, set()
    for checkpoint in checkpoints:
        screenshot = Path(checkpoint["screenshot"]).resolve()
        require(screenshot.is_relative_to(directory / "screenshots")
                and digest(screenshot) == checkpoint["screenshot_sha256"], "Changed or out-of-run screenshot")
        capture = screenshot.stem
        require(capture in captures and capture not in used, "Missing or reused capture command")
        index, state = captures[capture]
        require(index > previous and state == checkpoint["state"], "Capture order or native state differs")
        previous = index
        used.add(capture)
        indexed.setdefault(checkpoint["name"], []).append({**checkpoint, "input_index": index})
    return indexed


class NativeSave:
    """Independent ELF/ROM layouts and complete checksum-valid ordinary save bytes."""
    def __init__(self, build):
        self.build = build
        self.evidence = module("coral_native_geometry", "verify-adventure-evidence.py")
        self.reader = module("coral_native_save_reader", "reconcile-combat-progress.py")
        self.elf_path = Path(build["artifacts"]["pokeemerald.elf"]["path"])
        self.elf = self.evidence.NATIVE.Elf32(self.elf_path.read_bytes())
        self.rom = Path(build["artifacts"]["pokeemerald.gba"]["path"]).read_bytes()
        require(digest(self.elf_path) == build["elf_sha256"]
                and object_digest_bytes(self.rom) == build["rom_sha256"], "Retained ROM/ELF changed")
        self.geometry = self.evidence.save_layout(self.elf_path)
        command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(self.elf_path),
                   "-ex", 'printf "party_offset=%u\\n", (unsigned int)&((struct SaveBlock1*)0)->playerParty']
        result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=30)
        offsets = re.findall(r"^party_offset=(\d+)$", result.stdout, re.M)
        require(len(offsets) == 1, "ELF lacks saved party offset")
        self.party_offset = int(offsets[0])

    def read(self, symbol, size):
        address = self.elf.symbols[symbol]["address"]
        require(self.build["symbols"][symbol] == address, "Manifest differs from ELF symbol: " + symbol)
        return self.evidence.NATIVE.read_rom(self.rom, address, size)

    def layout(self, symbol, count):
        return struct.unpack(f"<{count}I", self.read(symbol, count * 4))

    def decode(self, path):
        raw = Path(path).read_bytes()
        saved = self.reader.read_saved_blocks(raw, self.geometry)
        sectors = {}
        for physical in range(saved["slot"] * 14, (saved["slot"] + 1) * 14):
            block = raw[physical * 4096:(physical + 1) * 4096]
            key = struct.unpack_from("<H", block, self.geometry["sector_id"])[0]
            sectors[key] = block[:self.geometry["data_bytes"]]
        storage = b"".join(sectors[i] for i in range(5, 14))[:self.geometry["storage_bytes"]]
        companion = saved_companions(saved["block1"], saved["block2"], storage,
            party_offset=self.party_offset, layout=self.layout("gAuroraCompanionLayout", 20),
            order=self.read("sSubstructOffsets", 96), include_birth_date=True)
        return saved, companion


def object_digest_bytes(value):
    import hashlib
    return hashlib.sha256(value).hexdigest()


def cross_record(state):
    raw = bytes.fromhex(state["helixCross"]["raw"])
    require(len(raw) == 20, "Incomplete cross receipt")
    if not any(raw):
        return {"flags": 0, "nautil_before": 0, "reva_before": 0, "reva_xp": 125}
    magic, version, flags, nautil, reva, xp, crc = struct.unpack("<HBB4I", raw)
    require(magic == 0xC048 and version == 1 and flags in (1, 7, 15)
            and zlib.crc32(raw[:16]) == crc, "Invalid cross receipt")
    if flags & 2:
        reward_delta(reva, xp)
        require(0 <= nautil <= 1000000 and reva == 125, "Invalid saved parent XP before birth")
    else:
        require(nautil == reva == 0 and xp == 125, "Unborn cross already has a reward")
    return {"flags": flags, "nautil_before": nautil, "reva_before": reva, "reva_xp": xp}


def saved_snapshot(native, path, template):
    saved, companion = native.decode(path)
    state = {**template, "companion": {**template["companion"], **companion}}
    offset, size, crc, version = native.layout("gHelixGenesisSaveLayout", 4)
    require((size, crc, version) == (52, 48, 1), "Unsupported genesis save ABI")
    state["helix"] = {"raw": saved["block1"][offset:offset + size].hex()}
    layout = native.layout("gHelixCrossSaveLayout", 14)
    require(layout[1:4] == (20, 10, 16) and len(set(layout[4:])) == 10, "Unsupported cross save ABI")
    cross = b""
    for variable in layout[4:]:
        at = layout[0] + (variable - 0x4000) * 2
        require(variable >= 0x4000 and 0 <= at <= len(saved["block1"]) - 2, "Invalid cross save offset")
        cross += saved["block1"][at:at + 2]
    state["helixCross"] = {"raw": cross.hex()}
    for key, symbol, count, size, magic in (
            ("adventure", "gAuroraAdventureSaveLayout", 24, 40, 0xAD71),
            ("combat", "gAuroraCombatSaveLayout", 20, 32, 0xC071)):
        state[key] = {"raw": native.reader.saved_vars(saved["block1"], list(native.layout(symbol, count)),
                                                    size=size, magic=magic).hex()}
    offset, original, reserved = native.layout("gAuroraIndividualSaveLayout", 3)
    require((original, reserved) == (76, 104), "Legacy identity allocation changed")
    data = saved["block2"][offset:offset + reserved]
    state["roster"] = {"original_raw": data[:original].hex(), "raw": data[original:].hex()}
    for key, variable in (("quest", 0x40F7), ("motivation", 0x40F8), ("investigation", 0x40F9)):
        value = struct.unpack_from("<H", saved["block1"], layout[0] + (variable - 0x4000) * 2)[0]
        (state["companion"] if key == "investigation" else state)[key] = value
    return saved, state


def native_bindings(native, package):
    mappings = package["native_mapping"]
    require(len(mappings) == 4 and [m["species"] for m in mappings] == [1579, 1580, 1581, 1582],
            "This route requires the four permanent prepared residents")
    for name, expected in (
            ("gHelixGenesisIds", bytes.fromhex("".join(m["individual_id"] for m in mappings))),
            ("gHelixGenesisProfiles", b"".join(profile_bytes(m) for m in mappings)),
            ("gHelixGenesisProfileHashes", bytes.fromhex("".join(m["battle_profile_sha256"] for m in mappings))),
            ("gHelixGenesisPersonalities", struct.pack("<4I", *[m["personality"] for m in mappings])),
            ("gHelixGenesisPackageHash", bytes.fromhex(package["package_sha256"]))):
        require(native.read(name, len(expected)) == expected, "Compiled native content differs: " + name)
    require(native.layout("gHelixCrossDescriptor", 8) == (1, 1, 0xC048, 1582, 125, 125, 20, 16),
            "Unsupported native birth/reward contract")
    require(native.layout("gPokemonBirthDateDescriptor", 6) == (1, 19, 5, 2000, 2099, 36525),
            "Unsupported native calendar contract")
    predecessor = native.read("gHelixGenesisPredecessorHash", 32).hex()
    require(predecessor == package["predecessor_sha256"], "Compiled predecessor compatibility differs")
    ledger = read_json(Path(native.build["helix_package"]) / "ledger.json")
    require(len(ledger["birth_events"]) == 1, "Exactly one accepted prepared birth is required")
    event = ledger["birth_events"][0]
    require(event["child_individual_id"] == mappings[3]["individual_id"]
            and [p["individual_id"] for p in event["parents"]] == [mappings[i]["individual_id"] for i in (0, 2)],
            "Prepared event has different child or living parents")
    event_ids = bytes.fromhex(event["event_id"] + "".join(p["reward_key"] for p in event["parents"]))
    require(native.read("gHelixCrossEventIds", 96) == event_ids, "Compiled birth/reward keys differ from accepted content")
    return predecessor


REQUIRED = ("coral-seed-loaded", "coral-preview", "coral-cancelled", "coral-cancel-offline-reload",
            "coral-unavailable", "coral-recovered", "coral-birth-ready", "coral-admitted",
            "coral-replay-no-duplicate", "coral-party-origin", "coral-boxed", "coral-boxed-origin",
            "coral-boxed-offline-reload", "coral-withdrawn", "coral-returned-origin",
            "coral-final-offline-reload", "coral-offline-origin", "coral-offline-replay")


def verify_diagnostic_prelude(directory, report, inputs, commands, captures, first_index, seed):
    prelude = report.get("diagnostic_prelude")
    if prelude is None:
        return 0
    archive = Path(prelude["directory"]).resolve()
    require(archive.is_relative_to(directory / "diagnostics") and prelude.get("schema_version") == 1,
            "Diagnostic archive is outside the isolated run")
    count, size = prelude["input_count"], prelude["input_bytes"]
    require(type(count) is int and 0 < count < first_index and type(size) is int and size > 0,
            "Invalid diagnostic input boundary")
    prefix = (archive / "inputs.jsonl").read_bytes()
    require(len(prefix) == size and (directory / "inputs.jsonl").read_bytes()[:size] == prefix
            and digest(archive / "inputs.jsonl") == prelude["inputs_sha256"]
            and [json.loads(line) for line in prefix.splitlines()] == inputs[:count],
            "Diagnostic input prelude was altered or does not bind the full input log")
    require(digest(archive / "coral-report.json") == prelude["report_sha256"]
            and digest(archive / "state.json") == prelude["state_sha256"], "Archived diagnostic report/state changed")
    diagnostic = read_json(archive / "coral-report.json")
    require(diagnostic.get("status") != "passed-state-assertions" and diagnostic.get("seed") == seed
            and prelude["unchanged_save_sha256"] == seed["sha256"], "Diagnostic was accepted or bound to another seed")
    bind_checkpoints(directory, diagnostic, captures)
    require(commands[count - 1][1] == "release" and all(entry["state"].get("saved") == 0 for entry in inputs[:count]),
            "Diagnostic prelude saved progression or did not release inputs")
    require(any(parts[1] == "reset" for parts in commands[count:first_index])
            and all(entry["state"].get("saved") == 0 for entry in inputs[count:first_index + 1]),
            "Accepted epoch did not return via ordinary Reset to the unchanged copied save")
    return count


def verify(directory):
    directory = directory.resolve()
    build, run, seed, report = (read_json(directory / filename) for filename in
                               ("build.json", "run.json", "seed.json", "coral-report.json"))
    require(build.get("exit_code") == 0 and report.get("suite") == "helix-coral-native"
            and report.get("status") == "passed-state-assertions", "CORAL route is incomplete")
    require(report.get("seed") == seed and set(seed) == {"path", "sha256"}, "Separate copied predecessor seed required")
    require(Path(seed["path"]).resolve() != (directory / "emerald-hack.sav").resolve()
            and digest(seed["path"]) == seed["sha256"], "Immutable predecessor seed changed")
    for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
        require(report.get(key) == build[key], "Report/build binding differs: " + key)
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"]
            and digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played fixture ROM differs")
    birth.stopped_processes(run)
    package = verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Immutable package differs")
    native = NativeSave(build)
    predecessor = native_bindings(native, package)
    inputs, commands, captures = birth.read_inputs(directory)
    indexed = bind_checkpoints(directory, report, captures)

    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated required checkpoint: " + label)
        return indexed[label][0]

    required = {label: unique(label) for label in REQUIRED}
    positions = [required[label]["input_index"] for label in REQUIRED]
    require(positions == sorted(positions), "Required CORAL checkpoints are out of order")
    initial, ready, admitted = (required[key] for key in ("coral-seed-loaded", "coral-birth-ready", "coral-admitted"))
    epoch_start = verify_diagnostic_prelude(directory, report, inputs, commands, captures, initial["input_index"], seed)
    first, born = initial["state"], admitted["state"]
    mappings = package["native_mapping"]
    nautil, child = mappings[0], mappings[3]
    source_save, source = saved_snapshot(native, seed["path"], first)
    require(bytes.fromhex(source["helix"]["raw"])[16:48].hex() == predecessor,
            "Seed is not the explicitly compiled predecessor")
    unchanged_genesis(source, first)
    require(source["helixCross"]["raw"] == first["helixCross"]["raw"] == "00" * 20
            and source["companion"]["party"] == first["companion"]["party"]
            and source["companion"]["boxed"] == first["companion"]["boxed"], "Continue changed predecessor identity/XP/date")
    baseline_parent = find_individual(first, nautil)
    require(birth.date_pair(baseline_parent) == (0, None), "Retained legacy parent was date-backfilled")
    receipt = cross_record(born)
    require(receipt["flags"] == 15 and receipt["nautil_before"] == baseline_parent["experience"]
            and receipt["reva_before"] == 125, "Birth receipt lost predecessor or prior XP")
    newborn = find_individual(born, child)
    birthday = birth.date_pair(newborn)
    require(birthday[1] is not None and newborn["experience"] == 125, "CORAL lacks native device birthday/initial XP")
    parent_after = find_individual(born, nautil)
    reward_delta(baseline_parent["experience"], parent_after["experience"])
    require(birth.date_pair(parent_after) == (0, None), "Reward backfilled the parent's unknown birth date")
    require(bytes.fromhex(born["helix"]["raw"])[16:48].hex() == package["package_sha256"], "Birth did not migrate package binding")
    unchanged_genesis(first, born, migrating=True)
    birth_occurrences = [i for i, entry in enumerate(inputs) if i >= initial["input_index"]
                         if any(m.get("species") == child["species"] or m.get("personality") == child["personality"]
                                for area in ("party", "boxed") for m in entry["state"].get("companion", {}).get(area, []))]
    require(birth_occurrences and ready["input_index"] < birth_occurrences[0] <= admitted["input_index"]
            and any(p[1:3] == ["press", "A"] for p in commands[ready["input_index"] + 1:birth_occurrences[0] + 1]),
            "First CORAL did not follow ordinary birth confirmation")
    calendar = birth.calendar_binding(directory, birthday[1], inputs[birth_occurrences[0]]["at"])
    baseline_other = sorted((stable_mon(m) for area in ("party", "boxed") for m in first["companion"][area]
                             if m["species"] != nautil["species"]), key=lambda m: identity(m))
    for captures_at_name in indexed.values():
        for checkpoint in captures_at_name:
            state, at = checkpoint["state"], checkpoint["input_index"]
            cross = cross_record(state)
            parent = find_individual(state, nautil)
            if at < birth_occurrences[0]:
                unchanged_genesis(first, state)
                require(state["helixCross"]["raw"] == first["helixCross"]["raw"]
                        and cross["flags"] == 0 and stable_mon(parent) == stable_mon(baseline_parent),
                        "Preview/cancel/failure paid XP or changed the parent")
                find_individual(state, child, required=False)
            else:
                unchanged_genesis(born, state)
                require(state["helixCross"]["raw"] == born["helixCross"]["raw"]
                        and stable_mon(parent) == stable_mon(parent_after)
                        and stable_mon(find_individual(state, child)) == stable_mon(newborn),
                        "Replay/PC/reload changed identity, birth date, receipt or XP")
            others = sorted((stable_mon(m) for area in ("party", "boxed") for m in state["companion"][area]
                             if m["species"] not in (nautil["species"], child["species"])), key=lambda m: identity(m))
            require(others == baseline_other, "Unrelated Pokémon changed during the cross route")
    require(find_individual(required["coral-unavailable"]["state"], nautil)["box"] >= 0,
            "Unavailable branch did not use a normally boxed parent")
    require(find_individual(required["coral-recovered"]["state"], nautil)["box"] == -1,
            "Parent was not normally recovered")
    require(find_individual(required["coral-boxed"]["state"], child)["box"] >= 0
            and find_individual(required["coral-withdrawn"]["state"], child)["box"] == -1,
            "CORAL was not moved through both PC directions")
    for label in ("coral-party-origin", "coral-boxed-origin", "coral-returned-origin", "coral-offline-origin"):
        view = required[label]["state"].get("helixPokedex", {})
        require(view.get("open") == 1 and view.get("page") == 2 and view.get("recipe") == 2
                and view.get("metadataReady") == 1, "CORAL native Origin was not captured: " + label)
    reloads = []
    for label in ("coral-cancel-offline-reload", "coral-boxed-offline-reload", "coral-final-offline-reload"):
        saved, loaded = unique(label + "-saved"), required[label]
        require(saved["input_index"] < loaded["input_index"] and saved["state"].get("saved", 0) > 0
                and shared.retained_state(saved["state"]) == shared.retained_state(loaded["state"])
                and saved["state"]["helixCross"]["raw"] == loaded["state"]["helixCross"]["raw"],
                "Offline Save/Continue changed native data")
        between = [p[1] for p in commands[saved["input_index"] + 1:loaded["input_index"]]]
        require("disconnect" in between and "reset" in between and between.index("disconnect") < between.index("reset")
                and "connect" not in between and loaded["state"]["settings"]["available"] == 0,
                "Reload was not offline")
        reloads.append(label)
    final = report["final_state"]
    require(final["locked"] == 0 and not final["helixPokedex"]["open"], "Final native controls remain locked")
    require(shared.retained_state(final) == shared.retained_state(inputs[-1]["state"])
            and final["helixCross"]["raw"] == inputs[-1]["state"]["helixCross"]["raw"], "Final released state differs")
    final_save, saved_final = saved_snapshot(native, directory / "emerald-hack.sav", final)
    unchanged_genesis(final, saved_final)
    require(final["helixCross"]["raw"] == saved_final["helixCross"]["raw"]
            and final["companion"]["party"] == saved_final["companion"]["party"]
            and final["companion"]["boxed"] == saved_final["companion"]["boxed"],
            "Final receipt/party/PC do not match the latest checksum-valid ordinary save")
    return {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "directory": str(directory), "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "package_sha256": package["package_sha256"], "predecessor_package_sha256": predecessor,
            "seed": seed, "source_save_counter": source_save["counter"], "checkpoints": len(report["checkpoints"]),
            "report_sha256": digest(directory / "coral-report.json"), "inputs_sha256": digest(directory / "inputs.jsonl"),
            "child_individual_id": child["individual_id"], "child_birth_date": birthday[1], "device_calendar": calendar,
            "parent_xp": {"nautil_before": baseline_parent["experience"], "nautil_after": parent_after["experience"],
                          "reva_before": receipt["reva_before"], "reva_after": receipt["reva_xp"]},
            "offline_reload_pairs": reloads, "save_sha256": digest(directory / "emerald-hack.sav"),
            "save_slot": final_save["slot"], "save_counter": final_save["counter"],
            "diagnostics": report.get("diagnostics", []),
            "diagnostic_prelude": report.get("diagnostic_prelude"),
            "scope": "Bound native input/screenshot/save evidence. Visual legibility and unplayed branches require separate review."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("passed", "checkpoints", "child_birth_date", "parent_xp")}))


if __name__ == "__main__":
    main()
