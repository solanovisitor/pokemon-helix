"""Immutable public character traits, independent of role and player state.

The seed belongs to a world character definition. It is never inferred from a
player, save, conversation or occupation. Profiles shape expression only.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from game_agents.public_lore import validate_public_value
from genetics.adventure_package import publish

SCHEMA = "helix-npc-personality-v1"
CATALOG_SCHEMA = "helix-npc-personality-catalog-v1"
MAX_DRAWS = 32
MAX_CATALOG_BYTES = 32768
NPC_IDS = ("ada", "geneticist", "ivo", "mira", "nursery", "reception")
PUBLIC_NAMES = MappingProxyType({"ada": "Ada", "geneticist": "Geneticist", "ivo": "Ivo",
                                "mira": "Mira", "nursery": "Nursery", "reception": "Reception"})
QUIRKS = MappingProxyType({
    "small_patterns": ("Notices small everyday patterns.", "Nota pequenos padroes do dia a dia."),
    "tidy_comparisons": ("Likes tidy comparisons.", "Gosta de comparacoes organizadas."),
    "thoughtful_pause": ("Pauses briefly before answering.", "Faz uma pausa antes de responder."),
    "weather_sayings": ("Enjoys ordinary weather sayings.", "Gosta de ditados sobre o tempo."),
    "counted_examples": ("Counts examples on their fingers.", "Conta exemplos nos dedos."),
    "everyday_analogies": ("Enjoys simple everyday analogies.", "Gosta de analogias do dia a dia."),
})
HUMORS = ("understated", "lighthearted", "matter_of_fact")
STYLES = ("concise", "reflective", "animated", "measured")
Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,79}$")]
Seed = Annotated[int, Field(ge=0, le=2**64 - 1)]
Level = Annotated[int, Field(ge=1, le=5)]


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")

def _hash(value) -> str:
    return sha256(_canonical(value)).hexdigest()


class PersonalityError(ValueError):
    """Fixed public failure; no rejected data is reflected."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True,
                              hide_input_in_errors=True, revalidate_instances="always")


class IntrinsicTraits(Strict):
    warmth: Level
    curiosity: Level
    patience: Level
    caution: Level
    sociability: Level


def _draw(world_id: str, npc_id: str, seed: int, draw_index: int) -> dict:
    """Versioned SHA-256 draws: no process RNG, role logic or mutable defaults."""
    root = _canonical([SCHEMA, world_id, npc_id, seed, draw_index])
    counter = 0
    def pick(count):
        nonlocal counter
        # Rejection sampling keeps each allowed value equally likely.
        for _ in range(256):
            block = sha256(root + b"/" + str(counter).encode("ascii")).digest()
            counter += 1
            value = int.from_bytes(block, "big")
            ceiling = 2**256 - 2**256 % count
            if value < ceiling:
                return value % count
        raise PersonalityError("Personality definition unavailable.")
    return {"traits": {name: pick(5) + 1 for name in
                       ("warmth", "curiosity", "patience", "caution", "sociability")},
            "humor": HUMORS[pick(len(HUMORS))], "speech_style": STYLES[pick(len(STYLES))],
            "safe_quirk": tuple(QUIRKS)[pick(len(QUIRKS))]}


class PersonalityDefinition(Strict):
    schema_version: Literal["helix-npc-personality-v1"] = SCHEMA
    world_id: Id
    npc_id: Literal["ivo", "reception", "geneticist", "nursery", "mira", "ada"]
    public_name: str
    definition_seed: Seed
    draw_index: Annotated[int, Field(ge=0, lt=MAX_DRAWS)]
    traits: IntrinsicTraits
    humor: Literal["understated", "lighthearted", "matter_of_fact"]
    speech_style: Literal["concise", "reflective", "animated", "measured"]
    safe_quirk: Literal["small_patterns", "tidy_comparisons", "thoughtful_pause",
                        "weather_sayings", "counted_examples", "everyday_analogies"]

    @model_validator(mode="after")
    def exact_definition(self):
        intrinsic = self.model_dump(include={"traits", "humor", "speech_style", "safe_quirk"})
        if self.public_name != PUBLIC_NAMES[self.npc_id] or intrinsic != _draw(
                self.world_id, self.npc_id, self.definition_seed, self.draw_index):
            raise PersonalityError("Personality definition unavailable.")
        validate_public_value(self.model_dump(mode="json"))
        return self

    @property
    def profile_sha256(self) -> str:
        return _hash(self.model_dump(mode="json"))


def _profiles(world_id: str, seed: int) -> tuple[PersonalityDefinition, ...]:
    profiles, admitted = [], set()
    for npc_id in NPC_IDS:
        for draw_index in range(MAX_DRAWS):
            values = _draw(world_id, npc_id, seed, draw_index)
            intrinsic = _hash(values)
            if intrinsic in admitted:
                continue
            profiles.append(PersonalityDefinition(world_id=world_id, npc_id=npc_id,
                public_name=PUBLIC_NAMES[npc_id], definition_seed=seed, draw_index=draw_index, **values))
            admitted.add(intrinsic)
            break
        else:
            raise PersonalityError("Distinct personality capacity exhausted.")
    return tuple(profiles)


class PersonalityCatalog(Strict):
    schema_version: Literal["helix-npc-personality-catalog-v1"] = CATALOG_SCHEMA
    world_id: Id
    definition_seed: Seed
    profiles: tuple[PersonalityDefinition, ...] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def exact_catalog(self):
        if self.profiles != _profiles(self.world_id, self.definition_seed):
            raise PersonalityError("Personality catalog unavailable.")
        return self

    @property
    def catalog_sha256(self) -> str:
        return _hash(self.model_dump(mode="json"))

    def select(self, npc_id: str) -> PersonalityDefinition:
        for profile in self.profiles:
            if profile.npc_id == npc_id:
                return profile
        raise PersonalityError("Unknown personality identifier.")

    @classmethod
    def load(cls, path: str | Path, *, expected_sha256: str | None = None):
        """Read an exact retained catalog. Missing/corrupt data never regenerates."""
        try:
            path = Path(path)
            if path.is_symlink() or path.stat().st_size > MAX_CATALOG_BYTES:
                raise PersonalityError("Personality catalog unavailable.")
            raw = path.read_bytes()
            if len(raw) > MAX_CATALOG_BYTES:
                raise PersonalityError("Personality catalog unavailable.")
            envelope = json.loads(raw)
            if not isinstance(envelope, dict) or set(envelope) != {"catalog", "catalog_sha256", "profile_sha256"}:
                raise PersonalityError("Personality catalog unavailable.")
            catalog = cls.model_validate_json(_canonical(envelope["catalog"]))
            if (envelope["catalog_sha256"] != catalog.catalog_sha256
                    or envelope["profile_sha256"] != {p.npc_id: p.profile_sha256 for p in catalog.profiles}
                    or (expected_sha256 is not None and expected_sha256 != catalog.catalog_sha256)):
                raise PersonalityError("Personality catalog unavailable.")
            if raw != _canonical(envelope) + b"\n":
                raise PersonalityError("Personality catalog unavailable.")
            return catalog
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            raise PersonalityError("Personality catalog unavailable.") from None

    @classmethod
    def create(cls, path: str | Path, *, world_id: str, seed: int):
        """Explicit new definition, or exact read-only reuse; never replaces a pin."""
        try:
            path = Path(path)
            if path.exists() or path.is_symlink():
                catalog = cls.load(path)
                if type(seed) is not int or catalog.world_id != world_id or catalog.definition_seed != seed:
                    raise PersonalityError("Use a new personality catalog for a new definition.")
                return catalog
            catalog = cls(world_id=world_id, definition_seed=seed, profiles=_profiles(world_id, seed))
            envelope = {"catalog": catalog.model_dump(mode="json"), "catalog_sha256": catalog.catalog_sha256,
                        "profile_sha256": {p.npc_id: p.profile_sha256 for p in catalog.profiles}}
            publish(path, _canonical(envelope) + b"\n")
            return cls.load(path, expected_sha256=catalog.catalog_sha256)
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            raise PersonalityError("Personality catalog unavailable; retain the existing definition.") from None


def personality_context(profile: PersonalityDefinition) -> dict:
    """The same expression-only projection is available to every NPC harness."""
    try:
        profile = PersonalityDefinition.model_validate(profile)
        result = {"schema_version": SCHEMA, "npc_id": profile.npc_id,
                  "name": profile.public_name, "profile_sha256": profile.profile_sha256,
                  "intrinsic_traits": profile.traits.model_dump(), "humor": profile.humor,
                  "speech_style": profile.speech_style,
                  "safe_quirk": {"en": QUIRKS[profile.safe_quirk][0], "pt": QUIRKS[profile.safe_quirk][1]},
                  "authority": "expression_only",
                  "boundary": "Traits shape wording only. Knowledge, costs, facts, effects and player choices come from their separate authoritative inputs."}
        validate_public_value(result)
        return result
    except (ValueError, TypeError, KeyError):
        raise PersonalityError("Personality definition unavailable.") from None
