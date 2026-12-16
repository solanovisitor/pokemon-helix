"""Event-driven local offers over the shared bounded QuestProgram producer.

Offers and negotiation successors are immutable proposals. A trusted receipt
adapter supplies observed progress; neither this director nor its model grants
items, effects, native acceptance or save success.
"""
from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3
import threading
from typing import Annotated, Literal

from pydantic import Field, model_validator

from game_agents.quest_program import (
    Digest, Identifier, Strict, admit, canonical, digest, parse, require,
)
from game_agents.quest_program_producer import (
    PlannerIntent, ProducedProgram, trainer_admission_context,
)
from game_agents.trainer_context import Preference, TrainerGameContext

STYLES = ("exploration", "research", "care", "combat", "novelty", "challenge")


class OfferTrigger(Strict):
    trigger_id: Identifier
    kind: Literal["requested", "event", "daily", "preference"]
    event_id: Identifier | None = None
    utc_day: Annotated[int, Field(ge=0, le=4000000)] | None = None

    @model_validator(mode="after")
    def binding(self):
        require((self.kind == "event") == (self.event_id is not None), "trigger_event_binding")
        require((self.kind == "daily") == (self.utc_day is not None), "trigger_day_binding")
        return self


class ProgressEvidence(Strict):
    """Returned by a trusted native/save reader, never accepted from a model."""
    evidence_id: Digest
    authority: Literal["native_observed", "synthetic_fixture"]
    history_scope: tuple[str, str, str, str]
    build_sha256: Digest
    program_sha256: Digest
    save_head_sha256: Digest
    save_generation: Annotated[int, Field(ge=0, le=0xffffffff)]
    completed_nodes: tuple[Annotated[int, Field(ge=0, le=31)], ...] = Field(max_length=32)
    receipt_ids: tuple[Digest, ...] = Field(min_length=1, max_length=32)
    outcome: Literal["none", "installation", "care", "training"]
    complete: bool = False

    @model_validator(mode="after")
    def distinct(self):
        require(len(set(self.completed_nodes)) == len(self.completed_nodes)
                and len(set(self.receipt_ids)) == len(self.receipt_ids), "duplicate_progress_evidence")
        require(not self.complete or self.outcome != "none", "complete_outcome_required")
        return self


class Offer(Strict):
    offer_id: Digest
    history_scope: tuple[str, str, str, str]
    context_incarnation_sha256: Digest
    proposal: ProducedProgram
    style: Literal["exploration", "research", "care", "combat", "novelty", "challenge"]
    status: Literal["offered", "accepted", "declined", "obsolete", "completed", "successor_pending"]
    repeated_method: bool = False
    parent_offer_id: Digest | None = None
    retained_node_hashes: tuple[Digest, ...] = Field(default=(), max_length=32)
    retained_receipt_ids: tuple[Digest, ...] = Field(default=(), max_length=32)


class RenewalResult(Strict):
    trigger_sha256: Digest
    offer_ids: tuple[Digest, ...] = Field(max_length=4)
    attempts: Annotated[int, Field(ge=0, le=8)]
    duplicates: Annotated[int, Field(ge=0, le=8)]
    unavailable: bool


class LocalOfferDirector:
    """Bounded event jobs and unbounded durable campaign archive, no timer loop."""

    def __init__(self, path, *, producer, registry, projection_rules, progress_reader=None,
                 mode="synthetic_fixture", target_offers=3, max_attempts=6):
        require(mode in {"native", "synthetic_fixture"} and callable(getattr(producer, "produce", None)),
                "director_configuration")
        require(type(target_offers) is int and 1 <= target_offers <= 4
                and type(max_attempts) is int and target_offers <= max_attempts <= 8, "director_budget")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.producer, self.registry, self.rules = producer, registry, projection_rules
        self.progress_reader, self.mode = progress_reader, mode
        self.target_offers, self.max_attempts = target_offers, max_attempts
        self.lock = threading.RLock()
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS director_settings(id INTEGER PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS director_scopes(scope TEXT PRIMARY KEY,revision INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS director_offers(
                  id TEXT PRIMARY KEY,scope TEXT NOT NULL,payload TEXT NOT NULL,sha TEXT NOT NULL,
                  status TEXT NOT NULL,structure TEXT NOT NULL,created INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS director_triggers(
                  id TEXT PRIMARY KEY,binding TEXT NOT NULL,result TEXT,status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS director_preferences(
                  scope TEXT NOT NULL,key TEXT NOT NULL,weight INTEGER NOT NULL,revision INTEGER NOT NULL,
                  PRIMARY KEY(scope,key));
                CREATE TABLE IF NOT EXISTS director_progress(
                  id TEXT PRIMARY KEY,offer TEXT NOT NULL,payload TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS director_declines(offer TEXT PRIMARY KEY,observed_at INTEGER NOT NULL);
            """)
            config = canonical({"mode": mode, "build": registry.build_sha256, "registry": registry.sha256,
                "rules": projection_rules.model_dump(mode="json"), "target": target_offers, "attempts": max_attempts})
            old = db.execute("SELECT value FROM director_settings WHERE id=1").fetchone()
            require(old is None or old[0] == config, "director_configuration_changed")
            db.execute("INSERT OR IGNORE INTO director_settings VALUES(1,?)", (config,))

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        self.path.chmod(0o600)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        try:
            with db:
                yield db
        finally:
            db.close()

    def _incarnation(self, context):
        return digest({"history": context.provenance.history_scope, "build": context.provenance.build_sha256,
                       "session": context.provenance.session_id, "epoch": context.provenance.native_epoch})

    def _context(self, context, npc_id="reception"):
        context = TrainerGameContext.model_validate(context)
        trainer_admission_context(context, self.registry, self.rules, npc_id=npc_id)
        require(self.mode != "native" or context.provenance.source != "synthetic_fixture", "native_context_required")
        scope = digest(context.provenance.history_scope)
        incarnation = self._incarnation(context)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT revision FROM director_scopes WHERE scope=?", (incarnation,)).fetchone()
            # Ordinary rollback needs a separately reconciled branch/context.
            # Refuse instead of exposing offers from a future mirrored head.
            require(old is None or context.provenance.revision >= old[0], "director_context_regressed")
            db.execute("INSERT INTO director_scopes VALUES(?,?) ON CONFLICT(scope) DO UPDATE SET revision=excluded.revision",
                       (incarnation, context.provenance.revision))
        return context, scope

    def _offer(self, row):
        require(row is not None and digest(json.loads(row["payload"])) == row["sha"], "offer_missing_or_corrupt")
        offer = parse(Offer, row["payload"])
        require(offer.offer_id == row["id"] and digest(offer.history_scope) == row["scope"]
                and offer.proposal.structure_sha256 == row["structure"], "offer_binding_corrupt")
        return parse(Offer, {**offer.model_dump(mode="json"), "status": row["status"]})

    def _read(self, offer_id, scope):
        with self._connect() as db:
            row = db.execute("SELECT * FROM director_offers WHERE id=? AND scope=?", (offer_id, scope)).fetchone()
            return self._offer(row)

    def _put(self, offer, revision):
        raw = canonical(offer)
        with self._connect() as db:
            old = db.execute("SELECT * FROM director_offers WHERE id=?", (offer.offer_id,)).fetchone()
            if old:
                require(old["payload"] == raw, "immutable_offer_conflict")
            else:
                db.execute("INSERT INTO director_offers VALUES(?,?,?,?,?,?,?)", (offer.offer_id,
                    digest(offer.history_scope), raw, digest(json.loads(raw)), offer.status,
                    offer.proposal.structure_sha256, revision))
        return offer

    def _styles(self, context, scope, npc_id="reception"):
        visible = context.visible_preferences(npc_id)
        weights = {p.key: p.weight for p in visible if p.source == "inferred"}
        weights.update({p.key: p.weight for p in visible if p.source == "explicit"})
        with self._connect() as db:
            weights.update({r["key"]: r["weight"] for r in db.execute(
                "SELECT * FROM director_preferences WHERE scope=?", (scope,))})
        return tuple(sorted(STYLES, key=lambda key: (-weights.get(key, 0), STYLES.index(key))))

    def correct_preference(self, context, *, key, weight, revision):
        """Explicit player correction; it changes ranking, never accepted content."""
        preference = Preference(key=key, weight=weight, source="explicit")
        require(type(revision) is int and 0 <= revision <= 0x7fffffffffffffff, "preference_revision")
        with self.lock:
            context, scope = self._context(context)
            with self._connect() as db:
                old = db.execute("SELECT * FROM director_preferences WHERE scope=? AND key=?", (scope, key)).fetchone()
                require(old is None or revision > old["revision"] or revision == old["revision"] and weight == old["weight"],
                        "preference_correction_conflict")
                db.execute("INSERT INTO director_preferences VALUES(?,?,?,?) ON CONFLICT(scope,key) DO UPDATE SET weight=excluded.weight,revision=excluded.revision",
                           (scope, key, weight, revision))
            return preference

    def available(self, context, *, npc_id="reception"):
        with self.lock:
            context, scope = self._context(context, npc_id)
            styles = self._styles(context, scope, npc_id)
            current = trainer_admission_context(context, self.registry, self.rules, npc_id=npc_id)
            with self._connect() as db:
                offers = [self._offer(r) for r in db.execute(
                    "SELECT * FROM director_offers WHERE scope=? AND status='offered'", (scope,))]
                feasible = []
                for offer in offers:
                    if offer.proposal.npc_id != npc_id:
                        continue
                    try:
                        require(offer.context_incarnation_sha256 == self._incarnation(context), "offer_incarnation_changed")
                        admit(offer.proposal.program, self.registry, current, mode=self.mode)
                    except ValueError:
                        db.execute("UPDATE director_offers SET status='obsolete' WHERE id=?", (offer.offer_id,))
                    else:
                        feasible.append(offer)
            return tuple(sorted(feasible, key=lambda o: (styles.index(o.style), o.offer_id)))

    def _trigger(self, trigger, context, scope, npc_id):
        trigger = parse(OfferTrigger, trigger)
        if trigger.kind == "event":
            matching = [e for e in context.recent_events if e.event_id == trigger.event_id and e.phase in {"completed", "cancelled"}
                        and e.kind not in {"state_delta", "gap"} and e.knowledge_scope == "public_player"]
            require(len(matching) == 1, "trigger_requires_observed_event")
            identity = {"scope": scope, "event": trigger.event_id}
        elif trigger.kind == "daily":
            require(trigger.utc_day == context.provenance.observed_at // 86400, "daily_trigger_clock_mismatch")
            return digest({"scope": scope, "npc": npc_id, "day": trigger.utc_day, "kind": "daily-v2"})
        else:
            identity = {"scope": scope, "kind": trigger.kind, "id": trigger.trigger_id}
        return digest({**identity, "npc": npc_id, "incarnation": self._incarnation(context),
                       "save_head": context.provenance.save_head_sha256,
                       "save_generation": context.provenance.save_generation})

    def _recent(self, scope, npc_id):
        with self._connect() as db:
            rows = db.execute("SELECT * FROM director_offers WHERE scope=? ORDER BY rowid DESC LIMIT 64", (scope,)).fetchall()
        offers = [self._offer(row) for row in rows]
        offers = [offer for offer in offers if offer.proposal.npc_id == npc_id]
        return tuple(dict.fromkeys(o.proposal.structure_sha256 for o in offers)), tuple(
            tuple(n.capability for n in o.proposal.program.nodes if n.capability) for o in offers[:16])

    def _retained_actions(self, scope):
        """Prevent a new topology from granting an already observed installation."""
        installations = {c.id for c in self.registry.capabilities if c.kind == "installation"}
        actions = set()
        with self._connect() as db:
            rows = db.execute("SELECT p.*,o.payload AS offer_payload,o.sha AS offer_sha FROM director_progress p "
                              "JOIN director_offers o ON o.id=p.offer WHERE o.scope=?", (scope,)).fetchall()
        for row in rows:
            evidence = parse(ProgressEvidence, row["payload"])
            require(digest(evidence) == row["sha"] and digest(json.loads(row["offer_payload"])) == row["offer_sha"],
                    "retained_progress_corrupt")
            parent = parse(Offer, row["offer_payload"])
            actions.update((n.capability, n.arguments) for n in parent.proposal.program.nodes
                           if n.id in evidence.completed_nodes and n.capability in installations)
        require(len(actions) <= 32, "retained_action_budget")
        return tuple(sorted(actions))

    def replenish(self, context, *, trigger, npc_id="reception", allow_repeats=False):
        """One bounded job per explicit request, actual event or UTC day."""
        require(type(allow_repeats) is bool, "repeat_policy_required")
        trigger = parse(OfferTrigger, trigger)
        with self.lock:
            context, scope = self._context(context, npc_id)
            trigger_sha = self._trigger(trigger, context, scope, npc_id)
            binding = digest({"context": context.project(npc_id=npc_id), "repeat": allow_repeats, "npc": npc_id})
            with self._connect() as db:
                old = db.execute("SELECT * FROM director_triggers WHERE id=?", (trigger_sha,)).fetchone()
                if old:
                    require(old["status"] == "complete", "director_trigger_outcome_unknown")
                    if trigger.kind in {"requested", "preference"}:
                        require(old["binding"] == binding, "director_trigger_binding_changed")
                    # Later observations may make an unaccepted offer infeasible.
                    # Replays never expose another NPC or an obsolete proposal.
                    result = parse(RenewalResult, old["result"])
                    available_ids = {o.offer_id for o in self.available(context, npc_id=npc_id)}
                    ids = tuple(i for i in result.offer_ids if i in available_ids)
                    return result.model_copy(update={"offer_ids": ids, "unavailable": not ids})
                db.execute("INSERT INTO director_triggers VALUES(?,?,NULL,'unknown')", (trigger_sha, binding))
            available = list(self.available(context, npc_id=npc_id))
            attempts = duplicates = 0
            styles = self._styles(context, scope, npc_id)
            while len(available) < self.target_offers and attempts < self.max_attempts:
                style = styles[attempts % len(styles)]
                recent, methods = self._recent(scope, npc_id)
                forbidden = self._retained_actions(scope)
                intent = PlannerIntent(preferred_styles=(style,), avoid_structure_sha256s=recent,
                                       recent_methods=methods, forbidden_actions=forbidden)
                request = "offer:" + digest({"trigger": trigger_sha, "attempt": attempts})
                attempts += 1
                try:
                    proposal = self.producer.produce(request, context, self.registry, self.rules, npc_id=npc_id, intent=intent)
                    proposal = parse(ProducedProgram, proposal)
                    admit(proposal.program, self.registry,
                          trainer_admission_context(context, self.registry, self.rules, intent=intent, npc_id=npc_id), mode=self.mode)
                    require(not any((n.capability, n.arguments) in forbidden for n in proposal.program.nodes if n.op == "action"),
                            "retained_effect_repeated")
                except ValueError:
                    continue
                with self._connect() as db:
                    matching = [self._offer(row) for row in db.execute(
                        "SELECT * FROM director_offers WHERE scope=? AND structure=?", (scope, proposal.structure_sha256))]
                    matching = [offer for offer in matching if offer.proposal.npc_id == npc_id]
                    seen = bool(matching)
                    concurrent = any(offer.status in {"offered", "accepted"} for offer in matching)
                    declined_only = bool(matching) and all(o.status in {"declined", "obsolete"} for o in matching)
                    decline_times = []
                    if declined_only:
                        for previous in matching:
                            # Existing journals have no decline timestamp. Start
                            # their cooldown now rather than inventing its age.
                            db.execute("INSERT OR IGNORE INTO director_declines VALUES(?,?)",
                                       (previous.offer_id, context.provenance.observed_at))
                            decline_times.append(db.execute("SELECT observed_at FROM director_declines WHERE offer=?",
                                                            (previous.offer_id,)).fetchone()[0])
                    declined_again = declined_only and context.provenance.observed_at >= max(decline_times) + 86400
                # Repeated installation proposals cannot make another irreversible
                # reward; repetition is explicit and only for care/training ends.
                repeatable = set(proposal.admission.consequence_classes) <= {"care", "training"}
                if concurrent or seen and not (declined_again or allow_repeats and repeatable):
                    duplicates += 1
                    continue
                offer = Offer(offer_id=digest({"request": request, "package": digest(proposal.program)}),
                    history_scope=context.provenance.history_scope, context_incarnation_sha256=self._incarnation(context),
                    proposal=proposal, style=style,
                    status="offered", repeated_method=seen)
                available.append(self._put(offer, context.provenance.revision))
            result = RenewalResult(trigger_sha256=trigger_sha, offer_ids=tuple(o.offer_id for o in available),
                                   attempts=attempts, duplicates=duplicates, unavailable=not available)
            with self._connect() as db:
                db.execute("UPDATE director_triggers SET result=?,status='complete' WHERE id=?", (canonical(result), trigger_sha))
            return result

    def select(self, context, offer_id, *, decision):
        """Explicit local accept/decline; actual native acceptance is separate."""
        require(decision in {"accept", "decline"}, "explicit_offer_decision_required")
        with self.lock:
            context, scope = self._context(context)
            offer = self._read(offer_id, scope)
            wanted = "accepted" if decision == "accept" else "declined"
            if offer.status == wanted:
                require(offer.context_incarnation_sha256 == self._incarnation(context), "accepted_offer_reconciliation_required")
                return offer
            require(offer.status == "offered" and offer.context_incarnation_sha256 == self._incarnation(context),
                    "offer_no_longer_selectable")
            if decision == "accept":
                admit(offer.proposal.program, self.registry,
                      trainer_admission_context(context, self.registry, self.rules, npc_id=offer.proposal.npc_id), mode=self.mode)
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if decision == "accept":
                    require(db.execute("SELECT count(*) FROM director_offers WHERE scope=? AND status='accepted'", (scope,)).fetchone()[0] < 2,
                            "accepted_offer_capacity")
                db.execute("UPDATE director_offers SET status=? WHERE id=?", (wanted, offer_id))
                if decision == "decline":
                    db.execute("INSERT OR IGNORE INTO director_declines VALUES(?,?)", (offer_id, context.provenance.observed_at))
            return self._read(offer_id, scope)

    def _progress(self, evidence_id, offer, context):
        require(callable(self.progress_reader), "trusted_progress_reader_required")
        evidence = parse(ProgressEvidence, self.progress_reader(evidence_id))
        require(evidence.evidence_id == evidence_id and evidence.program_sha256 == digest(offer.proposal.program)
                and evidence.history_scope == context.provenance.history_scope
                and evidence.build_sha256 == context.provenance.build_sha256
                and evidence.save_head_sha256 == context.provenance.save_head_sha256
                and evidence.save_generation == context.provenance.save_generation,
                "progress_current_head_mismatch")
        require(evidence.authority == ("native_observed" if self.mode == "native" else "synthetic_fixture"), "progress_authority_mismatch")
        require(all(n < len(offer.proposal.program.nodes) for n in evidence.completed_nodes), "progress_node_bounds")
        if evidence.complete:
            require(any(n.id in evidence.completed_nodes and n.op == "end" and n.outcome == evidence.outcome
                        for n in offer.proposal.program.nodes), "progress_terminal_evidence_required")
        raw = canonical(evidence)
        with self._connect() as db:
            old = db.execute("SELECT * FROM director_progress WHERE id=?", (evidence_id,)).fetchone()
            require(old is None or old["payload"] == raw and old["offer"] == offer.offer_id, "progress_receipt_conflict")
            db.execute("INSERT OR IGNORE INTO director_progress VALUES(?,?,?,?)", (evidence_id, offer.offer_id, raw, digest(evidence)))
        return evidence

    def complete(self, context, offer_id, *, evidence_id):
        with self.lock:
            context, scope = self._context(context)
            offer = self._read(offer_id, scope)
            require(offer.status in {"accepted", "completed"}, "accepted_offer_required")
            evidence = self._progress(evidence_id, offer, context)
            require(evidence.complete, "completion_not_observed")
            with self._connect() as db:
                db.execute("UPDATE director_offers SET status='completed' WHERE id=?", (offer_id,))
            return self._read(offer_id, scope)

    def successor(self, context, offer_id, *, request_id, evidence_id, goal, preference="research",
                  resource_limits=None, task="negotiate", npc_id="reception"):
        """Append a future proposal while retaining exact completed accepted nodes."""
        require(task in {"negotiate", "followup"}, "successor_task")
        with self.lock:
            context, scope = self._context(context)
            parent = self._read(offer_id, scope)
            require(parent.status in {"accepted", "completed"}, "accepted_offer_required")
            evidence = self._progress(evidence_id, parent, context)
            require(task != "followup" or evidence.complete, "followup_requires_observed_completion")
            retained = tuple(digest(parent.proposal.program.nodes[n]) for n in evidence.completed_nodes)
            irreversible = {cap.id for cap in self.registry.capabilities if cap.kind == "installation"}
            forbidden = tuple((n.capability, n.arguments) for n in parent.proposal.program.nodes
                              if n.id in evidence.completed_nodes and n.capability in irreversible)
            intent = PlannerIntent(goal=goal, preferred_styles=(preference,), resource_limits=resource_limits or {},
                task=task, retained_program_sha256=digest(parent.proposal.program), retained_node_hashes=retained,
                retained_effect_receipts=evidence.receipt_ids, forbidden_actions=forbidden,
                observed_outcomes=(evidence.outcome,) if evidence.outcome != "none" else ())
            proposal = parse(ProducedProgram, self.producer.produce(request_id, context, self.registry, self.rules,
                                                                   npc_id=npc_id, intent=intent))
            admit(proposal.program, self.registry,
                  trainer_admission_context(context, self.registry, self.rules, intent=intent, npc_id=npc_id), mode=self.mode)
            require(proposal.structure_sha256 != parent.proposal.structure_sha256, "successor_requires_mechanical_change")
            require(not any((n.capability, n.arguments) in forbidden for n in proposal.program.nodes if n.op == "action"),
                    "retained_effect_repeated")
            successor = Offer(offer_id=digest({"parent": offer_id, "request": request_id, "package": digest(proposal.program)}),
                history_scope=context.provenance.history_scope, context_incarnation_sha256=self._incarnation(context),
                proposal=proposal, style=preference,
                status="successor_pending", parent_offer_id=offer_id,
                retained_node_hashes=retained, retained_receipt_ids=evidence.receipt_ids)
            return self._put(successor, context.provenance.revision)

    def activate_successor(self, *args, **kwargs):
        # This standalone host API has no native consent/receipt adapter.
        # Controller replacement belongs to the separately bound HNS1 service.
        raise ValueError("native_successor_activation_unqualified")

    def stats(self, context):
        context, scope = self._context(context)
        with self._connect() as db:
            rows = db.execute("SELECT status,count(*) AS n FROM director_offers WHERE scope=? GROUP BY status", (scope,))
            return {row["status"]: row["n"] for row in rows}
