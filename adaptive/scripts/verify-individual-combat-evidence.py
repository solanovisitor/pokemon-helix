"""Verify retained combat/capture/birth and old-save migration evidence read-only.

Actual screenshots, ordinary saves, journals and compiled ROM/ELF bindings are
required. A separate explicit visual review is required for status='passed'.
This tool never controls an emulator, changes a save or consumes ledger rewards.
"""
from __future__ import annotations

import argparse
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
from genetics.individual_package import verify_individual_package, verify_compiled_combat
from genetics.progression_ledger import level_from_experience, validate_manifest
from hack_common import write_json


def load_script(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EVIDENCE = load_script("individual_combat_evidence_common", "verify-adventure-evidence.py")
RECONCILE = load_script("individual_combat_evidence_reconcile", "reconcile-combat-progress.py")
require, checkpoint = EVIDENCE.require, EVIDENCE.checkpoint
MAIN_VISUAL = {"both-expression-profiles-in-battle", "capture-exact-individual", "captured-in-pc",
               "birth-two-parents-xp-once", "completed-offline-reload"}
MIGRATION_VISUAL = {"v1-bound-save-admitted-before-consent", "migration-profile-stats-without-xp-or-move-change", "migrated-offline-reload"}


def point(report, name):
    return checkpoint(report, name)[1]["state"]


def record(state):
    return RECONCILE.decode_record(state["combat"]["raw"])


def family(state, manifest):
    """Resolve all present mapped IDs, including a migrated still-wild parent."""
    companion = state["companion"]
    require(RECONCILE.uint(companion.get("trainer_id")), "saved trainer ID required")
    found = {}
    for area, maximum in (("party", 6), ("boxed", 420)):
        entries = companion.get(area)
        require(isinstance(entries, list) and len(entries) <= maximum, "complete bounded party/PC snapshots required")
        positions = set()
        for mon in entries:
            require(isinstance(mon, dict) and RECONCILE.uint(mon.get("species"), 2047) and mon["species"] > 0
                    and RECONCILE.uint(mon.get("personality")) and RECONCILE.uint(mon.get("ot_id"))
                    and RECONCILE.uint(mon.get("slot"), 5 if area == "party" else 29)
                    and (mon.get("box") == -1 if area == "party" else RECONCILE.uint(mon.get("box"), 13)), "invalid native position or identity")
            position = (mon["box"], mon["slot"])
            require(position not in positions, "duplicate native storage position")
            positions.add(position)
            matches = [i for i, m in enumerate(manifest["native_mapping"])
                       if mon["species"] == m["species"] or mon["personality"] == m["personality"]]
            if not matches:
                continue
            require(len(matches) == 1, "ambiguous native mapping")
            index = matches[0]
            mapping = manifest["native_mapping"][index]
            require(index not in found and mon["species"] == mapping["species"] and mon["personality"] == mapping["personality"]
                    and mon["ot_id"] == companion["trainer_id"] and mon.get("checksum_valid") is True
                    and mon.get("is_egg") is False and mon.get("is_bad_egg") is False, "corrupt/duplicate native identity")
            level = level_from_experience(mon["experience"], "medium_fast")
            require(area == "boxed" or mon.get("level") == level, "saved level disagrees with retained curve")
            found[index] = {"individual_id": mapping["individual_id"], "area": area, "native": mon}
    return found


def same_individual(left, right, *, progression=True):
    fields = ("species", "personality", "ot_id", "moves", "is_egg", "is_bad_egg")
    if progression:
        fields += ("experience",)
    require(all(left.get(key) == right.get(key) for key in fields), "capture/PC/reload changed individual or progress")


def raw_binding(state, expected_hash):
    raw = bytes.fromhex(state["adventure"]["raw"])
    require(len(raw) == 40, "complete saved package record required")
    magic, flags, identity, crc = struct.unpack("<HH32sI", raw)
    require(magic == 0xAD71 and flags == 0x103 and identity.hex() == expected_hash and crc == zlib.crc32(raw[:36]),
            "saved package binding differs from expected migration stage")


def reload_pair(report, name, journal, captures, symbols):
    result = EVIDENCE.reload_pair(report, name, journal, captures, symbols)
    require(point(report, name + "-saved")["combat"]["raw"] == point(report, name)["combat"]["raw"],
            "combat receipt/issuance changed on offline reload")
    return result


def native_contract(state, manifest, rom_bytes):
    combat, adventure = state["combat"], state["adventure"]
    for section, key, name, count in ((combat, "descriptor", "gAuroraCombatDescriptor", 12),
                                      (adventure, "descriptor", "gAuroraAdventureDescriptor", 8)):
        require(section[key] == list(struct.unpack(f"<{count}I", rom_bytes(name, count * 4))), "snapshot descriptor differs from compiled ROM")
    for section, key, name, count in ((combat, "ids", "gAuroraCombatIds", 3),
                                      (combat, "profile_hashes", "gAuroraCombatProfileHashes", 3),
                                      (combat, "event_ids", "gAuroraCombatEventIds", 4),
                                      (adventure, "ids", "gAuroraAdventureIds", 4)):
        raw = rom_bytes(name, 32 * count)
        require(section[key] == [raw[i:i + 32].hex() for i in range(0, len(raw), 32)], "snapshot full identifiers differ from retained ROM")
    raw = rom_bytes("gAuroraCombatProfiles", 48)
    require(combat["profiles"] == [raw[i:i + 16].hex() for i in range(0, 48, 16)], "observed battle profiles differ from accepted compiled tables")
    require(adventure["ids"][:2] == [manifest["adventure_id"], manifest["package_sha256"]], "snapshot ROM package differs")


def battle_state(state, manifest, symbols):
    require(state["callback2"] & ~1 == symbols["BattleMainCB2"] & ~1, "battle screenshot must come from actual native battle")
    combat = state["combat"]
    require(combat["resolved"][:2] == [1, 3], "both actual battlers must resolve individual profiles")
    result = []
    for battler, slot in ((0, 0), (1, 2)):
        mon = combat["battlers"][battler]
        mapping = manifest["native_mapping"][slot]
        profile = bytes.fromhex(combat["profiles"][slot])
        require(mon["species"] == mapping["species"] and mon["personality"] == mapping["personality"]
                and mon["otId"] == state["companion"]["trainer_id"], "actual battler full mapping changed")
        require(mon["level"] == 5 and mon["experience"] == 125, "bounded proof requires unchanged level-five initial battlers")
        require(mon["types"] == list(profile[6:8])
                and mon["maxHP"] == (2 * profile[0] + 15) * mon["level"] // 100 + mon["level"] + 10,
                "accepted expression types/HP did not reach actual battle")
        # Pinned Emerald NATURE_* order and ModifyStatByNature in pokemon.c:
        # five groups (Atk, Def, Speed, SpAtk, SpDef), up by group/down by offset.
        nature = mon["personality"] % 25
        boosted, reduced = nature // 5 + 1, nature % 5 + 1
        stats = {}
        for stat, key in enumerate(("attack", "defense", "speed", "spAttack", "spDefense"), 1):
            expected = (2 * profile[stat] + 15) * mon["level"] // 100 + 5
            if boosted != reduced:
                if stat == boosted: expected = expected * 110 // 100
                elif stat == reduced: expected = expected * 90 // 100
            require(mon[key] == expected, "accepted expression did not reach actual " + key)
            stats[key] = expected
        result.append({"individual_id": mapping["individual_id"], "species": mon["species"], "personality": mon["personality"],
                       "ot_id": mon["otId"], "types": mon["types"], "level": mon["level"], "max_hp": mon["maxHP"],
                       "nature": nature, "stats": stats})
    return result


def verify_main(report, manifest, ledger, journal, captures, symbols):
    names = ["legacy-seed-loaded", "parent-adoption-declined", "first-parent-adopted", "cancelled-birth-no-xp", "missing-parent-no-xp",
             "escaped-same-individual-awaits", "capture-exact-individual", "captured-in-pc", "boxed-offline-reload", "captured-withdrawn",
             "ready-birth-cancelled-no-xp", "birth-two-parents-xp-once", "birth-replay-no-extra-xp", "completed-offline-reload"]
    indices = [checkpoint(report, name)[0] for name in names]
    require(indices == sorted(indices) and len(set(indices)) == len(indices), "required main checkpoints must preserve gameplay chronology")
    seed = point(report, "legacy-seed-loaded")
    declined = point(report, "parent-adoption-declined")
    require(seed["combat"]["raw"] == declined["combat"]["raw"] == "00" * 32
            and seed["adventure"]["raw"] == declined["adventure"]["raw"] == "00" * 40, "fresh/declined adoption changed binding")
    adopted = point(report, "first-parent-adopted")
    require(record(adopted)["flags"] == 1 and set(family(adopted, manifest)) == {0}, "fresh adoption must issue only first parent")
    for name in ("cancelled-birth-no-xp", "missing-parent-no-xp"):
        state = point(report, name)
        require(state["combat"]["raw"] == adopted["combat"]["raw"] and family(state, manifest) == family(adopted, manifest),
                "cancelled or failed birth changed retained family progress")
    battle_points = [(i, p) for i, p in enumerate(report["checkpoints"]) if p["name"] == "both-expression-profiles-in-battle"]
    escaped_at = checkpoint(report, "escaped-same-individual-awaits")[0]
    require(len(battle_points) >= 2 and battle_points[0][0] < escaped_at < battle_points[-1][0] < checkpoint(report, "capture-exact-individual")[0],
            "encounter retry must be recorded between first battle, escape and capture")
    first_battle = battle_state(battle_points[0][1]["state"], manifest, symbols)
    retried_battle = battle_state(battle_points[-1][1]["state"], manifest, symbols)
    require(first_battle == retried_battle, "retried encounter rerolled individual or expression effects")
    require(record(battle_points[-1][1]["state"])["attempts"] > record(battle_points[0][1]["state"])["attempts"], "retry attempt must advance durable counter")
    turn_index, turn = checkpoint(report, "expression-battle-turn")
    require(battle_points[-1][0] < turn_index < checkpoint(report, "capture-exact-individual")[0], "observed damage turn must follow retry and precede capture")
    require(battle_state(turn["state"], manifest, symbols) == retried_battle, "combat turn changed mapped expression profile")
    damage = []
    for side in (0, 1):
        before_hp = battle_points[-1][1]["state"]["combat"]["battlers"][side]["hp"]
        after_hp = turn["state"]["combat"]["battlers"][side]["hp"]
        require(0 < after_hp < before_hp, "both actual individuals must participate in a damaging combat turn")
        damage.append({"battler": side, "hp_before": before_hp, "hp_after": after_hp})
    escaped = point(report, "escaped-same-individual-awaits")
    require(record(escaped)["flags"] == 33 and set(family(escaped, manifest)) == {0}, "escape must leave wild ownership intact")
    captured = point(report, "capture-exact-individual")
    require(record(captured)["flags"] == 35 and record(captured)["outcome"] == 7, "successful capture flag/outcome required")
    caught_family = family(captured, manifest)
    require(set(caught_family) == {0, 2}, "capture must transfer only the committed parent")
    wild = retried_battle[1]
    require(all(caught_family[2]["native"][key] == wild[key] for key in ("species", "personality", "ot_id")), "capture changed battler identity")
    for name in ("captured-in-pc", "boxed-offline-reload", "captured-withdrawn", "ready-birth-cancelled-no-xp"):
        found = family(point(report, name), manifest)
        require(set(found) == {0, 2}, "child must not appear before successful birth")
        if name in ("captured-in-pc", "boxed-offline-reload"):
            require(found[2]["area"] == "boxed", "captured individual must actually be in ordinary PC storage")
        elif name == "captured-withdrawn":
            require(found[2]["area"] == "party", "captured individual must return through ordinary PC withdrawal")
        same_individual(caught_family[2]["native"], found[2]["native"])
    cancelled = point(report, "ready-birth-cancelled-no-xp")
    require(record(cancelled)["flags"] == 35, "cancelled ready birth cannot consume rewards")
    born = point(report, "birth-two-parents-xp-once")
    resolved = RECONCILE.resolve_snapshot(born, manifest, ledger)
    before, after = family(cancelled, manifest), family(born, manifest)
    require(record(born)["flags"] == 47 and set(after) == {0, 1, 2}, "successful birth must commit child plus both rewards")
    for native_index, slot in enumerate((0, 2)):
        same_individual(before[slot]["native"], after[slot]["native"], progression=False)
        old_xp, new_xp = before[slot]["native"]["experience"], after[slot]["native"]["experience"]
        require(new_xp == old_xp + 125 and record(born)["xp_before"][native_index] == old_xp
                and record(born)["xp_after"][native_index] == new_xp, "both parents must receive exactly the persisted 125 XP")
    require(after[1]["native"]["experience"] == 125, "child must retain its initial progression independent of parents' reward")
    for name in ("birth-replay-no-extra-xp", "completed-offline-reload"):
        state = point(report, name)
        require(state["combat"]["raw"] == born["combat"]["raw"], "replay/reload changed birth consumption or XP receipt")
        for slot, individual in family(state, manifest).items():
            same_individual(after[slot]["native"], individual["native"])
        require(set(family(state, manifest)) == {0, 1, 2}, "birth replay lost or duplicated the retained family")
    reloads = [reload_pair(report, name, journal, captures, symbols) for name in ("boxed-offline-reload", "completed-offline-reload")]
    return {"kind": "main", "battlers": retried_battle, "observed_damage_turn": damage, "same_individual_retry_and_capture": True,
            "pc_continuity": True, "both_parent_rewards": resolved["birth_receipt"], "offline_reloads": reloads,
            "final_checkpoint": "completed-offline-reload", "required_visual_checkpoints": sorted(MAIN_VISUAL)}


def verify_migration(report, manifest, ledger, journal, captures, symbols):
    names = ["v1-bound-save-admitted-before-consent", "migration-declined-all-records-unchanged", "declined-migration-offline-reload",
             "migration-confirmed-history-retained", "migration-profile-stats-without-xp-or-move-change", "migrated-offline-reload"]
    indices = [checkpoint(report, name)[0] for name in names]
    require(indices == sorted(indices) and len(set(indices)) == len(indices), "migration checkpoints must preserve chronology")
    old = point(report, names[0])
    require(old["combat"]["raw"] == "00" * 32, "migration source must have no new combat record")
    raw_binding(old, manifest["predecessor_package_sha256"])
    old_family = family(old, manifest)
    require(set(old_family) == {0, 1}, "migration evidence requires the retained v1 parent and preissued child")
    for name in names[1:3]:
        state = point(report, name)
        raw_binding(state, manifest["predecessor_package_sha256"])
        require(state["combat"]["raw"] == old["combat"]["raw"] and family(state, manifest) == old_family,
                "declined migration changed native records or progress")
    replay_name = "historical-birth-replay-no-extra-child-or-xp"
    reloaded_index = checkpoint(report, names[-1])[0]
    replay_before, _ = checkpoint(report, replay_name, reloaded_index)
    replay_after, _ = checkpoint(report, replay_name)
    require(indices[4] < replay_before < reloaded_index < replay_after, "migration needs historical birth replay before and after offline reload")
    for name in (*names[3:], replay_name, "migration-acceptance-state-assertions-complete"):
        state = point(report, name)
        raw_binding(state, manifest["package_sha256"])
        receipt = record(state)
        require(receipt["flags"] == 29 and receipt["xp_before"] == receipt["xp_after"] == [0, 0], "historical migration cannot reward or invent the wild parent")
        found = family(state, manifest)
        require(set(found) == {0, 1}, "migration must preserve both existing native identities without reissuance")
        for slot in (0, 1):
            same_individual(old_family[slot]["native"], found[slot]["native"])
            require(old_family[slot]["native"].get("pp") == found[slot]["native"].get("pp"), "migration reset learned move progress")
        require(state["combat"]["raw"] == point(report, "migration-confirmed-history-retained")["combat"]["raw"], "migration replay changed consumption")
        require(all(state["adventure"][field] == old["adventure"][field] for field in ("chapter", "discoveries")), "migration changed completed quest progress")
    return {"kind": "migration", "historical_child_consumed_without_reward": True, "existing_identity_xp_moves_preserved": True,
            "offline_reloads": [reload_pair(report, name, journal, captures, symbols)
                                for name in ("declined-migration-offline-reload", "migrated-offline-reload")],
            "final_checkpoint": "migrated-offline-reload", "required_visual_checkpoints": sorted(MIGRATION_VISUAL)}


def verify_run(run, package, *, migration=False):
    run, package = Path(run).resolve(), Path(package).resolve()
    report_name = "combat-migration-report.json" if migration else "combat-report.json"
    report, report_sha = EVIDENCE.read(run / report_name)
    require(report.get("source_seed_unchanged") is True, "run must retain an explicit unchanged-source assertion")
    journal_raw = (run / "inputs.jsonl").read_bytes()
    journal = [json.loads(line) for line in journal_raw.splitlines() if line]
    captures = EVIDENCE.screenshot_bindings(run, report, journal)
    seed = EVIDENCE.source_seed(run, report)
    build, build_sha, launch, rom_bytes = EVIDENCE.compiled_binding(run, report)
    manifest = verify_individual_package(package)
    require(build["adventure_package_sha256"] == launch["adventure_package_sha256"] == manifest["package_sha256"]
            and build["native_mapping"] == manifest["native_mapping"]
            and report["adventure_id"] == build["adventure_id"] == manifest["adventure_id"], "independently selected package differs from actual run")
    rom = (run / "emerald-hack.gba").read_bytes()
    verify_compiled_combat(manifest, package, build, rom)
    ledger = json.loads((package / "ledger.json").read_bytes())
    validate_manifest(ledger)
    initial_legacy = EVIDENCE.legacy_record(report["checkpoints"][0]["state"])
    for capture in report["checkpoints"]:
        state = capture["state"]
        native_contract(state, manifest, rom_bytes)
        family(state, manifest)
        require(EVIDENCE.legacy_record(state) == initial_legacy, "legacy identity/art/age record changed during new slice")
    result = (verify_migration if migration else verify_main)(report, manifest, ledger, journal, captures, build["symbols"])
    final = point(report, result["final_checkpoint"])
    saved = RECONCILE.verify_saved_observation(final, manifest, ledger, build, run / "emerald-hack.sav", package)
    return {**result, "run": str(run), "report_sha256": report_sha, "build_sha256": build_sha,
            "input_journal_sha256": sha256(journal_raw).hexdigest(), "package_sha256": manifest["package_sha256"],
            "source_seed": seed, "verified_screenshots": len(captures), "legacy_104_bytes_preserved": True,
            "ordinary_save": saved, "checkpoints": [{"name": p["name"], "screenshot": p["screenshot"],
                                                     "screenshot_sha256": p["screenshot_sha256"]} for p in report["checkpoints"]]}


def visual_review(path, results):
    if path is None:
        return {"status": "pending", "reason": "Explicit visual-review.json is required; byte/state checks do not inspect artwork."}
    review, checksum = EVIDENCE.read(Path(path))
    require(review.get("status") == "passed" and isinstance(review.get("reviewer"), str) and bool(review["reviewer"].strip())
            and isinstance(review.get("notes"), str) and len(review["notes"].strip()) >= 20, "explicit reviewer and meaningful visual notes required")
    require(isinstance(review.get("runs"), list) and len(review["runs"]) == len(results), "visual review must cover both actual runs")
    for result in results:
        matched = [entry for entry in review["runs"] if Path(entry["run"]).resolve() == Path(result["run"])]
        require(len(matched) == 1 and matched[0].get("report_sha256") == result["report_sha256"], "visual review must bind the exact current report")
        reviewed = matched[0].get("reviewed_checkpoints", [])
        existing = {p["name"] for p in result["checkpoints"]}
        require(isinstance(reviewed, list) and set(result["required_visual_checkpoints"]) <= set(reviewed) <= existing,
                "visual review omitted required combat/capture/birth/migration screens")
    return {"status": "passed", "path": str(Path(path).resolve()), "sha256": checksum,
            "reviewer": review["reviewer"], "notes": review["notes"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main_run", type=Path)
    parser.add_argument("migration_run", type=Path)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--visual-review", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/individual-combat/evidence-validation.json")
    args = parser.parse_args()
    require(args.main_run.resolve() != args.migration_run.resolve(), "fresh and migrated saves require separate isolated runs")
    results = [verify_run(args.main_run, args.package), verify_run(args.migration_run, args.package, migration=True)]
    reviewed = visual_review(args.visual_review, results)
    report = {"schema_version": 1, "suite": "individual-combat-capture-birth-migration",
              "status": "passed" if reviewed["status"] == "passed" else "pending_visual_review",
              "state_save_and_asset_checks": "passed", "runs": results, "visual_review": reviewed,
              "trust": "Selected local ordinary-button emulator evidence, independently bound to retained ROM/ELF/save bytes; not remote attestation."}
    write_json(args.output, report)
    print(json.dumps({"status": report["status"], "evidence": str(args.output.resolve()),
                      "verified_screenshots": sum(run["verified_screenshots"] for run in results)}))


if __name__ == "__main__":
    main()
