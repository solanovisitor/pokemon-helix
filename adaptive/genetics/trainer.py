"""Explicit local trainer profiles. Declared prose is data, never agent authority."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from genetics.primers import canonical, digest, hash_id, identifier

PROFILE_FIELDS = ("display_name", "pronouns", "appearance", "motivation", "values", "boundaries", "soul")


class SoulProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1] = 1
    display_name: str = Field(min_length=1, max_length=40)
    pronouns: str = Field(default="", max_length=40)
    appearance: str = Field(default="", max_length=240)
    motivation: str = Field(default="", max_length=400)
    values: list[str] = Field(default_factory=list, max_length=8)
    boundaries: list[str] = Field(default_factory=list, max_length=8)
    soul: str = Field(default="", max_length=4000)
    sharing: list[Literal["display_name", "pronouns", "appearance", "motivation", "values", "boundaries", "soul"]] = Field(default_factory=list, max_length=7)

    @field_validator("values", "boundaries")
    @classmethod
    def bounded_items(cls, values: list[str]) -> list[str]:
        if any(not 1 <= len(value) <= 160 for value in values):
            raise ValueError("profile list items must have 1..160 characters")
        return values

    @field_validator("sharing")
    @classmethod
    def unique_sharing(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("sharing fields must be unique")
        return values


class TrainerStore:
    """Append-only profile revisions, separate memories and observed game facts.

    Caller selects this file explicitly. No home-directory discovery/import,
    authentication claims, network, autonomous actions, or native save mutation.
    """
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS trainers(id TEXT PRIMARY KEY, creation_mode TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS profiles(trainer_id TEXT NOT NULL, revision INTEGER NOT NULL,
            profile_json TEXT NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY(trainer_id,revision));
          CREATE TABLE IF NOT EXISTS native_bindings(trainer_id TEXT NOT NULL, save_lineage TEXT NOT NULL,
            native_ot INTEGER NOT NULL, PRIMARY KEY(trainer_id,save_lineage));
          CREATE TABLE IF NOT EXISTS memories(trainer_id TEXT NOT NULL, memory_id TEXT NOT NULL,
            text TEXT NOT NULL, provenance TEXT NOT NULL, PRIMARY KEY(trainer_id,memory_id));
          CREATE TABLE IF NOT EXISTS game_facts(trainer_id TEXT NOT NULL, event_id TEXT NOT NULL,
            save_lineage TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(trainer_id,event_id));
        """)
        self.path.chmod(0o600)

    def close(self) -> None:
        self.db.close()

    def create(self, profile: dict, *, fixture_seed: str | None = None) -> dict:
        profile = SoulProfile.model_validate(profile).model_dump(mode="json")
        seed = hash_id(fixture_seed) if fixture_seed is not None else secrets.token_hex(32)
        trainer_id = hashlib.sha256(canonical(["helix-trainer-v1", seed])).hexdigest()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT 1 FROM trainers WHERE id=?", (trainer_id,)).fetchone():
                raise ValueError("trainer already exists; select it explicitly")
            self.db.execute("INSERT INTO trainers VALUES(?,?)", (trainer_id, "fixture" if fixture_seed else "os_csprng"))
            self.db.execute("INSERT INTO profiles VALUES(?,1,?,?)", (trainer_id, canonical(profile).decode(), digest(profile)))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.profile(trainer_id)

    def profile(self, trainer_id: str) -> dict:
        hash_id(trainer_id)
        row = self.db.execute("SELECT * FROM profiles WHERE trainer_id=? ORDER BY revision DESC LIMIT 1", (trainer_id,)).fetchone()
        if row is None:
            raise KeyError(trainer_id)
        value = SoulProfile.model_validate_json(row["profile_json"]).model_dump(mode="json")
        if digest(value) != row["sha256"]:
            raise ValueError("corrupt trainer profile")
        return {"trainer_id": trainer_id, "revision": row["revision"], "profile": value}

    def edit(self, trainer_id: str, profile: dict, *, expected_revision: int) -> dict:
        value = SoulProfile.model_validate(profile).model_dump(mode="json")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            current = self.profile(trainer_id)
            if type(expected_revision) is not int or current["revision"] != expected_revision:
                raise ValueError("profile changed; reread before editing")
            self.db.execute("INSERT INTO profiles VALUES(?,?,?,?)", (trainer_id, expected_revision + 1, canonical(value).decode(), digest(value)))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.profile(trainer_id)

    def import_profile(self, trainer_id: str, path: str | Path, *, expected_revision: int) -> dict:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > 16384:
            raise ValueError("explicit profile JSON must be <=16 KiB")
        return self.edit(trainer_id, json.loads(path.read_text()), expected_revision=expected_revision)

    def npc_context(self, trainer_id: str) -> dict:
        current = self.profile(trainer_id)
        profile = current["profile"]
        selected, budget = {}, 2400
        # Stable field order. Context is marked declared, never merged with facts.
        for field in PROFILE_FIELDS:
            if field not in profile["sharing"]:
                continue
            value = profile[field]
            if isinstance(value, list):
                kept = []
                for item in value:
                    if len(item) <= budget:
                        kept.append(item)
                        budget -= len(item)
                value = kept
            else:
                value = value[:budget]
                budget -= len(value)
            selected[field] = value
        return {"trainer_id": trainer_id, "profile_revision": current["revision"], "declared_profile": selected}

    def bind_native(self, trainer_id: str, save_lineage: str, native_ot: int) -> None:
        self.profile(trainer_id)
        identifier(save_lineage)
        if type(native_ot) is not int or not 0 <= native_ot <= 0xffffffff:
            raise ValueError("native OT must be an unsigned 32-bit identifier")
        with self.db:
            old = self.db.execute("SELECT native_ot FROM native_bindings WHERE trainer_id=? AND save_lineage=?", (trainer_id, save_lineage)).fetchone()
            if old and old[0] != native_ot:
                raise ValueError("save lineage already has a different native OT")
            self.db.execute("INSERT OR IGNORE INTO native_bindings VALUES(?,?,?)", (trainer_id, save_lineage, native_ot))

    def remember(self, trainer_id: str, memory_id: str, text: str, *, provenance: Literal["player_declared", "conversation_unconfirmed"]) -> None:
        self.profile(trainer_id)
        identifier(memory_id)
        if provenance not in ("player_declared", "conversation_unconfirmed") or not isinstance(text, str) or not 1 <= len(text) <= 2000:
            raise ValueError("bounded memory with explicit provenance required")
        with self.db:
            old = self.db.execute("SELECT text,provenance FROM memories WHERE trainer_id=? AND memory_id=?", (trainer_id, memory_id)).fetchone()
            if old and tuple(old) != (text, provenance):
                raise ValueError("memory ID is already bound")
            self.db.execute("INSERT OR IGNORE INTO memories VALUES(?,?,?,?)", (trainer_id, memory_id, text, provenance))

    def observe(self, trainer_id: str, event_id: str, save_lineage: str, facts: dict) -> None:
        self.profile(trainer_id)
        identifier(event_id)
        identifier(save_lineage)
        if not isinstance(facts, dict) or set(facts) - {"quest_state", "genesis_stage", "individual_id", "source_snapshot_sha256"}:
            raise ValueError("unsupported game fact fields")
        for key in ("quest_state", "genesis_stage"):
            if key in facts and (type(facts[key]) is not int or not 0 <= facts[key] <= 65535):
                raise ValueError("bounded game state required")
        for key in ("individual_id", "source_snapshot_sha256"):
            if key in facts:
                hash_id(facts[key])
        payload = canonical(facts).decode()
        with self.db:
            old = self.db.execute("SELECT save_lineage,payload FROM game_facts WHERE trainer_id=? AND event_id=?", (trainer_id, event_id)).fetchone()
            if old and tuple(old) != (save_lineage, payload):
                raise ValueError("game observation ID is already bound")
            self.db.execute("INSERT OR IGNORE INTO game_facts VALUES(?,?,?,?)", (trainer_id, event_id, save_lineage, payload))
