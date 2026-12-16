"""JEV1 proposals: strict data contracts, bounded decisions, no game authority.

No companion settings, profiles, private lore or dialogue adapters are loaded.
Network happens only with an explicitly constructed OpenRouterProvider. Native
code must still revalidate legality/context and own its own effect receipt.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import hashlib
import http.client
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

PROTOCOL = "JEV1"
MAX_REQUEST_BYTES = 32768
MAX_RESPONSE_BYTES = 32768
MAX_CANDIDATES = 16
MAX_QUESTIONS = 16
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
_MODEL = re.compile(r"[A-Za-z0-9_./:-]{1,160}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")


class DecisionError(ValueError):
    """Messages are fixed codes; remote bodies and secrets never enter errors."""


def _require(ok: bool, code: str = "invalid_contract") -> None:
    if not ok:
        raise DecisionError(code)


def _id(value: Any) -> str:
    _require(type(value) is str and _ID.fullmatch(value) is not None)
    return value


def _integer(value: Any, maximum: int = 0xffffffff) -> int:
    _require(type(value) is int and 0 <= value <= maximum)
    return value


def _number(value: Any, low: float, high: float) -> float:
    _require(type(value) in (int, float) and low <= value <= high and math.isfinite(value),
             "invalid_number")
    return float(value)


def _text(value: Any, maximum: int = 512) -> str:
    _require(type(value) is str and 1 <= len(value.encode("utf-8")) <= maximum
             and not any(ord(c) < 32 for c in value), "invalid_text")
    return value


def _shape(value: Any, required: set[str], optional: set[str] = frozenset()) -> None:
    _require(type(value) is dict and required <= value.keys() and value.keys() <= required | optional,
             "invalid_fields")


def _json_value(value: Any, depth: int = 0) -> None:
    _require(depth <= 8, "json_depth")
    if value is None or type(value) is bool:
        return
    if type(value) in (int, float):
        _number(value, -1e12, 1e12)
    elif type(value) is str:
        _require(len(value.encode("utf-8")) <= 4096, "json_text_limit")
    elif type(value) in (list, tuple):
        _require(len(value) <= 128, "json_array_limit")
        for item in value:
            _json_value(item, depth + 1)
    elif type(value) is dict:
        _require(len(value) <= 128, "json_object_limit")
        for key, item in value.items():
            _require(type(key) is str and 1 <= len(key) <= 128, "json_key")
            _json_value(item, depth + 1)
    else:
        raise DecisionError("invalid_json_type")


def canonical(value: Any) -> bytes:
    _json_value(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        _require(key not in value, "duplicate_json_key")
        value[key] = item
    return value


def decode(data: bytes, maximum: int = MAX_RESPONSE_BYTES) -> Any:
    _require(type(data) is bytes and 0 < len(data) <= maximum, "response_size")
    try:
        value = json.loads(data, object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(DecisionError("nonfinite_json")))
        _json_value(value)
        return value
    except (UnicodeError, ValueError, RecursionError):
        raise DecisionError("invalid_json") from None


@dataclass(frozen=True)
class Candidate:
    id: str
    facts: dict
    explanation_en: str
    explanation_pt: str

    def __post_init__(self):
        _id(self.id)
        _require(type(self.facts) is dict)
        _require(len(canonical(self.facts)) <= 2048, "candidate_size")
        _text(self.explanation_en, 256)
        _text(self.explanation_pt, 256)


@dataclass(frozen=True)
class DecisionContext:
    build_id: str
    abi: int
    policy_id: str
    player_id: str
    save_branch: str
    session: str
    epoch: int
    request_id: int
    scope: str
    scope_id: str
    revision: int
    protocol: str = PROTOCOL

    def __post_init__(self):
        _require(self.protocol == PROTOCOL)
        for value in (self.build_id, self.policy_id, self.player_id, self.save_branch,
                      self.session, self.scope_id):
            _id(value)
        for value in (self.abi, self.epoch, self.request_id, self.revision):
            _integer(value)
        _require(self.abi > 0 and self.scope in {"battle", "quest"})


def validate_questions(questions: dict, candidate_ids: set[str]) -> None:
    _require(type(questions) is dict and 1 <= len(questions) <= MAX_QUESTIONS)
    for name, question in questions.items():
        _id(name)
        _shape(question, {"type", "instructions", "criteria"})
        _text(question["instructions"], 1024)
        kind, criteria = question["type"], question["criteria"]
        if kind == "choice":
            _require(type(criteria) is dict and 1 <= len(criteria) <= MAX_CANDIDATES)
            for option, description in criteria.items():
                _id(option)
                _text(description)
        elif kind == "score":
            _require(type(criteria) is list and 2 <= len(criteria) <= 10)
            for description in criteria:
                _text(description)
        elif kind == "noul":
            _shape(criteria, {"true", "false"})
            for description in criteria.values():
                _text(description)
        else:
            raise DecisionError("unknown_question_type")
    _require("action" in questions and questions["action"]["type"] == "choice"
             and set(questions["action"]["criteria"]) == candidate_ids,
             "action_candidates_mismatch")


@dataclass(frozen=True)
class DecisionRequest:
    context: DecisionContext
    public_state: dict
    candidates: tuple[Candidate, ...]
    fallback_id: str | None
    questions: dict
    state_hash: str
    candidates_hash: str
    schema_version: int = 1

    @classmethod
    def create(cls, context: DecisionContext, public_state: dict,
               candidates: list[Candidate] | tuple[Candidate, ...], fallback_id: str | None,
               questions: dict | None = None) -> "DecisionRequest":
        # Detach nested input to stop callers mutating a queued snapshot.
        candidates = tuple(Candidate(**json.loads(canonical(asdict(c)))) for c in candidates)
        public_state = json.loads(canonical(public_state))
        if questions is None:
            questions = {"action": {"type": "choice", "instructions":
                "Select one authorized action using only the supplied public facts and policy. "
                "Unknown facts remain unknown. Do not infer hidden opponent actions or future randomness.",
                "criteria": {c.id: c.explanation_en for c in candidates}}} if candidates else {}
        questions = json.loads(canonical(questions))
        value = cls(context, public_state, candidates, fallback_id, questions,
                    digest(public_state), digest([asdict(c) for c in candidates]))
        value.validate()
        return value

    def validate(self):
        _require(type(self.context) is DecisionContext and type(self.schema_version) is int and self.schema_version == 1)
        self.context.__post_init__()
        _require(type(self.public_state) is dict and len(self.candidates) <= MAX_CANDIDATES)
        ids = set()
        for candidate in self.candidates:
            candidate.__post_init__()
            _require(candidate.id not in ids, "duplicate_candidate")
            ids.add(candidate.id)
        _require((self.fallback_id in ids) if ids else self.fallback_id is None, "illegal_fallback")
        if ids:
            validate_questions(self.questions, ids)
        else:
            _require(self.questions == {}, "empty_candidates_questions")
        _require(self.state_hash == digest(self.public_state)
                 and self.candidates_hash == digest([asdict(c) for c in self.candidates]), "snapshot_changed")
        _require(len(canonical(asdict(self))) <= MAX_REQUEST_BYTES, "request_size")

    @classmethod
    def from_dict(cls, value: dict) -> "DecisionRequest":
        _shape(value, {"schema_version", "context", "public_state", "candidates", "fallback_id",
                       "questions", "state_hash", "candidates_hash"})
        try:
            request = cls(**{**value, "context": DecisionContext(**value["context"]),
                             "candidates": tuple(Candidate(**c) for c in value["candidates"])})
            request.validate()
            return request
        except (TypeError, KeyError):
            raise DecisionError("invalid_request") from None

    @property
    def key(self) -> str:
        return digest(asdict(self.context))

    @property
    def payload_hash(self) -> str:
        return digest(asdict(self))

    def provider_payload(self, model: str) -> dict:
        self.validate()
        return {"model": model, "state": {"public_state": self.public_state,
                    "policy_id": self.context.policy_id,
                    "candidates": [{"id": c.id, "facts": c.facts} for c in self.candidates]},
                "questions": self.questions}


def _distribution(value: Any, keys: set[str]) -> dict:
    _shape(value, keys)
    for probability in value.values():
        _number(probability, 0, 1)
    _require(abs(sum(value.values()) - 1) <= .001, "invalid_distribution")
    return value


def validate_response(response: dict, request: DecisionRequest) -> dict:
    _require(len(canonical(response)) <= MAX_RESPONSE_BYTES, "response_size")
    _shape(response, {"answers", "model", "usage"}, {"id", "provider"})
    _require(type(response["model"]) is str and _MODEL.fullmatch(response["model"]) is not None,
             "invalid_model")
    for name in ("id", "provider"):
        if name in response:
            _text(response[name], 160)
    _shape(response["usage"], {"input_tokens", "output_tokens"}, {"cost"})
    _integer(response["usage"]["input_tokens"], 1000000)
    _integer(response["usage"]["output_tokens"], 1000000)
    if "cost" in response["usage"]:
        _number(response["usage"]["cost"], 0, 1000)
    _shape(response["answers"], set(request.questions))
    for name, question in request.questions.items():
        answer = response["answers"][name]
        kind = question["type"]
        if kind == "choice":
            _shape(answer, {"type", "choice", "confidence", "probabilities"})
            _require(type(answer["choice"]) is str and answer["choice"] in question["criteria"], "illegal_choice")
            probabilities = _distribution(answer["probabilities"], set(question["criteria"]))
            _require(probabilities[answer["choice"]] + .001 >= max(probabilities.values()), "choice_not_maximum")
            _number(answer["confidence"], 0, 1)
        elif kind == "score":
            _shape(answer, {"type", "score", "confidence", "legend", "probabilities"})
            legend = {str(i): criterion for i, criterion in enumerate(question["criteria"])}
            _require(answer["legend"] == legend, "score_legend_mismatch")
            probabilities = _distribution(answer["probabilities"], set(legend))
            score = _number(answer["score"], 0, len(legend)-1)
            _require(abs(score - sum(int(k)*v for k, v in probabilities.items())) <= .02,
                     "score_distribution_mismatch")
            _number(answer["confidence"], 0, 1)
        else:
            _shape(answer, {"type", "noul"})
            _number(answer["noul"], 0, 1)
        _require(answer["type"] == kind, "answer_type_mismatch")
    return response


@dataclass(frozen=True)
class LiveConfig:
    model: str
    deadline_seconds: float
    max_calls: int
    max_input_tokens: int
    max_total_usd: float
    reserve_per_call_usd: float
    budget_id: str

    def __post_init__(self):
        _require(type(self.model) is str and self.model.startswith("typesafe/jev-")
                 and _MODEL.fullmatch(self.model) is not None, "explicit_jev_model_required")
        _number(self.deadline_seconds, .05, 10)
        _integer(self.max_calls, 10000)
        _integer(self.max_input_tokens, 32000)
        _require(self.max_calls > 0 and self.max_input_tokens > 0)
        _number(self.max_total_usd, .000001, 100)
        _number(self.reserve_per_call_usd, .000001, self.max_total_usd)
        _id(self.budget_id)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise DecisionError("http_redirect")


@dataclass(frozen=True)
class OpenRouterProvider:
    config: LiveConfig
    key: str = field(repr=False)
    mode: str = field(default="openrouter", init=False)

    def __post_init__(self):
        self.config.__post_init__()
        _require(type(self.key) is str and 1 <= len(self.key) <= 4096
                 and all(33 <= ord(c) <= 126 for c in self.key), "explicit_key_required")

    def payload(self, request: DecisionRequest) -> bytes:
        payload = canonical(request.provider_payload(self.config.model))
        # No undocumented max_tokens parameter. This is an intentionally
        # conservative local estimate, not an assertion about provider tokenization.
        upper_estimate = len(payload) + 512 * len(request.questions)
        _require(upper_estimate <= self.config.max_input_tokens, "input_token_guard")
        return payload

    def evaluate(self, request: DecisionRequest) -> dict:
        payload = self.payload(request)
        http_request = Request(ENDPOINT, data=payload, headers={"Authorization": "Bearer " + self.key,
                       "Content-Type": "application/json", "Accept": "application/json"}, method="POST")
        try:
            # One attempt. Redirects cannot forward the credential elsewhere.
            with build_opener(_NoRedirect()).open(http_request, timeout=self.config.deadline_seconds) as response:
                _require(response.status == 200, "http_status")
                data = response.read(MAX_RESPONSE_BYTES + 1)
            result = validate_response(decode(data), request)
            _require(result["model"] == self.config.model or
                     result["model"].startswith(self.config.model + "-"), "returned_model_mismatch")
            _require(result["usage"]["input_tokens"] <= self.config.max_input_tokens, "reported_token_overrun")
            return result
        except HTTPError as exc:
            exc.close()
            raise DecisionError(f"http_{exc.code}" if exc.code in (400, 401, 402, 403, 404, 413, 429, 500, 502, 503, 524, 529)
                                else "http_status") from None
        except TimeoutError:
            raise DecisionError("transport_timeout") from None
        except URLError as error:
            raise DecisionError("transport_timeout" if isinstance(error.reason, TimeoutError) else "transport_failure") from None
        except (OSError, http.client.HTTPException):
            raise DecisionError("transport_failure") from None


@dataclass(frozen=True)
class FixtureProvider:
    mode: str = field(default="fixture", init=False)

    def evaluate(self, request: DecisionRequest) -> dict:
        answers = {}
        for name, question in request.questions.items():
            kind, criteria = question["type"], question["criteria"]
            if kind == "choice":
                selected = request.fallback_id if name == "action" else sorted(criteria)[0]
                answers[name] = {"type": kind, "choice": selected, "confidence": 1,
                                 "probabilities": {k: int(k == selected) for k in criteria}}
            elif kind == "score":
                answers[name] = {"type": kind, "score": 0, "confidence": 1,
                                 "legend": {str(i): value for i, value in enumerate(criteria)},
                                 "probabilities": {str(i): int(i == 0) for i in range(len(criteria))}}
            else:
                answers[name] = {"type": kind, "noul": .5}
        return validate_response({"answers": answers, "model": "fixture/jev-v1",
                                  "usage": {"input_tokens": 0, "output_tokens": 0, "cost": 0}}, request)


@dataclass(frozen=True)
class DecisionResult:
    context: DecisionContext
    state_hash: str
    candidates_hash: str
    payload_hash: str
    selected_id: str | None
    source: str
    reason_code: str
    explanation_en: str
    explanation_pt: str
    requested_model: str | None
    returned_model: str | None
    latency_ms: float
    timed_out: bool
    usage: dict
    answers: dict
    estimated_reserved_usd: float
    reported_cost_usd: float | None
    # OpenRouter usage.cost is a provider report, not a fetched billing invoice.
    billed_cost_usd: None = None
    stage: str = "proposed"
    schema_version: int = 1


def _result(request: DecisionRequest, source: str, reason: str, started: float,
            response: dict | None = None, config: LiveConfig | None = None) -> DecisionResult:
    selected = response["answers"]["action"]["choice"] if response and source in {"fixture", "openrouter"} else request.fallback_id
    candidate = next((c for c in request.candidates if c.id == selected), None)
    return DecisionResult(request.context, request.state_hash, request.candidates_hash, request.payload_hash,
                          selected, source, reason, candidate.explanation_en if candidate else "Native resolution.",
                          candidate.explanation_pt if candidate else "Resolução nativa.",
                          config.model if config else None, response["model"] if response else None,
                          round((time.monotonic()-started)*1000, 3), reason in {"deadline", "transport_timeout", "http_524"},
                          response["usage"] if response else {}, response["answers"] if response else {},
                          config.reserve_per_call_usd if config else 0,
                          response["usage"].get("cost") if response else None)


class DecisionJournal:
    """SQLite FULL commits reserve before any dispatch, retaining uncertain cost.

    Rows contain payload hashes and proposals, never keys or raw state. A native
    receipt is an observation only; this class cannot apply any game effects.
    """
    def __init__(self, path: str | Path, *, namespace: str = "fixture"):
        _text(namespace, 256)
        self.namespace = namespace
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, timeout=2)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS decision_budgets (id TEXT PRIMARY KEY, config TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS decisions (key TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                        "budget TEXT, reserved REAL NOT NULL, status TEXT NOT NULL, result TEXT, receipt TEXT)")
        self.db.commit()
        path.chmod(0o600)

    def close(self):
        self.db.close()

    def key(self, request: DecisionRequest) -> str:
        return digest({"namespace": self.namespace, "context": asdict(request.context)})

    def lookup(self, request: DecisionRequest):
        row = self.db.execute("SELECT payload,status,result FROM decisions WHERE key=?", (self.key(request),)).fetchone()
        if row:
            _require(row[0] == request.payload_hash, "request_key_conflict")
        return row

    def reserve(self, request: DecisionRequest, config: LiveConfig | None = None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.lookup(request):
                return False
            budget = config.budget_id if config else None
            reserve = config.reserve_per_call_usd if config else 0
            if config:
                identity = canonical(asdict(config)).decode()
                old = self.db.execute("SELECT config FROM decision_budgets WHERE id=?", (budget,)).fetchone()
                _require(old is None or old[0] == identity, "budget_config_conflict")
                self.db.execute("INSERT OR IGNORE INTO decision_budgets VALUES (?,?)", (budget, identity))
                count, total = self.db.execute("SELECT count(*),coalesce(sum(reserved),0) FROM decisions WHERE budget=?",
                                               (budget,)).fetchone()
                _require(count < config.max_calls and total + reserve <= config.max_total_usd + 1e-12,
                         "budget_exhausted")
            self.db.execute("INSERT INTO decisions VALUES (?,?,?,?,?,NULL,NULL)",
                            (self.key(request), request.payload_hash, budget, reserve, "reserved"))
        return True

    def complete(self, request: DecisionRequest, result: DecisionResult):
        cost = max(result.estimated_reserved_usd, result.reported_cost_usd or 0)
        with self.db:
            self.db.execute("UPDATE decisions SET status=?,result=?,reserved=max(reserved,?) "
                            "WHERE key=? AND payload=? AND status='reserved'",
                            ("proposed" if result.source in {"fixture", "openrouter", "native"} else "failed",
                             canonical(asdict(result)).decode(), cost, self.key(request), request.payload_hash))

    def cancel(self, request: DecisionRequest):
        with self.db:
            self.db.execute("UPDATE decisions SET status='cancelled' WHERE key=? AND payload=? "
                            "AND status NOT IN ('accepted','effect_confirmed')", (self.key(request), request.payload_hash))

    def accept(self, request: DecisionRequest, result: DecisionResult) -> bool:
        request.validate()
        _require(result.payload_hash == request.payload_hash and result.selected_id in {c.id for c in request.candidates},
                 "stale_or_illegal_result")
        with self.db:
            row = self.db.execute("SELECT result FROM decisions WHERE key=? AND payload=? AND status IN ('proposed','failed')",
                                  (self.key(request), request.payload_hash)).fetchone()
            if not row:
                return False
            _require(row[0] == canonical(asdict(result)).decode(), "result_changed")
            changed = self.db.execute("UPDATE decisions SET status='accepted' WHERE key=? "
                                      "AND status IN ('proposed','failed') AND result=?",
                                      (self.key(request), canonical(asdict(result)).decode())).rowcount
        return changed == 1

    def confirm_effect(self, request: DecisionRequest, native_receipt: str) -> bool:
        request.validate()
        _require(type(native_receipt) is str and _HASH.fullmatch(native_receipt) is not None, "invalid_receipt")
        with self.db:
            return self.db.execute("UPDATE decisions SET status='effect_confirmed',receipt=? WHERE key=? AND payload=? "
                                   "AND status='accepted'", (native_receipt, self.key(request), request.payload_hash)).rowcount == 1


def _worker(pipe, provider, request):
    try:
        pipe.send((True, provider.evaluate(request)))
    except DecisionError as error:
        pipe.send((False, str(error)))
    except Exception:
        pipe.send((False, "provider_failure"))
    finally:
        pipe.close()


@dataclass
class _Ticket:
    request: DecisionRequest
    started: float
    deadline: float
    result: DecisionResult | None = None
    consumed: bool = False


class DecisionService:
    """One killable worker, finite queued requests, total submission deadline.

    submit/poll run on the host, not on the emulator callback. poll never waits
    for network. Process termination prevents accumulation of orphaned threads.
    """
    def __init__(self, journal: str | Path | DecisionJournal, provider=None, *, queue_limit: int = 4,
                 deadline_seconds: float = .5):
        _integer(queue_limit, 16)
        _require(queue_limit > 0)
        _number(deadline_seconds, .01, 10)
        self.provider = provider if provider is not None else FixtureProvider()
        self.config = self.provider.config if isinstance(self.provider, OpenRouterProvider) else None
        namespace = "fixture" if self.config is None else f"openrouter:{self.config.model}"
        self.journal = journal if isinstance(journal, DecisionJournal) else DecisionJournal(journal, namespace=namespace)
        _require(self.journal.namespace == namespace, "journal_namespace_mismatch")
        self.deadline_seconds = self.config.deadline_seconds if self.config else deadline_seconds
        self.queue_limit = queue_limit
        self._tickets: dict[str, _Ticket] = {}
        self._queue: list[str] = []
        self._active = None
        self._closed = False
        # Spawn does not inherit an open SQLite connection, app threads or sockets.
        self._mp = multiprocessing.get_context("spawn")

    def submit(self, request: DecisionRequest) -> str:
        _require(not self._closed, "service_closed")
        request.validate()
        # Reconstruct to detach all caller-owned nested values.
        request = DecisionRequest.from_dict(json.loads(canonical(asdict(request))))
        key = request.key
        if key in self._tickets:
            _require(self._tickets[key].request.payload_hash == request.payload_hash, "request_key_conflict")
            return key
        _require(len(self._tickets) < 128, "ticket_capacity")
        now = time.monotonic()
        ticket = _Ticket(request, now, now + self.deadline_seconds)
        self._tickets[key] = ticket
        old = self.journal.lookup(request)
        if old:
            # Reuse only validated proposals. Reserved/failed/cancelled/accepted
            # contexts cannot cause a second paid dispatch after uncertainty.
            if old[1] == "proposed" and old[2]:
                try:
                    data = decode(old[2].encode(), 65536)
                    result = DecisionResult(**{**data, "context": DecisionContext(**data["context"])})
                    _require(result.payload_hash == request.payload_hash and result.context == request.context
                             and result.state_hash == request.state_hash and result.candidates_hash == request.candidates_hash
                             and result.selected_id in ({c.id for c in request.candidates} or {None})
                             and result.source in {"fixture", "openrouter", "native"}
                             and result.stage == "proposed" and type(result.schema_version) is int
                             and result.schema_version == 1 and type(result.timed_out) is bool
                             and result.billed_cost_usd is None, "journal_corruption")
                    _number(result.latency_ms, 0, 1000000)
                    _number(result.estimated_reserved_usd, 0, 100)
                    candidate = next((c for c in request.candidates if c.id == result.selected_id), None)
                    if candidate:
                        _require(result.explanation_en == candidate.explanation_en and
                                 result.explanation_pt == candidate.explanation_pt, "journal_corruption")
                    if result.source in {"fixture", "openrouter"}:
                        _require(result.source == self.provider.mode, "journal_corruption")
                        validate_response({"answers": result.answers, "model": result.returned_model,
                                           "usage": result.usage}, request)
                        _require(result.answers["action"]["choice"] == result.selected_id and
                                 result.reported_cost_usd == result.usage.get("cost"), "journal_corruption")
                        if self.config:
                            _require(result.requested_model == self.config.model and
                                     (result.returned_model == self.config.model or
                                      result.returned_model.startswith(self.config.model + "-")), "journal_corruption")
                    else:
                        _require(len(request.candidates) <= 1 and result.answers == {} and result.usage == {},
                                 "journal_corruption")
                    ticket.result = result
                except (TypeError, KeyError, DecisionError):
                    ticket.result = _result(request, "fallback", "journal_corruption", now, config=self.config)
            else:
                ticket.result = _result(request, "fallback", "journal_" + old[1], now, config=self.config)
            return key
        if len(self._queue) + int(self._active is not None) >= self.queue_limit:
            ticket.result = _result(request, "fallback", "queue_full", now)
            return key
        if len(request.candidates) <= 1:
            self.journal.reserve(request)
            ticket.result = _result(request, "native", "no_candidates" if not request.candidates else "single_candidate", now)
            self.journal.complete(request, ticket.result)
            return key
        if isinstance(self.provider, FixtureProvider):
            self.journal.reserve(request)
            ticket.result = _result(request, "fixture", "fixture_policy", now, self.provider.evaluate(request))
            self.journal.complete(request, ticket.result)
            return key
        try:
            if self.config:
                self.provider.payload(request)
            _require(self.journal.reserve(request, self.config), "journal_reserved")
        except DecisionError as error:
            ticket.result = _result(request, "fallback", str(error), now)
            return key
        self._queue.append(key)
        self._pump()
        return key

    def _stop_active(self):
        if self._active is None:
            return
        _, process, pipe = self._active
        if process.is_alive():
            process.terminate()
        process.join(timeout=.05)
        if process.is_alive():
            process.kill()
            process.join(timeout=.05)
        pipe.close()
        if not process.is_alive():
            process.close()
        self._active = None

    def _pump(self):
        now = time.monotonic()
        if self._active:
            key, process, pipe = self._active
            ticket = self._tickets[key]
            reason, response = None, None
            if now >= ticket.deadline:
                reason = "deadline"
            elif pipe.poll():
                try:
                    ok, value = pipe.recv()
                    if ok:
                        response = validate_response(value, ticket.request)
                        if self.config and response["usage"].get("cost", 0) > self.config.reserve_per_call_usd:
                            reason = "reported_cost_overrun"
                    else:
                        reason = value if type(value) is str and re.fullmatch(r"[a-z0-9_]{1,64}", value) else "provider_failure"
                except (EOFError, OSError, DecisionError):
                    reason = "invalid_provider_response"
            elif not process.is_alive():
                reason = "worker_crash"
            if reason or response is not None:
                ticket.result = _result(ticket.request, "fallback" if reason else self.provider.mode,
                                        reason or "provider_choice", ticket.started, response, self.config)
                self.journal.complete(ticket.request, ticket.result)
                self._stop_active()
        while self._active is None and self._queue:
            key = self._queue.pop(0)
            ticket = self._tickets[key]
            if ticket.result is not None or ticket.consumed:
                continue
            if time.monotonic() >= ticket.deadline:
                ticket.result = _result(ticket.request, "fallback", "deadline", ticket.started, config=self.config)
                self.journal.complete(ticket.request, ticket.result)
                continue
            parent, child = self._mp.Pipe(duplex=False)
            process = self._mp.Process(target=_worker, args=(child, self.provider, ticket.request), daemon=True)
            try:
                process.start()
                child.close()
                self._active = (key, process, parent)
            except Exception:
                child.close()
                parent.close()
                ticket.result = _result(ticket.request, "fallback", "worker_start", ticket.started, config=self.config)
                self.journal.complete(ticket.request, ticket.result)

    def poll(self, ticket_id: str, current_request: DecisionRequest) -> DecisionResult | None:
        _require(ticket_id in self._tickets, "unknown_ticket")
        ticket = self._tickets[ticket_id]
        current_request.validate()
        if current_request.payload_hash != ticket.request.payload_hash:
            self.cancel(ticket_id)
            return None
        self._pump()
        if ticket.consumed or ticket.result is None:
            return None
        ticket.consumed = True
        return ticket.result

    def cancel(self, ticket_id: str):
        _require(ticket_id in self._tickets, "unknown_ticket")
        ticket = self._tickets[ticket_id]
        ticket.consumed = True
        self.journal.cancel(ticket.request)
        if self._active and self._active[0] == ticket_id:
            self._stop_active()
        self._queue = [key for key in self._queue if key != ticket_id]

    def invalidate(self):
        """ROM change/reset/disconnect/rollback/battle end/save-branch change."""
        for key in self._tickets:
            self.cancel(key)
        self._tickets.clear()

    def decide(self, request: DecisionRequest) -> DecisionResult:
        ticket = self.submit(request)
        _require(not self._tickets[ticket].consumed, "already_delivered")
        while True:
            result = self.poll(ticket, request)
            if result is not None:
                return result
            time.sleep(.002)

    def close(self):
        if not self._closed:
            for key, ticket in self._tickets.items():
                if ticket.result is None:
                    self.cancel(key)
            self._stop_active()
            self.journal.close()
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def example_request() -> DecisionRequest:
    return DecisionRequest.create(DecisionContext("fixture-build", 1, "noa-tutor-v1", "synthetic-player",
        "synthetic-branch", "fixture-session", 1, 1, "battle", "noa-1", 1),
        {"opponent_action": "unknown", "fixture": True}, [
            Candidate("observe", {"authorized": True, "cost": 0}, "Observe the public move menu.", "Observe o menu de golpes."),
            Candidate("wait", {"authorized": True, "cost": 0}, "Wait for a player choice.", "Aguarde a escolha do jogador.")], "observe")


def main():
    parser = argparse.ArgumentParser(description="Bounded JEV1 proposal only; no game effects.")
    parser.add_argument("--mode", choices=("fixture", "openrouter"), default="fixture")
    parser.add_argument("--request", type=Path)
    parser.add_argument("--write-example", type=Path)
    parser.add_argument("--journal", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--deadline", type=float)
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--max-input-tokens", type=int)
    parser.add_argument("--max-total-usd", type=float)
    parser.add_argument("--reserve-per-call-usd", type=float)
    parser.add_argument("--budget-id")
    args = parser.parse_args()
    try:
        if args.write_example:
            args.write_example.write_bytes(canonical(asdict(example_request())) + b"\n")
            return
        _require(args.journal is not None, "explicit_journal_required")
        request = DecisionRequest.from_dict(decode(args.request.read_bytes(), MAX_REQUEST_BYTES)) if args.request else example_request()
        provider = FixtureProvider()
        if args.mode == "openrouter":
            _require(args.request is not None, "explicit_live_request_required")
            _require(all(value is not None for value in (args.model, args.deadline, args.max_calls,
                        args.max_input_tokens, args.max_total_usd, args.reserve_per_call_usd, args.budget_id)),
                     "explicit_live_limits_required")
            config = LiveConfig(args.model, args.deadline, args.max_calls, args.max_input_tokens,
                                args.max_total_usd, args.reserve_per_call_usd, args.budget_id)
            provider = OpenRouterProvider(config, os.environ.get("HELIX_JEV_OPENROUTER_API_KEY", ""))
        with DecisionService(args.journal, provider) as service:
            print(canonical(asdict(service.decide(request))).decode())
    except (DecisionError, OSError):
        parser.exit(2, "Decision request unavailable; check the explicit request and bounded configuration.\n")


if __name__ == "__main__":
    main()
