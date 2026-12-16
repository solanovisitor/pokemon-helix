"""Pure, explicit OpenRouter routing options; no discovery or network on import.

The exact low-effort IDs were checked against the public OpenRouter model
catalog on 2026-09-21. Unsupported/unknown IDs receive no reasoning override.
These routing preferences are not evidence of measured end-to-end latency.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re


POLICY_VERSION = "helix-openrouter-latency-cache-v2"
CACHE_VERSION = "helix-openrouter-cache-v1"
CACHE_TTL_SECONDS = 300
LOW_EFFORT_MODELS = frozenset({"z-ai/glm-5.3", "z-ai/glm-5.3-flash"})


def openrouter_options(model: str, *, cache_scope: object | None = None,
                       cache_namespace: str = "dialogue") -> dict:
    """Return a fresh request/ChatOpenAI extra_body fragment for an explicit ID."""
    if not isinstance(model, str) or re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}", model) is None:
        raise ValueError("an explicit supported model identifier is required")
    options = {"provider": {"sort": "latency", "require_parameters": True, "allow_fallbacks": False}}
    if model in LOW_EFFORT_MODELS:
        options["reasoning"] = {"effort": "low"}
    if cache_scope is not None:
        options["session_id"] = cache_session_id(model, cache_namespace, cache_scope)
    return options


def cache_session_id(model: str, namespace: str, scope: object) -> str:
    """Opaque routing hint, never a raw save/player/individual identifier.

    Put it in the body: response caching keys the body, not arbitrary headers.
    This is a local separation hint, not authentication or anonymization.
    """
    if namespace not in {"dialogue", "draft", "world", "candidate", "expression"}:
        raise ValueError("unsupported cache namespace")
    try:
        raw = json.dumps({"version": CACHE_VERSION, "namespace": namespace,
                          "model": model, "scope": scope}, sort_keys=True,
                         separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise ValueError("invalid cache scope") from None
    return "helix-cache:" + sha256(raw).hexdigest()


def openrouter_cache_headers() -> dict[str, str]:
    """Fresh per-call headers; retries, cache clearing and coalescing stay absent."""
    return {"X-OpenRouter-Cache": "true", "X-OpenRouter-Cache-TTL": str(CACHE_TTL_SECONDS)}


def cache_observation(response: object, headers=None) -> dict:
    """Allowlisted counters/status only; missing observations remain unknown."""
    response = response if isinstance(response, dict) else {}
    usage = response.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}

    def counter(value):
        return value if type(value) is int and 0 <= value <= 2**31 - 1 else None

    def header(name):
        if headers is None or not callable(getattr(headers, "get", None)):
            return None
        return headers.get(name, headers.get(name.lower()))

    def seconds(name):
        value = header(name)
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value):
            number = int(value)
            return number if number <= 86400 else None
        return None

    status = header("X-OpenRouter-Cache-Status")
    return {"prompt_cached_tokens": counter(details.get("cached_tokens")),
            "prompt_cache_write_tokens": counter(details.get("cache_write_tokens")),
            "response_cache_status": status if status in ("HIT", "MISS") else None,
            "response_cache_age_seconds": seconds("X-OpenRouter-Cache-Age"),
            "response_cache_ttl_seconds": seconds("X-OpenRouter-Cache-TTL")}


def observe_cache(observer, response: object, headers=None) -> None:
    """Optional trusted telemetry; its failure cannot change provider retry policy."""
    if observer is not None:
        try:
            observer(cache_observation(response, headers))
        except Exception:
            # No raw response, header, prompt or exception is reflected/logged.
            pass


def openrouter_policy_fingerprint(model: str) -> str:
    """Bind effective routing to a durable job without copying provider secrets."""
    value = {"version": POLICY_VERSION, "model": model, "options": openrouter_options(model),
             "cache": {"version": CACHE_VERSION, "headers": openrouter_cache_headers(),
                       "session_scope": "sha256-body-per-route-v1", "prompt_cache": "provider_automatic"}}
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
