"""Explicit shared-NPC adapter for GBA1 and selected fresh GBC1 context.

GBA1 carries coarse compatibility hints only; GBC1 must supply a verified native
capture. No effect or player choice is invented. Optional project tools queue
intent for later equipment review. Voice and selected profiles are declarations.
"""
from __future__ import annotations

from pathlib import Path
import time

from companion.npc_worker import NpcWorker, RuntimeResources, fixture_model, shared_runtime_factory
from companion.protocol import ProtocolError, parse_request
from game_agents.personas import NPC_IDS
from game_agents.player_context import snapshot_for_event, _validate_binding, NativeGameObservation
from game_agents.trainer_context import TrainerGameContext, digest
from companion.npc_time_context import NpcTimeStore
from game_agents.schemas import Dialogue, GameEvent


class SharedNpcDialogue:
    def __init__(self, directory: Path, *, personality_catalog, settings, save_id: str,
                 language=None, trainer_db=None, trainer_id=None, clock=None, game_context_reader=None,context_observer=None,
                 project_broker_factory=None,mode="fixture",live_config=None,live_key=None,
                 provider_gate=lambda:None,live_http_factory=None):
        if personality_catalog.world_id != "local-world":
            raise ValueError("shared_npc_world_mismatch")
        if bool(trainer_db) != bool(trainer_id):
            raise ValueError("selected_trainer_pair_required")
        self.settings, self.save_id, self.language = settings, save_id, language
        self.trainer_db, self.trainer_id = trainer_db, trainer_id
        self.game_context_reader=game_context_reader
        if mode not in {"fixture","openrouter"}:
            raise ValueError("npc_runtime_mode_invalid")
        if mode=="openrouter" and (live_config is None or not live_key or game_context_reader is None):
            raise ValueError("npc_live_fresh_context_and_config_required")
        if mode=="fixture" and (live_config is not None or live_key is not None or live_http_factory is not None):
            raise ValueError("npc_live_configuration_requires_explicit_mode")
        self.mode=mode
        def permission_gate():
            snapshot=settings.require_runtime(mode=mode)
            if mode=="openrouter":provider_gate()
            return snapshot["revision"]
        if project_broker_factory is not None and (not callable(project_broker_factory) or game_context_reader is None):
            raise ValueError("npc_project_context_required")
        now = clock or (lambda: int(time.time()))

        class PreparedRuntime:
            def __init__(inner, runtime, live):
                inner.runtime,inner.live = runtime,live
                inner.contacts = NpcTimeStore(Path(directory)/"npc-contacts.sqlite3")

            def invoke(inner, event, selection):
                request,capture,turn=selection
                permission_gate()
                observation=None if game_context_reader is None else (
                    game_context_reader.read(request) if capture is None else game_context_reader.fresh(request,capture))
                if inner.live is not None and (observation is None or observation.kind!="fresh_native_request"):
                    raise ValueError("npc_live_fresh_context_required")
                # Only this exact request's native capture overrides the host
                # default; retained observations cannot assert current locale.
                if language is None and observation is not None and observation.kind=="fresh_native_request":
                    event=GameEvent.model_validate(event.model_dump() | {"language":observation.context.language})
                if trainer_db:
                    # This SQLite connection belongs to the same owned worker.
                    from genetics.trainer import TrainerStore
                    store = TrainerStore(trainer_db)
                    try:
                        selected = store.npc_context(trainer_id)
                    finally:
                        store.close()
                    event = GameEvent.model_validate(event.model_dump() | {"trainer_context": selected})
                snapshot = snapshot_for_event(event, branch_id=save_id, revision=event.sequence,
                    observed_at=now(), personality_profile=personality_catalog.select(event.npc_id),
                    game_observation=observation)
                # This records the native request, even if later inference or
                # delivery fails. Generated prose never becomes a contact.
                _validate_binding(event, snapshot, now())
                if observation is not None and observation.kind == "fresh_native_request":
                    contact = inner.contacts.observe(observation, npc_id=event.npc_id, now=snapshot.observed_at)
                    context = TrainerGameContext.model_validate(observation.context.model_copy(update={"npc_time": contact}))
                    observation = NativeGameObservation.model_validate(observation.model_dump() | {
                        "context": context, "context_sha256": digest(context.local_record())})
                    snapshot = snapshot.model_copy(update={"game_observation": observation})
                try:
                    if inner.live is not None:inner.live.begin(event,snapshot,turn)
                    result = inner.runtime.invoke(event, snapshot)
                    permission_gate()
                    if inner.live is not None:inner.live.check()
                    return result
                finally:
                    if inner.live is not None:inner.live.end()

            def close(inner):
                inner.runtime.close()

        def create():
            live=None
            if mode=="openrouter":
                from companion.npc_live import NpcLiveSession
                permission_gate()
                live=NpcLiveSession(Path(directory)/"npc-live.sqlite3",config=live_config,key=live_key,
                    permission_gate=permission_gate,http_client=None if live_http_factory is None else live_http_factory())
            try:broker=None if project_broker_factory is None else project_broker_factory()
            except BaseException:
                if live is not None:live.close()
                raise
            factory=shared_runtime_factory(directory, model_factory=fixture_model if live is None else live.model,
                model_id="fixture/helix-npc" if live is None else live_config.model,
                personality_catalog=personality_catalog,clock=now,openrouter_transport=live is not None,
                dispatch_observer=context_observer,project_request_broker=broker,
                runtime_gate=None if live is None else live.check)
            try:resources=factory()
            except BaseException:
                if broker is not None:broker.close()
                if live is not None:live.close()
                raise
            def close():
                try:resources.close_client()
                finally:
                    try:
                        if broker is not None:broker.close()
                    finally:
                        if live is not None:live.close()
            try:
                prepared = PreparedRuntime(resources.runtime,live)
            except BaseException:
                try: resources.runtime.close()
                finally: close()
                raise
            return RuntimeResources(prepared,close)

        self.worker = NpcWorker(create)

    async def ready(self):
        await self.worker.ready()

    def parse_game_request(self,line):
        if self.game_context_reader is None:
            raise ProtocolError("native dialogue context not selected")
        from companion.npc_game_context import parse_native_request
        return parse_native_request(line)

    async def __call__(self, request, utterance="", *, game_capture=None):
        self.settings.require_runtime(mode=self.mode)
        _, request = parse_request(request.wire())
        event = GameEvent(kind="npc_dialogue",language=self.settings.dialogue_language(self.language),
            save_id=self.save_id,player_id=self.trainer_id or "local-player",session=request.session,
            epoch=request.epoch,sequence=request.request,npc_id=NPC_IDS[request.npc],player_utterance=utterance,
            rom={"motivation":request.motivation,"quest":request.quest,
                 "map_id":{1:"LittlerootTown",5:"HelixResearchPost",6:"HelixFieldVillage"}.get(request.npc,"HelixLaboratory")})
        turn=None
        if self.mode=="openrouter":
            from companion.npc_live import NpcLiveTurn
            turn=NpcLiveTurn()
        try:
            result = await self.worker.invoke(event, (request,game_capture,turn), timeout=8.0)
            self.settings.require_runtime(mode=self.mode)
            if turn is not None:turn.check()
        except BaseException:
            if turn is not None:turn.cancelled.set()
            raise
        if result["route"] != "npc":
            raise ProtocolError("only dialogue can cross the runtime bridge")
        return Dialogue.model_validate(result["result"]).text

    async def close(self):
        await self.worker.close()
