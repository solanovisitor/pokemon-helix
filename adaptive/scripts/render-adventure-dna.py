"""Export the saved v2 families as one offline, GBA-styled DNA learning lab.

This host viewer never writes game saves, genomes or accepted outputs. Images
are embedded but assigned only when the selected individual is displayed.
"""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from genetics.adventures import AdventureStore, validate_family
from genetics.battle_profiles import MOVE_NAMES_PT, STAT_NAMES_PT, TYPE_NAMES_PT, validate_battle_profile
from genetics.primers import VirtualGenome

MAX_FAMILY = 64
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 48 * 1024 * 1024


def _battle_packages(paths: list[Path]) -> dict:
    """Only display contracts retained in a verified native package."""
    if len(paths) > 8:
        raise ValueError("viewer admits up to eight explicitly selected battle packages")
    result = {}
    if paths:
        from genetics.individual_package import verify_individual_package
    for path in paths:
        path = Path(path)
        helix = json.loads((path / "manifest.json").read_bytes()).get("package_kind") == "helix-genesis-native-v1"
        if helix:
            from genetics.genesis_package import verify_genesis_package
            manifest = verify_genesis_package(path)
        else:
            manifest = verify_individual_package(path)
        for slot, mapping in enumerate(manifest["native_mapping"], 1):
            identity = mapping["individual_id"]
            profile_path = path / f"individuals/{identity}/battle.json" if helix else path / "profiles" / f"{identity}.json"
            profile = json.loads(profile_path.read_text())
            key = (manifest["adventure_id"], identity)
            value = {"profile": profile, "package_sha256": manifest["package_sha256"], "native_name": mapping["name"]}
            if helix:
                native_raw = (path / f"slot-{slot}/front.png").read_bytes()
                value["native_image"] = "data:image/png;base64," + base64.b64encode(native_raw).decode()
                value["native_image_sha256"] = __import__("hashlib").sha256(native_raw).hexdigest()
            if key in result and result[key] != value:
                raise ValueError("select only one retained battle revision per individual")
            result[key] = value
    return result


def build_payload(paths: list[Path], *, battle_packages: list[Path] | None = None) -> dict:
    if not 1 <= len(paths) <= 8:
        raise ValueError("viewer admits one to eight explicitly selected adventures")
    battles = _battle_packages(battle_packages or [])
    displayed_battles = set()
    adventures, image_budget = [], 0
    for index, path in enumerate(paths):
        store = AdventureStore.open(path)
        try:
            manifest = store.manifest
            values = store.list_individuals()
            if not 1 <= len(values) <= MAX_FAMILY:
                raise ValueError("viewer admits one to 64 retained individuals per adventure")
            validate_family(manifest, values)
            records = []
            for value in values:
                profile_record = store.accepted(value["id"], "profile")
                profile = json.loads(store.object_bytes(profile_record)) if profile_record else None
                battle_key = (manifest["adventure_id"], value["id"])
                battle = battles.get(battle_key)
                if battle is not None:
                    if profile is None:
                        raise ValueError("retained battle profile has no accepted expression")
                    validate_battle_profile(battle["profile"], individual=value, expression=profile,
                                           expression_sha256=profile_record["sha256"])
                    displayed_battles.add(battle_key)
                asset, image, role = None, None, None
                for candidate_role in ("front", "portrait", "source-art"):
                    candidate = store.accepted(value["id"], candidate_role)
                    if candidate:
                        asset, role = candidate, candidate_role
                        break
                art_status = "A imagem ainda está sendo preparada. Sua herança já está guardada."
                if asset:
                    raw = store.object_bytes(asset)
                    if len(raw) <= MAX_IMAGE_BYTES and image_budget + len(raw) <= MAX_TOTAL_IMAGE_BYTES:
                        image_budget += len(raw)
                        mime = "image/png" if raw.startswith(b"\x89PNG") else "image/jpeg" if raw.startswith(b"\xff\xd8") else "image/webp"
                        image = f"data:{mime};base64," + base64.b64encode(raw).decode()
                        art_status = "Imagem do jogo pronta." if role == "front" else "Ilustração pronta. A imagem de batalha ainda está em preparo."
                    else:
                        art_status = "Imagem guardada; ela é grande demais para aparecer neste laboratório."
                genotype = VirtualGenome.from_dict(value["genotype"])
                if battle and battle.get("native_image"):
                    image, role = battle["native_image"], "front"
                    art_status = "Imagem de batalha guardada no pacote preparado. Esta tela não lê o seu save."
                records.append({"individual": value, "alleles": [list(h) for h in genotype.haplotypes],
                                "profile": profile, "battle": battle, "image": image, "image_role": role, "image_status": art_status,
                                "image_sha256": battle["native_image_sha256"] if battle and battle.get("native_image") else asset["sha256"] if asset else None})
            story = store.retained_story()
            adventures.append({"id": manifest["adventure_id"], "title": story["title"] if story else f"Aventura {index + 1}",
                               "reference": manifest["reference"], "primers": manifest["primers"],
                               "records": records, "mutation_policy": manifest["mutation_policy"],
                               "creation_mode": manifest["creation_mode"], "genetic_schema": manifest["genetic_schema"]})
        finally:
            store.close()
    if displayed_battles != set(battles):
        raise ValueError("battle packages must belong to the selected retained families")
    return {"schema_version": 1, "adventures": adventures, "image_bytes_embedded": image_budget,
            "battle_labels": {"stats": STAT_NAMES_PT, "types": TYPE_NAMES_PT, "moves": MOVE_NAMES_PT},
            "scope": "offline_host_learning_viewer_read_only"}


def render(payload: dict) -> str:
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    return (ROOT / "scripts/adventure-dna.html").read_text().replace("/*__DATA__*/", data)


def selected_paths(path: Path) -> list[Path]:
    selected = json.loads(path.read_text())
    if not isinstance(selected, dict) or not selected or any(not isinstance(v, str) for v in selected.values()):
        raise ValueError("selected manifest must map adventure labels to local directories")
    return [Path(selected[key]) if Path(selected[key]).is_absolute() else ROOT / selected[key] for key in sorted(selected)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adventure", type=Path, action="append", help="Explicit saved adventure; may be repeated")
    parser.add_argument("--selected", type=Path, default=ROOT / "artifacts/adventures/selected.json")
    parser.add_argument("--battle-package", type=Path, action="append", help="Verified individual-combat package; may be repeated")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/adventures/dna-lab.html")
    args = parser.parse_args()
    paths = args.adventure or selected_paths(args.selected)
    payload = build_payload(paths, battle_packages=args.battle_package)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(payload))
    print(args.output.resolve())
    print(f"{len(paths)} adventures; {sum(len(a['records']) for a in payload['adventures'])} retained individuals; read-only offline lab")


if __name__ == "__main__":
    main()
