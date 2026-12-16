"""Explicit planner currency/consent envelope; imports never perform network I/O.

Reserve all four possible model calls, each at the verified endpoint's complete
context ceiling plus 6144 output tokens. Reservations are ceilings, not provider
receipts, and are never refunded after an uncertain or rejected attempt.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_CEILING, InvalidOperation
from hashlib import sha256
import inspect
import json
from pathlib import Path
import re
import sqlite3
import threading
import time

from companion.npc_live import NpcLiveConfig, NpcLiveError, NpcLiveSession

MODEL_CALLS = 4
OUTPUT_TOKENS = 6144
DEADLINE_SECONDS = 60


class PlannerLiveError(ValueError):
    """Fixed codes only: never provider payloads, secrets or raw OS errors."""


def require(value, code):
    if not value:
        raise PlannerLiveError(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return sha256(canonical(value).encode()).hexdigest()


def configured_permission(*, settings_path, config_path, api_key, model):
    """Re-read explicit settings/config/key selectors; never choose a provider."""
    from companion.settings import SettingsStore
    from companion.credentials import resolve_runtime_key
    import hmac
    settings = SettingsStore(settings_path)
    path = Path(config_path)
    config = PlannerLiveConfig.load(path)
    require(config.model == model, "project_live_model_configuration_changed")
    config_pin = sha256(path.read_bytes()).digest()
    def permission():
        try:
            require(path.is_file() and not path.is_symlink()
                    and sha256(path.read_bytes()).digest() == config_pin, "project_live_configuration_changed")
            current = settings.require_runtime(mode='openrouter')
            require(hmac.compare_digest(resolve_runtime_key(settings, 'openrouter'), api_key),
                    "project_live_credential_changed")
            return fingerprint([current['revision'], sha256(api_key.encode()).hexdigest()])
        except PlannerLiveError:
            raise
        except Exception:
            raise PlannerLiveError("project_live_permission_unavailable") from None
    permission()
    return config, permission


@dataclass(frozen=True)
class PlannerLiveConfig:
    budget_id: str
    model: str
    provider: str
    context_token_ceiling: int
    prompt_usd_per_million: str
    completion_usd_per_million: str
    max_requests: int
    max_total_usd: str
    reasoning_effort: str | None = None

    def __post_init__(self):
        require(self.reasoning_effort is None or self.reasoning_effort == 'low',
                "project_live_reasoning_invalid")
        # Share the NPC adapter's exact provider/rate/currency validation. The
        # planner reserves its own larger request geometry below.
        try:
            NpcLiveConfig(self.budget_id, self.model, self.provider,
                self.context_token_ceiling, self.prompt_usd_per_million,
                self.completion_usd_per_million, self.max_requests, self.max_total_usd)
        except NpcLiveError:
            raise PlannerLiveError("project_live_config_invalid") from None
        require(self.reserve_nanos <= self.total_nanos, "project_live_total_limit_invalid")

    @classmethod
    def load(cls, path):
        def unique(pairs):
            out = {}
            for key, value in pairs:
                require(key not in out, "project_live_config_duplicate_key")
                out[key] = value
            return out
        try:
            path = Path(path)
            require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 4096,
                    "project_live_config_bounds")
            value = json.loads(path.read_text(), object_pairs_hook=unique)
            fields = set(cls.__dataclass_fields__)
            require(type(value) is dict and set(value) in (fields, fields - {'reasoning_effort'}),
                    "project_live_config_fields")
            return cls(**value)
        except (OSError, TypeError, ValueError):
            raise PlannerLiveError("project_live_config_invalid") from None

    @property
    def call_nanos(self):
        usd = (Decimal(self.context_token_ceiling) * Decimal(self.prompt_usd_per_million)
               + OUTPUT_TOKENS * Decimal(self.completion_usd_per_million)) / 1_000_000
        return int((usd * 1_000_000_000).to_integral_value(rounding=ROUND_CEILING))

    @property
    def reserve_nanos(self):
        return MODEL_CALLS * self.call_nanos

    @property
    def total_nanos(self):
        return int(Decimal(self.max_total_usd) * 1_000_000_000)

    def provider_options(self):
        return {"provider": {"only": [self.provider], "allow_fallbacks": False,
            "require_parameters": True, "data_collection": "deny", "max_price": {
                "prompt": float(Decimal(self.prompt_usd_per_million)),
                "completion": float(Decimal(self.completion_usd_per_million)), "request": 0, "image": 0}},
            "reasoning": ({"effort": self.reasoning_effort} if self.reasoning_effort
                          else {"enabled": False})}


class _CatalogPolicy:
    """Reuse the already tested exact endpoint and conditional-price validator."""
    _prices = NpcLiveSession._prices
    _metadata = NpcLiveSession._metadata

    def __init__(self, gate, key, http):
        self.gate, self.config, self.http = gate, gate.config, http
        self.required_parameters = ('reasoning', 'max_tokens') if self.config.reasoning_effort else ()
        self._headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}

    def check(self):
        self.gate.check_active()


class PlannerLiveGate:
    def __init__(self, path, *, config, key, permission_gate, manifest_gate,
                 http_client=None, clock=time.monotonic):
        require(isinstance(config, PlannerLiveConfig) and callable(permission_gate)
                and callable(manifest_gate), "explicit_project_currency_and_consent_required")
        self.config, self.permission_gate, self.manifest_gate = config, permission_gate, manifest_gate
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.active = None
        self.closed = False
        self.permission()  # No network; offline/revoked launch fails immediately.
        if http_client is None:
            import httpx
            http_client = httpx.Client(follow_redirects=False, trust_env=False, timeout=2.0)
        self.catalog = _CatalogPolicy(self, key, http_client)
        pinned_config = asdict(config)
        if config.reasoning_effort is None:
            pinned_config.pop('reasoning_effort')  # Preserve existing spent ledgers.
        body = canonical({"policy": "planner-envelope-v1", "config": pinned_config,
                          "model_calls": MODEL_CALLS, "output_tokens": OUTPUT_TOKENS})
        try:
            with self.connect() as db:
                db.executescript('''PRAGMA trusted_schema=OFF;
                  CREATE TABLE IF NOT EXISTS project_live_config(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT);
                  CREATE TABLE IF NOT EXISTS project_live_requests(request_sha TEXT PRIMARY KEY,permission_sha TEXT,
                    reserved_nanos INTEGER,state TEXT,result_sha TEXT);
                  CREATE TABLE IF NOT EXISTS project_live_calls(request_sha TEXT,ordinal INTEGER,state TEXT,
                    actual_nanos INTEGER,PRIMARY KEY(request_sha,ordinal));
                  CREATE TABLE IF NOT EXISTS project_live_faults(code TEXT PRIMARY KEY);
                ''')
                db.execute('INSERT OR IGNORE INTO project_live_config VALUES(1,?)', (body,))
                require(db.execute('SELECT body FROM project_live_config WHERE id=1').fetchone()[0] == body,
                        "project_live_budget_configuration_changed")

        except BaseException:
            self.catalog.http.close()
            raise

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=2)
        try:
            self.path.chmod(0o600)
            with db:
                yield db
        finally:
            db.close()

    def permission(self):
        self.manifest_gate()
        value = self.permission_gate()
        require(type(value) is int and value > 0 or type(value) is str
                and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value), "project_permission_revision_required")
        return fingerprint(value)

    def check_active(self):
        with self.lock:
            require(not self.closed and self.active is not None, "project_live_owned_request_required")
            request, permission, deadline = self.active
            require(self.clock() < deadline, "project_live_lease_expired")
            require(self.permission() == permission, "project_live_permission_changed")
            return request

    def __call__(self, phase, metadata):
        require(phase in ("dispatch", "publication") and type(metadata) is dict,
                "project_gate_phase")
        request = metadata.get("request_sha256")
        require(type(request) is str and re.fullmatch('[a-f0-9]{64}', request), "project_request_binding")
        with self.lock:
            require(not self.closed, "project_live_closed")
            permission = self.permission()
            if phase == 'dispatch':
                require(metadata.get('max_model_calls') == MODEL_CALLS
                        and metadata.get('max_output_tokens') == OUTPUT_TOKENS
                        and metadata.get('deadline_seconds') == DEADLINE_SECONDS, "project_planner_limits_changed")
                with self.connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    require(db.execute('SELECT 1 FROM project_live_faults').fetchone() is None, "project_live_cost_envelope_fault")
                    require(db.execute('SELECT 1 FROM project_live_requests WHERE request_sha=?', (request,)).fetchone() is None,
                            "project_live_attempt_not_repeatable")
                    count, reserved = db.execute('SELECT count(*),coalesce(sum(reserved_nanos),0) FROM project_live_requests').fetchone()
                    require(count < self.config.max_requests and reserved + self.config.reserve_nanos <= self.config.total_nanos,
                            "project_live_budget_exhausted")
                    db.execute("INSERT INTO project_live_requests VALUES(?,?,?,'unknown',NULL)",
                               (request, permission, self.config.reserve_nanos))
                self.active = (request, permission, self.clock() + DEADLINE_SECONDS)
                return
            result = metadata.get('program_sha256', metadata.get('episode_sha256'))
            require(type(result) is str and re.fullmatch('[a-f0-9]{64}', result), "project_publication_binding")
            with self.connect() as db:
                row = db.execute('SELECT permission_sha,state,result_sha FROM project_live_requests WHERE request_sha=?', (request,)).fetchone()
                require(row is not None and row[0] == permission, "project_live_permission_changed")
                require(db.execute('SELECT 1 FROM project_live_faults').fetchone() is None, "project_live_cost_envelope_fault")
                if row[1] == 'published':
                    require(row[2] == result, "project_live_result_changed")
                    return  # Exact cached publication, with fresh permission, costs nothing.
                require(self.check_active() == request, "project_live_request_changed")
                calls = db.execute('SELECT state FROM project_live_calls WHERE request_sha=?', (request,)).fetchall()
                require(calls and len(calls) <= MODEL_CALLS and all(c[0] == 'responded' for c in calls),
                        "project_live_outcome_unknown")
                db.execute("UPDATE project_live_requests SET state='published',result_sha=? WHERE request_sha=?", (result, request))
            self.active = None

    def before_call(self, kwargs):
        request = self.check_active()
        require(kwargs.get('max_tokens', OUTPUT_TOKENS) == OUTPUT_TOKENS
                and not {'extra_body', 'model', 'max_completion_tokens', 'stream',
                         'reasoning', 'reasoning_effort'} & set(kwargs),
                "project_provider_options_changed")
        try:
            self.catalog._metadata()
        except NpcLiveError as error:
            raise PlannerLiveError(str(error).replace('npc_live_', 'project_live_')) from None
        except Exception:
            raise PlannerLiveError("project_live_catalog_unavailable") from None
        with self.lock, self.connect() as db:
            require(self.check_active() == request, "project_live_request_changed")
            db.execute('BEGIN IMMEDIATE')
            require(db.execute('SELECT 1 FROM project_live_faults').fetchone() is None, "project_live_cost_envelope_fault")
            require(db.execute("SELECT 1 FROM project_live_calls WHERE request_sha=? AND state!='responded'",
                               (request,)).fetchone() is None, "project_live_outcome_unknown")
            ordinal = db.execute('SELECT count(*) FROM project_live_calls WHERE request_sha=?', (request,)).fetchone()[0] + 1
            require(ordinal <= MODEL_CALLS, "project_live_model_call_limit")
            db.execute("INSERT INTO project_live_calls VALUES(?,?,'unknown',NULL)", (request, ordinal))
            return request, ordinal

    def after_call(self, identity, message):
        require(self.check_active() == identity[0], "project_live_request_changed")
        metadata = getattr(message, 'response_metadata', {}) or {}
        require(type(metadata) is dict, "project_live_usage_invalid")
        usage = metadata.get('token_usage', metadata.get('usage', {})) or {}
        require(type(usage) is dict, "project_live_usage_invalid")
        cost = usage.get('cost')
        actual = None
        if cost is not None:
            try:
                price = Decimal(str(cost))
                require(price.is_finite() and price >= 0, "project_live_usage_invalid")
                actual = int((price * 1_000_000_000).to_integral_value(rounding=ROUND_CEILING))
            except (InvalidOperation, TypeError):
                raise PlannerLiveError("project_live_usage_invalid") from None
        with self.connect() as db:
            if actual is not None and actual > self.config.call_nanos:
                db.execute("INSERT OR IGNORE INTO project_live_faults VALUES('provider_cost_exceeded_envelope')")
            else:
                changed = db.execute("UPDATE project_live_calls SET state='responded',actual_nanos=? WHERE request_sha=? AND ordinal=? AND state='unknown'",
                                     (actual, *identity)).rowcount
                require(changed == 1, "project_live_response_replayed")
        require(actual is None or actual <= self.config.call_nanos, "project_live_cost_envelope_fault")
        self.check_active()

    def model(self, wrapped):
        from langchain_core.language_models.chat_models import BaseChatModel
        from langchain_core.outputs import ChatGeneration, ChatResult
        from pydantic import Field
        require(isinstance(wrapped, BaseChatModel) and getattr(wrapped, 'max_retries', 0) == 0,
                "explicit_nonretrying_model_required")
        gate = self
        class GuardedPlannerModel(BaseChatModel):
            wrapped: BaseChatModel = Field(exclude=True, repr=False)
            model_name: str = gate.config.model
            max_retries: int = 0
            @property
            def _llm_type(self): return 'helix-cost-bounded-planner'
            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                identity = gate.before_call(kwargs)
                gate.check_active()
                answer = self.wrapped.invoke(messages, stop=stop, **kwargs)
                gate.after_call(identity, answer)
                return ChatResult(generations=[ChatGeneration(message=answer)])
            async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
                import asyncio
                identity = await asyncio.to_thread(gate.before_call, kwargs)
                gate.check_active()
                answer = await self.wrapped.ainvoke(messages, stop=stop, **kwargs)
                gate.after_call(identity, answer)
                return ChatResult(generations=[ChatGeneration(message=answer)])
            async def aclose(self):
                try:
                    closer = getattr(self.wrapped, 'aclose', None)
                    if callable(closer):
                        result = closer()
                        if inspect.isawaitable(result): await result
                    else:
                        client = getattr(self.wrapped, 'root_async_client', None)
                        if client is not None: await client.close()
                        client = getattr(self.wrapped, 'root_client', None)
                        if client is not None: client.close()
                finally:
                    gate.close()
        return GuardedPlannerModel(wrapped=wrapped)

    def close(self):
        with self.lock:
            self.closed = True
            self.active = None
            self.catalog.http.close()
