"""Read-only ROM observation -> explicit host breeding selection.

A local snapshot is user-selected observation, not cryptographic emulator
attestation. Every available raw record, checksum, deployment fingerprint and
native identity must agree before the host queue can inherit a new genome.
"""
from __future__ import annotations

from hashlib import sha256
import re
import struct
import zlib

from genetics.breeding import BreedingError, BreedingStore, _publish, canonical, digest
from genetics.edits import EditStore

TRUST = "user_selected_local_observation_not_cryptographic_emulator_attestation"


def _uint(value: object, maximum: int = 0xffffffff) -> bool:
    return type(value) is int and 0 <= value <= maximum


def _hex(value: object, length: int) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{%d}" % length, value) is not None


def seal_deployment(data: dict) -> dict:
    """Bind a deployment's reviewed asset/identity mapping to the compiled CRC."""
    if not isinstance(data, dict) or "manifest_crc32" in data:
        raise BreedingError("seal a deployment dictionary without an existing manifest CRC")
    sealed = {**data, "manifest_crc32": zlib.crc32(canonical(data))}
    validate_deployment(sealed)
    return sealed


def validate_deployment(value: dict) -> None:
    required = {"schema_version", "manifest_crc32", "roster_descriptor", "child", "original", "artifacts"}
    if (not isinstance(value, dict) or set(value) != required or type(value["schema_version"]) is not int
            or value["schema_version"] != 1 or not _uint(value["manifest_crc32"])
            or value["manifest_crc32"] != zlib.crc32(canonical({k: v for k, v in value.items() if k != "manifest_crc32"}))):
        raise BreedingError("deployment schema or manifest CRC is invalid")
    descriptor = value["roster_descriptor"]
    if (not isinstance(descriptor, list) or len(descriptor) != 8 or any(not _uint(n) for n in descriptor)
            or not 1 <= descriptor[0] <= 2047 or not 1 <= descriptor[1] <= 2047
            or descriptor[0] == descriptor[1] or any(n > 15 for n in descriptor[3:6])
            or descriptor[5:] != [8, 3, 7]):
        raise BreedingError("deployment requires the supported compiled roster descriptor")
    child, original, artifacts = value["child"], value["original"], value["artifacts"]
    if (not isinstance(child, dict) or set(child) != {"individual_id", "parents", "genotype_hex", "somatic_revision_id", "germline_revision_id"}
            or not _hex(child["individual_id"], 24) or not _hex(child["genotype_hex"], 32)
            or not isinstance(child["parents"], list) or len(child["parents"]) != 2
            or any(not _hex(parent, 24) for parent in child["parents"]) or len(set(child["parents"])) != 2
            or any(not _hex(child[key], 64) for key in ("somatic_revision_id", "germline_revision_id"))
            or child["somatic_revision_id"] == child["germline_revision_id"]):
        raise BreedingError("deployment child identity and explicit revision mapping are required")
    if (not isinstance(original, dict) or set(original) != {"individual_id", "genotype_hex", "art_sha256", "payload_crc32", "species", "personality"}
            or not _hex(original["individual_id"], 24) or not _hex(original["genotype_hex"], 32)
            or not _hex(original["art_sha256"], 64) or not _uint(original["payload_crc32"])
            or not _uint(original["personality"]) or not _uint(original["species"], 2047) or not original["species"]
            or original["individual_id"] == child["individual_id"] or original["species"] in descriptor[:2]
            or original["personality"] == descriptor[2]):
        raise BreedingError("deployment original identity is invalid or collides with the child")
    if (not isinstance(artifacts, dict)
            or set(artifacts) != {"base_package_sha256", "edited_package_sha256", "base_profile_id", "edited_profile_id"}
            or any(not _hex(checksum, 64) for checksum in artifacts.values())):
        raise BreedingError("deployment must bind reviewed packages and expression profiles")


def resolve_snapshot(snapshot: dict, deployment: dict) -> dict:
    """Validate bytes and native identity; return only the explicit selected revision."""
    validate_deployment(deployment)
    if not isinstance(snapshot, dict) or not _uint(snapshot.get("frame"), 2**53 - 1):
        raise BreedingError("a direct bounded emulator state snapshot with its frame is required")
    roster, companion, individual = (snapshot.get(key) for key in ("roster", "companion", "individual"))
    if (not isinstance(roster, dict) or not isinstance(companion, dict) or not isinstance(individual, dict)
            or roster.get("valid") is not True or individual.get("valid") is not True
            or roster.get("descriptor") != deployment["roster_descriptor"]
            or roster.get("expected_manifest_crc") != deployment["manifest_crc32"]
            or not _hex(roster.get("raw"), 56) or not _hex(roster.get("original_raw"), 152)):
        raise BreedingError("snapshot is incomplete or disagrees with its compiled deployment")
    raw = bytes.fromhex(roster["raw"])
    magic, version, flags, phenotype, genotype, original_days, days, manifest, reserved, crc = struct.unpack("<IBBBBHHI8sI", raw)
    if (magic != 0x31525541 or version != 1 or flags != 1 or not 0 <= genotype <= phenotype <= 1
            or manifest != deployment["manifest_crc32"] or reserved != bytes(8) or crc != zlib.crc32(raw[:24])):
        raise BreedingError("child must be issued with a valid roster extension, revision and CRC")
    decoded = {"legacy": False, "issued": True, "phenotype_revision": phenotype, "genotype_revision": genotype,
               "original_days": original_days, "child_days": days, "manifest_crc": manifest}
    if any(type(roster.get(key)) is not type(value) or roster.get(key) != value for key, value in decoded.items()):
        raise BreedingError("snapshot roster fields disagree with the raw extension")
    if days < 7:
        raise BreedingError("the selected child must be mature: at least seven saved simulated days")
    original = deployment["original"]
    raw_original = bytes.fromhex(roster["original_raw"])
    magic, version, flags, identity, genome, art, payload_crc, crc = struct.unpack("<IHH12s16s32sII", raw_original)
    if (magic != 0x31495541 or version != 1 or flags != 3 or crc != zlib.crc32(raw_original[:72])
            or identity.hex() != original["individual_id"] or genome.hex() != original["genotype_hex"]
            or art.hex() != original["art_sha256"] or payload_crc != original["payload_crc32"]):
        raise BreedingError("original 76-byte individual identity, art or checksum changed")
    expected_original = {"individual_id": identity.hex(), "genome": genome.hex(), "asset_sha256": art.hex(),
                         "capsule_crc": payload_crc, "metadata_crc": crc}
    if any(individual.get(key) != value for key, value in expected_original.items()):
        raise BreedingError("snapshot original identity disagrees with its raw record")
    natives = []
    for area, maximum in (("party", 6), ("boxed", 420)):
        entries = companion.get(area)
        if not isinstance(entries, list) or len(entries) > maximum:
            raise BreedingError("complete bounded party and PC snapshots are required")
        occupied = set()
        for mon in entries:
            if (not isinstance(mon, dict) or not _uint(mon.get("species"), 2047) or not mon["species"]
                    or not _uint(mon.get("personality")) or not _uint(mon.get("ot_id"))
                    or not _uint(mon.get("slot"), 5 if area == "party" else 29)
                    or (mon.get("box") != -1 if area == "party" else not _uint(mon.get("box"), 13))):
                raise BreedingError("invalid native party or box identity/position")
            position = (mon["box"], mon["slot"])
            if position in occupied:
                raise BreedingError("duplicate native storage position")
            occupied.add(position)
            natives.append((area, mon))
    descriptor = deployment["roster_descriptor"]
    originals = [mon for _, mon in natives if mon["species"] == original["species"] or mon["personality"] == original["personality"]]
    children = [(area, mon) for area, mon in natives if mon["species"] in descriptor[:2] or mon["personality"] == descriptor[2]]
    if (len(originals) != 1 or originals[0]["species"] != original["species"]
            or originals[0]["personality"] != original["personality"] or originals[0].get("checksum_valid") is not True
            or len(children) != 1):
        raise BreedingError("exactly one original and one child native identity are required")
    area, child = children[0]
    if (child["species"] != descriptor[phenotype] or child["personality"] != descriptor[2]
            or child["ot_id"] != originals[0]["ot_id"] or child.get("checksum_valid") is not True
            or child.get("is_egg", False) is not False or child.get("is_bad_egg", False) is not False):
        raise BreedingError("native child species, personality, trainer or checksum disagrees with its revision")
    scope = "germline" if genotype else "somatic" if phenotype else "original"
    revision = deployment["child"].get(scope + "_revision_id") if scope != "original" else None
    return {"individual_id": deployment["child"]["individual_id"], "revision_id": revision, "scope": scope,
            "child_days": days, "location": area, "native_personality": child["personality"],
            "native_ot_id": child["ot_id"], "trust": TRUST}


def enqueue_snapshot(store: BreedingStore, snapshot: dict, deployment: dict, *, mate_id: str, seed: int, request_key: str) -> dict:
    """Validate first, then enqueue locally; never writes emulator memory or saves."""
    selected = resolve_snapshot(snapshot, deployment)
    with store._transaction() as db:
        base = store._load(db, selected["individual_id"], ready=True)
        store._load(db, mate_id, ready=True)
        child = base["context"]["individual"]
        if (mate_id == child["id"] or child["genotype"]["packed_hex"] != deployment["child"]["genotype_hex"]
                or child["parents"] != deployment["child"]["parents"]
                or base["profile"].profile_id != deployment["artifacts"]["base_profile_id"]):
            raise BreedingError("registered parent genome, pedigree or expression disagrees with the deployment")
    if selected["revision_id"]:
        revision = EditStore(store).completed(selected["revision_id"])
        preview = revision["virtual_edit"]
        if (preview["individual_id"] != child["id"] or preview["scope"] != selected["scope"]
                or preview["base_context_sha256"] != digest(base["context"])
                or revision["profile"]["profile_id"] != deployment["artifacts"]["edited_profile_id"]):
            raise BreedingError("registered edit revision is not the compiled revision of this parent")
    observation = {"schema_version": 1, "kind": "rom_roster_snapshot", "trust": TRUST,
                   "snapshot": snapshot, "deployment": deployment, "selection": selected}
    observation_hash = digest(observation)
    # Object publication precedes queue commit; interrupted calls can reuse it.
    _publish(store.directory / "observations" / (observation_hash + ".json"), canonical(observation))
    status = store.enqueue(request_key, [child["id"], mate_id], seed=seed,
                           parent_revisions=[selected["revision_id"], None], observation_sha256=observation_hash)
    return {"selection": selected, "observation_sha256": observation_hash, "breeding": status}


# A separate binding preserves the legacy decoder and all of its 104 save bytes.
ADVENTURE_MAGIC = 0xAD71
ADVENTURE_NATIVE_SPECIES = (1576, 1577)


def decode_adventure_binding(raw_hex: str, descriptor: list, ids: list) -> dict:
    """Decode native package evidence without trusting Lua's derived booleans.

    The descriptor and IDs must come from the retained matching ROM. This is a
    user-selected local observation, not an authenticity proof for a ROM or save.
    """
    if (not _hex(raw_hex, 80) or not isinstance(descriptor, list) or len(descriptor) != 8
            or any(not _uint(n) for n in descriptor) or descriptor[0] not in (0, 1)
            or descriptor[1] != 1 or descriptor[3] != 2
            or (descriptor[4], descriptor[6]) != ADVENTURE_NATIVE_SPECIES
            or descriptor[5] == descriptor[7]
            or any(n in (0xdeb3e252, 0x5d3249ec) for n in (descriptor[5], descriptor[7]))
            or not isinstance(ids, list) or len(ids) != 4 or any(not _hex(n, 64) for n in ids)):
        raise BreedingError("adventure snapshot requires the bounded native descriptor and all four full IDs")
    enabled = descriptor[0] == 1
    if (enabled and (descriptor[2] not in (1, 2) or ids[2] == ids[3] or any(n == "0" * 64 for n in ids))
            or not enabled and (descriptor[2] != 0 or any(n != "0" * 64 for n in ids))):
        raise BreedingError("adventure content IDs or compiled variant are invalid")
    raw = bytes.fromhex(raw_hex)
    magic, version_flags, package_hash, checksum = struct.unpack("<HH32sI", raw)
    if raw == bytes(40):
        state = "unbound" if enabled else "disabled"
    elif (enabled and magic == ADVENTURE_MAGIC and version_flags == 0x0103
          and package_hash.hex() == ids[1] and checksum == zlib.crc32(raw[:36])):
        state = "bound"
    else:
        state = "invalid"
    return {"state": state, "enabled": enabled, "variant": descriptor[2],
            "adventure_id": ids[0], "package_sha256": ids[1],
            "individual_ids": ids[2:], "issued": [True, True] if state == "bound" else [False, False],
            "native_species": [descriptor[4], descriptor[6]],
            "native_personalities": [descriptor[5], descriptor[7]], "raw": raw_hex}


def resolve_adventure_snapshot(snapshot: dict, *, expected_package_sha256: str) -> dict:
    """Resolve full identity from a bound package plus validated native mapping.

    Supply the SHA-256 of the independently retained accepted package. Missing,
    boxed, or released issued identities remain listed; they are never reissued.
    """
    if not _hex(expected_package_sha256, 64) or not isinstance(snapshot, dict):
        raise BreedingError("an independently retained expected package SHA256 is required")
    adventure, companion = snapshot.get("adventure"), snapshot.get("companion")
    if not isinstance(adventure, dict) or not isinstance(companion, dict):
        raise BreedingError("adventure and complete native storage observations are required")
    binding = decode_adventure_binding(adventure.get("raw"), adventure.get("descriptor"), adventure.get("ids"))
    if binding["state"] != "bound" or binding["package_sha256"] != expected_package_sha256:
        raise BreedingError("save is not bound to the independently selected immutable package")
    # Lua's snapshot exports the trainer ID directly from SaveBlock2, not merely
    # whichever Pokemon happened to occur first in the party.
    trainer_id = companion.get("trainer_id")
    if not _uint(trainer_id):
        raise BreedingError("native save trainer identity is required")
    individuals = [{"individual_id": identity, "species": species, "personality": personality,
                    "location": "missing", "issued": True}
                   for identity, species, personality in zip(binding["individual_ids"], binding["native_species"],
                                                             binding["native_personalities"], strict=True)]
    for area, maximum in (("party", 6), ("boxed", 420)):
        entries = companion.get(area)
        if not isinstance(entries, list) or len(entries) > maximum:
            raise BreedingError("complete bounded party and PC snapshots are required")
        positions = set()
        for mon in entries:
            if (not isinstance(mon, dict) or not _uint(mon.get("species"), 2047) or not mon["species"]
                    or not _uint(mon.get("personality")) or not _uint(mon.get("ot_id"))
                    or not _uint(mon.get("slot"), 5 if area == "party" else 29)
                    or (mon.get("box") != -1 if area == "party" else not _uint(mon.get("box"), 13))):
                raise BreedingError("invalid native party or PC identity/position")
            position = (mon["box"], mon["slot"])
            if position in positions:
                raise BreedingError("duplicate native storage position")
            positions.add(position)
            candidates = [entry for entry in individuals if mon["species"] == entry["species"]
                          or mon["personality"] == entry["personality"]]
            if not candidates:
                continue
            if len(candidates) != 1:
                raise BreedingError("native species/personality mapping is contradictory")
            target = candidates[0]
            if (target["location"] != "missing" or mon["species"] != target["species"]
                    or mon["personality"] != target["personality"] or mon["ot_id"] != trainer_id
                    or mon.get("checksum_valid") is not True or mon.get("is_egg") is not False
                    or mon.get("is_bad_egg") is not False):
                raise BreedingError("duplicate, corrupt, egg, or incompatible adventure native identity")
            target.update(location=area, box=mon["box"], slot=mon["slot"])
    return {**binding, "individuals": individuals, "trainer_id": trainer_id, "trust": TRUST}
