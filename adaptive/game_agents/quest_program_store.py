"""Immutable quest packages and branch-bound mirrors of observed native receipts.

This store never owns inventory, applies game effects, or fabricates a native
receipt from a menu ACK. A trusted local adapter supplies observed receipts by
reference. Explicit fixture mode uses a separately labelled synthetic observer.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Literal

from pydantic import Field

from game_agents.quest_program import (
    AdmissionContext, CapabilityRegistry, Digest, Identifier, QuestProgram,
    Strict, admit, canonical, digest, parse, require,
)


class Scope(Strict):
    world_id: Identifier
    trainer_id: Identifier
    history_id: Identifier
    branch_id: Identifier
    build_sha256: Digest


class ObservedReceipt(Strict):
    receipt_id: Digest
    authority: Literal["local_native_observation", "synthetic_fixture"]
    scope: Scope
    instance_id: Identifier
    program_sha256: Digest
    sequence: int = Field(ge=1, le=0xFFFFFFFF)
    save_generation: int = Field(ge=0, le=0xFFFFFFFF)
    save_head_sha256: Digest
    node_id: int = Field(ge=0, le=31)
    event: Literal["choice", "observe", "action", "checkpoint", "end", "pause"]
    result: Literal["success", "unavailable", "cancelled"] = "success"
    choice_id: int | None = Field(default=None, ge=0, le=3)
    saved: Literal[True] = True


class ProgramStore:
    """At most two resident instances; archived packages/receipts remain durable.

    `receipt_reader` is a trusted observation adapter, never a provider tool. It
    must return data already reconciled to an ordinary save head. In fixture
    mode both admission and observation stay explicitly synthetic.
    """
    def __init__(self, path, *, mode="native", receipt_reader=None):
        require(mode in {"native", "synthetic_fixture"}, "store_mode_required")
        self.mode, self.receipt_reader = mode, receipt_reader
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA trusted_schema=OFF")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS program_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS program_packages(
              digest TEXT PRIMARY KEY, program_id TEXT NOT NULL, revision INTEGER NOT NULL,
              program TEXT NOT NULL, registry TEXT NOT NULL,
              UNIQUE(program_id,revision));
            CREATE TABLE IF NOT EXISTS program_instances(
              id TEXT PRIMARY KEY, package TEXT NOT NULL REFERENCES program_packages(digest),
              scope TEXT NOT NULL, status TEXT NOT NULL, node INTEGER NOT NULL,
              sequence INTEGER NOT NULL, generation INTEGER NOT NULL, head TEXT NOT NULL,
              outcomes TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS program_receipts(
              id TEXT PRIMARY KEY, instance TEXT NOT NULL REFERENCES program_instances(id),
              sequence INTEGER NOT NULL, payload TEXT NOT NULL, digest TEXT NOT NULL, post_state TEXT NOT NULL,
              UNIQUE(instance,sequence));
            CREATE TABLE IF NOT EXISTS program_recent(
              instance TEXT NOT NULL, sequence INTEGER NOT NULL, receipt TEXT NOT NULL,
              PRIMARY KEY(instance,sequence));
        """)
        with self.transaction():
            row = self.db.execute("SELECT value FROM program_settings WHERE key='mode'").fetchone()
            if row is None:
                require(self.db.execute("SELECT count(*) FROM program_instances").fetchone()[0] == 0,
                        "store_mode_binding_missing")
                self.db.execute("INSERT INTO program_settings VALUES('mode',?)", (mode,))
            else:
                require(row[0] == mode, "store_mode_binding_mismatch")

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def publish(self, program, registry, context):
        program, registry, context = parse(QuestProgram, program), parse(CapabilityRegistry, registry), parse(AdmissionContext, context)
        admission = admit(program, registry, context, mode=self.mode)
        checksum, raw, catalog = digest(program), canonical(program), canonical(registry)
        with self.transaction():
            old = self.db.execute("SELECT * FROM program_packages WHERE program_id=? AND revision=?",
                                  (program.program_id, program.revision)).fetchone()
            if old:
                require(old["digest"] == checksum and old["program"] == raw and old["registry"] == catalog,
                        "immutable_program_conflict")
            else:
                self.db.execute("INSERT INTO program_packages VALUES(?,?,?,?,?)",
                                (checksum, program.program_id, program.revision, raw, catalog))
        return admission

    def _package(self, checksum):
        row = self.db.execute("SELECT * FROM program_packages WHERE digest=?", (checksum,)).fetchone()
        require(row is not None, "program_package_missing")
        program, registry = parse(QuestProgram, row["program"]), parse(CapabilityRegistry, row["registry"])
        require(digest(program) == checksum and program.program_id == row["program_id"]
                and program.revision == row["revision"] and program.capability_pack_sha256 == registry.sha256,
                "program_package_corrupt")
        return program, registry

    def _instance(self, instance_id):
        row = self.db.execute("SELECT * FROM program_instances WHERE id=?", (instance_id,)).fetchone()
        require(row is not None, "unknown_instance")
        program, _ = self._package(row["package"])
        scope = parse(Scope, row["scope"])
        require(scope.build_sha256 == program.build_sha256 and 0 <= row["node"] < len(program.nodes)
                and row["status"] in {"active", "archived", "complete"}, "instance_binding_corrupt")
        return row

    def _capacity(self):
        require(self.db.execute("SELECT count(*) FROM program_instances WHERE status='active'").fetchone()[0] < 2,
                "resident_instance_capacity")

    def activate(self, instance_id, program_sha256, scope, context, *, save_generation, save_head_sha256):
        scope, context = parse(Scope, scope), parse(AdmissionContext, context)
        # Parse identity and head with the same strict receipt boundary.
        checked = parse(ObservedReceipt, dict(receipt_id="0" * 64, authority="synthetic_fixture", scope=scope.model_dump(mode="json"),
            instance_id=instance_id, program_sha256=program_sha256, sequence=1,
            save_generation=save_generation, save_head_sha256=save_head_sha256, node_id=0, event="pause"))
        with self.transaction():
            program, registry = self._package(program_sha256)
            require(scope.build_sha256 == program.build_sha256, "scope_build_mismatch")
            admit(program, registry, context, mode=self.mode)
            old = self.db.execute("SELECT * FROM program_instances WHERE id=?", (instance_id,)).fetchone()
            if old:
                require(old["package"] == program_sha256 and old["scope"] == canonical(scope)
                        and old["generation"] == save_generation and old["head"] == save_head_sha256,
                        "instance_identity_conflict")
                return self.instance(instance_id)
            self._capacity()
            self.db.execute("INSERT INTO program_instances VALUES(?,?,?,?,?,?,?,?,?)",
                (checked.instance_id, program_sha256, canonical(scope), "active", 0, 0,
                 save_generation, save_head_sha256, "[]"))
        return self.instance(instance_id)

    def instance(self, instance_id):
        """Latest mirrored head; ordinary-load callers must use at_saved_head."""
        row = self._instance(instance_id)
        return {"instance_id": row["id"], "program_sha256": row["package"],
                "scope": json.loads(row["scope"]), "status": row["status"], "node_id": row["node"],
                "sequence": row["sequence"], "save_generation": row["generation"],
                "save_head_sha256": row["head"], "outcomes": json.loads(row["outcomes"])}

    def _receipt_state(self, row):
        receipt = parse(ObservedReceipt, row["payload"])
        state = json.loads(row["post_state"])
        require(row["digest"] == digest({"receipt": json.loads(row["payload"]), "state": state})
                and row["id"] == receipt.receipt_id and row["instance"] == receipt.instance_id
                and row["sequence"] == receipt.sequence and state["instance_id"] == receipt.instance_id
                and state["program_sha256"] == receipt.program_sha256
                and state["scope"] == receipt.scope.model_dump(mode="json")
                and state["save_head_sha256"] == receipt.save_head_sha256
                and state["save_generation"] == receipt.save_generation
                and state["sequence"] == receipt.sequence, "retained_receipt_corrupt")
        return state

    def at_saved_head(self, instance_id, *, scope, save_head_sha256):
        """Project one observed historical head without exposing later effects.

        This does not rewind accepted history or authorize same-branch divergent
        writes. A divergent continuation needs an explicitly separate branch.
        """
        scope = parse(Scope, scope)
        instance = self._instance(instance_id)
        require(instance["scope"] == canonical(scope), "saved_projection_scope_mismatch")
        if instance["head"] == save_head_sha256:
            return self.instance(instance_id)
        for row in self.db.execute("SELECT * FROM program_receipts WHERE instance=? ORDER BY sequence DESC", (instance_id,)):
            state = self._receipt_state(row)
            if state["save_head_sha256"] == save_head_sha256:
                return state
        raise ValueError("saved_projection_unavailable")

    def archive(self, instance_id, *, scope, save_head_sha256):
        scope = parse(Scope, scope)
        with self.transaction():
            row = self._instance(instance_id)
            require(row["scope"] == canonical(scope) and row["head"] == save_head_sha256, "archive_head_mismatch")
            if row["status"] != "complete":
                self.db.execute("UPDATE program_instances SET status='archived' WHERE id=?", (instance_id,))
            self.db.execute("DELETE FROM program_recent WHERE instance=?", (instance_id,))

    def rehydrate(self, instance_id, *, scope, save_generation, save_head_sha256):
        scope = parse(Scope, scope)
        with self.transaction():
            row = self._instance(instance_id)
            require(row["scope"] == canonical(scope) and row["generation"] == save_generation
                    and row["head"] == save_head_sha256, "rehydration_head_mismatch")
            require(row["status"] != "complete", "completed_instance_stays_complete")
            if row["status"] == "archived":
                self._capacity()
                self.db.execute("UPDATE program_instances SET status='active' WHERE id=?", (instance_id,))
        return self.instance(instance_id)

    def observe(self, receipt_id):
        """Resolve an opaque reference through the trusted observer and mirror it."""
        require(self.receipt_reader is not None, "native_observer_required")
        require(isinstance(receipt_id, str) and len(receipt_id) == 64, "invalid_receipt_reference")
        receipt = parse(ObservedReceipt, self.receipt_reader(receipt_id))
        require(receipt.receipt_id == receipt_id, "receipt_reference_mismatch")
        authority = "local_native_observation" if self.mode == "native" else "synthetic_fixture"
        require(receipt.authority == authority, "receipt_authority_mismatch")
        raw = canonical(receipt)
        with self.transaction():
            old = self.db.execute("SELECT * FROM program_receipts WHERE id=?", (receipt_id,)).fetchone()
            if old:
                require(old["payload"] == raw, "receipt_identity_conflict")
                return self._receipt_state(old)
            row = self._instance(receipt.instance_id)
            require(row["scope"] == canonical(receipt.scope) and row["package"] == receipt.program_sha256,
                    "receipt_scope_mismatch")
            require(row["status"] == "active" and receipt.sequence == row["sequence"] + 1
                    and receipt.node_id == row["node"], "stale_observed_transition")
            require(receipt.save_generation >= row["generation"], "saved_generation_regressed")
            require(receipt.save_generation != row["generation"] or receipt.save_head_sha256 == row["head"],
                    "same_generation_head_conflict")
            program, registry = self._package(row["package"])
            node = program.nodes[row["node"]]
            target, status, outcomes = node.id, "active", set(json.loads(row["outcomes"]))
            if receipt.event == "pause":
                require(receipt.result == "cancelled" and receipt.choice_id is None, "pause_cannot_complete")
            else:
                require(receipt.event == node.op, "receipt_operation_mismatch")
                if node.op == "choice":
                    require(receipt.result == "success" and receipt.choice_id is not None
                            and receipt.choice_id < len(node.choices), "observed_choice_required")
                    target = node.choices[receipt.choice_id].next
                else:
                    require(receipt.choice_id is None, "unexpected_observed_choice")
                    if receipt.result == "unavailable":
                        require(node.op in {"action", "observe"}, "unexpected_failure_receipt")
                        target = node.id if node.alternate == 255 else node.alternate
                    else:
                        require(receipt.result == "success", "invalid_observed_result")
                        if node.op == "end":
                            require(node.outcome == "none" or node.outcome in outcomes, "saved_outcome_missing")
                            status = "complete"
                        else:
                            target = node.next
                            if node.capability:
                                cap = next(c for c in registry.capabilities if c.id == node.capability)
                                variant = next(v for v in cap.variants if v.arguments == node.arguments and v.condition == node.condition)
                                if variant.outcome != "none":
                                    outcomes.add(variant.outcome)
            self.db.execute("UPDATE program_instances SET status=?,node=?,sequence=?,generation=?,head=?,outcomes=? WHERE id=?",
                (status, target, receipt.sequence, receipt.save_generation, receipt.save_head_sha256,
                 canonical(sorted(outcomes)), receipt.instance_id))
            post_state = self.instance(receipt.instance_id)
            checksum = digest({"receipt": json.loads(raw), "state": post_state})
            self.db.execute("INSERT INTO program_receipts VALUES(?,?,?,?,?,?)",
                (receipt_id, receipt.instance_id, receipt.sequence, raw, checksum, canonical(post_state)))
            self.db.execute("INSERT INTO program_recent VALUES(?,?,?)", (receipt.instance_id, receipt.sequence, receipt_id))
            self.db.execute("DELETE FROM program_recent WHERE instance=? AND sequence <= ?",
                            (receipt.instance_id, receipt.sequence - 16))
            if status == "complete":
                self.db.execute("DELETE FROM program_recent WHERE instance=?", (receipt.instance_id,))
        return self.instance(receipt.instance_id)

    def stats(self):
        return {"active_instances": self.db.execute("SELECT count(*) FROM program_instances WHERE status='active'").fetchone()[0],
                "completed_instances": self.db.execute("SELECT count(*) FROM program_instances WHERE status='complete'").fetchone()[0],
                "retained_receipts": self.db.execute("SELECT count(*) FROM program_receipts").fetchone()[0],
                "resident_recent": self.db.execute("SELECT count(*) FROM program_recent").fetchone()[0]}
