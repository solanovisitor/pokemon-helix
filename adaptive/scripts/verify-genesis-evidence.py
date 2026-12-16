"""Verify retained Helix screenshots/state/ROM bindings without controlling mGBA.

Reports remain unchanged. Rejected diagnostic checkpoints retain all integrity
checks but never count as successful milestones. Hashes do not imply visual
review or authenticated remote gameplay.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from genetics.genesis_package import verify_genesis_package
from genetics.genesis_snapshot import profile_bytes, resolve_snapshot
from helix_title_assets import verify_build_manifest as verify_helix_title_manifest
from helix_generated_title_assets import verify_build_manifest as verify_generated_title_manifest


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


EVIDENCE = module("helix_evidence_common", "verify-adventure-evidence.py")
RECONCILE = module("helix_evidence_saved", "reconcile-genesis.py")
require = EVIDENCE.require
DESCRIPTOR = [1, 1, 3, 1579, 1580, 1581, 0x484C5831, 16, 0x31475848]


def check_record(helix, package_hash):
    raw = bytes.fromhex(helix["raw"])
    require(len(raw) == 52, "complete 52-byte genesis record required")
    values = struct.unpack("<I8B2H32sI", raw)
    magic, version, stage, soul, dna, recipe, issued, wins, outcome, attempts, memories, package, crc = values
    fields = dict(stage=stage, soul=soul, dna_choice=dna, recipe=recipe, issued=issued,
                  duel_wins=wins, outcome=outcome, attempts=attempts, memories=memories,
                  package_sha256=package.hex())
    require(all(helix.get(k) == v for k, v in fields.items()), "snapshot fields differ from raw genesis record")
    if stage == 0:
        require(raw == bytes(52) and helix.get("valid_crc") is False, "stage zero must be the uninitialized record")
    else:
        require(magic == 0x31475848 and version == 1 and zlib.crc32(raw[:48]) == crc
                and helix.get("valid_crc") is True, "genesis magic/version/CRC mismatch")
        require(package.hex() == package_hash and 1 <= stage <= 6 and soul in (0, 1, 2, 3)
                and dna in (0, 1) and recipe in (0, 1, 2) and wins in (0, 1)
                and issued == int(stage == 6), "invalid genesis stage/package/issuance")
        require(stage < 2 or soul in (1, 2, 3), "registered trainer requires selected soul")
        require(stage < 3 or recipe in (1, 2), "selected project requires a viable recipe")
    return fields


def check_state(state, manifest):
    helix, companion = state["helix"], state["companion"]
    mappings = manifest["native_mapping"]
    expected = {"descriptor": DESCRIPTOR, "ids": [m["individual_id"] for m in mappings],
                "personalities": [m["personality"] for m in mappings],
                "profile_hashes": [m["battle_profile_sha256"] for m in mappings],
                "profiles": [profile_bytes(m).hex() for m in mappings]}
    require(all(helix.get(k) == v for k, v in expected.items()), "snapshot native mapping/profile differs from package")
    record = check_record(helix, manifest["package_sha256"])
    if record["issued"]:
        return resolve_snapshot(state, manifest)
    for area, maximum in (("party", 6), ("boxed", 420)):
        entries = companion.get(area)
        require(isinstance(entries, list) and len(entries) <= maximum, "bounded complete party/PC required")
        require(not any(mon.get("species") == m["species"] or mon.get("personality") == m["personality"]
                        for mon in entries for m in mappings), "unissued native founder or rival is present")
    return {"record": record, "individual_id": None, "location": None}


def check_battle(state, manifest, symbols):
    helix, mappings = state["helix"], manifest["native_mapping"]
    require(state["callback2"] & ~1 == symbols["BattleMainCB2"] & ~1
            and helix["resolved"][:2] == [helix["recipe"], 3], "both native battle profiles must resolve")
    player, rival = state["combat"]["battlers"][:2]
    require(player["otId"] == state["companion"]["trainer_id"] and rival["otId"] != player["otId"],
            "rival and player must have distinct native owners")
    for mon, slot in ((player, helix["recipe"] - 1), (rival, 2)):
        mapping, profile = mappings[slot], profile_bytes(mappings[slot])
        require(mon["species"] == mapping["species"] and mon["personality"] == mapping["personality"]
                and mon["types"] == list(profile[6:8])
                and mon["maxHP"] == (2 * profile[0] + 15) * mon["level"] // 100 + mon["level"] + 10,
                "actual battle species/personality/types/HP differ from accepted individual")


def source_seed(run, report):
    seed, _ = EVIDENCE.read(run / "seed.json")
    require(seed == report["seed"], "launcher/report seed mismatch")
    if seed == {"new_game": True}:
        return {"new_game": True, "source_save": None}
    require(set(seed) == {"path", "sha256"}, "new-game must not invent a source seed")
    path = Path(seed["path"])
    require(path.resolve() != (run / "emerald-hack.sav").resolve()
            and sha256(path.read_bytes()).hexdigest() == seed["sha256"], "source seed changed or was not copied")
    return {**seed, "unchanged": True}


def compiled_binding(run, report, manifest):
    build, build_sha, _, rom_bytes = EVIDENCE.compiled_binding(run, report)
    require(build["helix_package_sha256"] == report["helix_package_sha256"] == manifest["package_sha256"]
            and build["helix_native_mapping"] == manifest["native_mapping"]
            and report["adventure_id"] == build["adventure_id"], "package/report/build identities differ")
    require(set(build["artifacts"]) == {"pokeemerald.gba", "pokeemerald.elf"}, "exact ROM/ELF inventory required")
    for name, artifact in build["artifacts"].items():
        path = Path(artifact["path"])
        require(path.is_file() and path.stat().st_size == artifact["bytes"]
                and sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
                == build["rom_sha256" if name.endswith(".gba") else "elf_sha256"], "retained artifact inventory changed: " + name)
    elf = EVIDENCE.NATIVE.Elf32(Path(build["artifacts"]["pokeemerald.elf"]["path"]).read_bytes())
    verify_helix_title_manifest(ROOT, build, elf.symbols, (run / "emerald-hack.gba").read_bytes())
    verify_generated_title_manifest(ROOT, build, elf.symbols, (run / "emerald-hack.gba").read_bytes())
    mappings = manifest["native_mapping"]
    for name, expected in (
        ("gHelixGenesisDescriptor", struct.pack("<9I", *DESCRIPTOR)),
        ("gHelixGenesisPackageHash", bytes.fromhex(manifest["package_sha256"])),
        ("gHelixGenesisIds", bytes.fromhex("".join(m["individual_id"] for m in mappings))),
        ("gHelixGenesisPersonalities", struct.pack("<3I", *[m["personality"] for m in mappings])),
        ("gHelixGenesisProfileHashes", bytes.fromhex("".join(m["battle_profile_sha256"] for m in mappings))),
        ("gHelixGenesisProfiles", b"".join(profile_bytes(m) for m in mappings))):
        require(build["symbols"][name] == elf.symbols[name]["address"]
                and rom_bytes(name, len(expected)) == expected, "actual compiled binding differs: " + name)
    return build, build_sha


def reload_pair(report, name, journal, captures, symbols):
    after_i, after = EVIDENCE.checkpoint(report, name)
    before_i, before = EVIDENCE.checkpoint(report, name + "-saved", after_i)
    old, new = before["state"], after["state"]
    require(before_i > 0 and old["saved"] == new["saved"]
            and old["saved"] > report["checkpoints"][before_i - 1]["state"]["saved"], "ordinary save counter did not advance and persist")
    for state in (old, new):
        require(state["callback2"] & ~1 == symbols["CB2_Overworld"] & ~1
                and state["locked"] == state["script"] == 0, "reload must return to playable overworld")
    require(all(old[k] == new[k] for k in ("group", "map", "x", "y", "quest", "motivation"))
            and old["helix"]["raw"] == new["helix"]["raw"]
            and all(old["companion"][k] == new["companion"][k] for k in ("trainer_id", "party", "boxed")),
            "genesis, location, or native party/PC changed on reload")
    for section, keys in (("roster", ("raw", "original_raw")), ("adventure", ("raw",)), ("combat", ("raw",))):
        require(all(old[section][key] == new[section][key] for key in keys), "retained legacy record changed on reload")
    start, end = (captures[Path(p["screenshot"]).stem]["journal_index"] for p in (before, after))
    operations = [entry["command"].split("|")[1] for entry in journal[start + 1:end]]
    require(start < end and "disconnect" in operations and "reset" in operations
            and operations.index("disconnect") < operations.index("reset")
            and "connect" not in operations[operations.index("disconnect") + 1:]
            and new["frame"] < old["frame"], "offline emulator reset not demonstrated")
    return {"saved_checkpoint": before["name"], "reloaded_checkpoint": after["name"], "saved_counter": new["saved"],
            "identities_and_progress_identical": True, "offline_reset_journaled": True}


def verify_report(path, rejected):
    path = path.resolve()
    run = path.parent
    report, report_sha = EVIDENCE.read(path)
    build, _ = EVIDENCE.read(run / "build.json")
    manifest = verify_genesis_package(Path(build["helix_package"]))
    build, build_sha = compiled_binding(run, report, manifest)
    seed = source_seed(run, report)
    journal_raw = (run / "inputs.jsonl").read_bytes()
    journal = [json.loads(line) for line in journal_raw.splitlines() if line]
    captures = EVIDENCE.screenshot_bindings(run, report, journal)
    checkpoints, diagnostics, reloads = [], [], []
    for index, point in enumerate(report["checkpoints"]):
        name = point["name"]
        selected = check_state(point["state"], manifest)
        require(all(point["state"].get(k) == v for k, v in point.get("asserted", {}).items()), "recorded checkpoint assertion is false")
        result = {"index": index, "name": name, "stage": selected["record"]["stage"],
                  "individual_id": selected["individual_id"], "location": selected["location"],
                  "screenshot_sha256": point["screenshot_sha256"]}
        if name in rejected:
            diagnostics.append(result)
        else:
            require(not name.startswith("rejected-"), "rejected diagnostic must be explicitly listed with --reject-checkpoint")
            if name == "distinct-rival-native-battle":
                check_battle(point["state"], manifest, build["symbols"])
            checkpoints.append(result)
    names = {p["name"] for p in checkpoints}
    for name in sorted(names):
        if name.endswith("offline-reload") and name + "-saved" in names:
            reloads.append(reload_pair(report, name, journal, captures, build["symbols"]))
    summary = {"report": str(path), "report_sha256": report_sha, "build_sha256": build_sha,
               "rom_sha256": report["rom_sha256"], "elf_sha256": report["elf_sha256"],
               "package_sha256": manifest["package_sha256"], "helix_adventure_id": manifest["adventure_id"],
               "retained_legacy_adventure_id": report["adventure_id"], "source_seed": seed,
               "journal_sha256": sha256(journal_raw).hexdigest(), "captured_checkpoints": len(captures),
               "verified_checkpoints": checkpoints, "rejected_diagnostics": diagnostics, "offline_reloads": reloads,
               "source_report_status": report.get("status"), "source_visual_review": report.get("visual_review"),
               "scope": "Integrity and native state checked; source report is not promoted to passed."}
    return summary, report, manifest, build


def unchanged_project(before, after):
    require(before["helix"]["raw"] == after["helix"]["raw"]
            and all(before["companion"][key] == after["companion"][key] for key in ("trainer_id", "party", "boxed")),
            "cancelled/replayed project changed its record or native individuals")


def opening_milestones(runs, expected_stages):
    # A chronological fresh session must demonstrate the entire initial flow;
    # unrelated captures with matching labels cannot be spliced into one birth.
    for summary, report, _, _ in runs:
        if summary["source_seed"] != {"new_game": True, "source_save": None}:
            continue
        accepted = {p["index"] for p in summary["verified_checkpoints"]}
        points = [(i, p) for i, p in enumerate(report["checkpoints"]) if i in accepted]
        if not set(expected_stages).issubset({p["name"] for _, p in points}):
            continue
        selected = {}
        previous = -1
        for name, stage in expected_stages.items():
            candidates = [(i, p) for i, p in points if p["name"] == name and i > previous]
            require(bool(candidates), "opening milestone chronology differs: " + name)
            index, point = candidates[0]
            require(point["state"]["helix"]["stage"] == stage, "opening milestone stage differs: " + name)
            selected[name] = (index, point["state"])
            previous = index
        require(not selected["laboratory-first-session-no-starter"][1]["companion"]["party"], "new game already has a starter")
        for name, preceding in (("recipe-cancelled", "recipe-preview-"),
                                ("preparation-cancelled", "genome-preparation-confirmation"),
                                ("birth-cancelled-ready-retained", "birth-ready")):
            index, after = selected[name]
            candidates = [p["state"] for i, p in points if i < index and p["name"].startswith(preceding)]
            require(bool(candidates), "cancel lacks its preceding confirmation: " + name)
            unchanged_project(candidates[-1], after)
        unchanged_project(selected["first-hybrid-admitted"][1], selected["birth-replay-no-duplicate"][1])
        return {"report": summary["report"], "rom_sha256": summary["rom_sha256"], "milestones": list(expected_stages),
                "cancellations_and_replay_preserve_project": True}
    require(False, "a complete chronological fresh-session opening report is required")


def complete_milestones(runs, primary_path, final_checkpoint):
    primary = next((entry for entry in runs if Path(entry[0]["report"]) == primary_path.resolve()), None)
    require(primary is not None, "--primary-report must be among selected reports")
    expected_stages = {"laboratory-first-session-no-starter": 1, "trainer-registration-complete": 2,
                       "recipe-cancelled": 2, "recipe-selected": 3, "preparation-cancelled": 3,
                       "genome-prepared": 4, "birth-cancelled-ready-retained": 5,
                       "first-hybrid-admitted": 6, "birth-replay-no-duplicate": 6,
                       "first-hybrid-summary": 6, "first-hybrid-summary-stats": 6}
    opening = opening_milestones(runs, expected_stages)
    summary, report, manifest, build = primary
    accepted = {p["index"] for p in summary["verified_checkpoints"]}
    def point(name):
        entries = [(i, p["state"]) for i, p in enumerate(report["checkpoints"]) if p["name"] == name and i in accepted]
        require(bool(entries), "missing primary final-ROM milestone: " + name)
        return entries[-1]
    boxed_i, boxed = point("founder-boxed-offline-reload")
    withdrawn_i, withdrawn = point("founder-withdrawn-offline-reload")
    require(boxed_i < withdrawn_i and resolve_snapshot(boxed, manifest)["location"] == "boxed"
            and resolve_snapshot(withdrawn, manifest)["location"] == "party", "ordinary PC deposit/reload/withdraw cycle missing")
    left, right = resolve_snapshot(boxed, manifest)["native"], resolve_snapshot(withdrawn, manifest)["native"]
    require(all(left[k] == right[k] for k in ("species", "personality", "ot_id", "experience", "moves", "pp")), "PC cycle changed individual/progress")
    defeat_i, defeat = point("optional-rival-defeat-persisted")
    battle_i, battle = point("distinct-rival-native-battle")
    win_i, win = point("optional-rival-win-persisted")
    require(defeat_i < battle_i < win_i and defeat["helix"]["outcome"] == 2 and defeat["helix"]["duel_wins"] == 0
            and win["helix"]["outcome"] == 1 and win["helix"]["duel_wins"] == 1
            and win["helix"]["attempts"] > defeat["helix"]["attempts"], "defeat/retry/win not demonstrated on final ROM")
    check_battle(battle, manifest, build["symbols"])
    final_i, final = point(final_checkpoint)
    require(final_i > win_i and final["helix"]["duel_wins"] == 1
            and any(p["reloaded_checkpoint"] == final_checkpoint for p in summary["offline_reloads"]), "final saved/reloaded win required")
    proof = RECONCILE.saved_evidence(final, manifest, build, primary_path.parent / "emerald-hack.sav")
    return {"primary_report": str(primary_path.resolve()), "final_checkpoint": final_checkpoint,
            "opening_milestones": opening, "pc_identity_progress_preserved": True,
            "final_rom_defeat_retry_win": True, "ordinary_save_matches_final_snapshot": proof}


def verify(paths, *, rejected=(), primary=None, require_complete=False, final_checkpoint="completed-offline-reload"):
    require(paths and len({p.resolve() for p in paths}) == len(paths), "select distinct evidence reports")
    runs = [verify_report(path, set(rejected)) for path in paths]
    observed_rejections = {p["name"] for run in runs for p in run[0]["rejected_diagnostics"]}
    require(set(rejected) == observed_rejections, "each explicit rejected diagnostic must exist")
    require(len({run[0]["package_sha256"] for run in runs}) == 1, "reports must bind one selected package")
    complete = None
    if require_complete:
        require(primary is not None, "--require-complete needs --primary-report")
        complete = complete_milestones(runs, primary, final_checkpoint)
    return {"schema_version": 1, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": "complete-evidence-valid" if require_complete else "evidence-valid",
            "visual_review": "not inferred; inspect captured screenshots separately",
            "requires_complete": require_complete, "reports": [run[0] for run in runs], "complete_milestones": complete,
            "saves_modified": False, "emulator_controlled": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--reject-checkpoint", action="append", default=[])
    parser.add_argument("--primary-report", type=Path)
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--final-checkpoint", default="completed-offline-reload")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "verification output already exists; retain prior evidence")
    result = verify(args.reports, rejected=args.reject_checkpoint, primary=args.primary_report,
                    require_complete=args.require_complete, final_checkpoint=args.final_checkpoint)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as target:
        target.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": result["status"], "reports": len(result["reports"]),
                      "checkpoints": sum(p["captured_checkpoints"] for p in result["reports"]), "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
