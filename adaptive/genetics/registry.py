"""One canonical local development registry; no chain, funds or global service.

An authority process owns this database. Save copies are observations, never
independent ownership authorities. Authentication and distributed deployment
remain external work; this is not protection against a forged registry file.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3
from typing import Protocol

from genetics.birth_dates import BIRTH_DATE_SOURCE, validate_birth_date
from genetics.primers import canonical, digest, hash_id


class AdmissionPolicy(Protocol):
    version: str
    def admit(self, request: dict) -> None: ...


@dataclass(frozen=True)
class ReviewedDevelopmentPolicy:
    """Replaceable eligibility gate. No prices, scarcity caps or donor economics."""
    version: str = "helix-reviewed-development-v1"

    def admit(self, request: dict) -> None:
        if request["kind"] not in ("genesis", "breeding", "trainer_founder"):
            raise ValueError("unsupported development admission kind")
        for key in ("individual_id", "owner_id", "birth_key", "genesis_sha256", "package_sha256", "profile_sha256", "art_sha256"):
            hash_id(request[key])


class LocalRegistry:
    def __init__(self, path: str | Path, *, policy: AdmissionPolicy | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.policy = policy or ReviewedDevelopmentPolicy()
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", self.policy.version):
            raise ValueError("bounded admission policy version required")
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS individuals(individual_id TEXT PRIMARY KEY, birth_key TEXT NOT NULL UNIQUE,
            genesis_sha256 TEXT NOT NULL, owner_id TEXT NOT NULL, revision INTEGER NOT NULL, admission TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS registry_events(event_id TEXT PRIMARY KEY, request TEXT NOT NULL, receipt TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS save_observations(observation_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS birth_date_observations(
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, observation_id TEXT NOT NULL UNIQUE,
            individual_id TEXT NOT NULL, request TEXT NOT NULL, receipt TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS birth_dates_by_individual ON birth_date_observations(individual_id,sequence);
          CREATE TABLE IF NOT EXISTS individual_birth_dates(
            individual_id TEXT PRIMARY KEY, observation_id TEXT NOT NULL UNIQUE);
        """)

    def close(self) -> None:
        self.db.close()

    def _replay(self, event_id: str, request: dict) -> dict | None:
        if not isinstance(event_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}", event_id):
            raise ValueError("bounded canonical event ID required")
        row = self.db.execute("SELECT request,receipt FROM registry_events WHERE event_id=?", (event_id,)).fetchone()
        if row:
            if row["request"] != canonical(request).decode():
                raise ValueError("registry event ID is already bound to another request")
            return json.loads(row["receipt"])
        return None

    def _event(self, event_id: str, request: dict, state: dict) -> dict:
        receipt = {"schema_version": 1, "authority": "local-development-only", "event_id": event_id,
                   "request_sha256": digest(request), **state}
        receipt["receipt_sha256"] = digest(receipt)
        self.db.execute("INSERT INTO registry_events VALUES(?,?,?)", (event_id, canonical(request).decode(), canonical(receipt).decode()))
        return receipt

    def individual(self, individual_id: str) -> dict:
        row = self.db.execute("SELECT * FROM individuals WHERE individual_id=?", (hash_id(individual_id),)).fetchone()
        if row is None:
            raise KeyError(individual_id)
        return {"individual_id": row["individual_id"], "birth_key": row["birth_key"], "genesis_sha256": row["genesis_sha256"],
                "owner_id": row["owner_id"], "revision": row["revision"], "admission": json.loads(row["admission"])}

    def mint(self, *, event_id: str, individual_id: str, owner_id: str, birth_key: str, genesis_sha256: str,
             package_sha256: str, profile_sha256: str, art_sha256: str, kind: str) -> dict:
        request = {"operation": "mint", "policy_version": self.policy.version, "individual_id": individual_id, "owner_id": owner_id,
                   "birth_key": birth_key, "genesis_sha256": genesis_sha256, "package_sha256": package_sha256,
                   "profile_sha256": profile_sha256, "art_sha256": art_sha256, "kind": kind}
        self.policy.admit(request)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            prior = self._replay(event_id, request)
            if prior:
                self.db.commit()
                return prior
            if self.db.execute("SELECT 1 FROM individuals WHERE individual_id=? OR birth_key=?", (individual_id, birth_key)).fetchone():
                raise ValueError("individual or birth already has canonical admission; a copied save cannot mint again")
            self.db.execute("INSERT INTO individuals VALUES(?,?,?,?,1,?)", (individual_id, birth_key, genesis_sha256, owner_id, canonical(request).decode()))
            receipt = self._event(event_id, request, {"operation": "mint", "individual_id": individual_id, "owner_id": owner_id, "revision": 1})
            self.db.commit()
            return receipt
        except Exception:
            self.db.rollback()
            raise

    def transfer(self, *, event_id: str, individual_id: str, from_owner: str, to_owner: str, expected_revision: int) -> dict:
        """Explicit local transfer simulation; no ordinary game action calls this."""
        for value in (individual_id, from_owner, to_owner):
            hash_id(value)
        if from_owner == to_owner or type(expected_revision) is not int or expected_revision < 1:
            raise ValueError("distinct owners and an exact expected revision required")
        request = {"operation": "transfer", "individual_id": individual_id, "from_owner": from_owner,
                   "to_owner": to_owner, "expected_revision": expected_revision}
        self.db.execute("BEGIN IMMEDIATE")
        try:
            prior = self._replay(event_id, request)
            if prior:
                self.db.commit()
                return prior
            state = self.individual(individual_id)
            if state["owner_id"] != from_owner or state["revision"] != expected_revision:
                raise ValueError("stale ownership claim; preserve the save branch and reconcile canonical ownership")
            self.db.execute("UPDATE individuals SET owner_id=?,revision=revision+1 WHERE individual_id=?", (to_owner, individual_id))
            receipt = self._event(event_id, request, {"operation": "transfer", "individual_id": individual_id,
                "owner_id": to_owner, "revision": expected_revision + 1})
            self.db.commit()
            return receipt
        except Exception:
            self.db.rollback()
            raise

    def birth_date(self, individual_id: str) -> dict:
        """Return the first accepted known date, without modifying legacy records."""
        state = self.individual(individual_id)
        row = self.db.execute("""SELECT o.request FROM individual_birth_dates AS b
            JOIN birth_date_observations AS o ON o.observation_id=b.observation_id
            WHERE b.individual_id=?""", (individual_id,)).fetchone()
        request = json.loads(row["request"]) if row else None
        return {"individual_id": individual_id, "birth_key": state["birth_key"],
                "package_sha256": state["admission"]["package_sha256"],
                "birth_date": request["birth_date"] if request else None,
                "source": request["source"] if request else None,
                "observation_id": request["observation_id"] if request else None,
                "proof": request["proof"] if request else None}

    def birth_date_observations(self, individual_id: str) -> list[dict]:
        """Read retained observations in commit order, including conflicts."""
        self.individual(individual_id)
        return [{"request": json.loads(row["request"]), "receipt": json.loads(row["receipt"])}
                for row in self.db.execute("SELECT request,receipt FROM birth_date_observations WHERE individual_id=? ORDER BY sequence",
                                           (individual_id,))]

    def record_birth_date(self, *, observation_id: str, individual_id: str, birth_key: str,
                          package_sha256: str, birth_date: str | None, proof: dict) -> dict:
        """Retain explicitly verified native birth evidence; first known date wins.

        This is a trusted local import API. Hashes bind the caller's selected
        evidence; they do not attest an emulator or independently prove its date.
        Existing mint, transfer and breeding receipts remain unchanged.
        """
        if not isinstance(observation_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}", observation_id):
            raise ValueError("bounded birth observation ID required")
        for value in (individual_id, birth_key, package_sha256):
            hash_id(value)
        birth_date = validate_birth_date(birth_date)
        required = {"save_sha256", "rom_sha256", "elf_sha256", "snapshot_sha256"}
        optional = {"save_slot", "save_counter", "trust"}
        if not isinstance(proof, dict) or not required <= proof.keys() or not proof.keys() <= required | optional:
            raise ValueError("selected save, ROM, ELF and snapshot proof hashes required")
        for key in required:
            hash_id(proof[key])
        if "save_slot" in proof and (type(proof["save_slot"]) is not int or proof["save_slot"] not in (0, 1)):
            raise ValueError("invalid proof save slot")
        if "save_counter" in proof and (type(proof["save_counter"]) is not int or not 0 <= proof["save_counter"] <= 0xffffffff):
            raise ValueError("invalid proof save counter")
        if "trust" in proof and (not isinstance(proof["trust"], str) or not 1 <= len(proof["trust"]) <= 1024):
            raise ValueError("bounded proof trust description required")
        if len(canonical(proof)) > 4096:
            raise ValueError("birth evidence exceeds size bound")
        request = {"schema_version": 1, "operation": "observe_birth_date", "observation_id": observation_id,
                   "individual_id": individual_id, "birth_key": birth_key, "package_sha256": package_sha256,
                   "birth_date": birth_date, "source": BIRTH_DATE_SOURCE, "proof": proof}
        frozen = canonical(request).decode()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            state = self.individual(individual_id)
            if state["birth_key"] != birth_key or state["admission"]["package_sha256"] != package_sha256:
                raise ValueError("birth observation differs from the admitted individual binding")
            prior = self.db.execute("SELECT request,receipt FROM birth_date_observations WHERE observation_id=?", (observation_id,)).fetchone()
            if prior:
                if prior["request"] != frozen:
                    raise ValueError("birth observation ID is already bound to another request")
                self.db.commit()
                return json.loads(prior["receipt"])
            current = self.birth_date(individual_id)
            known = current["birth_date"]
            status = "unknown" if birth_date is None else "accepted" if known is None else "matches" if known == birth_date else "conflict"
            receipt = {"schema_version": 1, "authority": "local-development-only", "operation": "observe_birth_date",
                       "observation_id": observation_id, "individual_id": individual_id, "request_sha256": digest(request),
                       "status": status, "observed_birth_date": birth_date,
                       "canonical_birth_date": birth_date if status == "accepted" else known,
                       "canonical_observation_id": observation_id if status == "accepted" else current["observation_id"]}
            receipt["receipt_sha256"] = digest(receipt)
            self.db.execute("INSERT INTO birth_date_observations(observation_id,individual_id,request,receipt) VALUES(?,?,?,?)",
                            (observation_id, individual_id, frozen, canonical(receipt).decode()))
            if status == "accepted":
                self.db.execute("INSERT INTO individual_birth_dates VALUES(?,?)", (individual_id, observation_id))
            self.db.commit()
            return receipt
        except Exception:
            self.db.rollback()
            raise

    def observe_save(self, *, observation_id: str, individual_id: str, claimed_owner: str, save_sha256: str,
                     history_sha256: str) -> dict:
        """Retain diverging histories without making them authoritative owners."""
        for value in (individual_id, claimed_owner, save_sha256, history_sha256):
            hash_id(value)
        if not isinstance(observation_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}", observation_id):
            raise ValueError("bounded observation ID required")
        payload = {"individual_id": individual_id, "claimed_owner": claimed_owner, "save_sha256": save_sha256, "history_sha256": history_sha256}
        with self.db:
            row = self.db.execute("SELECT payload FROM save_observations WHERE observation_id=?", (observation_id,)).fetchone()
            if row and row[0] != canonical(payload).decode():
                raise ValueError("observation already bound")
            self.db.execute("INSERT OR IGNORE INTO save_observations VALUES(?,?)", (observation_id, canonical(payload).decode()))
        state = self.individual(individual_id)
        return {**payload, "canonical_owner": state["owner_id"], "revision": state["revision"],
                "ownership_matches": claimed_owner == state["owner_id"], "creates_tradable_individual": False}
