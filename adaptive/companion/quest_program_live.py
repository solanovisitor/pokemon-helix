"""Explicit bounded external-model qualification; construction makes no API call."""
from hashlib import sha256
from pathlib import Path
import importlib.metadata
import json
import re

from companion.quest_program_director_backend import director_qualification_backend
from game_agents.quest_program import require


def live_director_backend(*, manifest_path, state_dir, world_id, model, max_external_attempts,
                          api_key, chat_model=None,segmented=False,live_config=None,permission_gate=None,http_client=None):
    require(isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}", model) is not None,
            "explicit_project_model_required")
    require(type(max_external_attempts) is int and 1 <= max_external_attempts <= 1024,
            "explicit_project_attempt_budget_required")
    require(isinstance(api_key, str) and re.fullmatch(r"[\x21-\x7e]{1,4096}", api_key) is not None,
            "explicit_project_credential_required")
    from companion.planner_live import PlannerLiveConfig, PlannerLiveGate
    require(isinstance(live_config, PlannerLiveConfig) and callable(permission_gate),
            "explicit_project_currency_and_consent_required")
    require(live_config.model == model, "project_live_model_configuration_changed")
    path = Path(manifest_path)
    manifest_bytes = path.read_bytes()
    manifest = json.loads(manifest_bytes)
    manifest_pin = sha256(manifest_bytes).digest()

    def manifest_gate():
        require(path.is_file() and sha256(path.read_bytes()).digest() == manifest_pin, "project_manifest_changed")

    gate = PlannerLiveGate(Path(state_dir) / "live-budget.sqlite3", config=live_config, key=api_key,
        permission_gate=permission_gate, manifest_gate=manifest_gate, http_client=http_client)
    try:
        if chat_model is None:
            from game_agents.deepagents_adapter import OPENAI_ADAPTER_VERSION
            from companion.openrouter_reasoning import OpenRouterReasoningChat
            # The pinned adapter can use a different HTTP major version from
            # the catalog client. Own both clients; never use its shared pool.
            from langchain_openai._compat import httpx as provider_httpx
            require(importlib.metadata.version("langchain-openai") == OPENAI_ADAPTER_VERSION,
                    "unsupported_project_provider_adapter")
            # A non-streaming reasoning reply includes thinking and tool output.
            # Both producers and the gate retain their 60-second overall lease.
            timeout = (provider_httpx.Timeout(read=45.0, connect=3.0, write=10.0, pool=3.0)
                       if live_config.reasoning_effort == "low" else 10)
            chat_model = OpenRouterReasoningChat(model=model, api_key=api_key, base_url="https://openrouter.ai/api/v1",
                max_retries=0, timeout=timeout, max_tokens=6144, openai_proxy="",
                http_client=provider_httpx.Client(trust_env=False, follow_redirects=False, timeout=timeout),
                http_async_client=provider_httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=timeout),
                extra_body=live_config.provider_options())
        chat_model = gate.model(chat_model)
        if segmented:
            from companion.quest_segment_backend import segmented_qualification_backend
        factory=segmented_qualification_backend if segmented else director_qualification_backend
        backend = factory(build_sha256=manifest["rom_sha256"], state_dir=state_dir,
            world_id=world_id, capability_mask=manifest.get("helix_dynamic_capabilities", 510),
            chat_model=chat_model, model_id=model, external_gate=gate, max_external_attempts=max_external_attempts)
    except BaseException:
        gate.close()
        raise
    backend.live_gate = gate
    backend.background_candidates = True
    return backend
