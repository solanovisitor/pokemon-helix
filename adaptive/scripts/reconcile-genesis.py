#!/usr/bin/env python3
"""Bind a selected ordinary saved genesis to a private trainer and local registry.

Reads save/ROM/ELF/package only. This is selected local evidence, not a claim of
authenticated gameplay or a deployed global registration network.
"""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from genetics.adventures import AdventureStore, _write_once
from genetics.genesis_package import verify_genesis_package
from genetics.genesis_snapshot import profile_bytes, require, resolve_snapshot, saved_companions
from genetics.primers import canonical, digest
from genetics.registry import LocalRegistry
from genetics.trainer import TrainerStore
from hack_common import TOOLCHAIN


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def saved_evidence(snapshot: dict, manifest: dict, build: dict, save_path: Path) -> dict:
    require(build.get("exit_code") == 0 and build.get("helix_package_sha256") == manifest["package_sha256"], "matching successful Helix build required")
    artifacts = build["artifacts"]
    rom = Path(artifacts["pokeemerald.gba"]["path"]).read_bytes()
    elf_path = Path(artifacts["pokeemerald.elf"]["path"])
    require(sha256(rom).hexdigest() == artifacts["pokeemerald.gba"]["sha256"] == build["rom_sha256"]
            and sha256(elf_path.read_bytes()).hexdigest() == artifacts["pokeemerald.elf"]["sha256"] == build["elf_sha256"], "retained ROM/ELF checksum differs")
    evidence = module("genesis_saved_evidence", "verify-adventure-evidence.py")
    saved_reader = module("genesis_saved_reader", "reconcile-combat-progress.py")
    elf = evidence.NATIVE.Elf32(elf_path.read_bytes())
    def read(name, size):
        address = elf.symbols[name]["address"]
        require(build["symbols"][name] == address, "build symbol differs from matching ELF")
        return evidence.NATIVE.read_rom(rom, address, size)
    mappings, helix = manifest["native_mapping"], snapshot["helix"]
    for name, expected in (
        ("gHelixGenesisIds", bytes.fromhex("".join(m["individual_id"] for m in mappings))),
        ("gHelixGenesisPackageHash", bytes.fromhex(manifest["package_sha256"])),
        ("gHelixGenesisProfileHashes", bytes.fromhex("".join(m["battle_profile_sha256"] for m in mappings))),
        ("gHelixGenesisProfiles", b"".join(profile_bytes(m) for m in mappings)),
        ("gHelixGenesisPersonalities", struct.pack("<3I", *[m["personality"] for m in mappings])),
        ("gHelixGenesisDescriptor", struct.pack("<9I", *helix["descriptor"]))):
        require(read(name, len(expected)) == expected, "compiled native binding differs: " + name)
    native_layout = struct.unpack("<4I", read("gHelixGenesisSaveLayout", 16))
    require(native_layout[1:] == (52, 48, 1), "unsupported genesis save layout")
    raw_save = save_path.read_bytes()
    geometry = evidence.save_layout(elf_path)
    saved = saved_reader.read_saved_blocks(raw_save, geometry)
    offset = native_layout[0]
    require(saved["block1"][offset:offset + 52].hex() == helix["raw"], "genesis observation differs from latest complete checksum-valid save")
    companion_layout = struct.unpack("<20I", read("gAuroraCompanionLayout", 80))
    has_birth_dates = "gPokemonBirthDateDescriptor" in elf.symbols
    if has_birth_dates:
        require(struct.unpack("<6I", read("gPokemonBirthDateDescriptor", 24)) == (1, 19, 5, 2000, 2099, 36525),
                "unsupported per-Pokemon birth date layout")
    trainer_offset = companion_layout[18]
    require(int.from_bytes(saved["block2"][trainer_offset:trainer_offset + 4], "little") == snapshot["companion"]["trainer_id"], "native OT differs from the ordinary save")
    command = [str(TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(elf_path),
               "-ex", 'printf "party_offset=%u\\n", (unsigned int)&((struct SaveBlock1*)0)->playerParty']
    dwarf = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    offsets = re.findall(r"^party_offset=(\d+)$", dwarf.stdout, re.M)
    require(len(offsets) == 1, "matching ELF must expose the saved party offset")
    sectors = {}
    for physical in range(saved["slot"] * 14, (saved["slot"] + 1) * 14):
        block = raw_save[physical * 4096:(physical + 1) * 4096]
        sector_id = struct.unpack_from("<H", block, geometry["sector_id"])[0]
        sectors[sector_id] = block[:geometry["data_bytes"]]
    storage = b"".join(sectors[i] for i in range(5, 14))[:geometry["storage_bytes"]]
    native = saved_companions(saved["block1"], saved["block2"], storage, party_offset=int(offsets[0]),
                             layout=companion_layout, order=read("sSubstructOffsets", 96), include_birth_date=has_birth_dates)
    resolved_saved = resolve_snapshot({"helix": helix, "companion": native}, manifest)
    resolved_snapshot = resolve_snapshot(snapshot, manifest)
    require(resolved_saved == resolved_snapshot, "selected companion identity, location or progress differs from encrypted ordinary saved party/PC")
    return {"save_sha256": sha256(raw_save).hexdigest(), "save_slot": saved["slot"], "save_counter": saved["counter"],
            "rom_sha256": build["rom_sha256"], "elf_sha256": build["elf_sha256"], "snapshot_sha256": digest(snapshot),
            "trust": "Selected local native observation; genesis record, OT and exact encrypted saved party/PC companion independently match checksum-valid sectors and retained ROM/ELF."}


def reconcile(*, package: Path, store_path: Path, snapshot: dict, save_path: Path, trainer_path: Path,
              trainer_id: str, registry_path: Path, output: Path, build_dir: Path | None = None) -> dict:
    manifest = verify_genesis_package(package)
    selected = resolve_snapshot(snapshot, manifest)
    build = json.loads(((build_dir if build_dir is not None else package / "build") / "build.json").read_bytes())
    proof = saved_evidence(snapshot, manifest, build, save_path)
    store, trainers, registry = AdventureStore.open(store_path), TrainerStore(trainer_path), LocalRegistry(registry_path)
    try:
        require(store.manifest["adventure_id"] == manifest["adventure_id"], "retained host adventure differs")
        trainers.profile(trainer_id)
        person = store.individual(selected["individual_id"])
        require("genesis" in person, "selected individual is not an ancient reconstruction")
        profile, art = (store.accepted(person["id"], role) for role in ("profile", "source-art"))
        require(profile is not None and art is not None, "accepted genesis content is missing")
        mapping = manifest["native_mapping"][selected["record"]["recipe"] - 1]
        package_people = {p["id"]: p for p in json.loads((package / "family.json").read_bytes())}
        require(person == package_people[person["id"]] and profile["sha256"] == mapping["expression_sha256"]
                and art["sha256"] == mapping["source_sha256"], "local genesis content differs from compiled acceptance")
        lineage = "helix-" + manifest["adventure_id"][:32]
        trainers.bind_native(trainer_id, lineage, selected["native_ot"])
        receipt = registry.mint(event_id="genesis:" + person["id"], individual_id=person["id"], owner_id=trainer_id,
            birth_key=digest([manifest["adventure_id"], person["intent_id"]]), genesis_sha256=digest(person),
            package_sha256=manifest["package_sha256"], profile_sha256=profile["sha256"], art_sha256=art["sha256"], kind="genesis")
        rival = store.individual(manifest["native_mapping"][2]["individual_id"])
        rival_profile, rival_art = (store.accepted(rival["id"], role) for role in ("profile", "source-art"))
        rival_mapping = manifest["native_mapping"][2]
        require(rival == package_people[rival["id"]] and rival_profile is not None and rival_art is not None
                and rival_profile["sha256"] == rival_mapping["expression_sha256"] and rival_art["sha256"] == rival_mapping["source_sha256"],
                "local rival content differs from compiled acceptance")
        rival_owner = digest(["helix-local-npc-trainer-v1", manifest["adventure_id"], "rival"])
        rival_receipt = registry.mint(event_id="rival:" + rival["id"], individual_id=rival["id"], owner_id=rival_owner,
            birth_key=digest([manifest["adventure_id"], rival["intent_id"]]), genesis_sha256=digest(rival),
            package_sha256=manifest["package_sha256"], profile_sha256=rival_profile["sha256"], art_sha256=rival_art["sha256"], kind="trainer_founder")
        trainers.observe(trainer_id, "genesis-" + proof["snapshot_sha256"][:48], lineage,
            {"genesis_stage": 6, "individual_id": person["id"], "source_snapshot_sha256": proof["snapshot_sha256"]})
        observation = registry.observe_save(observation_id="genesis-" + proof["snapshot_sha256"], individual_id=person["id"],
            claimed_owner=trainer_id, save_sha256=proof["save_sha256"], history_sha256=proof["snapshot_sha256"])
        result = {"schema_version": 1, "status": "local-canonical-admission" if observation["ownership_matches"] else "ownership-conflict-offline-history-retained", "package_sha256": manifest["package_sha256"],
                  "trainer_id": trainer_id, "selection": selected, "evidence": proof, "receipt": receipt, "observation": observation,
                  "rival_receipt": rival_receipt,
                  "breeding_xp_awarded": 0, "saves_modified": False}
        # Birth is a separate lifecycle fact. Mint/reconciliation time, package
        # preparation and the rival's admission are never used as its date.
        # Preserve legacy receipts/results when the matching ROM has no DoB ABI.
        if "birth_date_raw" in selected["native"]:
            result["birth_date_observation"] = registry.record_birth_date(
                observation_id="genesis-birth-" + proof["snapshot_sha256"], individual_id=person["id"],
                birth_key=digest([manifest["adventure_id"], person["intent_id"]]),
                package_sha256=manifest["package_sha256"], birth_date=selected["native"]["birth_date"], proof=proof)
            if result["birth_date_observation"]["status"] == "conflict":
                result["status"] = ("birth-date-conflict-offline-history-retained" if observation["ownership_matches"]
                                    else "birth-date-and-ownership-conflicts-offline-history-retained")
        _write_once(output, canonical(result) + b"\n")
        return result
    finally:
        registry.close()
        trainers.close()
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "store", "snapshot", "save", "trainer-store", "registry", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, help="Exact retained build directory; defaults to PACKAGE/build. Must match the package and selected saved observation.")
    parser.add_argument("--trainer", required=True)
    args = parser.parse_args()
    result = reconcile(package=args.package, store_path=args.store, snapshot=json.loads(args.snapshot.read_bytes()), save_path=args.save,
        trainer_path=args.trainer_store, trainer_id=args.trainer, registry_path=args.registry, output=args.output, build_dir=args.build_dir)
    print(json.dumps({"status": result["status"], "individual_id": result["selection"]["individual_id"], "receipt_sha256": result["receipt"]["receipt_sha256"]}, indent=2))
