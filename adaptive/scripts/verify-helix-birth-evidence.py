"""Verify isolated native birth-date and legacy-unknown evidence, read-only.

Both directories need completed pokedex-report.json, build/run/seed.json,
inputs.jsonl and the final ordinary save. The birth directory additionally needs
genesis-report.json with fresh no-starter, birth-ready, first-hybrid-admitted and
birth-replay-no-duplicate checkpoints, plus device-calendar-observation.json.
Each route needs an ORIGIN capture before and after an offline Save/Continue.
The native date is decoded from Pokémon bytes; the host calendar only
corroborates its date and never supplies a missing birthday.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from genetics.birth_dates import decode_birth_date, validate_birth_date
from genetics.genesis_package import verify_genesis_package
from genetics.genesis_snapshot import resolve_snapshot
from genetics.primers import digest as object_digest


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


shared = module("birth_shared_evidence", "verify-helix-signal-evidence.py")
dex = module("birth_pokedex_evidence", "verify-helix-pokedex-evidence.py")
digest, require = shared.digest, shared.require
ALLOWED_COMMANDS = {"press", "capture", "release", "reset", "disconnect", "connect", "settingsdisconnect", "settingsconnect"}
BIRTH_LABELS = ("laboratory-first-session-no-starter", "birth-ready", "first-hybrid-admitted", "birth-replay-no-duplicate")


def read_json(path, limit=32 * 1024 * 1024):
    path = Path(path)
    require(path.is_file() and path.stat().st_size <= limit, "Missing or oversized evidence: " + str(path))
    return json.loads(path.read_bytes())


def aware_time(value):
    require(isinstance(value, str), "Expected recorded ISO timestamp")
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None, "Recorded timestamp must include its offset")
    return parsed


def stopped_processes(run):
    require(run.get("stopped_at_utc"), "Run is not recorded stopped")
    require(aware_time(run["stopped_at_utc"]) >= aware_time(run["started_at_utc"]), "Run stop predates its start")
    require(set(run.get("processes", {})) >= {"emulator", "companion"}, "Both managed processes must be identified")
    for name in ("emulator", "companion"):
        process = run["processes"][name]
        require(type(process.get("pid")) is int and process["pid"] > 0
                and isinstance(process.get("identity"), str) and process["identity"], "Missing managed process identity")
        result = subprocess.run(["ps", "-p", str(process["pid"]), "-o", "lstart=", "-o", "command="],
                                capture_output=True, text=True, timeout=10, check=False)
        require(result.returncode in (0, 1), "Could not inspect managed process identity")
        current = result.stdout.strip() if result.returncode == 0 else None
        require(current != process["identity"], "Managed process is still running: " + name)


def read_inputs(directory):
    path = directory / "inputs.jsonl"
    require(path.is_file() and path.stat().st_size <= 128 * 1024 * 1024, "Missing or oversized native input log")
    inputs = [json.loads(line) for line in path.read_text().splitlines()]
    require(0 < len(inputs) <= 100000, "Input log is empty or exceeds the bounded route")
    captures, commands, previous = {}, [], -1
    for index, entry in enumerate(inputs):
        parts = entry["command"].split("|")
        require(len(parts) in (3, 4) and parts[1] in ALLOWED_COMMANDS, "Unexpected native controller command")
        require(parts[0].isdigit() and int(parts[0]) > previous, "Native command sequence repeated or regressed")
        previous = int(parts[0])
        require(entry["state"].get("command") == previous, "Input response differs from command sequence")
        require(type(entry.get("at")) in (int, float) and math.isfinite(entry["at"]), "Invalid input observation time")
        commands.append(parts)
        if parts[1] == "capture":
            require(parts[2] and parts[2] not in captures, "Duplicate native capture command")
            captures[parts[2]] = (index, entry["state"])
    require(commands[-1][1] == "release", "Final injected input release is missing")
    return inputs, commands, captures


def date_pair(mon):
    require("birth_date_raw" in mon and "birth_date" in mon, "Native observation lacks date encoding")
    decoded = decode_birth_date(mon["birth_date_raw"])
    require(mon.get("checksum_valid") is True and mon["birth_date"] == decoded,
            "Date differs from its checksum-valid native encoding")
    return mon["birth_date_raw"], decoded


def legacy_records(state):
    return {"original": state["roster"]["original_raw"], "roster": state["roster"]["raw"],
            "adventure": state["adventure"]["raw"], "combat": state["combat"]["raw"]}


def storage_return_transient(inputs, index, *, callback, storage_callback, overworld_callback,
                             package, individual_id, expected_pair):
    """Recognize only a bracketed invalid PC read during native field return.

    MoveSaveBlocks_ResetHeap relocates gPokemonStoragePtr before copying storage
    back. A non-transactional frame observer can read those intermediate bytes.
    Never waive a capture, a checksum-valid change, or a lasting discrepancy.
    """
    if not 0 < index < len(inputs) - 1:
        return False
    entry = inputs[index]
    state = entry["state"]
    if (entry["command"].split("|")[1] != "press" or entry["command"].split("|")[2] != "B"
            or state.get("callback2", 0) & ~1 != callback & ~1 or state.get("tasks") != []):
        return False
    current = state.get("companion", {}).get("boxed", [])
    mapping = next(m for m in package["native_mapping"] if m["individual_id"] == individual_id)
    candidates = [mon for mon in current if mon.get("species") == mapping["species"] or mon.get("personality") == mapping["personality"]]
    if not candidates or any(mon.get("checksum_valid") is not False for mon in current):
        return False
    before, after = inputs[index - 1]["state"], inputs[index + 1]["state"]
    if (before.get("callback2", 0) & ~1 != storage_callback & ~1
            or after.get("callback2", 0) & ~1 != overworld_callback & ~1
            or not all(mon.get("checksum_valid") is True for neighbor in (before, after)
                       for area in ("party", "boxed") for mon in neighbor.get("companion", {}).get(area, []))):
        return False
    try:
        left, right = resolve_snapshot(before, package), resolve_snapshot(after, package)
        baseline = dex.browse_invariant(before)
        intermediate = dex.browse_invariant(state)
        intermediate["boxed"] = baseline["boxed"]
        return (left["individual_id"] == right["individual_id"] == individual_id
                and left["location"] == right["location"] == "boxed"
                and date_pair(left["native"]) == date_pair(right["native"]) == expected_pair
                and baseline == dex.browse_invariant(after) == intermediate)
    except (ValueError, KeyError, TypeError):
        return False


def calendar_binding(directory, birthday, born_at):
    path = directory / "device-calendar-observation.json"
    value = read_json(path, 4096)
    require(value.get("schema_version") == 1 and value.get("source") == "host-device-calendar-observation",
            "Explicit before/after device-calendar observation required")
    before, after = value["before"], value["after"]
    start, end = aware_time(before["observed_at_utc"]), aware_time(after["observed_at_utc"])
    require(0 <= (end - start).total_seconds() <= 86400 and start.timestamp() <= born_at <= end.timestamp(),
            "Clock observations do not bracket the captured birth")
    first, last = validate_birth_date(before["date"]), validate_birth_date(after["date"])
    require(first is not None and last is not None and 0 <= (date.fromisoformat(last) - date.fromisoformat(first)).days <= 1,
            "Invalid observed device-calendar interval")
    require(first <= birthday <= last, "Native birthday differs from the observed device calendar")
    return {"path": str(path), "sha256": digest(path), "before": before, "after": after,
            "scope": "Local device-calendar corroboration; not UTC birth time or authenticated clock attestation."}


def verify(directory, *, is_birth):
    directory = directory.resolve()
    build, run, seed = (read_json(directory / name, 64 * 1024 * 1024) for name in ("build.json", "run.json", "seed.json"))
    require(build.get("exit_code") == 0, "A successful matching build is required")
    for name, key in (("pokeemerald.gba", "rom_sha256"), ("pokeemerald.elf", "elf_sha256")):
        item = build["artifacts"][name]
        require(digest(item["path"]) == item["sha256"] == build[key], "Compiled artifact changed: " + name)
    require(digest(directory / "emerald-hack.gba") == build["rom_sha256"], "Played ROM differs")
    package = verify_genesis_package(Path(build["helix_package"]))
    require(package["package_sha256"] == build["helix_package_sha256"], "Retained package differs")
    require(run.get("mode") == "fixture" and run.get("rom_sha256") == build["rom_sha256"], "Run/build/mode mismatch")
    stopped_processes(run)
    if is_birth:
        require(seed == {"new_game": True}, "New birth must start through ordinary New Game")
    else:
        require(set(seed) == {"path", "sha256"} and Path(seed["path"]).resolve() != (directory / "emerald-hack.sav").resolve(),
                "Legacy route requires a separately retained copied seed")
        require(digest(seed["path"]) == seed["sha256"], "Retained legacy source seed changed")

    native = module("birth_native_geometry", "verify-adventure-evidence.py")
    elf = native.NATIVE.Elf32(Path(build["artifacts"]["pokeemerald.elf"]["path"]).read_bytes())
    rom = Path(build["artifacts"]["pokeemerald.gba"]["path"]).read_bytes()
    for symbol in ("gPokemonBirthDateDescriptor", "gHelixPokedexPackageHash", "gHelixPokedexView"):
        require(symbol in elf.symbols and build["symbols"][symbol] == elf.symbols[symbol]["address"], "Native symbol differs: " + symbol)
    return_symbol = "CB2_ReturnToFieldLocal"
    for symbol in (return_symbol, "CB2_PokeStorage", "CB2_Overworld"):
        require((build["symbols"][symbol] & ~1) == (elf.symbols[symbol]["address"] & ~1), "Storage/field callback differs from ELF: " + symbol)
    descriptor = struct.unpack("<6I", native.NATIVE.read_rom(rom, build["symbols"]["gPokemonBirthDateDescriptor"], 24))
    require(descriptor == (1, 19, 5, 2000, 2099, 36525), "Unsupported compiled date format")
    require(native.NATIVE.read_rom(rom, build["symbols"]["gHelixPokedexPackageHash"], 32).hex() == package["package_sha256"],
            "Native specsheet metadata binds another package")

    report_names = ["genesis-report.json", "pokedex-report.json"] if is_birth else ["pokedex-report.json"]
    reports, checkpoints = {}, []
    inputs, commands, captures = read_inputs(directory)
    used_captures = set()
    for filename in report_names:
        report = read_json(directory / filename)
        require(report.get("seed") == seed, "Report belongs to another seed")
        for key in ("rom_sha256", "elf_sha256", "helix_package_sha256"):
            require(report.get(key) == build[key], "Report/build binding differs: " + key)
        require(report.get("suite") == ("helix-new-game-genesis" if filename == "genesis-report.json" else "helix-individual-pokedex"),
                "Unexpected evidence suite")
        if filename == "pokedex-report.json":
            require(report.get("status") == "passed-state-assertions", "Native UI route has not completed")
        else:
            require(report.get("status") not in ("failed", "error"), "New birth report is failed")
        require(0 < len(report["checkpoints"]) <= 1000, "Missing or excessive report checkpoints")
        previous = -1
        for checkpoint in report["checkpoints"]:
            screenshot = Path(checkpoint["screenshot"]).resolve()
            require(screenshot.is_relative_to(directory / "screenshots") and digest(screenshot) == checkpoint["screenshot_sha256"],
                    "Screenshot is outside its run or changed: " + checkpoint["name"])
            capture = screenshot.stem
            require(capture in captures and capture not in used_captures, "Missing/reused native screenshot capture")
            index, observed = captures[capture]
            require(index > previous and observed == checkpoint["state"], "Checkpoint differs from its ordered input capture")
            previous = index
            used_captures.add(capture)
            checkpoints.append({**checkpoint, "input_index": index, "report": filename})
        reports[filename] = report
    checkpoints.sort(key=lambda checkpoint: checkpoint["input_index"])
    indexed = {}
    for checkpoint in checkpoints:
        indexed.setdefault(checkpoint["name"], []).append(checkpoint)

    def unique(label):
        require(len(indexed.get(label, [])) == 1, "Missing/repeated required checkpoint: " + label)
        return indexed[label][0]

    birth_index, first_birth_input, calendar = -1, -1, None
    if is_birth:
        fresh, admitted, replay = (unique(label) for label in (BIRTH_LABELS[0], BIRTH_LABELS[2], BIRTH_LABELS[3]))
        ready = [c for c in indexed.get("birth-ready", []) if fresh["input_index"] < c["input_index"] < admitted["input_index"]]
        require(ready and admitted["input_index"] < replay["input_index"], "Birth and replay checkpoints are out of order")
        require(fresh["state"]["helix"]["stage"] == 1 and not shared.collection(fresh["state"]), "Fresh New Game already has a companion")
        for checkpoint in ready:
            require(checkpoint["state"]["helix"]["stage"] == 5 and checkpoint["state"]["helix"]["issued"] == 0
                    and not shared.collection(checkpoint["state"]), "Birth-ready state is already issued")
        require(admitted["state"]["helix"]["raw"] == replay["state"]["helix"]["raw"]
                and shared.collection(admitted["state"]) == shared.collection(replay["state"])
                and shared.experience(admitted["state"]) == shared.experience(replay["state"]),
                "Birth replay changed the admission record, collection or XP")
        birth_index = admitted["input_index"]
        first = admitted["state"]
    else:
        first = checkpoints[0]["state"]
    selection = resolve_snapshot(first, package)
    expected_pair = date_pair(selection["native"])
    require((expected_pair[1] is not None) if is_birth else expected_pair == (0, None),
            "New birth lacks a real date, or legacy founder has been backfilled")
    chosen = package["native_mapping"][selection["record"]["recipe"] - 1]
    if is_birth:
        occurrences = [index for index, entry in enumerate(inputs)
                       if any(mon.get("species") == chosen["species"] or mon.get("personality") == chosen["personality"]
                              for area in ("party", "boxed") for mon in entry["state"].get("companion", {}).get(area, []))]
        require(occurrences, "Birth was not observed in native inputs")
        first_birth_input = occurrences[0]
        last_ready = max(checkpoint["input_index"] for checkpoint in ready)
        require(last_ready < first_birth_input <= birth_index
                and any(parts[1:3] == ["press", "A"] for parts in commands[last_ready + 1:first_birth_input + 1]),
                "First native founder did not follow the ordinary birth confirmation")
        calendar = calendar_binding(directory, expected_pair[1], inputs[first_birth_input]["at"])
    baseline_legacy = legacy_records(first)
    origin_views = []
    for checkpoint in checkpoints:
        state, index = checkpoint["state"], checkpoint["input_index"]
        if is_birth and index < birth_index:
            require(not any(m.get("species") in (1579, 1580, 1581) for area in ("party", "boxed")
                            for m in state["companion"][area]), "Founder existed before the recorded birth")
            continue
        current = resolve_snapshot(state, package)
        require(current["individual_id"] == selection["individual_id"] and current["native_ot"] == selection["native_ot"]
                and date_pair(current["native"]) == expected_pair, "Founder identity or birthday changed: " + checkpoint["name"])
        require(legacy_records(state) == baseline_legacy, "Existing legacy records changed: " + checkpoint["name"])
        view = dex.native_view(state, current)
        if view == (2, 0, 0):
            origin_views.append(checkpoint)
    require(origin_views, "No bound native ORIGIN page capture")
    # Every available input observation is checked as well as report checkpoints.
    # Empty transient memory during reset/title is not treated as a birth or loss.
    transients = {}
    for index, entry in enumerate(inputs):
        if is_birth and index < first_birth_input:
            continue
        companion = entry["state"].get("companion", {})
        for area in ("party", "boxed"):
            for mon in companion.get(area, []):
                if mon.get("species") == chosen["species"] or mon.get("personality") == chosen["personality"]:
                    if area == "boxed" and mon.get("checksum_valid") is False and storage_return_transient(
                            inputs, index, callback=build["symbols"][return_symbol], package=package,
                            storage_callback=build["symbols"]["CB2_PokeStorage"], overworld_callback=build["symbols"]["CB2_Overworld"],
                            individual_id=selection["individual_id"], expected_pair=expected_pair):
                        transients[index] = {"input_index": index, "input_sha256": object_digest(entry),
                            "before_input_index": index - 1, "after_input_index": index + 1,
                            "callback": return_symbol, "command": entry["command"],
                            "reason": "Checksum-invalid storage bytes during native save-block relocation; immediate valid boxed-founder observations have identical retained data.",
                            "excluded_from_birth_date_claim": True, "no_capture_excluded": True}
                        continue
                    require(mon.get("species") == chosen["species"] and mon.get("personality") == chosen["personality"]
                            and mon.get("ot_id") == selection["native_ot"] and date_pair(mon) == expected_pair,
                            "Founder birthday/identity changed in the native input log")

    reloads = []
    for saved in checkpoints:
        # The completed Pokédex route uses SignalRun's explicit settings-offline
        # Save/Continue contract. Earlier resumable genesis saves are retained
        # observations, not substitutes for this required UI persistence proof.
        if saved["report"] != "pokedex-report.json" or not saved["name"].endswith("-saved") or saved["input_index"] < birth_index:
            continue
        label = saved["name"][:-6]
        if label not in indexed:
            continue
        loaded = unique(label)
        start, end = saved["input_index"], loaded["input_index"]
        require(start < end and type(saved["state"].get("saved")) is int and saved["state"]["saved"] > 0,
                "Reload has no preceding completed ordinary save")
        require(shared.retained_state(saved["state"]) == shared.retained_state(loaded["state"]), "Save/Continue changed retained state")
        between = [parts[1] for parts in commands[start + 1:end]]
        require("disconnect" in between and "reset" in between and between.index("disconnect") < between.index("reset")
                and not {"connect", "settingsconnect"}.intersection(between), "Reload lacks ordinary offline disconnect/reset")
        disconnected = max((i for i in range(start + 1) if commands[i][1] == "settingsdisconnect"), default=-1)
        require(disconnected >= 0 and not {"connect", "settingsconnect"}.intersection(parts[1] for parts in commands[disconnected:end]), "Settings bridge was not disconnected")
        require(loaded["state"]["settings"]["available"] == 0 and not loaded["state"]["helixPokedex"]["open"]
                and loaded["state"]["locked"] == 0, "Offline Continue did not return field controls")
        before_origin = [c for c in origin_views if c["input_index"] < start]
        after_origin = [c for c in origin_views if c["input_index"] > end
                        and c["state"]["settings"]["available"] == 0
                        and not {"connect", "settingsconnect"}.intersection(p[1] for p in commands[end:c["input_index"]])]
        require(before_origin and after_origin, "Offline reload needs native ORIGIN captures before and after")
        reopened = after_origin[0]
        buttons = [parts[2] for parts in commands[end:reopened["input_index"]] if parts[1] == "press"]
        require("START" in buttons and "A" in buttons and any(b in buttons for b in ("R", "RIGHT")), "ORIGIN reopening lacks ordinary menu/navigation inputs")
        reloads.append({"label": label, "origin_before": before_origin[-1]["name"], "origin_after": reopened["name"],
                        "saved_input_index": start, "reloaded_input_index": end, "birthday_unchanged": True})
    require(reloads, "No completed offline Save/Continue with ORIGIN reopened")
    final = reports["pokedex-report.json"]["final_state"]
    require(not final["helixPokedex"]["open"] and final["locked"] == 0, "Final native controls are not released")
    require(shared.retained_state(final) == shared.retained_state(checkpoints[-1]["state"])
            == shared.retained_state(inputs[-1]["state"]), "Final state differs from last bound checkpoint or input release")
    require(date_pair(resolve_snapshot(final, package)["native"]) == expected_pair, "Final founder date differs")
    # This calls the existing strict saved_evidence API and also binds the legacy
    # records/quest variables to the latest checksum-valid ordinary save sectors.
    proof = shared.saved_binding(directory, final, build)
    return {"directory": str(directory), "kind": "new-birth" if is_birth else "legacy-unknown",
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"], "package_sha256": package["package_sha256"],
            "individual_id": selection["individual_id"], "birth_date_raw": expected_pair[0], "birth_date": expected_pair[1],
            "date_source": "device_rtc_calendar" if is_birth else None, "seed": seed,
            "seed_check": "ordinary-new-game" if is_birth else "retained-source-sha256-unchanged",
            "first_birth_input_index": first_birth_input if is_birth else None,
            "birth_replay_without_new_individual_or_xp": True if is_birth else None,
            "reports": {name: {"sha256": digest(directory / name), "diagnostics": report.get("diagnostics", [])} for name, report in reports.items()},
            "input_count": len(inputs), "inputs_sha256": digest(directory / "inputs.jsonl"), "checkpoint_count": len(checkpoints),
            "all_screenshot_hashes_and_native_capture_states_bound": True, "all_valid_birth_date_observations_stable": True,
            "transient_storage_observations": list(transients.values()),
            "legacy_records_preserved": True, "offline_reload_pairs": reloads,
            "origin_checkpoints": [c["name"] for c in origin_views], "device_calendar_observation": calendar,
            "final_saved_evidence": proof, "run_sha256": digest(directory / "run.json"), "stopped_at_utc": run["stopped_at_utc"],
            "both_managed_processes_stopped": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--birth-run", type=Path, required=True)
    parser.add_argument("--legacy-run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(args.birth_run.resolve() != args.legacy_run.resolve(), "Birth and legacy need separate isolated runs")
    birth, legacy = verify(args.birth_run, is_birth=True), verify(args.legacy_run, is_birth=False)
    require(all(birth[key] == legacy[key] for key in ("rom_sha256", "elf_sha256", "package_sha256")), "Mixed compiled builds/packages")
    result = {"schema_version": 1, "passed": True, "verified_at_utc": datetime.now(timezone.utc).isoformat(),
              "new_birth": birth, "legacy": legacy, "checkpoint_count": birth["checkpoint_count"] + legacy["checkpoint_count"],
              "scope": "Local native birth-date, identity, input/capture and ordinary-save proof. Host timestamps never supply DoB. Visual legibility, ordinary egg hatching, cross-ROM trading and authenticated clock/ownership attestation require separate evidence."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": True, "checkpoints": result["checkpoint_count"], "birth_date": birth["birth_date"], "legacy_birth_date": legacy["birth_date"]}))


if __name__ == "__main__":
    main()
