"""Explicit offline SDK qualification path from TGX1 context to pinned QPG1.

The injected deterministic model runs the actual shared Deep Agents harness.
Native-semantic fixture plans remain provisional; this supplies no release
evidence and imports no provider or credentials.
"""
from pathlib import Path
import json
import threading

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from companion.quest_program_service import QualificationCandidate, fixture_qualification_backend
from game_agents.npc_personality import PersonalityCatalog
from game_agents.quest_program import compile_records, digest, require
from game_agents.quest_program_producer import DeepAgentQuestProducer, ProjectionRules, trainer_admission_context
from game_agents.trainer_context import TrainerGameContext


class OfflineQualificationModel(BaseChatModel):
    model_name: str = "fixture/native-program-sdk-v1"
    max_retries: int = 0
    _candidate = PrivateAttr(default=None)
    _calls: int = PrivateAttr(default=0)

    @property
    def _llm_type(self):
        return "helix-native-program-offline-fixture"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._calls += 1
        require(self._candidate is not None, "offline_candidate_required")
        dossier = json.loads(next(m.content for m in messages if isinstance(m, HumanMessage)))
        require(dossier["capability_pack_sha256"] == self._candidate.capability_pack_sha256,
                "offline_candidate_context_mismatch")
        if not isinstance(messages[-1], ToolMessage):
            call = {"name": "read_capability_catalog", "args": {}, "id": "native-catalog"}
        else:
            call = {"name": "QuestProgram", "args": self._candidate.model_dump(mode="json"), "id": "native-program"}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=[call]))])


def sdk_fixture_qualification_backend(*, build_sha256, state_dir, world_id, seed=20260922):
    """Same schema/admission as external injection, with no external inference."""
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    catalog = PersonalityCatalog.create(state_dir / "personalities.json", world_id=world_id, seed=seed)
    model = OfflineQualificationModel()
    producer = DeepAgentQuestProducer(state_dir / "planner.sqlite3", chat_model=model,
        model_id=model.model_name, personality_catalog=catalog)
    fixture = fixture_qualification_backend(build_sha256=build_sha256)
    rules = ProjectionRules(sample_resources={"prepared_sample": "expedition.prepared_sample"},
                            map_facts={"at_lab": (2, 5)})
    lock = threading.Lock()
    paired = {}

    def select(snapshot, *, slot, language, trainer_context):
        with lock:
            context = TrainerGameContext.model_validate(trainer_context)
            require(context.provenance.build_sha256 == build_sha256 and context.language == language
                    and context.provenance.revision == snapshot.sequence,
                    "sdk_snapshot_context_mismatch")
            program, registry, _, eligibility = fixture.plan(snapshot, slot=slot, language=language)
            # This registry is derived by trusted native-semantic adapter code.
            # It is synthetic qualification evidence, never a model-supplied pin.
            values = {name: getattr(context, name) for name in type(context).model_fields}
            values["provenance"] = context.provenance.model_copy(update={"capability_manifest_sha256": registry.sha256})
            context = TrainerGameContext.model_validate(values)
            request_id = "sdk:" + digest({"scope": context.provenance.history_scope,
                "session": context.provenance.session_id, "epoch": context.provenance.native_epoch,
                "snapshot": snapshot.snapshot_sha256, "slot": slot, "language": language})
            model._candidate = program
            try:
                proposal = producer.produce(request_id, context, registry, rules,
                                            npc_id="nursery" if program.nodes[-1].outcome == "care" else "geneticist")
            finally:
                model._candidate = None
            admitted = trainer_admission_context(context, registry, rules)
            candidates = tuple(QualificationCandidate(compile_records(proposal.program, registry, admitted,
                language=locale, mode="synthetic_fixture"), build_sha256, proposal.program.revision, eligibility)
                for locale in ("en", "pt-BR"))
            paired.clear()
            paired[digest(proposal.program)] = candidates
            return next(candidate for candidate in candidates if candidate.records.language == language)

    def localizations(snapshot, candidate):
        require(candidate.records.program_sha256 in paired, "sdk_localizations_unavailable")
        return paired[candidate.records.program_sha256]

    select.requires_worker_thread = True
    select.accepts_trainer_context = True
    select.localizations = localizations
    select.producer = producer
    select.offline_model = model
    return select
