"""One reviewed host-fixture assay using built-in LangChain HITL interrupts.

The SQLite coordinator is the sole inventory/quest authority. This adapter's
journal records binding and dispatch only; it is not a graph checkpointer.
"""
from __future__ import annotations

import re

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from langsmith import tracing_context

from game_agents.npc_middleware import DeepAgentNpcResponder, NpcMiddlewareContext, TRANSACTION_TOOL
from game_agents.npc_personality import personality_context
from game_agents.player_context import build_human_message, inspect_human_message
from game_agents.quest_coordinator import QuestCoordinator, PlayerEvent, Scope, canonical, digest
from game_agents.public_lore import validate_public_value

SCHEMA = "helix-npc-assay-hitl-v1"


class TransactionError(ValueError):
    """Safe fixed refusal; rejected arguments never appear in the message."""


def _require(value):
    if not value:
        raise TransactionError("Transaction unavailable; no automatic retry.")


class AssayTransaction:
    """Single proposal/approval turn in the same shared NPC graph.

    Construct only from an existing coordinator assay prompt plus the selected
    player's validated context. The caller explicitly owns presentation/input.
    """
    def __init__(self, coordinator, packet, *, event, snapshot, profile, chat_model,
                 model_id: str, thread_id: str, now: int, checkpointer=None):
        _require(isinstance(thread_id, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", thread_id))
        self.coordinator = coordinator
        self._database_path = coordinator._db.execute("PRAGMA database_list").fetchone()["file"]
        _require(bool(self._database_path))
        run = coordinator._run(packet.run_id)
        _require(packet == run.packet and packet.npc_role == "researcher"
                 and "run_assay" in {choice.id for choice in packet.choices})
        human = build_human_message(event, snapshot, personality_profile=profile, now=now)
        payload = inspect_human_message(human)["context"]
        _require(event.npc_id == "mira" and profile.npc_id == "mira"
                 and event.world_id == packet.scope.world_id
                 and event.player_id == packet.scope.player_id
                 and event.save_id == packet.scope.save_history_id
                 and snapshot.scope.branch_id == packet.scope.branch_id
                 and snapshot.revision == packet.expected_revision
                 and ("pt" if event.language == "pt-BR" else "en") == packet.language
                 and (event.session, event.epoch, event.sequence) ==
                     (run.request.session, run.request.epoch, run.request.sequence))
        self.binding = {"schema": SCHEMA, "thread_id": thread_id,
            "packet": packet.model_dump(mode="json"), "packet_sha256": digest(packet.model_dump(mode="json")),
            "human_context_sha256": payload["binding"]["context_sha256"],
            "profile_sha256": profile.profile_sha256, "medium_cost": 1,
            "action": "run_assay", "session": event.session, "epoch": event.epoch, "sequence": event.sequence}
        self.action_id = digest(self.binding)
        self.config = {"configurable": {"thread_id": "npc-assay:" + self.action_id}, "recursion_limit": 12}
        self._permit = False
        self._scope = packet.scope
        self._profile = profile
        self._packet = packet
        self._context_hash = payload["binding"]["context_sha256"]
        coordinator._db.execute("CREATE TABLE IF NOT EXISTS npc_hitl (run TEXT PRIMARY KEY, "
            "action TEXT NOT NULL UNIQUE, binding TEXT NOT NULL, phase TEXT NOT NULL, decision TEXT)")
        with coordinator._transaction():
            row = coordinator._db.execute("SELECT * FROM npc_hitl WHERE run=?", (packet.run_id,)).fetchone()
            if row:
                _require(row["action"] == self.action_id and row["binding"] == canonical(self.binding))
            else:
                _require(run.delivery_status in {"generated_unconfirmed", "choice_pending"})
                coordinator._db.execute("INSERT INTO npc_hitl VALUES(?,?,?,?,NULL)",
                    (packet.run_id, self.action_id, canonical(self.binding), "reserved"))

        @tool(TRANSACTION_TOOL, return_direct=True)
        def apply_assay(action_id: str) -> str:
            """Propose the fixed one-medium synthetic assay for explicit player review."""
            _require(self._permit and action_id == self.action_id)
            # The authoritative handler repeats scope/revision/context/Bag,
            # individual and location checks in its own SQLite transaction.
            # SDK ToolNode executes on a worker: use a thread-owned connection
            # to the same authority, never disable SQLite thread protection.
            authority = QuestCoordinator(self._database_path)
            try:
                row = authority._db.execute("SELECT * FROM npc_hitl WHERE run=?", (self._packet.run_id,)).fetchone()
                _require(row is not None and row["binding"] == canonical(self.binding)
                         and row["action"] == self.action_id and row["phase"] == "decision_submitted"
                         and row["decision"] == "approve")
                return canonical(authority.choose(self._event("approve")))
            finally:
                authority.close()

        self.checkpointer = InMemorySaver() if checkpointer is None else checkpointer
        self.responder = DeepAgentNpcResponder(chat_model, model_id=model_id,
            transaction_tool=apply_assay, checkpointer=self.checkpointer)
        self.context = NpcMiddlewareContext(human,
            SystemMessage(content="Stable NPC personality: " + canonical(personality_context(profile))),
            model_id, transaction={"name": TRANSACTION_TOOL, "arguments": {"action_id": self.action_id},
                "cost": {"item": "fictional_medium", "quantity": 1},
                "authority": "synthetic_fixture_only", "requires_player_approval": True})

    def _row(self):
        row = self.coordinator._db.execute("SELECT * FROM npc_hitl WHERE run=?", (self._packet.run_id,)).fetchone()
        _require(row is not None and row["action"] == self.action_id and row["binding"] == canonical(self.binding))
        return row

    def _phase(self, phase, decision=None, *, expected=None):
        with self.coordinator._transaction():
            row = self._row()
            _require(expected is None or row["phase"] == expected)
            self.coordinator._db.execute("UPDATE npc_hitl SET phase=?,decision=? WHERE run=?",
                (phase, decision, self._packet.run_id))

    def _event(self, decision):
        packet = self._packet
        return PlayerEvent(event_id="hitl:" + self.action_id[:48], instance_id=packet.instance_id,
            scope=packet.scope, expected_revision=packet.expected_revision,
            context_version=packet.context_version, context_sha256=packet.context_sha256,
            environment_sha256=packet.environment_sha256, prompt_id=packet.prompt_id,
            packet_sha256=self.binding["packet_sha256"], choice_id="run_assay" if decision == "approve" else "B",
            session=self.binding["session"], epoch=self.binding["epoch"], sequence=self.binding["sequence"])

    def _receipt(self, decision):
        event = self._event(decision)
        existing = self.coordinator._db.execute("SELECT 1 FROM events WHERE instance=? AND id=?",
            (event.instance_id, event.event_id)).fetchone()
        # Only call the existing duplicate path when its receipt is present.
        return self.coordinator.choose(event) if existing else None

    def start(self):
        row = self._row()
        _require(row["phase"] in {"reserved", "awaiting_player"})
        run = self.coordinator._run(self._packet.run_id)
        _require(run.delivery_status in {"generated_unconfirmed", "choice_pending"})
        try:
            self.coordinator._check_binding(self.coordinator.instance(self._packet.instance_id), run.request)
        except ValueError:
            raise TransactionError("Transaction unavailable; no automatic retry.") from None
        if row["phase"] == "awaiting_player":
            _require(bool(self.responder.graph.get_state(self.config).tasks))
            return self.presentation()
        _require(row["phase"] == "reserved")
        self._phase("dispatched", expected="reserved")
        try:
            with tracing_context(enabled=False):
                output = self.responder.graph.invoke({"messages": [HumanMessage(content="Propose the fixed assay for review.")]},
                    context=self.context, config=self.config)
            interrupts = output.get("__interrupt__", ())
            _require(len(interrupts) == 1)
            request = interrupts[0].value
            _require(len(request["action_requests"]) == 1
                     and request["action_requests"][0]["name"] == TRANSACTION_TOOL
                     and request["action_requests"][0]["args"] == {"action_id": self.action_id}
                     and request["review_configs"] == [{"action_name": TRANSACTION_TOOL,
                         "allowed_decisions": ["approve", "reject"]}])
            self._phase("awaiting_player", expected="dispatched")
            return self.presentation()
        except Exception:
            raise TransactionError("Transaction unavailable; no automatic retry.") from None

    def presentation(self):
        _require(self._row()["phase"] == "awaiting_player")
        # Only display is player-facing. Binding metadata stays with the adapter.
        display = {"question": {"en": "Use 1 Culture Medium for the test?", "pt": "Usar 1 Meio de Cultura no teste?"},
            "explanation": {"en": "This is a fictional test, not a DNA test.",
                            "pt": "É um teste fictício, não um teste de DNA."},
            "choices": [{"id": "approve", "label": {"en": "Run test", "pt": "Fazer teste"}},
                        {"id": "reject", "label": {"en": "Not now", "pt": "Agora não"}}],
            "cancel_button": "B"}
        validate_public_value(display)
        return {"schema": SCHEMA, "binding": {"action_id": self.action_id, "thread_id": self.binding["thread_id"],
            "scope": self._scope.model_dump(mode="json"), "profile_sha256": self.binding["profile_sha256"],
            "human_context_sha256": self._context_hash}, "status": "awaiting_player", "display": display,
            "timeout_action": "none", "allow_edit": False,
            "native_save_acknowledged": False}

    def acknowledge_presentation(self):
        _require(self._row()["phase"] == "awaiting_player")
        self.coordinator.acknowledge_presentation(self._packet.run_id, self.binding["packet_sha256"], self._scope)

    def resume(self, decision: str, *, action_id: str, thread_id: str, scope,
               profile, human_context_sha256: str):
        """Explicit trusted player input only; B is rejection, never a default."""
        try:
            _require(decision in {"approve", "reject", "B"})
            decision = "reject" if decision == "B" else decision
            supplied_scope = Scope.model_validate_json(canonical(scope.model_dump(mode="json") if isinstance(scope, Scope) else scope))
            personality_context(profile)
            _require(action_id == self.action_id and thread_id == self.binding["thread_id"]
                     and supplied_scope == self._scope and profile.profile_sha256 == self.binding["profile_sha256"]
                     and human_context_sha256 == self._context_hash)
            row = self._row()
            _require(row["decision"] in {None, decision})
            existing = self._receipt(decision)
            if existing is not None:
                return {"status": "approved" if decision == "approve" else "rejected", "terminal": True,
                        "receipt": existing, "reused": True}
            _require(row["phase"] == "awaiting_player"
                     and bool(self.responder.graph.get_state(self.config).tasks))
            _require(self.coordinator._run(self._packet.run_id).delivery_status == "choice_pending")
            self.coordinator._check_binding(self.coordinator.instance(self._packet.instance_id),
                                            self.coordinator._run(self._packet.run_id).request)
            self._phase("decision_submitted", decision, expected="awaiting_player")
            self._permit = decision == "approve"
            try:
                with tracing_context(enabled=False):
                    result = self.responder.graph.invoke(Command(resume={"decisions": [{"type": decision}]}),
                        context=self.context, config=self.config)
            finally:
                self._permit = False
            _require(not result.get("__interrupt__") and isinstance(result["messages"][-1], ToolMessage))
            if decision == "reject":
                receipt = self.coordinator.choose(self._event(decision))
            else:
                receipt = self._receipt(decision)
                _require(receipt is not None)
            self._phase("complete", decision, expected="decision_submitted")
            return {"status": "approved" if decision == "approve" else "rejected", "terminal": True,
                    "receipt": receipt, "reused": False}
        except Exception:
            raise TransactionError("Transaction unavailable; no automatic retry.") from None
