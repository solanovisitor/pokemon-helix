"""One owned NPC inference thread; deadlines never release a live provider lease."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import math
import threading
from typing import Callable


class NpcWorkerError(RuntimeError):
    """Fixed error codes, never provider bodies or player data."""


@dataclass(frozen=True)
class RuntimeResources:
    runtime: object
    close_client: Callable[[], None] = lambda: None


class NpcWorker:
    """Create, invoke and close SQLite/runtime/model resources on one thread.

    One running request, no request queue. Timeout/cancellation discards the
    caller's wait; the provider keeps its lease until it actually finishes. An
    uncertain event cannot be submitted again through this worker. The runtime's
    own durable journal remains the authority across process restart.
    """
    def __init__(self, factory: Callable[[], object]):
        if not callable(factory):
            raise ValueError("runtime_factory_required")
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="helix-npc")
        self._lock = threading.Lock()
        self._active = None
        self._closing = False
        self._uncertain = set()
        self._close_future = None
        self._ready = self._executor.submit(self._create, factory)

    @staticmethod
    def _create(factory):
        value = factory()
        return value if isinstance(value, RuntimeResources) else RuntimeResources(value)

    @staticmethod
    def _key(event):
        return (event.memory_scope, event.npc_id, event.event_key)

    def _run(self, event, snapshot):
        return self._ready.result().runtime.invoke(event, snapshot)

    async def ready(self):
        """Finish owned client construction before advertising a listening service."""
        await asyncio.shield(asyncio.wrap_future(self._ready))

    def _finished(self, future):
        # Retrieve exceptions even when the event loop caller timed out.
        try:
            future.exception()
        finally:
            with self._lock:
                if self._active is future:
                    self._active = None

    async def invoke(self, event, snapshot, *, timeout: float = 8.0):
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 600:
            raise ValueError("npc_deadline_bounds")
        key = self._key(event)
        with self._lock:
            if self._closing:
                raise NpcWorkerError("npc_worker_closed")
            if key in self._uncertain:
                raise NpcWorkerError("npc_outcome_unknown")
            if self._active is not None:
                raise NpcWorkerError("npc_worker_busy")
            future = self._executor.submit(self._run, event, snapshot)
            self._active = future
        # Register outside the lock: already finished Futures call immediately.
        future.add_done_callback(self._finished)
        wrapped = asyncio.wrap_future(future)
        try:
            return await asyncio.wait_for(asyncio.shield(wrapped), timeout)
        except (TimeoutError, asyncio.CancelledError):
            with self._lock:
                self._uncertain.add(key)
            # asyncio's wrapper also needs exception retrieval after caller exit.
            wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            raise
        except Exception:
            # Factory/runtime errors are safe fixed errors; no retry is attempted.
            raise NpcWorkerError("npc_dispatch_failed") from None

    def _release(self):
        resources = self._ready.result()
        try:
            resources.runtime.close()
        finally:
            resources.close_client()

    async def close(self):
        with self._lock:
            self._closing = True
            if self._close_future is None:
                self._close_future = self._executor.submit(self._release)
                # No new submissions; queued close still runs after active work.
                self._executor.shutdown(wait=False)
            future = self._close_future
        try:
            await asyncio.shield(asyncio.wrap_future(future))
        except asyncio.CancelledError:
            # Resource cleanup remains queued on its owning thread.
            raise
        except Exception:
            raise NpcWorkerError("npc_worker_close_failed") from None


def shared_runtime_factory(directory, *, model_factory, model_id, personality_catalog,
                           close_model=lambda model: None, **runtime_options):
    """Explicit factory; client construction occurs only in the owned thread."""
    def create():
        from game_agents.npc_middleware import create_shared_npc_runtime
        model = model_factory()
        try:
            runtime = create_shared_npc_runtime(directory, chat_model=model, model_id=model_id,
                personality_catalog=personality_catalog, **runtime_options)
        except BaseException:
            close_model(model)
            raise
        return RuntimeResources(runtime, lambda: close_model(model))
    return create


def fixture_model():
    """Local deterministic SDK model; no credentials, provider or network access."""
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    class FixtureNpcModel(BaseChatModel):
        model_name: str = "fixture/helix-npc"
        max_retries: int = 0

        @property
        def _llm_type(self):
            return "helix-npc-fixture"

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            import json
            payload = json.loads(messages[-1].content[0]["text"])
            language = payload["binding"]["language"]
            offered={t.get("function",{}).get("name") for t in kwargs.get("tools",[])}
            if {"request_project","inspect_project_job"}<=offered:
                # Explicit broker-enabled fixture exercises real SDK dispatch.
                # A later turn inspects the existing idea unless the actual
                # player supplied an explicit supported correction. Reuse the
                # broker's grammar; generated goals never declare preferences.
                from companion.npc_project_jobs import player_constraints,player_preference_command
                utterance=payload["player"]["utterance"]
                command=player_preference_command(utterance)
                if command is not None:
                    name="inspect_project_preferences" if command=="inspect" else "correct_project_preferences"
                    if name in offered:
                        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="",tool_calls=[
                            {"name":name,"args":{},"id":"fixture-preferences-"+str(payload["binding"]["event_sequence"])}]))])
                declared=player_constraints(utterance)
                correction=bool(declared["avoid_combat"] or declared["resource_limits"] or declared["reset"])
                inspect=not correction and (bool(payload.get("prior_dialogue")) or
                    any(word in utterance.casefold() for word in ("status","andamento")))
                name="inspect_project_job" if inspect else "request_project"
                args={} if inspect else {"goal":"Find a useful next project.","preferred_styles":[],"resource_limits":{}}
                return ChatResult(generations=[ChatGeneration(message=AIMessage(content="",tool_calls=[
                    {"name":name,"args":args,"id":"fixture-project-"+str(payload["binding"]["event_sequence"])}]))])
            text = "Observe a água antes de escolher." if language == "pt-BR" else "Look at the water before choosing."
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    return FixtureNpcModel()
