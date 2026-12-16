"""Aggregate retained real-mGBA evidence without operating the emulator.

The validator checks captured state, screenshot and build/package bindings. It
never infers a visual review from hashes. Supply a separate explicit review JSON
only after inspecting screenshots; otherwise visual review remains pending.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import itertools
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventure_package import sprite_diversity, verify_package
from genetics.primers import digest
from genetics.rom_snapshot import decode_adventure_binding, resolve_adventure_snapshot
from game_agents.adventure_story import StoryGraph
from hack_common import TOOLCHAIN, write_json

spec = importlib.util.spec_from_file_location("adventure_evidence_png", Path(__file__).with_name("verify-lifecycle-art.py"))
PIXELS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PIXELS)
spec = importlib.util.spec_from_file_location("adventure_evidence_native", Path(__file__).with_name("verify-adventure-art.py"))
NATIVE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(NATIVE)


class EvidenceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def read(path: Path):
    raw = path.read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def checkpoint(report: dict, name: str, before: int | None = None):
    found = [(i, entry) for i, entry in enumerate(report["checkpoints"])
             if entry["name"] == name and (before is None or i < before)]
    require(bool(found), f"Missing required checkpoint: {name}")
    # Retain failed/repeated attempts in the report. Use the latest named stage
    # within the required chronological bound; every capture is still checked.
    return found[-1]


def screenshot_bindings(run: Path, report: dict, journal: list) -> dict:
    captures = {}
    for i, entry in enumerate(journal):
        command = entry["command"].split("|")
        require(len(command) == 4 and command[1] in {"press", "capture", "reset", "release", "disconnect", "connect"},
                "Journal includes an unsupported non-button/state-control operation")
        if command[1] == "capture":
            captures.setdefault(command[2], []).append((i, entry))
    result = {}
    for point in report["checkpoints"]:
        path = Path(point["screenshot"]).resolve()
        require(path.is_relative_to(run / "screenshots") and path.is_file(), "Checkpoint screenshot is missing or outside its run")
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == point["screenshot_sha256"], "Checkpoint screenshot SHA256 changed")
        PIXELS.decode_screenshot(raw)  # Native 240x160 PNG, CRC/filter/stream checks.
        entries = captures.get(path.stem, [])
        require(len(entries) == 1 and entries[0][1]["state"] == point["state"],
                "Checkpoint state must equal its unique completed journaled capture")
        require(point["state"].get("busy") is False, "Checkpoint captured an unfinished operation")
        result[path.stem] = {"journal_index": entries[0][0], "sha256": point["screenshot_sha256"], "name": point["name"]}
    require(bool(result), "No captured screenshots")
    return result


def source_seed(run: Path, report: dict) -> dict:
    seed, _ = read(run / "seed.json")
    require(seed == report["seed"], "Report and launcher source seeds differ")
    path = Path(seed["path"])
    require(path.is_file() and sha256(path.read_bytes()).hexdigest() == seed["sha256"], "Read-only source seed changed")
    require(path.resolve() != (run / "emerald-hack.sav").resolve(), "Run must use a separate copied save")
    require((run / "emerald-hack.sav").is_file(), "Run's ordinary save file is missing")
    return seed


def compiled_binding(run: Path, report: dict):
    build, build_sha = read(run / "build.json")
    launch, _ = read(run / "run.json")
    rom = (run / "emerald-hack.gba").read_bytes()
    rom_sha = sha256(rom).hexdigest()
    require(build.get("exit_code") == 0 and build["rom_sha256"] == rom_sha == report["rom_sha256"] == launch["rom_sha256"],
            "Run/build/report/launch ROM identities differ")
    require(launch.get("mode") == "fixture", "Prepared verification requires explicit fixture/offline launch mode")
    elf_path = Path(build["artifacts"]["pokeemerald.elf"]["path"])
    elf_raw = elf_path.read_bytes()
    elf_sha = sha256(elf_raw).hexdigest()
    require(elf_sha == build["elf_sha256"] == build["artifacts"]["pokeemerald.elf"]["sha256"], "Retained matching ELF changed")
    if "elf_sha256" in report:
        require(report["elf_sha256"] == elf_sha, "Captured report belongs to another ELF")
    elf = NATIVE.Elf32(elf_raw)
    for segment in elf.programs:
        if segment["type"] == 1 and segment["filesz"]:
            require(NATIVE.read_rom(rom, segment["paddr"], segment["filesz"]) == elf_raw[segment["offset"]:segment["offset"] + segment["filesz"]],
                    "Actual run ROM differs from its retained ELF load segments")
    for symbol in ("gAuroraAdventureDescriptor", "gAuroraAdventureIds", "CB2_Overworld", "BattleMainCB2"):
        mask = ~1 if symbol in ("CB2_Overworld", "BattleMainCB2") else 0xffffffff
        require(build["symbols"][symbol] & mask == elf.symbols[symbol]["address"] & mask,
                "Reported symbol differs from matching ELF")
    def rom_bytes(symbol, count):
        offset = build["symbols"][symbol] - 0x08000000
        require(0 <= offset <= len(rom) - count, "Build symbol lies outside actual run ROM")
        return rom[offset:offset + count]
    return build, build_sha, launch, rom_bytes


def save_layout(elf_path: Path) -> dict:
    """Ask this exact ELF for offsets and sizes, never stale source comments."""
    expressions = {"sector_bytes": "sizeof(struct SaveSector)", "data_bytes": "sizeof(((struct SaveSector*)0)->data)",
                   **{f"sector_{field}": f"&((struct SaveSector*)0)->{field}" for field in ("id", "checksum", "signature", "counter")},
                   "save_block_1": "sizeof(struct SaveBlock1)", "save_block_2": "sizeof(struct SaveBlock2)",
                   "storage_bytes": "sizeof(struct PokemonStorage)",
                   "bag_items": "&((struct SaveBlock1*)0)->bag.items", "bag_bytes": "sizeof(((struct SaveBlock1*)0)->bag.items)",
                   "encryption_key": "&((struct SaveBlock2*)0)->encryptionKey",
                   "item_bytes": "sizeof(struct ItemSlot)", "item_id": "&((struct ItemSlot*)0)->itemId",
                   "item_id_bytes": "sizeof(((struct ItemSlot*)0)->itemId)",
                   "quantity": "&((struct ItemSlot*)0)->quantity", "quantity_bytes": "sizeof(((struct ItemSlot*)0)->quantity)",
                   "super_potion_id": "ITEM_SUPER_POTION"}
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(elf_path)]
    for name, expression in expressions.items():
        command.extend(["-ex", f'printf "{name}=%u\\n", (unsigned int)({expression})'])
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    values = {name: int(value) for name, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
    require(values.keys() == expressions.keys(), "Required saved bag/item/sector DWARF layouts are missing")
    require(values["sector_bytes"] == 4096 and values["data_bytes"] == 3968 and values["super_potion_id"] == 29,
            "Unexpected save format or reward item")
    require(values["quantity_bytes"] == 2 and values["item_id_bytes"] in (1, 2, 4), "Unsupported native item widths")
    return values


def save_checksum(raw: bytes) -> int:
    total = sum(struct.unpack_from("<I", raw, at)[0] for at in range(0, len(raw) - len(raw) % 4, 4)) & 0xffffffff
    return ((total >> 16) + total) & 0xffff


def saved_bag(path: Path, layout: dict) -> dict:
    """Decode the latest fully valid ordinary save slot; never write the save."""
    raw = path.read_bytes()
    sector_size, payload = layout["sector_bytes"], layout["data_bytes"]
    require(len(raw) >= 28 * sector_size, "Ordinary save has fewer than two complete sector slots")
    sizes = [layout["save_block_2"]]
    for structure, chunks in (("save_block_1", 4), ("storage_bytes", 9)):
        sizes.extend(max(0, min(payload, layout[structure] - i * payload)) for i in range(chunks))
    require(len(sizes) == 14 and all(0 <= size <= payload for size in sizes), "Save structures exceed ordinary slot allocation")
    valid_slots = []
    for slot in (0, 1):
        sectors, counters = {}, set()
        for physical in range(slot * 14, (slot + 1) * 14):
            block = raw[physical * sector_size:(physical + 1) * sector_size]
            identity = struct.unpack_from("<H", block, layout["sector_id"])[0]
            checksum = struct.unpack_from("<H", block, layout["sector_checksum"])[0]
            signature = struct.unpack_from("<I", block, layout["sector_signature"])[0]
            counter = struct.unpack_from("<I", block, layout["sector_counter"])[0]
            if signature != 0x08012025 or identity >= 14 or checksum != save_checksum(block[:sizes[identity]]):
                continue
            if identity in sectors:
                sectors = {}  # Duplicate IDs cannot demonstrate an atomic full save.
                break
            sectors[identity] = block[:sizes[identity]]
            counters.add(counter)
        if len(sectors) == 14 and len(counters) == 1:
            valid_slots.append({"slot": slot, "counter": counters.pop(), "sectors": sectors})
    require(bool(valid_slots), "No checksum-valid complete ordinary save slot")
    # Match Emerald's counter selection including its explicit rollover pair.
    if len(valid_slots) == 2 and {slot["counter"] for slot in valid_slots} == {0, 0xffffffff}:
        latest = next(slot for slot in valid_slots if slot["counter"] == 0)
    else:
        latest = max(valid_slots, key=lambda slot: slot["counter"])
    block1 = b"".join(latest["sectors"][i] for i in range(1, 5))
    block2 = latest["sectors"][0]
    key = struct.unpack_from("<I", block2, layout["encryption_key"])[0] & 0xffff
    require(layout["bag_items"] + layout["bag_bytes"] <= len(block1) and layout["bag_bytes"] % layout["item_bytes"] == 0,
            "Saved bag is outside the checksum-valid SaveBlock1")
    counts = {}
    for offset in range(layout["bag_items"], layout["bag_items"] + layout["bag_bytes"], layout["item_bytes"]):
        item_id = int.from_bytes(block1[offset + layout["item_id"]:offset + layout["item_id"] + layout["item_id_bytes"]], "little")
        quantity = struct.unpack_from("<H", block1, offset + layout["quantity"])[0] ^ key
        if item_id:
            counts[item_id] = counts.get(item_id, 0) + quantity
    return {"path": str(path.resolve()), "sha256": sha256(raw).hexdigest(), "slot": latest["slot"],
            "save_counter": latest["counter"], "valid_slots": len(valid_slots), "item_counts": counts}


def reward_save(run: Path, source: Path, build: dict) -> dict:
    layout = save_layout(Path(build["artifacts"]["pokeemerald.elf"]["path"]))
    before, after = saved_bag(source, layout), saved_bag(run / "emerald-hack.sav", layout)
    item = layout["super_potion_id"]
    difference = after["item_counts"].get(item, 0) - before["item_counts"].get(item, 0)
    require(difference == 2, "Saved Super Potion count must increase by exactly two after reward and repeated dialogue")
    return {"item_id": item, "quantity_increase": difference, "source_count": before["item_counts"].get(item, 0),
            "final_count": after["item_counts"].get(item, 0), "source_save": {k: v for k, v in before.items() if k != "item_counts"},
            "final_save": {k: v for k, v in after.items() if k != "item_counts"}, "dwarf_layout": layout,
            "scope": "Observed source-to-final save delta after repeated reward dialogue; full-bag/loss branches have separate script tests."}


def family_state(state: dict, manifest: dict) -> dict:
    resolved = resolve_adventure_snapshot(state, expected_package_sha256=manifest["package_sha256"])
    expected = manifest["native_mapping"]
    require(resolved["adventure_id"] == manifest["adventure_id"] and resolved["individual_ids"] == [entry["individual_id"] for entry in expected],
            "Saved full individual identities disagree with accepted package")
    found = {}
    for mapping, identity in zip(expected, resolved["individuals"], strict=True):
        require(identity["location"] in ("party", "boxed") and identity["species"] == mapping["species"]
                and identity["personality"] == mapping["personality"], "An issued native family member is missing or mismapped")
        mon = next(mon for mon in state["companion"][identity["location"]]
                   if mon["species"] == mapping["species"] and mon["personality"] == mapping["personality"])
        found[identity["individual_id"]] = {"location": identity["location"], "native": mon}
    return found


def legacy_record(state: dict):
    roster = state["roster"]
    require(roster.get("valid") is True and state["individual"].get("valid") is True, "Legacy saved records must validate")
    require(len(bytes.fromhex(roster["original_raw"])) == 76 and len(bytes.fromhex(roster["raw"])) == 28,
            "Legacy record must remain 76 original + 28 extension bytes")
    return roster["original_raw"] + roster["raw"]


def reload_pair(report: dict, prefix: str, journal: list, captures: dict, symbols: dict) -> dict:
    reloaded_index, after = checkpoint(report, prefix)
    saved_index, before = checkpoint(report, prefix + "-saved", reloaded_index)
    require(saved_index < reloaded_index, "Reload must follow the matching saved checkpoint")
    old, new = before["state"], after["state"]
    require(old["saved"] == new["saved"] and old["saved"] > 0, "Saved counter must persist through normal reload")
    earlier = report["checkpoints"][:saved_index]
    require(bool(earlier) and old["saved"] > earlier[-1]["state"]["saved"], "No observed normal-save counter increment")
    for state in (old, new):
        require((state["callback2"] & ~1) == (symbols["CB2_Overworld"] & ~1) and state["locked"] == 0 and state["script"] == 0,
                "Save/reload checkpoints must return to the playable overworld")
    for key in ("group", "map", "x", "y", "quest", "motivation"):
        require(old[key] == new[key], "Location or original scene progress changed on reload")
    for key in ("raw", "chapter", "discoveries"):
        require(old["adventure"][key] == new["adventure"][key], "Adventure binding or chapter rerolled on reload")
    require(legacy_record(old) == legacy_record(new), "Legacy identity/art/ages/revisions changed on reload")
    require(all(old["companion"][area] == new["companion"][area] for area in ("party", "boxed")),
            "Native party/PC identity, stats or placement changed on reload")
    start = captures[Path(before["screenshot"]).stem]["journal_index"]
    end = captures[Path(after["screenshot"]).stem]["journal_index"]
    require(start < end, "Journal capture order differs from report")
    operations = [entry["command"].split("|")[1] for entry in journal[start + 1:end]]
    require("reset" in operations and "disconnect" in operations and operations.index("disconnect") < operations.index("reset")
            and "connect" not in operations[operations.index("disconnect") + 1:],
            "Reload needs a recorded disconnect then emulator reset without reconnection")
    require(new["frame"] < old["frame"], "Reset frame counter was not observed")
    return {"saved_checkpoint": before["name"], "reloaded_checkpoint": after["name"], "saved_counter": old["saved"],
            "chapter": new["adventure"]["chapter"], "identities_and_progress_identical": True, "offline_reset_journaled": True}


def verify_run(run: Path) -> dict:
    run = run.resolve()
    report, report_sha = read(run / "adventure-report.json")
    journal_raw = (run / "inputs.jsonl").read_bytes()
    journal = [json.loads(line) for line in journal_raw.splitlines() if line]
    captures = screenshot_bindings(run, report, journal)
    seed = source_seed(run, report)
    build, build_sha, launch, rom_bytes = compiled_binding(run, report)
    package = Path(build["adventure_package"]).resolve()
    manifest = verify_package(package)
    require(manifest["package_sha256"] == build["adventure_package_sha256"] == launch["adventure_package_sha256"]
            and manifest["adventure_id"] == report["adventure_id"] == build["adventure_id"] == launch["adventure_id"],
            "Run does not bind the independently retained accepted package")
    require(manifest["native_mapping"] == build["native_mapping"] and manifest["variant"] == build["compiled_variant"],
            "Native mapping or story differs from matching build")
    descriptor = list(struct.unpack("<8I", rom_bytes("gAuroraAdventureDescriptor", 32)))
    expected_descriptor = [1, 1, manifest["variant"], 2, *itertools.chain.from_iterable(
        (entry["species"], entry["personality"]) for entry in manifest["native_mapping"])]
    require(descriptor == expected_descriptor, "Actual ROM descriptor differs from the accepted story and native mapping")
    ids_raw = rom_bytes("gAuroraAdventureIds", 128)
    ids = [ids_raw[i:i + 32].hex() for i in range(0, 128, 32)]
    require(ids == [manifest["adventure_id"], manifest["package_sha256"], *[entry["individual_id"] for entry in manifest["native_mapping"]]],
            "Actual ROM full IDs differ from retained package")
    baseline_index, baseline = checkpoint(report, "legacy-seed-loaded")
    baseline_raw = legacy_record(baseline["state"])
    baseline_decoded = decode_adventure_binding(baseline["state"]["adventure"]["raw"], descriptor, ids)
    require(baseline_decoded["state"] == "unbound", "Adventure must begin from an unbound copied seed")
    adopted_index, adopted = checkpoint(report, "family-adopted")
    require(adopted_index > baseline_index, "Family adoption must follow copied-seed boot")
    for i, point in enumerate(report["checkpoints"]):
        state = point["state"]
        require(state["adventure"]["descriptor"] == descriptor and state["adventure"]["ids"] == ids,
                "Checkpoint claims a different compiled ROM mapping")
        require(legacy_record(state) == baseline_raw, "Original identity/art/age/revision bytes changed during adventure")
        require(state["companion"]["investigation"] == baseline["state"]["companion"]["investigation"] == 6
                and state["roster"]["lab_clue"] == baseline["state"]["roster"]["lab_clue"] == 1,
                "Old quest completion or awarded lab clue was reinterpreted")
        if i >= adopted_index:
            family_state(state, manifest)
    mid = reload_pair(report, "midquest-offline-reload", journal, captures, build["symbols"])
    require(mid["chapter"] in (1, 2), "Midquest reload must preserve an incomplete accepted investigation")
    completed = reload_pair(report, "completed-offline-reload", journal, captures, build["symbols"])
    require(completed["chapter"] == 3, "Final reload must preserve successfully rewarded chapter 3")
    won_index, won = checkpoint(report, "double-battle-won")
    battle_index, battle = checkpoint(report, "same-primer-double-battle", won_index)
    before, after = battle["state"], won["state"]
    require(before["companion"]["battle_flags"] & 1 and (before["callback2"] & ~1) == (build["symbols"]["BattleMainCB2"] & ~1),
            "Captured scene is not the actual native double battle")
    pair_before, pair_after = family_state(before, manifest), family_state(after, manifest)
    slots = before["adventure"]["active_slots"]
    require(isinstance(slots, list) and len(slots) == 2 and len(set(slots)) == 2, "Need distinct active party slots for battlers 0 and 2")
    expected_slots = {value["native"]["slot"] for value in pair_before.values() if value["location"] == "party"}
    require(set(slots) == expected_slots and len(expected_slots) == 2, "The active double battlers are not both exact mapped individuals")
    require(after["companion"]["battle_outcome"] == 1 and after["adventure"]["chapter"] >= 2,
            "Encounter victory and deterministic chapter progression were not observed")
    gains = {identity: pair_after[identity]["native"]["experience"] - value["native"]["experience"] for identity, value in pair_before.items()}
    require(all(value > 0 for value in gains.values()), "Both exact family individuals must gain XP in the observed encounter")
    pc = {}
    for name, location in (("family-both-deposited", "boxed"), ("family-both-withdrawn", "party")):
        index, point = checkpoint(report, name)
        identities = family_state(point["state"], manifest)
        require(all(entry["location"] == location for entry in identities.values()), f"{name} must show both mapped individuals {location}")
        pc[name] = {"checkpoint_index": index, "identities": identities}
    require(pc["family-both-deposited"]["checkpoint_index"] < pc["family-both-withdrawn"]["checkpoint_index"], "Withdraw must follow observed deposit")
    for identity in pair_before:
        deposited = pc["family-both-deposited"]["identities"][identity]["native"]
        withdrawn = pc["family-both-withdrawn"]["identities"][identity]["native"]
        for key in ("species", "personality", "ot_id", "experience", "moves"):
            require(deposited[key] == withdrawn[key], "Native identity/XP/moves changed during ordinary PC transfer")
    final_index, _ = checkpoint(report, "completed-offline-reload-saved")
    reminder_index, reminder = checkpoint(report, "north-pool-completed-reminder", final_index)
    rewarded_index, rewarded = checkpoint(report, "north-pool-completed", reminder_index)
    require(won_index < rewarded_index < reminder_index < final_index
            and rewarded["state"]["adventure"]["chapter"] == reminder["state"]["adventure"]["chapter"] == 3,
            "Final save must follow victory, one completed reward and repeated completion dialogue")
    reward = reward_save(run, Path(seed["path"]), build)
    return {"run": str(run), "status": "passed", "report_sha256": report_sha, "build_sha256": build_sha,
            "journal_sha256": sha256(journal_raw).hexdigest(), "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"],
            "adventure_id": manifest["adventure_id"], "package": str(package), "package_sha256": manifest["package_sha256"],
            "variant": manifest["variant"], "source_seed": seed, "source_seed_unchanged": True,
            "verified_screenshots": len(captures), "checkpoints": [{"name": p["name"], "screenshot_sha256": p["screenshot_sha256"]} for p in report["checkpoints"]],
            "legacy_104_bytes_sha256": sha256(bytes.fromhex(baseline_raw)).hexdigest(), "legacy_bytes_and_progress_preserved": True,
            "midquest_reload": mid, "completed_reload": completed,
            "battle": {"before_checkpoint_index": battle_index, "won_checkpoint_index": won_index, "battler_indices": [0, 2], "active_party_slots": slots, "xp_gains": gains},
            "pc": pc, "reward": reward, "source_report_visual_review": report.get("visual_review", "missing")}


def diversity(results: list[dict]) -> dict:
    require(len(results) == 2 and {result["variant"] for result in results} == {1, 2}, "Two completed materially different story variants are required")
    require(len({result["adventure_id"] for result in results}) == len({result["package_sha256"] for result in results}) == 2,
            "The two runs must use independent immutable adventures/packages")
    assets, structures = [], []
    for result in results:
        package = Path(result["package"])
        manifest, _ = read(package / "manifest.json")
        graph = StoryGraph.model_validate_json((package / "story.json").read_bytes())
        structures.append(graph.structure_fingerprint())
        for slot, mapping in enumerate(manifest["native_mapping"], 1):
            profile, _ = read(package / f"individuals/{mapping['individual_id']}/profile.json")
            assets.append({**mapping, "package": package, "slot": slot, "expression_scores_sha256": digest(profile["expression"]["scores"])})
    require(len(set(structures)) == 2, "Story variation is only identity/wording, not causal structure")
    for field in ("individual_id", "genome_sha256", "expression_scores_sha256"):
        require(len({asset[field] for asset in assets}) == 4, f"Playable sample collides at {field}")
    comparisons = []
    for first, second in itertools.combinations(assets, 2):
        roles = {role: sprite_diversity((first["package"] / f"slot-{first['slot']}/{role}.png").read_bytes(),
                                        (second["package"] / f"slot-{second['slot']}/{role}.png").read_bytes(), role)
                 for role in ("front", "back", "icon")}
        require(all(not value["exact_duplicate"] for value in roles.values()), "Independent native individuals have duplicate final visible pixels")
        comparisons.append({"first_id": first["individual_id"], "second_id": second["individual_id"], "roles": roles})
    return {"sample_individuals": 4, "identity_collisions": 0, "canonical_genome_collisions": 0, "expression_score_collisions": 0,
            "story_structure_fingerprints": structures, "decoded_art_comparisons": comparisons,
            "scope": "Exact differences in this accepted four-individual sample; meaningful visual distinction needs the separate review and does not imply global collision impossibility."}


def visual_review(path: Path | None, results: list[dict]) -> dict:
    if path is None:
        return {"status": "pending", "reason": "No explicit reviewer attestation supplied. Hash/state checks do not constitute visual inspection."}
    review, checksum = read(path)
    require(review.get("status") == "passed" and isinstance(review.get("reviewer"), str) and bool(review["reviewer"].strip())
            and isinstance(review.get("notes"), str) and len(review["notes"].strip()) >= 20, "Explicit reviewer and meaningful visual-review notes required")
    entries = review.get("runs", [])
    require(len(entries) == len(results), "Visual attestation must cover both verified runs")
    for result in results:
        matches = [entry for entry in entries if Path(entry["run"]).resolve() == Path(result["run"])]
        require(len(matches) == 1 and matches[0].get("report_sha256") == result["report_sha256"], "Visual review must bind the current complete report")
        names = matches[0].get("reviewed_checkpoints", [])
        existing = {point["name"] for point in result["checkpoints"]}
        require(isinstance(names, list) and bool(names) and set(names) <= existing, "Visual attestation lists missing screenshots")
        require({"same-primer-double-battle", "family-both-deposited", "family-both-withdrawn", "completed-offline-reload"} <= set(names),
                "Visual review must include both-family battle, PC and completed reload scenes")
    return {"status": "passed", "attestation": str(path.resolve()), "sha256": checksum, "reviewer": review["reviewer"], "notes": review["notes"],
            "method": "Explicit reviewer attestation supplied separately; never inferred by the validator."}


def verify_legacy(run: Path) -> dict:
    """Read-only support for an optional focused legacy compatibility run.

    Specify a run containing legacy-report.json, or one unambiguous report with
    legacy-seed-loaded and either supported retained legacy reload prefix.
    """
    run = run.resolve()
    candidates = [run / "legacy-report.json"] if (run / "legacy-report.json").exists() else list(run.glob("*report.json"))
    matched = []
    for path in candidates:
        report, checksum = read(path)
        names = {point["name"] for point in report.get("checkpoints", [])}
        prefixes = [prefix for prefix in ("legacy-offline-reload", "legacy-v1-offline-reload")
                    if {"legacy-seed-loaded", prefix + "-saved", prefix} <= names]
        if len(prefixes) == 1:
            matched.append((path, report, checksum, prefixes[0]))
    require(len(matched) == 1, "Optional legacy run requires one explicit seed/reload checkpoint report")
    path, report, checksum, prefix = matched[0]
    journal = [json.loads(line) for line in (run / "inputs.jsonl").read_bytes().splitlines() if line]
    captures = screenshot_bindings(run, report, journal)
    seed = source_seed(run, report)
    build, _, _, _ = compiled_binding(run, report)
    _, before = checkpoint(report, "legacy-seed-loaded")
    _, after = checkpoint(report, prefix)
    require(legacy_record(before["state"]) == legacy_record(after["state"]), "Legacy copied record changed across reload")
    require(all(before["state"]["companion"][area] == after["state"]["companion"][area] for area in ("party", "boxed")),
            "Legacy native collection changed during compatibility reload")
    reload = reload_pair(report, prefix, journal, captures, build["symbols"])
    return {"run": str(run), "report": str(path), "report_sha256": checksum, "rom_sha256": build["rom_sha256"],
            "source_seed": seed, "verified_screenshots": len(captures), "legacy_104_bytes_preserved": True, "reload": reload,
            "scope": "Explicit copied legacy load/reload regression; no visual-review inference."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs=2, type=Path)
    parser.add_argument("--legacy", action="append", type=Path, default=[])
    parser.add_argument("--visual-review", type=Path, help="Explicit reviewer/status/notes/runs JSON; each run binds report_sha256 and reviewed_checkpoints")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/adventures/evidence-validation.json")
    args = parser.parse_args()
    results = [verify_run(run) for run in args.runs]
    art = diversity(results)
    reviewed = visual_review(args.visual_review, results)
    report = {"schema_version": 1, "suite": "two-adventures-two-families-stable-reload", "state_and_asset_checks": "passed",
              "status": "passed" if reviewed["status"] == "passed" else "pending_visual_review",
              "runs": results, "diversity": art, "legacy_regressions": [verify_legacy(run) for run in args.legacy],
              "visual_review": reviewed,
              "trust": "Retained local emulator observation with consistent hashes and journaled buttons, not cryptographic attestation of external machine activity."}
    write_json(args.output, report)
    print(json.dumps({"status": report["status"], "state_and_asset_checks": "passed", "evidence": str(args.output.resolve())}))


if __name__ == "__main__":
    main()
