from __future__ import annotations

import argparse
import asyncio
from functools import partial
import os
from pathlib import Path
import re
import signal

from .server import Companion, EventLog
from .settings import ConsentVoiceProviders, SettingsError, SettingsStore
from .credentials import CredentialError, resolve_runtime_key


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Ivo dialogue bridge; fixture is offline by default.")
    parser.add_argument("--mode", choices=("fixture", "openrouter"), default="fixture")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL", ""))
    parser.add_argument("--npc-runtime", choices=("legacy", "shared"), default="legacy",
                        help="Explicit shared Deep Agents fixture runtime; GBA1 context remains limited")
    parser.add_argument("--npc-personalities", type=Path, help="Pinned public catalog required by shared runtime")
    parser.add_argument("--npc-live-config",type=Path,help="Explicit immutable model/rate/currency envelope for shared OpenRouter qualification")
    parser.add_argument("--npc-context-store", type=Path, help="Explicit read-only verified project context journal")
    parser.add_argument("--npc-context-history", type=Path, help="Explicit native epoch journal paired with context store")
    parser.add_argument("--npc-context-programs", type=Path, help="Explicit read-only pinned program cache for public current-project guidance")
    parser.add_argument("--npc-context-build", help="Exact ROM SHA256 for native dialogue context")
    parser.add_argument("--npc-context-branch", help="Selected project save-history branch")
    parser.add_argument("--npc-context-session", help="Current launcher session; never discover old runs")
    parser.add_argument("--npc-project-store",type=Path,help="Explicit shared project-request journal; requests await native equipment review")
    parser.add_argument("--settings", type=Path,
                        help="Local preferences JSON; defaults beside memory-db, without modifying saves")
    parser.add_argument("--setup-panel", action="store_true",
                        help="Developer only: enable the optional local HTTP setup panel")
    parser.add_argument("--save-id", default="manual-local", help="Stable host-side save lineage identifier")
    parser.add_argument("--language", choices=("en", "en-US", "pt-BR"),
                        help="Explicit dialogue override; otherwise use fresh native locale or the selected host language")
    parser.add_argument("--memory-db", type=Path,
                        default=Path(__file__).resolve().parents[1] / ".local/companion/memory.sqlite3")
    parser.add_argument("--art-cache", type=Path, help="Immutable generated-art cache (default beside memory-db)")
    parser.add_argument("--world-state", type=Path, help="Optional backend planner database; supplies public guidance only")
    parser.add_argument("--trainer-db", type=Path, help="Explicit local trainer store; no automatic profile discovery")
    parser.add_argument("--trainer-id", help="Trainer whose explicitly shared profile fields may reach dialogue")
    parser.add_argument("--voice-mode", choices=("off", "fixture", "live"), default="off")
    parser.add_argument("--voice-port", type=int, default=8766)
    parser.add_argument("--voice-max-turns", type=int, default=3)
    parser.add_argument("--voice-retention-reviewed", action="store_true",
                        help="Operator has reviewed the configured isolated Voa and ElevenLabs retention terms")
    args = parser.parse_args()
    context_values=(args.npc_context_store,args.npc_context_history,args.npc_context_build,args.npc_context_branch,args.npc_context_session)
    if any(context_values) and (not all(context_values) or args.npc_runtime != "shared"):
        parser.error("native dialogue context requires shared runtime and all five explicit context selectors")
    if args.npc_project_store and (not all(context_values) or args.npc_runtime!="shared"):
        parser.error("NPC project requests require shared runtime and all five native context selectors")
    if args.npc_context_programs and (not all(context_values) or args.npc_runtime!="shared"):
        parser.error("public project context requires shared runtime and all five native context selectors")
    game_context_reader=None
    if all(context_values):
        from .npc_game_context import RecentNativeContextReader
        try:
            game_context_reader=RecentNativeContextReader(args.npc_context_store,args.npc_context_history,
                build_sha256=args.npc_context_build,branch=args.npc_context_branch,launcher_session=args.npc_context_session,
                programs=args.npc_context_programs)
        except ValueError:
            parser.error("invalid native dialogue context selectors")
    if (args.npc_runtime == "shared") != bool(args.npc_personalities):
        parser.error("--npc-runtime shared and --npc-personalities must be selected together")
    live_config=None
    if args.npc_runtime=="shared" and args.mode=="openrouter":
        if not args.npc_live_config:
            parser.error("shared live NPC runtime requires an explicit --npc-live-config price and currency envelope")
        from .npc_live import NpcLiveConfig,NpcLiveError
        try:live_config=NpcLiveConfig.load(args.npc_live_config)
        except NpcLiveError as error:parser.error(str(error))
        if live_config.model!=args.model or not all(context_values):
            parser.error("shared live NPC runtime requires matching explicit model and all fresh native context selectors")
    elif args.npc_live_config:
        parser.error("--npc-live-config requires --npc-runtime shared --mode openrouter")
    if args.npc_runtime == "shared" and args.world_state:
        parser.error("shared NPC runtime has no world-state adapter yet")
    personality_catalog = None
    if args.npc_runtime == "shared":
        from game_agents.npc_personality import PersonalityCatalog
        try:
            personality_catalog = PersonalityCatalog.load(args.npc_personalities)
            if personality_catalog.world_id != "local-world":
                raise ValueError("catalog must belong to local-world")
        except (ValueError, OSError):
            parser.error("shared NPC personality catalog unavailable or belongs to another world")
    try:
        settings = SettingsStore(args.settings or args.memory_db.parent / "settings.json")
        settings_snapshot = settings.require_runtime(mode=args.mode, voice_mode=args.voice_mode)
    except SettingsError as error:
        parser.error(str(error))
    if not 1024 <= args.port <= 65535:
        parser.error("port must be between 1024 and 65535")
    if args.voice_mode != "off" and (not 1024 <= args.voice_port <= 65535 or args.voice_port == args.port):
        parser.error("voice-port must be a distinct port between 1024 and 65535")
    if not 1 <= args.voice_max_turns <= 20:
        parser.error("voice-max-turns must be between 1 and 20")
    if bool(args.trainer_db) != bool(args.trainer_id):
        parser.error("trainer-db and trainer-id must be selected together")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", args.save_id):
        parser.error("save-id must be a stable alphanumeric identifier")
    key = None
    if args.mode == "openrouter":
        if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}", args.model):
            parser.error("openrouter mode requires an explicit --model or OPENROUTER_MODEL")
        try:
            key = resolve_runtime_key(settings, "openrouter")
        except (CredentialError, SettingsError) as error:
            parser.error(str(error))
    from game_agents.service import invoke_dialogue
    world_store = None
    if args.world_state:
        from game_agents.world_planner import WorldPlannerStore
        world_store = WorldPlannerStore(args.world_state, world_id="local-world")

    trainer_store = None
    if args.trainer_db:
        from genetics.trainer import TrainerStore
        trainer_store = TrainerStore(args.trainer_db)
        trainer_store.npc_context(args.trainer_id)  # Validate explicit identity before serving.
        trainer_store.close()

    invoke = partial(invoke_dialogue, mode=args.mode, key=key, model=args.model or None,
                       save_id=args.save_id, memory_path=args.memory_db,
                       world_store=world_store)
    runtime_setup = None
    def require_provider_config():
        if runtime_setup is not None:
            runtime_setup.require_provider_config()
    def provider(request, utterance=""):
        # Recheck revocation at each turn. Saved consent never selects a provider.
        settings.require_runtime(mode=args.mode)
        if args.mode == "openrouter":
            require_provider_config()
        context = None
        if args.trainer_db:
            # SQLite connections belong to the inference worker that uses them.
            selected_store = TrainerStore(args.trainer_db)
            try:
                context = selected_store.npc_context(args.trainer_id)
            finally:
                selected_store.close()
        result = invoke(request, trainer_context=context, player_utterance=utterance,
                        language=settings.dialogue_language(args.language))
        settings.require_runtime(mode=args.mode)
        if args.mode == "openrouter":
            require_provider_config()
        return result
    log = EventLog(args.log)
    voice = None
    if args.voice_mode != "off":
        from .voice import VoiceController, VoiceProviders, FixtureVoiceProviders, mac_playback
        from .protocol import ProtocolError
        try:
            voice_providers = FixtureVoiceProviders() if args.voice_mode == "fixture" else VoiceProviders(
                stt_url=os.environ.get("VOA_HELIX_STT_URL", ""), stt_token=os.environ.get("VOA_HELIX_STT_TOKEN", ""),
                tts_key=resolve_runtime_key(settings, "elevenlabs"), voice_id=os.environ.get("ELEVENLABS_VOICE_ID", ""),
                contract=os.environ.get("VOA_HELIX_STT_CONTRACT", ""), retention_reviewed=args.voice_retention_reviewed)
            async def consented_playback(audio):
                settings.require_runtime(voice_mode=args.voice_mode)
                if args.voice_mode == "live":
                    require_provider_config()
                await mac_playback(audio)
            voice = VoiceController(ConsentVoiceProviders(settings, voice_providers, mode=args.voice_mode,
                                    provider_gate=require_provider_config),
                                    playback=consented_playback, log=log, max_turns=args.voice_max_turns)
        except (ProtocolError, CredentialError, SettingsError) as error:
            parser.error(str(error))
    from genetics.lifecycle import (ArtCache, CacheError, CacheMiss, import_candidate, ROOT,
                                    DEMO_ID, DEMO_GENOTYPE, DEMO_ART_SHA256)
    from .lifecycle import LifecycleService

    art_cache = args.art_cache or args.memory_db.parent / "individual-art"
    cache = ArtCache(art_cache)
    try:
        try:
            cache.load(DEMO_ID, DEMO_GENOTYPE, DEMO_ART_SHA256)
        except CacheMiss:
            import_candidate(ROOT, art_cache)
    except CacheError as error:
        # A corrupt binding is never repaired. Dialogue can still start, and the
        # art service reports its precise failure for the ROM's offline cache.
        log("art_cache_unavailable", kind=type(error).__name__)
    lifecycle = LifecycleService(cache, log=log)
    log("runtime", runtime="local", orchestration="deepagents-shared" if personality_catalog else "langgraph", save_id=args.save_id,
        model=args.model if args.mode=="openrouter" else "fixture/helix-npc" if personality_catalog else "fixture-v1", language=settings.dialogue_language(args.language),
        settings_revision=settings_snapshot["revision"], host_timezone=settings_snapshot["observed"]["timezone"])
    async def serve():
        nonlocal runtime_setup
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
        from .settings_service import SettingsService
        from .lab_service import LabService
        setup = SettingsService(settings, mode=args.mode, voice_mode=args.voice_mode, voice=voice)
        runtime_setup = setup
        shared_npc = None
        try:
            if personality_catalog is not None:
                from .shared_npc import SharedNpcDialogue
                broker_factory=None
                if args.npc_project_store:
                    from .npc_project_jobs import ProjectRequestBroker
                    broker_factory=lambda:ProjectRequestBroker(args.npc_project_store,
                        build_sha256=args.npc_context_build,branch=args.npc_context_branch)
                shared_npc = SharedNpcDialogue(args.memory_db.parent / "shared-npc", personality_catalog=personality_catalog,
                    settings=settings,save_id=args.save_id,language=args.language,
                    trainer_db=args.trainer_db,trainer_id=args.trainer_id,game_context_reader=game_context_reader,
                    context_observer=lambda **fields:log("npc_model_context",**fields),project_broker_factory=broker_factory,
                    mode=args.mode,live_config=live_config,live_key=key,provider_gate=require_provider_config)
                await shared_npc.ready()
            await setup.start(device_panel=args.setup_panel)
            if args.setup_panel:
                log("setup_panel", url=setup.url, developer=True)
            companion = Companion(provider, mode=args.mode, log=log, lifecycle=lifecycle,
                                  voice=voice, voice_provider=provider, setup=setup,
                                  lab=LabService(args.memory_db.parent / "lab-jobs.sqlite3", log=log),
                                  async_provider=shared_npc)
            if voice:
                from .voice_panel import VoicePanel
                def microphone_allowed():
                    snapshot = settings.require_runtime(voice_mode=args.voice_mode)
                    if args.voice_mode == "live":
                        require_provider_config()
                    return snapshot["preferences"]["microphone"] == "ask"
                panel = VoicePanel(voice, mode=args.voice_mode, port=args.voice_port,
                                   allow_microphone=microphone_allowed,
                                   language=lambda: settings.snapshot()["preferences"]["language"])
                log("voice_panel", url=f"http://127.0.0.1:{args.voice_port}", mode=args.voice_mode,
                    max_turns=args.voice_max_turns)
                await asyncio.gather(companion.serve(args.host, args.port), panel.serve())
            else:
                await companion.serve(args.host, args.port)
        finally:
            if shared_npc is not None:
                await shared_npc.close()
            await setup.close()
            if voice:
                audio_task = voice.current.audio_task if voice.current else None
                voice.cancel()
                if audio_task:
                    await asyncio.gather(audio_task, return_exceptions=True)
            loop.remove_signal_handler(signal.SIGTERM)
    try:
        asyncio.run(serve())
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass


if __name__ == "__main__":
    main()
