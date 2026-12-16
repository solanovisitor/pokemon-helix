"""Read-only, explicitly selected ordinary-save adapter for accepted Helix v13.

Reuses the retained independent sector/ELF/Pokémon decoders. No emulator input,
save editing, registry mutation, provider, private profile or author canon access.
"""
from __future__ import annotations

from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct

from genetics.genesis_snapshot import decode_record, saved_companions
from genetics.primers import digest as package_digest
from .world_observation import NativeBinding, SavedFacts, SaveObservation, digest, VALID_PROGRESS

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE_SHA256 = "bf09007a880e16a733595fe16f0edca0de40abee4753583ce348b4c101a8acd8"


def file_hash(path):
    with Path(path).open("rb") as handle:
        return sha256(handle.read()).hexdigest()


class V13SaveAdapter:
    def __init__(self):
        acceptance = ROOT / "artifacts/helix-utility/acceptance-v13.json"
        if file_hash(acceptance) != ACCEPTANCE_SHA256:
            raise ValueError("accepted v13 identity differs")
        self.acceptance = json.loads(acceptance.read_bytes())
        spec = importlib.util.spec_from_file_location("helix_v13_observation_decoder", ROOT / "scripts/verify-helix-coral-evidence.py")
        self.decoder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.decoder)
        accepted = self.acceptance
        build = json.loads((ROOT / accepted["build"] / "build.json").read_bytes())
        for key in ("rom_sha256", "elf_sha256", "source_identity_sha256", "helix_package_sha256"):
            if build[key] != accepted[key]:
                raise ValueError("build differs from accepted v13: " + key)
        self.package = self.decoder.verify_genesis_package(ROOT / accepted["helix_package"])
        if self.package["package_sha256"] != accepted["helix_package_sha256"]:
            raise ValueError("individual package differs from accepted v13")
        region = ROOT / accepted["region_package"]
        manifest = json.loads((region / "manifest.json").read_bytes())
        if (manifest["package_sha256"] != accepted["region_package_sha256"]
                or package_digest({k: v for k, v in manifest.items() if k != "package_sha256"}) != manifest["package_sha256"]):
            raise ValueError("region package differs from accepted v13")
        for name, expected in manifest["files"].items():
            target = (region / name).resolve()
            if not target.is_relative_to(region.resolve()) or file_hash(target) != expected:
                raise ValueError("region package file differs")
        self.native = self.decoder.NativeSave(build)
        self.predecessor = self.decoder.native_bindings(self.native, self.package)
        if (self.native.layout("gHelixCrossAdmissionReleased", 1) != (0,)
                or struct.unpack("<5H", self.native.read("gHelixUtilityDescriptor", 10)) != (1, 0x521F, 0x523F, 0x525F, 6)):
            raise ValueError("unsupported native utility/CORAL contract")
        self.binding = NativeBinding(**{key: accepted[key] for key in (
            "rom_sha256", "elf_sha256", "source_identity_sha256", "region_package_sha256")},
            individual_package_sha256=accepted["helix_package_sha256"])

    def observe(self, path: str | Path) -> SaveObservation:
        # One bounded read: a live writer cannot substitute bytes between
        # provenance hashing and decoding. Select completed/copied saves only.
        with Path(path).open("rb") as handle:
            raw = handle.read(131089)
        if len(raw) not in (131072, 131088):
            raise ValueError("v13 observation requires 128 KiB, optionally with the retained 16-byte emulator footer")
        native = self.native
        saved = native.reader.read_saved_blocks(raw, native.geometry)
        sectors = {}
        for physical in range(saved["slot"] * 14, (saved["slot"] + 1) * 14):
            block = raw[physical * 4096:(physical + 1) * 4096]
            key = struct.unpack_from("<H", block, native.geometry["sector_id"])[0]
            sectors[key] = block[:native.geometry["data_bytes"]]
        storage = b"".join(sectors[i] for i in range(5, 14))[:native.geometry["storage_bytes"]]
        companion = saved_companions(saved["block1"], saved["block2"], storage,
            party_offset=native.party_offset, layout=native.layout("gAuroraCompanionLayout", 20),
            order=native.read("sSubstructOffsets", 96), include_birth_date=True)
        offset, size, crc, version = native.layout("gHelixGenesisSaveLayout", 4)
        if (size, crc, version) != (52, 48, 1) or not 0 <= offset <= len(saved["block1"]) - size:
            raise ValueError("unsupported genesis layout")
        genesis = saved["block1"][offset:offset + size]
        saved_package = genesis[16:48].hex()
        if saved_package not in (self.package["package_sha256"], self.predecessor):
            raise ValueError("save has no explicit compatible individual package")
        record = decode_record(genesis, saved_package)
        mapping = self.package["native_mapping"][record["recipe"] - 1]
        state = {"companion": companion}
        # All resident candidates must resolve exact species+personality+OT;
        # absent is observed as absent, never recreated or silently boxed.
        founder = None
        area = "absent"
        for index, candidate in enumerate(self.package["native_mapping"]):
            hits = [(where, mon) for where in ("party", "boxed") for mon in companion[where]
                    if mon["species"] == candidate["species"] or mon["personality"] == candidate["personality"]]
            if index != record["recipe"] - 1:
                self.decoder.find_individual(state, candidate, required=False)
            else:
                founder = self.decoder.find_individual(state, candidate, required=bool(hits))
                if founder is not None:
                    area = hits[0][0]
        cross_layout = native.layout("gHelixCrossSaveLayout", 14)
        if cross_layout[1:4] != (20, 10, 16) or len(set(cross_layout[4:])) != 10:
            raise ValueError("unsupported cross layout")
        cross = b""
        for variable in cross_layout[4:]:
            at = cross_layout[0] + (variable - 0x4000) * 2
            if variable < 0x4000 or not 0 <= at <= len(saved["block1"]) - 2:
                raise ValueError("cross variable out of bounds")
            cross += saved["block1"][at:at + 2]
        if self.decoder.cross_record({"helixCross": {"raw": cross.hex()}})["flags"] not in (0, 1):
            raise ValueError("historical CORAL birth is outside the blocked observation scope")
        offset, variable, size, version = native.layout("gHelixRegionSaveLayout", 4)
        at = offset + (variable - 0x4000) * 2
        if (variable, size, version) != (0x40FF, 2, 1) or not 0 <= at <= len(saved["block1"]) - 2:
            raise ValueError("unsupported regional progress layout")
        progress = struct.unpack_from("<H", saved["block1"], at)[0]
        if progress not in VALID_PROGRESS:
            raise ValueError("unknown regional progress; preserve and refuse")
        research, utility = VALID_PROGRESS[progress]
        facts = SavedFacts(raw_progress=progress, research=research, utility=utility,
            founder_id=mapping["individual_id"], founder_recipe=record["recipe"], founder_location=area,
            founder_xp=None if founder is None else founder["experience"],
            founder_birth_date=None if founder is None else founder["birth_date"])
        lineage = digest({"individual": mapping["individual_id"], "native_ot": companion["trainer_id"],
                          "schema": "local-lineage-v1"})
        return SaveObservation(lineage_key=lineage, save_sha256=sha256(raw).hexdigest(),
            state_sha256=sha256(saved["block1"] + saved["block2"] + storage).hexdigest(),
            save_counter=saved["counter"], binding=self.binding, facts=facts)
