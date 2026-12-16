"""Scoped NPC proposals deferred until a real native project request.

The broker stores intent and status only. It neither allocates native slots nor
accepts a program, spends inventory, or treats generated goals as player choices.
Every SQLite connection belongs to the caller for one short transaction.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import time

from game_agents.public_lore import validate_public_text
from game_agents.quest_program import canonical, digest, require
from game_agents.quest_program_producer import PlannerIntent, ROLES
from game_agents.trainer_context import TrainerGameContext, NpcTimeContext
from companion.project_preferences import PreferenceJournal, preference_command

STYLES = frozenset({"exploration", "combat", "care", "research", "novelty", "challenge"})
STATES = frozenset({"awaiting_native_context", "planning", "ready", "active", "paused", "completed", "unavailable", "unknown", "expired"})


def player_constraints(utterance):
    """Small explicit EN/PT grammar; other prose stays intent, never a fact."""
    command = preference_command(utterance)
    limit = command["patch"].get("sample_limit")
    return {"avoid_combat": command["patch"].get("avoid_combat", False),
            "resource_limits": {} if limit is None else {"prepared_sample": limit}, "reset": command["reset"]}


def player_preference_command(utterance):
    return preference_command(utterance)["kind"]


@dataclass(frozen=True)
class ProjectRequest:
    job_id: str
    npc_id: str
    language: str
    goal: str
    preferred_styles: tuple[str, ...]
    resource_limits: dict[str, int]
    avoid_combat: bool
    player_utterance: str
    intent_source: str = "npc_suggestion"
    style_weights: dict[str, int] = field(default_factory=dict)
    preference_revision: int = 0
    npc_time: dict | None = None

    def __post_init__(self):
        require(type(self.job_id) is str and re.fullmatch(r"[a-f0-9]{64}", self.job_id)
                and self.npc_id in ROLES and self.language in {"en", "pt-BR"}
                and type(self.goal) is str and 0 < len(self.goal) <= 160
                and type(self.avoid_combat) is bool and self.intent_source == "npc_suggestion", "project_request_shape")
        require(type(self.preferred_styles) is tuple and len(self.preferred_styles) <= 3
                and set(self.preferred_styles) <= STYLES and len(set(self.preferred_styles)) == len(self.preferred_styles)
                and type(self.resource_limits) is dict and set(self.resource_limits) <= {"prepared_sample"}
                and all(type(v) is int and 0 <= v <= 999 for v in self.resource_limits.values()), "project_request_constraints")
        validate_public_text(self.goal)
        player_constraints(self.player_utterance)
        require(type(self.style_weights) is dict and set(self.style_weights) <= STYLES
                and all(type(v) is int and -2 <= v <= 2 for v in self.style_weights.values())
                and type(self.preference_revision) is int and self.preference_revision >= 0, "project_request_preferences")
        if self.npc_time is not None:
            timing = NpcTimeContext.model_validate_json(canonical(self.npc_time))
            require(timing.npc_id == self.npc_id, "project_contact_npc_mismatch")

    def planner_intent(self, base):
        require(isinstance(base, PlannerIntent), "project_base_intent")
        limits = dict(base.resource_limits)
        for name, limit in self.resource_limits.items():
            limits[name] = min(limits.get(name, limit), limit)
        forbidden = tuple(dict.fromkeys(base.forbidden_actions + (((9, (0,)),) if self.avoid_combat else ())))
        styles = self.preferred_styles
        if any(self.style_weights.values()):
            styles = tuple(sorted(STYLES, key=lambda s: (-self.style_weights.get(s, 0),
                styles.index(s) if s in styles else 6, s)))
        return PlannerIntent.model_validate({**base.model_dump(), "goal": self.goal,
            "preferred_styles": styles, "resource_limits": limits,
            "forbidden_actions": forbidden, "player_utterance": self.player_utterance,
            "npc_time": None if self.npc_time is None else NpcTimeContext.model_validate_json(canonical(self.npc_time))})


class ProjectRequestBroker:
    def __init__(self, path, *, build_sha256, branch, clock=None):
        require(re.fullmatch(r"[a-f0-9]{64}", build_sha256) is not None, "project_broker_build")
        require(type(branch) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", branch), "project_broker_branch")
        self.path, self.build, self.branch = Path(path), build_sha256, branch
        self.clock = clock or (lambda: int(time.time()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS project_broker_config(build TEXT,branch TEXT);
              CREATE TABLE IF NOT EXISTS npc_project_jobs(
                id TEXT PRIMARY KEY,event TEXT NOT NULL UNIQUE,scope TEXT NOT NULL,history TEXT NOT NULL,
                npc TEXT NOT NULL,locale TEXT NOT NULL,binding TEXT NOT NULL,body TEXT NOT NULL,
                state TEXT NOT NULL,native_job TEXT UNIQUE,package TEXT,created INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS project_player_constraints(
                event TEXT PRIMARY KEY,history TEXT NOT NULL,body TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS project_native_heads(native_key TEXT PRIMARY KEY,id TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS project_publications(
                job_id TEXT PRIMARY KEY,instance_id TEXT NOT NULL,serial INTEGER NOT NULL,
                package TEXT NOT NULL,checksum TEXT NOT NULL);
            """)
            row = db.execute("SELECT build,branch FROM project_broker_config").fetchone()
            require(row is None or row == (build_sha256, branch), "project_broker_scope_changed")
            if row is None: db.execute("INSERT INTO project_broker_config VALUES(?,?)", (build_sha256, branch))
        self.preferences = PreferenceJournal(self.path, build_sha256=build_sha256)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=.2)
        self.path.chmod(0o600)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            with db: yield db
        finally:
            db.close()

    def close(self):
        pass  # Connections are short-lived, never shared across workers.

    def _binding(self, context):
        context = TrainerGameContext.model_validate(context)
        p = context.provenance
        require(p.build_sha256 == self.build and p.branch_id == self.branch
                and p.source == "native_live" and p.native_epoch > 0
                and re.fullmatch(r"native-[a-f0-9]{32}", p.save_history_id), "project_native_context_required")
        session_base = p.session_id.split("-")[0]
        require(re.fullmatch(r"[a-f0-9]{32,64}", session_base), "project_launcher_binding")
        launch = session_base[:32]
        history = digest([self.build, p.history_scope])
        return context, digest([history, launch, p.native_epoch]), history

    def bound(self, context, *, npc_id, request_id, player_utterance="", fresh=False):
        context, scope, history = self._binding(context)
        require(fresh is True and 0 <= self.clock() - context.provenance.observed_at <= 30,
                "project_fresh_context_required")
        require(npc_id in ROLES and type(request_id) is str and re.fullmatch(r"[a-f0-9]{64}", request_id),
                "project_npc_request_binding")
        player_constraints(player_utterance)
        return BoundProjectRequests(self, context, scope, history, npc_id, request_id, player_utterance)

    def _preference_snapshot(self, context, db):
        history = self.preferences.scope(context)
        old = db.execute("SELECT event,body FROM project_player_constraints WHERE history=? ORDER BY rowid DESC LIMIT 1", (history,)).fetchone()
        if old:
            legacy = json.loads(old[1])
            patch = {"avoid_combat": legacy["avoid_combat"], "sample_limit": legacy["resource_limits"].get("prepared_sample")}
        else:
            patch = {}
        self.preferences.seed_legacy(context, source="broker", patch=patch,
                                     event_id=digest(["legacy", history, old]), db=db)
        return self.preferences.snapshot(context, db=db)

    def _preferences(self, bound, *, correct=False):
        context, scope, _ = self._binding(bound.context)
        require(scope == bound.scope and 0 <= self.clock() - context.provenance.observed_at <= 30,
                "project_fresh_context_required")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            result = self._preference_snapshot(context, db)
            status = "preferences"
            if correct:
                command = preference_command(bound.player_utterance)
                status = "preferences_unchanged"
                if command["kind"] == "correct":
                    event_id = digest([scope, bound.npc_id, bound.request_id, "preferences"])
                    replay = self.preferences.has_event(context, event_id, db=db)
                    result = self.preferences.apply(context, event_id=event_id,
                        source="explicit_player_text", patch=command["patch"], reset=command["reset"],
                        utterance=bound.player_utterance, npc_id=bound.npc_id, db=db)
                    # Unclaimed suggestions may be reconsidered under the new
                    # explicit settings. Started jobs and published/accepted
                    # pins retain their original immutable input and budgets.
                    if not replay:
                        db.execute("UPDATE npc_project_jobs SET state='expired' WHERE history=? AND state='awaiting_native_context'",
                                   (bound.history,))
                    status = "preferences_reset" if command["reset"] else "preferences_updated"
            return {**result, "status": status, "language": context.language, "native_acceptance": False,
                    "focus": preference_command(bound.player_utterance)["focus"] if not correct else None}

    def _request(self, bound, *, goal, preferred_styles=(), resource_limits=None, intent_source="npc_suggestion"):
        require(intent_source == "npc_suggestion" and type(goal) is str and 0 < len(goal) <= 160, "project_goal_bounds")
        validate_public_text(goal)
        require(type(preferred_styles) in {tuple, list} and len(preferred_styles) <= 3
                and all(type(s) is str and s in STYLES for s in preferred_styles)
                and len(set(preferred_styles)) == len(preferred_styles), "project_styles")
        resource_limits = {} if resource_limits is None else resource_limits
        require(type(resource_limits) is dict and set(resource_limits) <= {"prepared_sample"}
                and all(type(v) is int and 0 <= v <= 999 for v in resource_limits.values()), "project_resource_limits")
        context, scope, history = self._binding(bound.context)
        require(scope == bound.scope and 0 <= self.clock() - context.provenance.observed_at <= 30,
                "project_fresh_context_required")
        event = digest([scope, bound.npc_id, bound.request_id])
        input_binding = digest([digest(context.local_record()), goal, preferred_styles, resource_limits, bound.player_utterance])
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT id,binding,state FROM npc_project_jobs WHERE event=?", (event,)).fetchone()
            if old:
                require(old[1] == input_binding, "project_request_rebinding")
                return self._status(old[0], old[2], context.language)
            db.execute("UPDATE npc_project_jobs SET state='expired' WHERE history=? AND scope<>? AND state='awaiting_native_context'", (history, scope))
            if db.execute("SELECT count(*) FROM npc_project_jobs WHERE scope=? AND state IN ('awaiting_native_context','planning')", (scope,)).fetchone()[0] >= 4:
                return self._status(None, "unavailable", context.language)
            explicit = player_constraints(bound.player_utterance)
            preferences = self._preference_snapshot(context, db)
            command = preference_command(bound.player_utterance)
            if command["kind"] == "correct":
                db.execute("INSERT INTO project_player_constraints VALUES(?,?,?)", (event, history, canonical(explicit)))
                preferences = self.preferences.apply(context, event_id=event, source="explicit_player_text",
                    patch=command["patch"], reset=command["reset"], utterance=bound.player_utterance, npc_id=bound.npc_id, db=db)
            declared = preferences["explicit"]
            limits = dict(resource_limits)
            if declared["sample_limit"] is not None:
                limits["prepared_sample"] = min(limits.get("prepared_sample", declared["sample_limit"]), declared["sample_limit"])
            # Retain the exact player wording separately from the NPC suggestion.
            record = ProjectRequest(job_id=digest([event, input_binding]), npc_id=bound.npc_id,
                language=context.language, goal=goal, preferred_styles=tuple(preferred_styles), resource_limits=limits,
                avoid_combat=declared["avoid_combat"], player_utterance=bound.player_utterance,
                style_weights=declared["style_weights"], preference_revision=preferences["revision"],
                npc_time=None if context.npc_time is None else context.npc_time.model_dump(mode="json"))
            db.execute("INSERT INTO npc_project_jobs VALUES(?,?,?,?,?,?,?,?,'awaiting_native_context',NULL,NULL,?)",
                (record.job_id, event, scope, history, bound.npc_id, context.language, input_binding,
                 canonical({"payload":record.__dict__, "sha256":digest(record.__dict__)}), self.clock()))
        return self._status(record.job_id, "awaiting_native_context", context.language)

    @staticmethod
    def _status(job_id, state, language):
        return {"job_id": job_id, "status": state, "language": language, "native_acceptance": False}

    def _inspect(self, bound, job_id=None):
        require(job_id is None or type(job_id) is str and re.fullmatch(r"[a-f0-9]{64}", job_id), "project_job_id")
        _, scope, _ = self._binding(bound.context)
        require(scope == bound.scope and 0 <= self.clock() - bound.context.provenance.observed_at <= 30,
                "project_fresh_context_required")
        with self.connect() as db:
            if job_id is None:
                row = db.execute("SELECT id,state,scope FROM npc_project_jobs WHERE history=? AND npc=? AND locale=? ORDER BY rowid DESC LIMIT 1",
                    (bound.history, bound.npc_id, bound.context.language)).fetchone()
            else:
                row = db.execute("SELECT id,state,scope FROM npc_project_jobs WHERE id=? AND history=? AND npc=? AND locale=?",
                    (job_id, bound.history, bound.npc_id, bound.context.language)).fetchone()
            publication = None if row is None else db.execute(
                "SELECT job_id,instance_id,serial,package,checksum FROM project_publications WHERE job_id=?", (row[0],)).fetchone()
        if row is not None and publication is not None:
            require(digest(list(publication[:4])) == publication[4], "project_publication_corrupt")
            # This is a view of the current native project, never a durable claim
            # that a proposal was accepted or that an old save includes its future.
            identity = f"instance:{publication[1]}:serial:{publication[2]}"
            progress = bound.context.progress
            if identity in progress.completed_quests:
                return self._status(row[0], "completed", bound.context.language)
            if identity in progress.active_quests:
                return self._status(row[0], "active", bound.context.language)
            if identity in getattr(progress, "inactive_quests", ()):
                return self._status(row[0], "paused", bound.context.language)
        return self._status(None, "not_found", bound.context.language) if row is None else self._status(
            row[0], row[1] if row[2] == bound.scope else "expired", bound.context.language)

    @staticmethod
    def _record(body):
        stored = json.loads(body)
        require(set(stored) == {"payload", "sha256"} and digest(stored["payload"]) == stored["sha256"], "project_job_corrupt")
        values = stored["payload"]; values["preferred_styles"] = tuple(values["preferred_styles"])
        return ProjectRequest(**values)

    def claim(self, context, *, native_job):
        context, scope, history = self._binding(context)
        require(type(native_job) is str and re.fullmatch(r"[a-f0-9]{64}", native_job), "project_native_job")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT j.body,j.scope,j.locale,j.state FROM npc_project_jobs j "
                "JOIN project_native_heads h ON h.id=j.id WHERE h.native_key=?", (native_job,)).fetchone()
            if row:
                require(row[1:3] == (scope, context.language), "project_native_job_scope_changed")
                if row[3] in {"planning", "ready"}: return self._record(row[0])
                replacement = db.execute("SELECT body FROM npc_project_jobs WHERE scope=? AND locale=? "
                    "AND state='awaiting_native_context' ORDER BY rowid LIMIT 1", (scope, context.language)).fetchone()
                require(replacement is not None, "project_job_" + row[3])
                old, new = self._record(row[0]), self._record(replacement[0])
                require(bool(new.player_utterance) and (new.player_utterance, new.goal, new.resource_limits, new.avoid_combat)
                        != (old.player_utterance, old.goal, old.resource_limits, old.avoid_combat), "project_explicit_correction_required")
            db.execute("UPDATE npc_project_jobs SET state='expired' WHERE history=? AND scope<>? AND state='awaiting_native_context'", (history, scope))
            row = db.execute("SELECT id,body,locale FROM npc_project_jobs WHERE scope=? AND state='awaiting_native_context' ORDER BY rowid LIMIT 1", (scope,)).fetchone()
            if row is None:
                # Explicit host preferences survive a new project, while model
                # suggestions alone never change later requests or native history.
                declared = db.execute("SELECT p.event,p.body,j.body FROM project_player_constraints p "
                    "JOIN npc_project_jobs j ON j.event=p.event WHERE p.history=? ORDER BY p.rowid DESC LIMIT 1", (history,)).fetchone()
                preferences = self._preference_snapshot(context, db)
                limits = preferences["explicit"]
                if not (limits["avoid_combat"] or limits["sample_limit"] is not None or any(limits["style_weights"].values())): return None
                latest = db.execute("SELECT body FROM project_preference_events WHERE scope=? ORDER BY rowid DESC LIMIT 1", (history,)).fetchone()
                latest = json.loads(latest[0]) if latest else {}
                prior = self._record(declared[2]) if declared else None
                record = ProjectRequest(job_id=digest([native_job, preferences, "declared-player-limits"]),
                    npc_id=latest.get("npc_id") or (prior.npc_id if prior else "reception"), language=context.language,
                    goal="Find a useful project within the player's limits.", preferred_styles=(),
                    resource_limits={} if limits["sample_limit"] is None else {"prepared_sample": limits["sample_limit"]},
                    avoid_combat=limits["avoid_combat"], player_utterance=latest.get("utterance", prior.player_utterance if prior else ""),
                    style_weights=limits["style_weights"], preference_revision=preferences["revision"])
                body = canonical({"payload":record.__dict__, "sha256":digest(record.__dict__)})
                db.execute("INSERT INTO npc_project_jobs VALUES(?,?,?,?,?,?,?,?,'planning',?,NULL,?)",
                    (record.job_id, digest([native_job, "declared-player-limits"]), scope, history, record.npc_id,
                     context.language, digest([native_job, preferences]), body, digest([native_job,record.job_id]), self.clock()))
                db.execute("INSERT OR REPLACE INTO project_native_heads VALUES(?,?)", (native_job,record.job_id))
                return record
            require(row[2] == context.language, "project_job_locale_changed")
            db.execute("UPDATE npc_project_jobs SET state='planning',native_job=? WHERE id=?", (digest([native_job,row[0]]), row[0]))
            db.execute("INSERT OR REPLACE INTO project_native_heads VALUES(?,?)", (native_job,row[0]))
            return self._record(row[1])

    def finish(self, request, *, state, package=None):
        require(isinstance(request, ProjectRequest) and state in {"ready", "unavailable", "unknown"}
                and (state != "ready" or type(package) is str and re.fullmatch(r"[a-f0-9]{64}", package)), "project_job_result")
        with self.connect() as db:
            row = db.execute("SELECT state,package FROM npc_project_jobs WHERE id=?", (request.job_id,)).fetchone()
            require(row is not None and (row[0] == "planning" or row == (state, package)), "project_job_result_changed")
            db.execute("UPDATE npc_project_jobs SET state=?,package=? WHERE id=?", (state, package, request.job_id))

    def publish(self, request, *, instance_id, serial, package):
        """Bind a validated retained proposal; native observations alone activate it."""
        require(isinstance(request, ProjectRequest) and type(instance_id) is str
                and re.fullmatch(r"[a-f0-9]{32}", instance_id) and type(serial) is int
                and 0 < serial < 0xffffffff and type(package) is str
                and re.fullmatch(r"[a-f0-9]{64}", package), "project_publication_binding")
        values = (request.job_id, instance_id, serial, package)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state,package,body FROM npc_project_jobs WHERE id=?", (request.job_id,)).fetchone()
            require(row is not None and self._record(row[2]) == request
                    and (row[0] == "planning" or row[:2] == ("ready", package)), "project_job_result_changed")
            old = db.execute("SELECT job_id,instance_id,serial,package,checksum FROM project_publications WHERE job_id=?",
                             (request.job_id,)).fetchone()
            expected = (*values, digest(list(values)))
            require(old is None or old == expected, "project_publication_changed")
            db.execute("INSERT OR IGNORE INTO project_publications VALUES(?,?,?,?,?)", expected)
            db.execute("UPDATE npc_project_jobs SET state='ready',package=? WHERE id=?", (package, request.job_id))

    def reconcile_publication(self, *, native_job, instance_id, serial, package, language):
        """Recover only an already claimed job from validated immutable bytes."""
        require(type(native_job) is str and re.fullmatch(r"[a-f0-9]{64}", native_job)
                and language in {"en", "pt-BR"}, "project_publication_scope")
        with self.connect() as db:
            row = db.execute("SELECT j.body,j.state,j.package,j.locale FROM npc_project_jobs j "
                "JOIN project_native_heads h ON h.id=j.id WHERE h.native_key=?", (native_job,)).fetchone()
        if row is None or row[1] not in {"planning", "ready"} or row[3] != language:
            return False
        if row[2] is not None and row[2] != package:
            return False
        self.publish(self._record(row[0]),instance_id=instance_id,serial=serial,package=package)
        return True


@dataclass(frozen=True)
class BoundProjectRequests:
    broker: ProjectRequestBroker
    context: TrainerGameContext
    scope: str
    history: str
    npc_id: str
    request_id: str
    player_utterance: str

    def request_project(self, goal, preferred_styles=(), resource_limits=None, intent_source="npc_suggestion"):
        return self.broker._request(self, goal=goal, preferred_styles=preferred_styles,
            resource_limits=resource_limits, intent_source=intent_source)

    def inspect_project_job(self, job_id=None):
        return self.broker._inspect(self, job_id)

    def inspect_project_preferences(self):
        return self.broker._preferences(self)

    def correct_project_preferences(self):
        return self.broker._preferences(self, correct=True)
