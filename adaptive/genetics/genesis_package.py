"""Portable reviewed laboratory content, separate from retained v1/v2 packages."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
from itertools import combinations

from genetics.adventures import AdventureStore, validate_family
from genetics.adventure_package import (ASSET_NAMES, ROOT, _check_record, _palette, _read,
    decoded_pixels, publish, sprite_diversity)
from genetics.battle_profiles import derive_battle_profile, native_battle_fields, validate_battle_profile
from genetics.expression import ExpressionBody
from genetics.primers import canonical, digest, hash_id
from genetics.roster import decode_png

PACKAGE_KIND = "helix-genesis-native-v1"
SUCCESSOR_KIND = "helix-genesis-native-v2"
ROLES = ("founder_one", "founder_two", "rival")
NAMES = ("NAUTIL", "FERRO", "REVA")
SPECIES = (1579, 1580, 1581)
SUCCESSOR_ROLES = (*ROLES, "later_child")
SUCCESSOR_NAMES = (*NAMES, "CORAL")
SUCCESSOR_SPECIES = (*SPECIES, 1582)
INTERPRETATION = "Model-mediated fictional expression; no fixed allele-to-color, score, morphology or battle-stat mapping."
GENESIS_INTERPRETATION = "Ancient sample provenance is not a living parent. Reconstruction awards no breeding XP. Synthetic trainer contribution is fictional and does not infer personal traits."


def _personality(identity: str) -> int:
    return int.from_bytes(sha256(canonical([PACKAGE_KIND, "personality", identity])).digest()[:4], "little") or 1


def _context(adventure: dict, person: dict, profiles: dict, acceptance: dict) -> dict:
    def inputs(identities):
        return [{"individual_id": identity, "profile": profiles[identity], "image_sha256": acceptance[identity]["source-art"]["sha256"]} for identity in identities]
    value = {"schema_version": 1, "adventure_id": adventure["adventure_id"], "individual": person,
        "reference": adventure["reference"], "primers": [next(p for p in adventure["primers"] if p["primer_id"] == item["primer_id"] and p["version"] == item["version"]) for item in person["primer_ancestry"]],
        "parents": inputs(person["parents"] or []), "interpretation": INTERPRETATION}
    if "genesis" in person:
        value["donors"] = inputs([person["genesis"]["donor_id"]])
        value["genesis_interpretation"] = GENESIS_INTERPRETATION
    return value


def _verify(manifest: dict, blobs: dict) -> None:
    def data(name):
        return json.loads(blobs[name])
    successor = manifest.get("package_kind") == SUCCESSOR_KIND
    capacity = 4 if successor else 3
    roles, names, species = (SUCCESSOR_ROLES, SUCCESSOR_NAMES, SUCCESSOR_SPECIES) if successor else (ROLES, NAMES, SPECIES)
    if (manifest.get("schema_version") != (2 if successor else 1) or manifest.get("package_kind") not in (PACKAGE_KIND, SUCCESSOR_KIND)
            or manifest.get("package_sha256") != digest({k: v for k, v in manifest.items() if k != "package_sha256"})
            or manifest.get("resident_capacity") != capacity or not isinstance(manifest.get("review_note"), str)
            or not 16 <= len(manifest["review_note"]) <= 4096):
        raise ValueError("unsupported or changed genesis package manifest")
    adventure, family, acceptance = (data(name) for name in ("adventure.json", "family.json", "acceptance.json"))
    if (adventure["adventure_id"] != manifest["adventure_id"] or adventure["creation_mode"] != manifest["creation_mode"]
            or adventure["creation_mode"] not in ("os_csprng", "deterministic_fixture") or not isinstance(family, list) or not 4 <= len(family) <= 64):
        raise ValueError("invalid genesis adventure identity/capacity")
    people = validate_family(adventure, family)
    if set(acceptance) != set(people):
        raise ValueError("incomplete retained genesis ancestry inventory")
    production = adventure["creation_mode"] == "os_csprng"
    profiles = {identity: data(f"individuals/{identity}/profile.json") for identity in people}
    required = {"adventure.json", "family.json", "acceptance.json", "icon-palette.pal"}
    for identity, person in people.items():
        stem = f"individuals/{identity}"
        required.update(f"{stem}/{name}" for name in ("profile.json", "source.png", "context.json", "battle.json"))
        records, profile = acceptance[identity], profiles[identity]
        if set(records) != {"profile", "source-art"}:
            raise ValueError("every retained donor/individual requires actual expression and art")
        _check_record(records["profile"], blobs[f"{stem}/profile.json"], "profile", production)
        _check_record(records["source-art"], blobs[f"{stem}/source.png"], "source-art", production)
        decode_png(blobs[f"{stem}/source.png"])
        expected_context = _context(adventure, person, profiles, acceptance)
        if data(f"{stem}/context.json") != expected_context:
            raise ValueError("genesis context must bind the actual ancient/donor and parental inputs")
        ExpressionBody.model_validate(profile["expression"])
        parents = person["parents"] or []
        if (profile["individual_id"] != identity or profile["adventure_id"] != adventure["adventure_id"]
                or profile["genome_sha256"] != person["genome_sha256"] or profile["context_sha256"] != digest(expected_context)
                or profile["provenance"] != records["profile"]["provenance"] or profile["provenance"]["context_sha256"] != digest(expected_context)
                or profile["parent_profile_sha256"] != [acceptance[p]["profile"]["sha256"] for p in parents]
                or profile["parent_image_sha256"] != [acceptance[p]["source-art"]["sha256"] for p in parents]
                or records["source-art"]["provenance"].get("profile_sha256") != records["profile"]["sha256"]):
            raise ValueError("genesis profile/source binding differs")
        validate_battle_profile(data(f"{stem}/battle.json"), individual=person, expression=profile, expression_sha256=records["profile"]["sha256"])
    mappings = manifest["native_mapping"]
    if not isinstance(mappings, list) or len(mappings) != capacity:
        raise ValueError("wrong compiled genesis resident capacity")
    if len({m["individual_id"] for m in mappings}) != capacity or len({m["personality"] for m in mappings}) != capacity:
        raise ValueError("native founder choices and rival require distinct permanent identities")
    icon_palette = _palette(blobs["icon-palette.pal"])
    if icon_palette != _palette((ROOT / "game/graphics/pokemon/icon_palettes/pal3.pal").read_bytes()):
        raise ValueError("compiled icon palette differs")
    closure = set()
    def include(identity):
        if identity in closure:
            return
        closure.add(identity)
        for ancestor in people[identity]["parents"] or []:
            include(ancestor)
        if "genesis" in people[identity]:
            include(people[identity]["genesis"]["donor_id"])
    for index, mapping in enumerate(mappings):
        identity = mapping["individual_id"]
        if identity not in people:
            raise ValueError("resident individual is missing")
        include(identity)
        person, records = people[identity], acceptance[identity]
        battle = data(f"individuals/{identity}/battle.json")
        if (mapping["role"] != roles[index] or mapping["name"] != names[index] or mapping["species"] != species[index]
                or mapping["personality"] != _personality(identity) or mapping["genome_sha256"] != person["genome_sha256"]
                or mapping["expression_sha256"] != records["profile"]["sha256"] or mapping["source_sha256"] != records["source-art"]["sha256"]
                or mapping["battle_profile_sha256"] != battle["profile_sha256"] or mapping["battle_fields"] != native_battle_fields(battle)):
            raise ValueError("native mapping is not bound to its exact retained individual")
        if (index < 2 and ("genesis" not in person or person["parents"] is not None)) or (index == 2 and "genesis" in person):
            raise ValueError("two ancient reconstructions and one separate living rival required")
        if index == 3 and ("genesis" in person or person["parents"] != [mappings[0]["individual_id"], mappings[2]["individual_id"]]):
            raise ValueError("CORAL must retain the accepted ordered NAUTIL and REVA parents")
        stem = f"slot-{index + 1}"
        required.update(f"{stem}/{name}" for name in (*ASSET_NAMES, "conversion.json"))
        conversion = data(f"{stem}/conversion.json")
        if conversion["source_sha256"] != mapping["source_sha256"] or conversion["icon_palette_index"] != 3 or set(conversion["files"]) != set(ASSET_NAMES):
            raise ValueError("conversion must bind the actual source and compiled palette")
        front_palette = None
        for name in ASSET_NAMES:
            raw = blobs[f"{stem}/{name}"]
            if sha256(raw).hexdigest() != conversion["files"][name]:
                raise ValueError("converted bytes differ from review")
            if name == "normal.pal":
                if _palette(raw) != front_palette:
                    raise ValueError("normal palette differs from native sprites")
                continue
            role = name[:-4]
            pixels = decoded_pixels(raw, role)
            if sha256(pixels).hexdigest() != mapping["pixels_sha256"][role]:
                raise ValueError("decoded native pixels differ")
            _, _, _, _, chunks, _ = decode_png(raw)
            colors = chunks[b"PLTE"]
            if role == "front":
                front_palette = colors
            elif role == "back" and colors != front_palette:
                raise ValueError("front/back palettes differ")
            elif role == "icon" and colors != icon_palette:
                raise ValueError("native icon must use palette 3")
    if closure != set(people):
        raise ValueError("package must retain exactly the complete resident ancestry")
    diversity = {}
    for a, b in combinations(range(1, capacity + 1), 2):
        for role in ("front", "back", "icon"):
            value = sprite_diversity(blobs[f"slot-{a}/{role}.png"], blobs[f"slot-{b}/{role}.png"], role)
            if value["exact_duplicate"]:
                raise ValueError("founder choices and rival need distinct decoded artwork")
            diversity[f"{a}-{b}-{role}"] = value
    if successor:
        required.update(("predecessor.json", "ledger.json"))
        _verify_predecessor(manifest, blobs, people, acceptance)
        _verify_birth(manifest, data("ledger.json"), people, adventure, acceptance)
    if diversity != manifest["diversity"] or set(blobs) != required:
        raise ValueError("genesis package inventory/diversity differs")


def _verify_predecessor(manifest, blobs, people, acceptance):
    """Reconstruct and verify every original byte; migration never relabels content."""
    predecessor = json.loads(blobs["predecessor.json"])
    if (predecessor.get("package_kind") != PACKAGE_KIND
            or manifest.get("predecessor_sha256") != predecessor.get("package_sha256")
            or manifest["native_mapping"][:3] != predecessor.get("native_mapping")
            or manifest["adventure_id"] != predecessor.get("adventure_id")):
        raise ValueError("successor predecessor mapping/identity differs")
    old_ids = {name.split("/")[1] for name in predecessor["files"] if name.startswith("individuals/")}
    if not old_ids <= set(people):
        raise ValueError("successor dropped predecessor individuals")
    old_blobs = {}
    for name, checksum in predecessor["files"].items():
        if name == "family.json":
            raw = canonical(sorted((people[i] for i in old_ids), key=lambda p: p["id"]))
        elif name == "acceptance.json":
            raw = canonical({i: acceptance[i] for i in old_ids})
        else:
            raw = blobs[name]
        if sha256(raw).hexdigest() != checksum:
            raise ValueError("successor changed retained predecessor content")
        old_blobs[name] = raw
    _verify(predecessor, old_blobs)


def _verify_birth(manifest, ledger, people, adventure, acceptance):
    from genetics.progression_ledger import validate_manifest
    validate_manifest(ledger)
    if ledger["adventure_id"] != manifest["adventure_id"] or ledger["encounters"] or len(ledger["birth_events"]) != 1:
        raise ValueError("successor requires exactly one prepared birth event")
    birth = ledger["birth_events"][0]
    child = people[manifest["native_mapping"][3]["individual_id"]]
    if (birth["status"] != "prepared" or birth["receipt"] is not None
            or birth["child_individual_id"] != child["id"] or birth["birth_intent"] != child["intent_id"]
            or [p["individual_id"] for p in birth["parents"]] != child["parents"]):
        raise ValueError("successor birth is consumed or differs from the accepted family")
    def binding(identity):
        return {"individual_id": identity, "individual_sha256": digest(people[identity]),
                "genome_sha256": people[identity]["genome_sha256"], "primer_ancestry": people[identity]["primer_ancestry"],
                "reference_sha256": digest(adventure["reference"]),
                "expression_sha256": acceptance[identity]["profile"]["sha256"],
                "source_art_sha256": acceptance[identity]["source-art"]["sha256"]}
    if birth["child_binding"] != binding(child["id"]) or any(p["binding"] != binding(p["individual_id"]) for p in birth["parents"]):
        raise ValueError("successor birth genome, expression or artwork binding differs")


def verify_genesis_package(directory: str | Path) -> dict:
    directory = Path(directory)
    try:
        manifest = json.loads(_read(directory / "manifest.json"))
        blobs = {}
        for name, checksum in manifest["files"].items():
            if not re.fullmatch(r"[a-z0-9_-]+(?:/[a-z0-9_.-]+)*\.[a-z0-9]+", name) or ".." in name:
                raise ValueError("invalid retained package path")
            if any((directory / parent).is_symlink() for parent in Path(name).parents):
                raise ValueError("linked package directories are unsupported")
            blobs[name] = _read(directory / name)
            if sha256(blobs[name]).hexdigest() != hash_id(checksum):
                raise ValueError("retained package bytes changed")
        present = {p.relative_to(directory).as_posix() for p in directory.rglob("*")
                   if (p.is_file() or p.is_symlink()) and p.relative_to(directory).parts[0] != "build"}
        if present != set(blobs) | {"manifest.json"}:
            raise ValueError("unlisted or missing genesis package content")
        if sum(map(len, blobs.values())) > 128 * 1024 * 1024:
            raise ValueError("genesis package exceeds bounded content budget")
        _verify(manifest, blobs)
        return manifest
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError, StopIteration) as error:
        raise ValueError("incomplete or malformed genesis package") from error


def export_genesis_package(store: AdventureStore, directory: str | Path, *, selected: dict, art_directories: dict, review_note: str,
                           predecessor: str | Path | None = None, ledger: dict | None = None) -> dict:
    successor = predecessor is not None
    roles, names, species = (SUCCESSOR_ROLES, SUCCESSOR_NAMES, SUCCESSOR_SPECIES) if successor else (ROLES, NAMES, SPECIES)
    if set(selected) != set(roles) or set(art_directories) != set(roles):
        raise ValueError("select exactly two founders and the rival")
    previous = verify_genesis_package(predecessor) if successor else None
    if successor and (previous["package_kind"] != PACKAGE_KIND or ledger is None):
        raise ValueError("successor requires its explicit v1 predecessor and prepared ledger")
    people = {}
    def include(identity):
        if identity in people:
            return
        person = store.individual(identity)
        people[identity] = person
        for ancestor in person["parents"] or []:
            include(ancestor)
        if "genesis" in person:
            include(person["genesis"]["donor_id"])
    for identity in selected.values():
        include(identity)
    blobs = {"adventure.json": canonical(store.manifest), "family.json": canonical(sorted(people.values(), key=lambda v: v["id"])),
             "icon-palette.pal": (ROOT / "game/graphics/pokemon/icon_palettes/pal3.pal").read_bytes()}
    acceptance, battles = {}, {}
    for identity, person in people.items():
        records = {role: store.accepted(identity, role) for role in ("profile", "source-art")}
        if any(value is None for value in records.values()):
            raise ValueError("every retained individual requires accepted actual expression and art")
        acceptance[identity] = records
        stem = f"individuals/{identity}"
        blobs[f"{stem}/profile.json"] = store.object_bytes(records["profile"])
        blobs[f"{stem}/source.png"] = store.object_bytes(records["source-art"])
        blobs[f"{stem}/context.json"] = canonical(store.generation_context(identity))
        battles[identity] = derive_battle_profile(person, json.loads(blobs[f"{stem}/profile.json"]), expression_sha256=records["profile"]["sha256"])
        blobs[f"{stem}/battle.json"] = canonical(battles[identity])
    blobs["acceptance.json"] = canonical(acceptance)
    mappings = []
    for index, role in enumerate(roles):
        identity = selected[role]
        for name in (*ASSET_NAMES, "conversion.json"):
            blobs[f"slot-{index + 1}/{name}"] = _read(Path(art_directories[role]) / name)
        mappings.append({"role": role, "name": names[index], "species": species[index], "individual_id": identity,
            "personality": _personality(identity), "genome_sha256": people[identity]["genome_sha256"],
            "expression_sha256": acceptance[identity]["profile"]["sha256"], "source_sha256": acceptance[identity]["source-art"]["sha256"],
            "battle_profile_sha256": battles[identity]["profile_sha256"], "battle_fields": native_battle_fields(battles[identity]),
            "pixels_sha256": {part: sha256(decoded_pixels(blobs[f"slot-{index + 1}/{part}.png"], part)).hexdigest() for part in ("front", "back", "icon")}})
    diversity = {f"{a}-{b}-{part}": sprite_diversity(blobs[f"slot-{a}/{part}.png"], blobs[f"slot-{b}/{part}.png"], part)
                 for a, b in combinations(range(1, len(roles) + 1), 2) for part in ("front", "back", "icon")}
    if successor:
        blobs["predecessor.json"] = canonical(previous)
        blobs["ledger.json"] = canonical(ledger)
    manifest = {"schema_version": 2 if successor else 1, "package_kind": SUCCESSOR_KIND if successor else PACKAGE_KIND, "adventure_id": store.manifest["adventure_id"],
        "creation_mode": store.manifest["creation_mode"], "resident_capacity": len(roles), "native_mapping": mappings,
        "review_note": review_note, "diversity": diversity, "files": {name: sha256(raw).hexdigest() for name, raw in sorted(blobs.items())}}
    if successor:
        manifest["predecessor_sha256"] = previous["package_sha256"]
    manifest["package_sha256"] = digest(manifest)
    _verify(manifest, blobs)
    directory = Path(directory)
    for name, raw in blobs.items():
        publish(directory / name, raw)
    publish(directory / "manifest.json", canonical(manifest) + b"\n")
    return verify_genesis_package(directory)


def content_header(manifest: dict, package: str | Path | None = None) -> bytes:
    """C macros from a verified manifest; no JSON or model text is executed."""
    if manifest.get("package_kind") not in (PACKAGE_KIND, SUCCESSOR_KIND) or manifest.get("package_sha256") != digest({k: v for k, v in manifest.items() if k != "package_sha256"}):
        raise ValueError("verify a genesis manifest before C export")
    if package is not None and verify_genesis_package(package) != manifest:
        raise ValueError("header manifest differs from retained package")
    def raw(checksum):
        return "{" + ", ".join("0x" + checksum[i:i + 2] for i in range(0, len(hash_id(checksum)), 2)) + "}"
    mappings = manifest["native_mapping"]
    successor = manifest["package_kind"] == SUCCESSOR_KIND
    if successor and package is None:
        raise ValueError("successor header requires the retained package and prepared birth ledger")
    birth = json.loads((Path(package) / "ledger.json").read_bytes())["birth_events"][0] if successor else None
    fields = []
    for mapping in mappings:
        value = mapping["battle_fields"]
        # Bound even when called without loading files; full derivation is in verify.
        if (len(value["base_stats"]) != 6 or any(type(v) is not int or not 40 <= v <= 90 for v in value["base_stats"])
                or len(value["types"]) != 2 or any(not re.fullmatch(r"TYPE_(WATER|NORMAL|ICE|PSYCHIC)", v) for v in value["types"])
                or len(value["moves"]) != 4 or any(not re.fullmatch(r"MOVE_(TACKLE|WATER_GUN|QUICK_ATTACK|CONFUSION|SWIFT|GROWL|HARDEN)", v) for v in value["moves"])):
            raise ValueError("unsupported native battle fields")
        fields.append("{{" + ", ".join(map(str, value["base_stats"])) + "}, {" + ", ".join(value["types"]) + "}, {" + ", ".join(value["moves"]) + "}}")
    return "\n".join([
        "// Generated from an independently verified immutable Helix package.",
        "#ifndef GUARD_HELIX_GENESIS_CONTENT_H", "#define GUARD_HELIX_GENESIS_CONTENT_H", "#define HELIX_GENESIS_ENABLED 1",
        "#define HELIX_GENESIS_RESIDENT_COUNT " + str(len(mappings)),
        "#define HELIX_GENESIS_HAS_PREDECESSOR " + str(int(successor)),
        "#define HELIX_GENESIS_PREDECESSOR_BYTES " + raw(manifest["predecessor_sha256"] if successor else "00" * 32),
        "#define HELIX_CROSS_ENABLED " + str(int(successor)),
        "#define HELIX_CROSS_BREEDING_XP 125",
        "#define HELIX_CROSS_RIVAL_INITIAL_XP 125",
        "#define HELIX_CROSS_EVENT_IDS {" + ", ".join(raw(v) for v in ([birth["event_id"], *[p["reward_key"] for p in birth["parents"]]] if birth else ["00" * 32] * 3)) + "}",
        "#define HELIX_GENESIS_PACKAGE_BYTES " + raw(manifest["package_sha256"]),
        "#define HELIX_GENESIS_IDS {" + ", ".join(raw(m["individual_id"]) for m in mappings) + "}",
        "#define HELIX_GENESIS_PERSONALITIES {" + ", ".join(f"0x{m['personality']:08X}" for m in mappings) + "}",
        '#define HELIX_GENESIS_NAMES {' + ", ".join('_("' + m["name"] + '")' for m in mappings) + '}',
        "#define HELIX_GENESIS_PROFILES {" + ", ".join(fields) + "}",
        "#define HELIX_GENESIS_PROFILE_HASHES {" + ", ".join(raw(m["battle_profile_sha256"]) for m in mappings) + "}",
        "#endif", ""]).encode("ascii")
