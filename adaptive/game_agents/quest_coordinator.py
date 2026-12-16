"""Bounded, synthetic V19 quest coordination; no native save or network adapter.

The existing indicator calculation is reused. Only explicit fixture-player
events can change this local rehearsal's progress/inventory. Presentation, NPC
memory and world guidance are separate from that authoritative fixture state.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal, get_origin

from pydantic import BaseModel, ConfigDict, Field, model_validator

from game_agents.npc_quest_generator import _native_widths
from game_agents.public_lore import validate_public_value
from genetics import lab_simulation

Role = Literal["researcher", "observer", "guide"]
ROLES = ("researcher", "observer", "guide")
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Counter = Annotated[int, Field(ge=0, le=65535)]
MAX_INSTANCES = 16
MAX_CONTEXTS = 32
MAX_TURNS = 64
MAX_EVENTS = 128
MAX_CHECKPOINTS = 16
MAX_BYTES = 32768


def canonical(value: object) -> str:
    return lab_simulation.canonical(value).decode("ascii")


def digest(value: object) -> str:
    return sha256(canonical(value).encode("ascii")).hexdigest()


class CoordinatorError(ValueError):
    """Safe fixed codes: never reflect rejected input in a public failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise CoordinatorError(code)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              hide_input_in_errors=True, revalidate_instances="always")

    @model_validator(mode="before")
    @classmethod
    def literal_types(cls, value):
        if isinstance(value, dict):
            value = dict(value)
            # Before validators otherwise lose strict JSON-array -> tuple
            # handling in Pydantic. Only declared immutable sequence fields
            # accept arrays; all scalar type checks remain strict.
            for name, field in cls.model_fields.items():
                if get_origin(field.annotation) is tuple and isinstance(value.get(name), list):
                    value[name] = tuple(value[name])
            for name in ("schema_version", "definition_version", "medium_cost"):
                if name in value:
                    require(type(value[name]) is int, "invalid_input")
            if "allow_free_text" in value:
                require(value["allow_free_text"] is False, "invalid_input")
        return value


class Text(Strict):
    en: str = Field(min_length=1, max_length=65)
    pt: str = Field(min_length=1, max_length=65)

    @model_validator(mode="after")
    def validate_copy(self):
        validate_public_value(self.model_dump())
        widths = _native_widths()
        for value in (self.en, self.pt):
            lines = value.split("\n")
            require(len(lines) <= 2, "text_bounds")
            for line in lines:
                require(bool(re.fullmatch(r"[ -~]{1,32}", line)), "text_bounds")
                require(not any(char in line for char in "{}$\\"), "text_bounds")
                require(all(char in widths for char in line)
                        and sum(widths[char] for char in line) <= 200, "text_bounds")
        return self


class NpcBinding(Strict):
    role: Role
    npc_id: Literal["mira", "ada", "ivo"]
    purpose: Text


class QuestDefinition(Strict):
    schema_version: Literal[1] = 1
    quest_id: Literal["helix-indicator-interview-v19"] = "helix-indicator-interview-v19"
    definition_version: Literal[1] = 1
    status: Literal["synthetic_host_fixture"] = "synthetic_host_fixture"
    canon_ref: Literal["helix-public-laboratory-v1"] = "helix-public-laboratory-v1"
    title: Text
    objective: Text
    npcs: tuple[NpcBinding, ...] = Field(min_length=3, max_length=3)
    handler_id: Literal["indicator-assay-fixture-v1"] = "indicator-assay-fixture-v1"
    model_id: Literal["helix-indicator-hill-v1"] = "helix-indicator-hill-v1"
    medium_cost: Literal[1] = 1
    completion: Literal["one_bound_assay_receipt"] = "one_bound_assay_receipt"
    implementation_sha256: Hash
    calculation_sha256: Hash

    @model_validator(mode="after")
    def bindings(self):
        require({npc.role: npc.npc_id for npc in self.npcs}
                == {"researcher": "mira", "observer": "ada", "guide": "ivo"}, "npc_binding")
        validate_public_value(self.model_dump(mode="json"))
        return self


def fixture_definition() -> QuestDefinition:
    """One fixed public definition. Hash pins implementation, not native readiness."""
    return QuestDefinition(
        title=Text(en="A small comparison", pt="Uma pequena comparacao"),
        objective=Text(en="Compare an indicator response.", pt="Compare a resposta do indicador."),
        npcs=(
            NpcBinding(role="researcher", npc_id="mira", purpose=Text(
                en="Prepare the controlled assay.", pt="Prepare o ensaio controlado.")),
            NpcBinding(role="observer", npc_id="ada", purpose=Text(
                en="Choose what to compare.", pt="Escolha o que comparar.")),
            NpcBinding(role="guide", npc_id="ivo", purpose=Text(
                en="Recall the next step.", pt="Relembre o proximo passo.")),
        ),
        implementation_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
        calculation_sha256=sha256(Path(lab_simulation.__file__).read_bytes()).hexdigest(),
    )


class Scope(Strict):
    world_id: ID
    player_id: ID
    save_history_id: ID
    branch_id: ID


class WorldFact(Strict):
    fact_id: ID
    kind: Literal["clue", "confirmed_fact", "belief"]
    evidence_id: ID
    text: Text
    npc_scope: tuple[Role, ...] = Field(min_length=1, max_length=3)
    attributed_to: ID | None = None
    origin: Literal["synthetic_fixture"] = "synthetic_fixture"

    @model_validator(mode="after")
    def evidence(self):
        require(len(set(self.npc_scope)) == len(self.npc_scope), "fact_scope")
        require((self.kind == "belief") == (self.attributed_to is not None), "belief_attribution")
        validate_public_value(self.model_dump(mode="json"))
        return self


class WorldContextProjection(Strict):
    world_id: ID
    context_version: Counter
    previous_sha256: Hash | None = None
    director_plan_ref: ID
    confirmed_event_head: ID
    canon_ref: Literal["helix-public-laboratory-v1"] = "helix-public-laboratory-v1"
    origin: Literal["synthetic_fixture"] = "synthetic_fixture"
    facts: tuple[WorldFact, ...] = Field(default=(), max_length=16)

    @model_validator(mode="after")
    def unique_facts(self):
        require(len({fact.fact_id for fact in self.facts}) == len(self.facts), "duplicate_fact")
        validate_public_value(self.model_dump(mode="json"))
        return self


def fixture_context(world_id: str = "fixture-world") -> WorldContextProjection:
    return WorldContextProjection(world_id=world_id, context_version=0,
        director_plan_ref="fixture-plan-0", confirmed_event_head="fixture-head-0")


class FixtureEnvironment(Strict):
    """Trusted synthetic adapter state, never an inferred native observation."""
    environment_revision: Counter = 0
    save_anchor: Hash
    save_format: Literal["synthetic-v19"] = "synthetic-v19"
    individual_id: ID
    individual_sha256: Hash
    individual_occurrences: int = Field(default=1, ge=0, le=2)
    availability: Literal["ready", "boxed", "fainted", "missing"] = "ready"
    location: Literal["mira", "ada", "ivo", "elsewhere"] = "ada"
    field_guide: bool = True
    reader: bool = True
    medium: int = Field(default=1, ge=0, le=99)


class SaveBinding(Strict):
    save_anchor: Hash
    individual_id: ID
    individual_sha256: Hash


class QuestProgress(Strict):
    status: Literal["offered", "active", "completed"] = "offered"
    revision: Counter = 0
    accepted_start_receipt: ID | None = None
    interest: Literal["none", "sheltered", "exposed"] = "none"
    condition_confirmed: bool = False
    hypothesis: Literal["none", "stable", "sensitive"] = "none"
    assay_receipt: ID | None = None
    outcome: Literal["none", "stable", "sensitive"] = "none"
    confirmed_facts: tuple[WorldFact, ...] = Field(default=(), max_length=1)

    @model_validator(mode="after")
    def possible(self):
        require((self.status == "offered") == (self.accepted_start_receipt is None), "progress_invalid")
        if self.status == "offered":
            require(self.interest == self.hypothesis == self.outcome == "none"
                    and self.revision == 0 and not self.confirmed_facts
                    and not self.condition_confirmed, "progress_invalid")
        else:
            require(self.revision > 0, "progress_invalid")
        require(not self.condition_confirmed or self.interest != "none", "progress_invalid")
        require(self.hypothesis == "none" or self.condition_confirmed, "progress_invalid")
        complete = self.status == "completed"
        require(complete == (self.assay_receipt is not None)
                == (self.outcome != "none") == bool(self.confirmed_facts), "progress_invalid")
        if complete:
            require(self.hypothesis != "none" and self.revision >= 3
                    and self.confirmed_facts[0].evidence_id == self.assay_receipt, "progress_invalid")
        return self


class QuestInstance(Strict):
    instance_id: ID
    scope: Scope
    definition_sha256: Hash
    binding: SaveBinding
    progress: QuestProgress
    environment: FixtureEnvironment
    parent_checkpoint_sha256: Hash | None = None


class TurnRequest(Strict):
    origin: Literal["fixture_player"] = "fixture_player"
    run_id: ID
    instance_id: ID
    scope: Scope
    npc_role: Role
    language: Literal["en", "pt"] = "en"
    expected_revision: Counter
    context_version: Counter
    context_sha256: Hash
    environment_sha256: Hash
    session: ID
    epoch: Counter
    sequence: Counter


class Choice(Strict):
    id: ID
    label: Text

    @model_validator(mode="after")
    def short_choice(self):
        for label in (self.label.en, self.label.pt):
            require("\n" not in label and 2 <= len(label.split()) <= 3, "choice_bounds")
        return self


class PromptPacket(Strict):
    tool: Literal["ask_user_question"] = "ask_user_question"
    prompt_id: ID
    run_id: ID
    instance_id: ID
    scope: Scope
    definition_sha256: Hash
    npc_role: Role
    language: Literal["en", "pt"]
    expected_revision: Counter
    context_version: Counter
    context_sha256: Hash
    environment_sha256: Hash
    question: Text
    choices: tuple[Choice, ...] = Field(min_length=1, max_length=3)
    allow_free_text: Literal[False] = False
    cancel_button: Literal["B"] = "B"
    after_delivery: Literal["yield_until_player_input"] = "yield_until_player_input"

    @model_validator(mode="after")
    def unique_choices(self):
        require(len({choice.id for choice in self.choices}) == len(self.choices), "duplicate_choice")
        return self


class ConversationRun(Strict):
    request: TurnRequest
    packet: PromptPacket
    packet_sha256: Hash
    delivery_status: Literal["generated_unconfirmed", "choice_pending", "resolved", "cancelled", "stale"]
    selected_choice: ID | None = None


class PlayerEvent(Strict):
    origin: Literal["fixture_player"] = "fixture_player"
    event_id: ID
    instance_id: ID
    scope: Scope
    expected_revision: Counter
    context_version: Counter
    context_sha256: Hash
    environment_sha256: Hash
    prompt_id: ID
    packet_sha256: Hash
    choice_id: ID
    session: ID
    epoch: Counter
    sequence: Counter


def _data(model: BaseModel) -> dict:
    return model.model_dump(mode="json")


def _parse(model, value):
    try:
        raw = canonical(_data(value) if isinstance(value, BaseModel) else value)
        require(len(raw.encode("ascii")) <= MAX_BYTES, "payload_bounds")
        return model.model_validate_json(raw)
    except (ValueError, TypeError, RecursionError) as exc:
        raise CoordinatorError("invalid_input") from None


def _changed(model, **updates):
    return _parse(type(model), _data(model) | updates)


def _choice(identifier, en, pt):
    return Choice(id=identifier, label=Text(en=en, pt=pt))


def _menu(instance: QuestInstance, role: Role):
    progress = instance.progress
    later = _choice("leave", "Maybe later", "Mais tarde")
    if progress.status == "completed":
        return Text(en="What next?", pt="Qual o proximo passo?"), (
            _choice("review_notes", "Review notes", "Rever notas"),
            _choice("leave", "Leave now", "Sair agora"))
    if role == "observer" or (role == "researcher" and progress.interest == "none"):
        return Text(en="What would you compare?", pt="O que quer comparar?"), (
            _choice("interest_sheltered", "Sheltered water", "Agua abrigada"),
            _choice("interest_exposed", "Exposed water", "Agua exposta"), later)
    if role == "guide":
        return Text(en="Who would you visit?", pt="Quem quer visitar?"), (
            _choice("visit_observer", "Visit observer", "Visitar observadora"),
            _choice("visit_researcher", "Visit researcher", "Visitar pesquisadora"), later)
    if not progress.condition_confirmed:
        return Text(en="Use your comparison plan?", pt="Usar seu plano de comparacao?"), (
            _choice("use_plan", "Use my plan", "Usar meu plano"),
            _choice("compare_again", "Compare again", "Comparar novamente"),
            _choice("leave", "Leave now", "Sair agora"))
    if progress.hypothesis == "none":
        return Text(en="How might it respond?", pt="Como pode responder?"), (
            _choice("predict_stable", "Stay steady", "Ficar estavel"),
            _choice("predict_sensitive", "React strongly", "Reagir bastante"), later)
    return Text(en="Use one medium to test?", pt="Usar um meio no teste?"), (
        _choice("run_assay", "Run assay", "Fazer ensaio"),
        _choice("review_prediction", "Review prediction", "Rever previsao"), later)


class QuestCoordinator:
    """One local SQLite authority for at most sixteen synthetic instances.

    Public API calls parse a strict bounded schema. BEGIN IMMEDIATE covers final
    state validation, inventory, progress, conversation resolution and receipt.
    No model callback, IO operation or native command occurs within that commit.
    """

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(path, timeout=2, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA trusted_schema=OFF")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS definitions (
                digest TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS contexts (
                world TEXT NOT NULL, version INTEGER NOT NULL, digest TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(world, version));
            CREATE TABLE IF NOT EXISTS instances (
                id TEXT PRIMARY KEY, world TEXT NOT NULL, player TEXT NOT NULL,
                history TEXT NOT NULL, branch TEXT NOT NULL, payload TEXT NOT NULL,
                digest TEXT NOT NULL, UNIQUE(world, player, history, branch));
            CREATE TABLE IF NOT EXISTS conversations (
                run TEXT PRIMARY KEY, instance TEXT NOT NULL REFERENCES instances(id),
                world TEXT NOT NULL, player TEXT NOT NULL, status TEXT NOT NULL,
                payload TEXT NOT NULL, digest TEXT NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS one_speaker_per_player
                ON conversations(world, player)
                WHERE status IN ('generated_unconfirmed', 'choice_pending');
            CREATE TABLE IF NOT EXISTS events (
                instance TEXT NOT NULL REFERENCES instances(id), id TEXT NOT NULL,
                request TEXT NOT NULL, result TEXT NOT NULL, digest TEXT NOT NULL,
                PRIMARY KEY(instance, id));
            CREATE TABLE IF NOT EXISTS checkpoints (
                instance TEXT NOT NULL REFERENCES instances(id), id TEXT NOT NULL,
                payload TEXT NOT NULL, digest TEXT NOT NULL,
                PRIMARY KEY(instance, id));
        """)

    def close(self):
        self._db.close()

    @contextmanager
    def _transaction(self):
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        else:
            self._db.execute("COMMIT")

    @staticmethod
    def _decode(row, model):
        require(row is not None, "unknown_record")
        raw = row["payload"]
        require(len(raw.encode("ascii")) <= MAX_BYTES
                and sha256(raw.encode("ascii")).hexdigest() == row["digest"], "damaged_record")
        return _parse(model, json.loads(raw))

    def _instance(self, instance_id):
        row = self._db.execute("SELECT * FROM instances WHERE id=?", (instance_id,)).fetchone()
        value = self._decode(row, QuestInstance)
        require(value.instance_id == row["id"] and (value.scope.world_id, value.scope.player_id,
                value.scope.save_history_id, value.scope.branch_id)
                == (row["world"], row["player"], row["history"], row["branch"]), "damaged_record")
        definition = self._db.execute("SELECT * FROM definitions WHERE digest=?",
                                      (value.definition_sha256,)).fetchone()
        checked = self._decode(definition, QuestDefinition)
        require(checked == fixture_definition(), "unsupported_definition")
        return value

    def instance(self, instance_id: str) -> QuestInstance:
        """Immutable snapshot; no mutable ORM object can bypass validation."""
        return self._instance(instance_id)

    def _write_instance(self, value):
        raw = canonical(_data(value))
        self._db.execute("UPDATE instances SET payload=?, digest=? WHERE id=?",
                         (raw, digest(_data(value)), value.instance_id))

    def context(self, world_id: str) -> WorldContextProjection:
        return self._decode(self._db.execute(
            "SELECT * FROM contexts WHERE world=? ORDER BY version DESC LIMIT 1",
            (world_id,)).fetchone(), WorldContextProjection)

    def publish_fixture_context(self, projection):
        """Append evidenced synthetic world facts; retain all previous versions."""
        projection = _parse(WorldContextProjection, projection)
        with self._transaction():
            old = self._db.execute("SELECT * FROM contexts WHERE world=? ORDER BY version DESC LIMIT 1",
                                   (projection.world_id,)).fetchone()
            same = self._db.execute("SELECT * FROM contexts WHERE world=? AND version=?",
                                    (projection.world_id, projection.context_version)).fetchone()
            if same:
                require(self._decode(same, WorldContextProjection) == projection, "context_conflict")
                return digest(_data(projection))
            if old:
                previous = self._decode(old, WorldContextProjection)
                require(projection.context_version == previous.context_version + 1
                        and projection.previous_sha256 == old["digest"], "context_chain")
                facts = {fact.fact_id: fact for fact in projection.facts}
                require(all(facts.get(fact.fact_id) == fact for fact in previous.facts), "fact_rewrite")
            else:
                require(projection.context_version == 0 and projection.previous_sha256 is None,
                        "context_chain")
            count = self._db.execute("SELECT count(*) FROM contexts WHERE world=?",
                                     (projection.world_id,)).fetchone()[0]
            require(count < MAX_CONTEXTS, "context_budget")
            self._db.execute("INSERT INTO contexts VALUES(?,?,?,?)", (
                projection.world_id, projection.context_version, digest(_data(projection)),
                canonical(_data(projection))))
            self._invalidate("world=?", (projection.world_id,))
        return digest(_data(projection))

    def create_instance(self, instance_id: str, scope, environment) -> QuestInstance:
        scope = _parse(Scope, scope)
        environment = _parse(FixtureEnvironment, environment)
        definition = fixture_definition()
        instance = _parse(QuestInstance, dict(instance_id=instance_id, scope=_data(scope),
            definition_sha256=digest(_data(definition)), progress=_data(QuestProgress()),
            binding={name: getattr(environment, name) for name in SaveBinding.model_fields},
            environment=_data(environment)))
        with self._transaction():
            self.context(scope.world_id)
            require(environment.environment_revision == 0, "initial_environment_revision")
            self._insert_instance(instance, definition)
        return instance

    def _insert_instance(self, instance, definition):
        require(self._db.execute("SELECT count(*) FROM instances").fetchone()[0] < MAX_INSTANCES,
                "instance_budget")
        require(self._db.execute("SELECT 1 FROM instances WHERE id=? OR "
            "(world=? AND player=? AND history=? AND branch=?)", (instance.instance_id,
             instance.scope.world_id, instance.scope.player_id, instance.scope.save_history_id,
             instance.scope.branch_id)).fetchone() is None, "instance_conflict")
        self._db.execute("INSERT OR IGNORE INTO definitions VALUES(?,?)",
                         (instance.definition_sha256, canonical(_data(definition))))
        self._db.execute("INSERT INTO instances VALUES(?,?,?,?,?,?,?)", (
            instance.instance_id, instance.scope.world_id, instance.scope.player_id,
            instance.scope.save_history_id, instance.scope.branch_id,
            canonical(_data(instance)), digest(_data(instance))))

    def _run(self, run_id):
        row = self._db.execute("SELECT * FROM conversations WHERE run=?", (run_id,)).fetchone()
        run = self._decode(row, ConversationRun)
        require(run.request.run_id == row["run"] and run.request.instance_id == row["instance"]
                and run.delivery_status == row["status"]
                and run.packet_sha256 == digest(_data(run.packet)), "damaged_record")
        return run

    def _write_run(self, run):
        self._db.execute("UPDATE conversations SET status=?,payload=?,digest=? WHERE run=?", (
            run.delivery_status, canonical(_data(run)), digest(_data(run)), run.request.run_id))

    def _invalidate(self, clause, values):
        rows = self._db.execute("SELECT run FROM conversations WHERE " + clause
            + " AND status IN ('generated_unconfirmed','choice_pending')", values).fetchall()
        for row in rows:
            self._write_run(_changed(self._run(row[0]), delivery_status="stale"))

    def update_fixture_environment(self, instance_id: str, environment) -> QuestInstance:
        """Explicit trusted fixture observation, not a tool available to an NPC."""
        environment = _parse(FixtureEnvironment, environment)
        with self._transaction():
            instance = self._instance(instance_id)
            require(environment.environment_revision == instance.environment.environment_revision + 1,
                    "stale_environment")
            instance = _changed(instance, environment=_data(environment))
            self._write_instance(instance)
            self._invalidate("instance=?", (instance_id,))
        return instance

    def _check_binding(self, instance, request):
        require(instance.scope == request.scope, "scope_mismatch")
        require(instance.progress.revision == request.expected_revision, "stale_revision")
        context = self.context(instance.scope.world_id)
        require(request.context_version == context.context_version
                and request.context_sha256 == digest(_data(context)), "stale_context")
        require(request.environment_sha256 == digest(_data(instance.environment)), "stale_environment")

    def ask_user_question(self, request) -> PromptPacket:
        """Return exactly one authored presentation packet, then yield control.

        Returning a packet is not display acknowledgement or player input. The
        host cannot submit an answer and does not advance on elapsed time.
        """
        request = _parse(TurnRequest, request)
        with self._transaction():
            previous = self._db.execute("SELECT 1 FROM conversations WHERE run=?",
                                         (request.run_id,)).fetchone()
            if previous:
                run = self._run(request.run_id)
                require(run.request == request, "turn_conflict")
                return run.packet
            instance = self._instance(request.instance_id)
            self._check_binding(instance, request)
            require(instance.environment.location == {"researcher": "mira", "observer": "ada",
                    "guide": "ivo"}[request.npc_role], "wrong_location")
            require(self._db.execute("SELECT count(*) FROM conversations WHERE instance=?",
                    (instance.instance_id,)).fetchone()[0] < MAX_TURNS, "turn_budget")
            require(self._db.execute("SELECT 1 FROM conversations WHERE world=? AND player=? "
                    "AND status IN ('generated_unconfirmed','choice_pending')",
                    (request.scope.world_id, request.scope.player_id)).fetchone() is None, "speaker_busy")
            # Session ordering belongs to presentation, not the quest facts.
            for row in self._db.execute("SELECT run FROM conversations WHERE instance=?",
                                        (instance.instance_id,)).fetchall():
                prior = self._run(row[0]).request
                if prior.session == request.session:
                    require((request.epoch, request.sequence) > (prior.epoch, prior.sequence),
                            "stale_turn_sequence")
            question, choices = _menu(instance, request.npc_role)
            packet = PromptPacket(prompt_id="prompt:" + digest(_data(request))[:48],
                run_id=request.run_id, instance_id=instance.instance_id, scope=instance.scope,
                definition_sha256=instance.definition_sha256, npc_role=request.npc_role,
                language=request.language, expected_revision=request.expected_revision,
                context_version=request.context_version, context_sha256=request.context_sha256,
                environment_sha256=request.environment_sha256, question=question, choices=choices)
            run = ConversationRun(request=request, packet=packet, packet_sha256=digest(_data(packet)),
                                  delivery_status="generated_unconfirmed")
            self._db.execute("INSERT INTO conversations VALUES(?,?,?,?,?,?,?)", (
                request.run_id, instance.instance_id, request.scope.world_id, request.scope.player_id,
                run.delivery_status, canonical(_data(run)), digest(_data(run))))
        return packet

    def acknowledge_presentation(self, run_id: str, packet_sha256: str, scope) -> ConversationRun:
        scope = _parse(Scope, scope)
        with self._transaction():
            run = self._run(run_id)
            require(scope == run.request.scope and packet_sha256 == run.packet_sha256,
                    "presentation_mismatch")
            if run.delivery_status == "choice_pending":
                return run
            require(run.delivery_status == "generated_unconfirmed", "presentation_closed")
            self._check_binding(self._instance(run.request.instance_id), run.request)
            run = _changed(run, delivery_status="choice_pending")
            self._write_run(run)
        return run

    def pending(self, instance_id: str) -> ConversationRun | None:
        """Read-only resume/wait. There is intentionally no timeout transition."""
        self._instance(instance_id)
        row = self._db.execute("SELECT run FROM conversations WHERE instance=? AND "
            "status IN ('generated_unconfirmed','choice_pending')", (instance_id,)).fetchone()
        return self._run(row[0]) if row else None

    def _revalidate_assay(self, instance):
        env, progress = instance.environment, instance.progress
        require(env.location == "mira", "wrong_location")
        require(env.save_anchor == instance.binding.save_anchor, "save_mismatch")
        require(env.individual_id == instance.binding.individual_id
                and env.individual_sha256 == instance.binding.individual_sha256
                and env.individual_occurrences == 1 and env.availability == "ready", "individual_unavailable")
        require(env.field_guide and env.reader and env.medium >= 1, "inventory_unavailable")
        require(progress.status == "active" and progress.interest != "none"
                and progress.hypothesis != "none" and progress.assay_receipt is None, "assay_unavailable")

    def choose(self, event) -> dict:
        event = _parse(PlayerEvent, event)
        request_raw = canonical(_data(event))
        with self._transaction():
            old = self._db.execute("SELECT * FROM events WHERE instance=? AND id=?",
                                   (event.instance_id, event.event_id)).fetchone()
            if old:
                require(old["request"] == request_raw, "event_conflict")
                result = json.loads(old["result"])
                require(digest({"request": request_raw, "result": result}) == old["digest"],
                        "damaged_receipt")
                return result
            instance = self._instance(event.instance_id)
            self._check_binding(instance, event)
            row = self._db.execute("SELECT run FROM conversations WHERE instance=? AND "
                "status='choice_pending'", (event.instance_id,)).fetchone()
            require(row is not None, "no_presented_prompt")
            run = self._run(row[0])
            packet = run.packet
            require(event.prompt_id == packet.prompt_id and event.packet_sha256 == run.packet_sha256
                    and event.expected_revision == packet.expected_revision
                    and event.context_sha256 == packet.context_sha256
                    and event.context_version == packet.context_version
                    and event.environment_sha256 == packet.environment_sha256
                    and event.scope == packet.scope, "prompt_mismatch")
            require((event.session, event.epoch, event.sequence) == (
                run.request.session, run.request.epoch, run.request.sequence), "event_sequence")
            require(event.choice_id == "B" or event.choice_id in {choice.id for choice in packet.choices},
                    "unsupported_choice")
            require(self._db.execute("SELECT count(*) FROM events WHERE instance=?",
                    (instance.instance_id,)).fetchone()[0] < MAX_EVENTS, "event_budget")
            updated, assay, effect = self._transition(instance, event, packet.npc_role)
            result = {"origin": "synthetic_fixture", "instance_id": instance.instance_id,
                      "scope": _data(instance.scope), "event_id": event.event_id,
                      "definition_sha256": instance.definition_sha256,
                      "prompt_id": packet.prompt_id, "packet_sha256": run.packet_sha256,
                      "context_sha256": event.context_sha256,
                      "before_revision": instance.progress.revision,
                      "after_revision": updated.progress.revision, "effect": effect,
                      "consumed_medium": int(assay is not None), "assay": assay,
                      "native_save_acknowledged": False, "next_prompt": None}
            self._write_instance(updated)
            self._write_run(_changed(run, selected_choice=event.choice_id,
                delivery_status="cancelled" if event.choice_id in ("B", "leave") else "resolved"))
            self._db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (
                instance.instance_id, event.event_id, request_raw, canonical(result),
                digest({"request": request_raw, "result": result})))
        return result

    def _transition(self, instance, event, role):
        progress, environment = instance.progress, instance.environment
        choice = event.choice_id
        if choice in ("B", "leave", "visit_observer", "visit_researcher", "review_notes"):
            return instance, None, "none"
        updates = {"revision": progress.revision + 1}
        result = None
        effect = "interview_intent"
        if choice.startswith("interest_"):
            updates.update(status="active", interest=choice.removeprefix("interest_"), hypothesis="none",
                           condition_confirmed=role == "researcher",
                           accepted_start_receipt=progress.accepted_start_receipt or event.event_id)
        elif choice == "use_plan":
            updates["condition_confirmed"] = True
            effect = "condition_only"
        elif choice == "compare_again":
            updates.update(interest="none", hypothesis="none", condition_confirmed=False)
            effect = "condition_only"
        elif choice.startswith("predict_"):
            updates["hypothesis"] = choice.removeprefix("predict_")
            effect = "hypothesis_only"
        elif choice == "review_prediction":
            updates["hypothesis"] = "none"
            effect = "hypothesis_only"
        elif choice == "run_assay":
            self._revalidate_assay(instance)
            result = lab_simulation.simulate(progress.interest, progress.hypothesis, {
                "request_id": event.event_id, "save_lineage": instance.scope.save_history_id,
                "individual_id": environment.individual_id,
                "snapshot_sha256": digest(_data(instance)), "quest_revision": progress.revision})
            # The fixture owns both ledger fields in this transaction. The ROM
            # keeps its separate native Bag/receipt handler and ordinary Save.
            environment = _changed(environment, medium=environment.medium - 1,
                                   environment_revision=environment.environment_revision + 1)
            fact = WorldFact(fact_id="indicator-response", kind="confirmed_fact",
                evidence_id=event.event_id, npc_scope=ROLES, text=Text(
                    en="This tested indicator was\n" + ("steady." if result["interpretation"] == "stable" else "responsive."),
                    pt="O indicador testado foi\n" + ("estavel." if result["interpretation"] == "stable" else "responsivo.")))
            updates.update(status="completed", assay_receipt=event.event_id,
                           outcome=result["interpretation"], confirmed_facts=[_data(fact)])
            effect = "assay_receipt"
        else:
            raise CoordinatorError("unsupported_choice")
        return _changed(instance, progress=_data(_changed(progress, **updates)),
                        environment=_data(environment)), result, effect

    def read_npc_knowledge(self, instance_id: str, role: Role, *, scope) -> dict:
        require(role in ROLES, "unsupported_role")
        instance = self._instance(instance_id)
        require(instance.scope == _parse(Scope, scope), "scope_mismatch")
        context = self.context(instance.scope.world_id)
        runs = [self._run(row[0]) for row in self._db.execute(
            "SELECT run FROM conversations WHERE instance=? ORDER BY rowid", (instance_id,))]
        return {"npc_role": role, "definition_sha256": instance.definition_sha256,
                "revision": instance.progress.revision, "status": instance.progress.status,
                "interest": instance.progress.interest, "hypothesis": instance.progress.hypothesis,
                "confirmed_facts": [_data(fact) for fact in instance.progress.confirmed_facts
                                    if role in fact.npc_scope],
                "world_context_sha256": digest(_data(context)),
                "world_facts": [_data(fact) for fact in context.facts if role in fact.npc_scope],
                "memory": [{"run_id": run.request.run_id, "choice_id": run.selected_choice,
                            "delivery_status": run.delivery_status}
                           for run in runs if run.request.npc_role == role][-6:]}

    def save_fixture_checkpoint(self, instance_id: str, checkpoint_id: str) -> str:
        """Explicit synthetic checkpoint; never claims ordinary Save/Continue."""
        _parse(Scope, dict(world_id=checkpoint_id, player_id="fixture", save_history_id="fixture",
                           branch_id="fixture"))
        with self._transaction():
            instance = self._instance(instance_id)
            raw, checksum = canonical(_data(instance)), digest(_data(instance))
            row = self._db.execute("SELECT * FROM checkpoints WHERE instance=? AND id=?",
                                   (instance_id, checkpoint_id)).fetchone()
            if row:
                require(self._decode(row, QuestInstance) == instance, "checkpoint_conflict")
                return checksum
            require(self._db.execute("SELECT count(*) FROM checkpoints WHERE instance=?",
                    (instance_id,)).fetchone()[0] < MAX_CHECKPOINTS, "checkpoint_budget")
            self._db.execute("INSERT INTO checkpoints VALUES(?,?,?,?)",
                             (instance_id, checkpoint_id, raw, checksum))
        return checksum

    def fork_fixture_branch(self, source_instance_id: str, checkpoint_id: str,
                            new_instance_id: str, new_scope) -> QuestInstance:
        """Preserve copied/rollback branches; never merge receipts or conversations."""
        new_scope = _parse(Scope, new_scope)
        with self._transaction():
            self._instance(source_instance_id)
            row = self._db.execute("SELECT * FROM checkpoints WHERE instance=? AND id=?",
                                   (source_instance_id, checkpoint_id)).fetchone()
            source = self._decode(row, QuestInstance)
            require(new_scope.world_id == source.scope.world_id and new_scope != source.scope,
                    "branch_scope")
            if new_scope.save_history_id == source.scope.save_history_id:
                require(new_scope.player_id == source.scope.player_id
                        and new_scope.branch_id != source.scope.branch_id, "branch_scope")
            instance = _changed(source, instance_id=new_instance_id, scope=_data(new_scope),
                                parent_checkpoint_sha256=row["digest"])
            self._insert_instance(instance, fixture_definition())
        return instance


def run_fixture_demo(output: str | Path) -> dict:
    """Reproduce two explicitly scripted synthetic players, never native input.

    A new output directory is required. Interrupted/previous runs are preserved;
    verification reconstructs the scenario elsewhere instead of modifying it.
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    store = QuestCoordinator(output / "fixture.sqlite3")
    transcript, sequences, scopes = [], {}, {}

    def move(player, location):
        old = store.instance(player)
        state = store.update_fixture_environment(player, _data(old.environment) | {
            "location": location, "environment_revision": old.environment.environment_revision + 1})
        transcript.append({"operation": "fixture_location", "instance_id": player,
                           "environment": _data(state.environment)})

    def prompt(player, role):
        instance, context = store.instance(player), store.context("fixture-world")
        sequence = sequences.get(player, 0) + 1
        sequences[player] = sequence
        request = TurnRequest(run_id=f"{player}-turn-{sequence}", instance_id=player,
            scope=instance.scope, npc_role=role, language="pt" if player == "bob" else "en",
            expected_revision=instance.progress.revision, context_version=context.context_version,
            context_sha256=digest(_data(context)), environment_sha256=digest(_data(instance.environment)),
            session=player + "-session", epoch=0, sequence=sequence)
        packet = store.ask_user_question(request)
        store.acknowledge_presentation(packet.run_id, digest(_data(packet)), instance.scope)
        transcript.append({"operation": "present", "request": _data(request), "packet": _data(packet)})
        return packet

    def event(packet, choice):
        request = store._run(packet.run_id).request
        return PlayerEvent(event_id="event:" + packet.run_id, instance_id=packet.instance_id,
            scope=packet.scope, expected_revision=packet.expected_revision,
            context_version=packet.context_version, context_sha256=packet.context_sha256,
            environment_sha256=packet.environment_sha256, prompt_id=packet.prompt_id,
            packet_sha256=digest(_data(packet)), choice_id=choice,
            session=request.session, epoch=request.epoch, sequence=request.sequence)

    def select(packet, choice):
        selection = event(packet, choice)
        result = store.choose(selection)
        transcript.append({"operation": "synthetic_player_choice", "event": _data(selection),
                           "receipt": result})
        return selection, result

    try:
        context = fixture_context()
        store.publish_fixture_context(context)
        for player in ("alice", "bob"):
            scopes[player] = Scope(world_id="fixture-world", player_id=player,
                save_history_id=player + "-history", branch_id="original")
            initial = store.create_instance(player, scopes[player], FixtureEnvironment(
                save_anchor=digest(player + "-save"), individual_id=player + "-companion",
                individual_sha256=digest(player + "-individual"), location="ivo"))
            transcript.append({"operation": "create_instance", "instance": _data(initial)})
            select(prompt(player, "guide"), "visit_observer")
            move(player, "ada")
        select(prompt("alice", "observer"), "B")
        select(prompt("alice", "observer"), "interest_sheltered")
        select(prompt("bob", "observer"), "interest_exposed")
        for player, prediction in (("alice", "stable"), ("bob", "sensitive")):
            move(player, "mira")
            select(prompt(player, "researcher"), "use_plan")
            select(prompt(player, "researcher"), "predict_" + prediction)
        select(prompt("alice", "researcher"), "B")
        checkpoint = store.save_fixture_checkpoint("alice", "before-assay")
        stale = prompt("alice", "researcher")
        projection = _changed(context, context_version=1, previous_sha256=digest(_data(context)),
            director_plan_ref="fixture-plan-1", confirmed_event_head="fixture-observation-1", facts=[
                _data(WorldFact(fact_id="board-dry", kind="confirmed_fact", evidence_id="fixture-observation-1",
                    npc_scope=ROLES, text=Text(en="The test board is dry.", pt="A placa de teste esta seca.")))])
        store.publish_fixture_context(projection)
        transcript.append({"operation": "fixture_world_projection", "projection": _data(projection)})
        try:
            store.choose(event(stale, "run_assay"))
        except CoordinatorError as exc:
            require(str(exc) == "stale_context", "demo_refusal")
            transcript.append({"operation": "stale_choice_refused", "code": str(exc)})
        else:
            raise CoordinatorError("demo_stale_accepted")
        last_event, alice_result = select(prompt("alice", "researcher"), "run_assay")
        _, bob_result = select(prompt("bob", "researcher"), "run_assay")
        store.close()
        store = QuestCoordinator(output / "fixture.sqlite3")
        replay = store.choose(last_event)
        require(replay == alice_result, "demo_replay")
        transcript.append({"operation": "restart_exact_replay", "receipt": replay})
        for player in ("alice", "bob"):
            select(prompt(player, "researcher"), "review_notes")
        final = {player: _data(store.instance(player)) for player in ("alice", "bob")}
        knowledge = {player: {role: store.read_npc_knowledge(player, role, scope=scopes[player])
                             for role in ROLES} for player in ("alice", "bob")}
        require(alice_result["assay"]["values"] == [10, 11, 13]
                and bob_result["assay"]["values"] == [46, 50, 54], "demo_model_result")
        require(all(state["environment"]["medium"] == 0 and state["progress"]["status"] == "completed"
                    for state in final.values()), "demo_completion")
        report = {"schema_version": 1, "origin": "synthetic_fixture", "provider_requests": 0,
                  "native_quest_played": False, "ordinary_saves_tested": False,
                  "definition": _data(fixture_definition()), "definition_sha256": digest(_data(fixture_definition())),
                  "player_instances": 2, "npc_roles": list(ROLES),
                  "cancelled_prompts": 2, "stale_refusals": 1, "exact_restart_replays": 1,
                  "consumed_medium_total": 2, "checkpoint_sha256": checkpoint,
                  "final_instances": final, "knowledge": knowledge,
                  "transcript_sha256": digest(transcript)}
    finally:
        store.close()
    (output / "transcript.json").write_text(canonical(transcript) + "\n", encoding="ascii")
    report["database_sha256"] = sha256((output / "fixture.sqlite3").read_bytes()).hexdigest()
    (output / "report.json").write_text(canonical(report) + "\n", encoding="ascii")
    return report


def verify_fixture_demo(output: str | Path) -> dict:
    """Semantic replay in a temporary directory; the retained run stays read-only."""
    import tempfile

    output = Path(output)
    require({path.name for path in output.iterdir()} == {
        "fixture.sqlite3", "transcript.json", "report.json"}, "demo_inventory")
    report = json.loads((output / "report.json").read_text(encoding="ascii"))
    transcript = json.loads((output / "transcript.json").read_text(encoding="ascii"))
    require(report["database_sha256"] == sha256((output / "fixture.sqlite3").read_bytes()).hexdigest()
            and report["transcript_sha256"] == digest(transcript), "demo_checksum")
    with tempfile.TemporaryDirectory() as temporary:
        reproduced = run_fixture_demo(Path(temporary) / "replay")
        replay_transcript = json.loads((Path(temporary) / "replay" / "transcript.json").read_text())
        # SQLite bytes can vary across supported SQLite builds. The independent
        # fresh execution must reproduce all semantic data and retained rows.
        require({key: value for key, value in reproduced.items() if key != "database_sha256"}
                == {key: value for key, value in report.items() if key != "database_sha256"}
                and transcript == replay_transcript, "demo_semantic_mismatch")
        expected = sqlite3.connect(f"file:{Path(temporary) / 'replay' / 'fixture.sqlite3'}?mode=ro", uri=True)
        actual = sqlite3.connect(f"file:{output / 'fixture.sqlite3'}?mode=ro", uri=True)
        try:
            for table in ("definitions", "contexts", "instances", "conversations", "events", "checkpoints"):
                require(actual.execute("SELECT * FROM " + table + " ORDER BY rowid").fetchall()
                        == expected.execute("SELECT * FROM " + table + " ORDER BY rowid").fetchall(),
                        "demo_database_mismatch")
        finally:
            expected.close()
            actual.close()
    return {"status": "verified", "scope": "synthetic_host_only", "player_instances": 2,
            "transcript_sha256": report["transcript_sha256"]}


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("demo", "verify"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = run_fixture_demo(args.output) if args.operation == "demo" else verify_fixture_demo(args.output)
    print(canonical(result if args.operation == "verify" else {
        "status": "complete", "scope": "synthetic_host_only", "player_instances": 2,
        "transcript_sha256": result["transcript_sha256"], "report": str(args.output / "report.json")}))


if __name__ == "__main__":
    main()
