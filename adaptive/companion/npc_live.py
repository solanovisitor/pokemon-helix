"""Explicit, bounded text-only shared NPC inference. No network on import.

Rates are provider filters, not a total-price setting. Reserve the verified
model's entire configured context ceiling plus 128 output tokens at those rates.
Every attempt remains charged to the local ceiling, including unknown outcomes.
Only provider usage can report an actual charge; this ledger is not a receipt.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import threading
import time


class NpcLiveError(RuntimeError):
    """Fixed codes only; never credentials, input, or provider response bodies."""


def _require(value, code):
    if not value: raise NpcLiveError(code)


def _json(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)


def _money(value):
    _require(type(value) is str and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,9})?",value),"npc_live_price_invalid")
    result=Decimal(value)
    _require(result.is_finite(),"npc_live_price_invalid")
    return result


@dataclass(frozen=True)
class NpcLiveConfig:
    budget_id: str
    model: str
    provider: str
    context_token_ceiling: int
    prompt_usd_per_million: str
    completion_usd_per_million: str
    max_calls: int
    max_total_usd: str

    def __post_init__(self):
        _require(type(self.budget_id) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}",self.budget_id),"npc_live_budget_id_invalid")
        _require(type(self.model) is str and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}",self.model),"npc_live_model_invalid")
        _require(type(self.provider) is str and re.fullmatch(r"[A-Za-z0-9_./-]{1,100}",self.provider),"npc_live_provider_invalid")
        _require(type(self.context_token_ceiling) is int and 1024<=self.context_token_ceiling<=2_000_000,"npc_live_context_limit_invalid")
        _require(type(self.max_calls) is int and 1<=self.max_calls<=1024,"npc_live_call_limit_invalid")
        _money(self.prompt_usd_per_million);_money(self.completion_usd_per_million)
        _require(_money(self.max_total_usd)>0 and self.reserve_nanos<=self.total_nanos,"npc_live_total_limit_invalid")

    @classmethod
    def load(cls,path):
        try:
            path=Path(path)
            _require(path.stat().st_size<=4096,"npc_live_config_bounds")
            value=json.loads(path.read_text())
            _require(type(value) is dict and set(value)==set(cls.__dataclass_fields__),"npc_live_config_fields")
            return cls(**value)
        except (OSError,TypeError,ValueError):raise NpcLiveError("npc_live_config_invalid") from None

    @property
    def reserve_nanos(self):
        usd=(Decimal(self.context_token_ceiling)*_money(self.prompt_usd_per_million)
             +Decimal(128)*_money(self.completion_usd_per_million))/1_000_000
        return int((usd*1_000_000_000).to_integral_value(rounding=ROUND_CEILING))

    @property
    def total_nanos(self):
        return int(_money(self.max_total_usd)*1_000_000_000)


class NpcLiveTurn:
    """Caller-owned cancellation flag; only the worker accesses its ledger."""
    def __init__(self,*,clock=time.monotonic,timeout=7.5):
        self.clock=clock
        self.deadline=clock()+timeout
        self.cancelled=threading.Event()

    def check(self):
        _require(not self.cancelled.is_set() and self.clock()<self.deadline,"npc_live_lease_expired")


class NpcLiveSession:
    """Construct, dispatch, and close on the single owned NPC worker."""
    def __init__(self,path,*,config:NpcLiveConfig,key:str,permission_gate,http_client=None):
        _require(isinstance(config,NpcLiveConfig) and callable(permission_gate),"npc_live_explicit_configuration_required")
        _require(type(key) is str and bool(key.strip()),"npc_live_key_required")
        self.config,self.permission_gate=config,permission_gate
        self.owner=threading.get_ident()
        self.turn=None;self.event_key=None;self.context_sha=None
        self.permission_revision=None
        self._headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"}
        if http_client is None:
            import httpx
            http_client=httpx.Client(follow_redirects=False,trust_env=False,timeout=6.0)
        self.http=http_client
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path,isolation_level=None,timeout=2)
        try:
            self.db.executescript("""PRAGMA trusted_schema=OFF;
              CREATE TABLE IF NOT EXISTS live_config (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS live_attempts (event_key TEXT PRIMARY KEY, context_sha TEXT NOT NULL,
                request_sha TEXT NOT NULL, reserved_nanos INTEGER NOT NULL, state TEXT NOT NULL, actual_nanos INTEGER);
              CREATE TABLE IF NOT EXISTS live_faults (code TEXT PRIMARY KEY);
            """)
            body=_json(asdict(config))
            self.db.execute("INSERT OR IGNORE INTO live_config VALUES(1,?)",(body,))
            _require(self.db.execute("SELECT body FROM live_config WHERE id=1").fetchone()[0]==body,"npc_live_budget_configuration_changed")
        except BaseException:
            self.db.close();self.http.close();raise

    def check(self):
        # LangGraph may run its single return_direct tool on an SDK helper
        # thread. This read-only gate must work there too; no client/ledger use.
        _require(self.turn is not None,"npc_live_owned_turn_required")
        self.turn.check()
        _require(self.permission_gate()==self.permission_revision,"npc_live_permission_changed")

    def begin(self,event,snapshot,turn):
        _require(threading.get_ident()==self.owner and self.turn is None and isinstance(turn,NpcLiveTurn),"npc_live_turn_conflict")
        self.turn=turn
        self.permission_revision=self.permission_gate()
        self.event_key=sha256(_json([event.memory_scope,event.npc_id,event.event_key]).encode()).hexdigest()
        self.context_sha=sha256(_json(snapshot.model_dump(mode="json")).encode()).hexdigest()
        self.check()

    def end(self):
        self.turn=None;self.event_key=None;self.context_sha=None;self.permission_revision=None

    def close(self):
        _require(threading.get_ident()==self.owner,"npc_live_owner_mismatch")
        try:self.db.close()
        finally:self.http.close()

    def _metadata(self):
        self.check()
        from urllib.parse import quote
        response=self.http.get("https://openrouter.ai/api/v1/models/"+quote(self.config.model,safe="/")+"/endpoints",headers=self._headers,timeout=2.0)
        _require(response.status_code==200,"npc_live_catalog_unavailable")
        _require(len(response.content)<=8_000_000,"npc_live_catalog_bounds")
        model=response.json().get("data",{})
        _require(model.get("id")==self.config.model,"npc_live_model_unavailable")
        architecture=model.get("architecture",{})
        _require("text" in architecture.get("input_modalities",[]) and architecture.get("output_modalities")==["text"],"npc_live_text_model_required")
        endpoints=[row for row in model.get("endpoints",[]) if isinstance(row,dict) and row.get("tag")==self.config.provider]
        _require(bool(endpoints),"npc_live_provider_unavailable")
        for endpoint in endpoints:
            required = getattr(self, 'required_parameters', ())
            _require(not required or set(required) <= set(endpoint.get('supported_parameters') or []),
                     "npc_live_model_parameters_unavailable")
            length=endpoint.get("context_length")
            _require(type(length) is int and 0<length<=self.config.context_token_ceiling,"npc_live_model_context_changed")
            _require(endpoint.get("status")==0,"npc_live_provider_unavailable")
            prices=endpoint.get("pricing",{})
            _require(not endpoint.get("supports_implicit_caching") or "input_cache_write" in prices,"npc_live_cache_price_unknown")
            self._prices(prices)
        self.check()

    def _prices(self,prices):
        _require(type(prices) is dict and {"prompt","completion"}<=set(prices),"npc_live_model_pricing_unknown")
        for name,value in prices.items():
            if name=="overrides":
                _require(value==[],"npc_live_conditional_pricing_unqualified")
                continue
            try:price=Decimal(str(value))
            except InvalidOperation:raise NpcLiveError("npc_live_model_pricing_unknown") from None
            _require(price.is_finite() and price>=0,"npc_live_model_pricing_unknown")
            ceiling=(_money(self.config.prompt_usd_per_million)/1_000_000 if name in {"prompt","input_cache_read","input_cache_write"}
                     else _money(self.config.completion_usd_per_million)/1_000_000 if name in {"completion","internal_reasoning"} else Decimal(0))
            _require(price<=ceiling,"npc_live_model_price_changed")

    def _reserve(self,body):
        self.check()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            _require(self.db.execute("SELECT 1 FROM live_faults").fetchone() is None,"npc_live_cost_envelope_fault")
            _require(self.db.execute("SELECT 1 FROM live_attempts WHERE event_key=?",(self.event_key,)).fetchone() is None,"npc_live_attempt_not_repeatable")
            count,total=self.db.execute("SELECT count(*),coalesce(sum(reserved_nanos),0) FROM live_attempts").fetchone()
            _require(count<self.config.max_calls and total+self.config.reserve_nanos<=self.config.total_nanos,"npc_live_budget_exhausted")
            self.db.execute("INSERT INTO live_attempts VALUES(?,?,?,?, 'unknown',NULL)",
                (self.event_key,self.context_sha,sha256(_json(body).encode()).hexdigest(),self.config.reserve_nanos))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK");raise

    def generate(self,messages,**kwargs):
        """One synchronous text request, no retry, fallback, images, or cache writes."""
        _require(threading.get_ident()==self.owner,"npc_live_owner_mismatch")
        from langchain_core.messages import AIMessage,HumanMessage,SystemMessage
        converted=[]
        for message in messages:
            _require(isinstance(message,(SystemMessage,HumanMessage)),"npc_live_text_messages_required")
            content=message.content
            if isinstance(content,list):
                _require(all(type(block) is dict and block.get("type")=="text" and isinstance(block.get("text"),str) for block in content),"npc_live_text_messages_required")
                content="\n".join(block["text"] for block in content)
            _require(isinstance(content,str),"npc_live_text_messages_required")
            converted.append({"role":"system" if isinstance(message,SystemMessage) else "user","content":content})
        body={"model":self.config.model,"messages":converted,"max_tokens":128,"stream":False,
              "provider":{"only":[self.config.provider],"allow_fallbacks":False,"require_parameters":True,"data_collection":"deny",
                "max_price":{"prompt":float(_money(self.config.prompt_usd_per_million)),
                  "completion":float(_money(self.config.completion_usd_per_million)),"request":0,"image":0}},
              "reasoning":{"enabled":False}}
        tools=kwargs.get("tools",[])
        if tools:
            _require(isinstance(tools,list) and len(tools)<=4,"npc_live_tool_bounds")
            body["tools"]=tools
            body["parallel_tool_calls"]=False
        _require(len(_json(body).encode())<=65536,"npc_live_request_bounds")
        self._metadata()
        self._reserve(body)  # Durable unknown BEFORE the only paid operation.
        self.check()
        response=self.http.post("https://openrouter.ai/api/v1/chat/completions",headers=self._headers,
            json=body,timeout=min(6.0,max(.001,self.turn.deadline-self.turn.clock())))
        self.check()
        _require(response.status_code==200 and len(response.content)<=65536,"npc_live_provider_unavailable")
        data=response.json()
        usage=data.get("usage",{})
        # Provider-reported usage is evidence, never a local refund authority.
        cost=usage.get("cost")
        actual=None
        if cost is not None:
            try:price=Decimal(str(cost))
            except InvalidOperation:raise NpcLiveError("npc_live_usage_invalid") from None
            _require(price.is_finite() and price>=0,"npc_live_usage_invalid")
            actual=int((price*1_000_000_000).to_integral_value(rounding=ROUND_CEILING))
            if actual>self.config.reserve_nanos:
                self.db.execute("INSERT OR IGNORE INTO live_faults VALUES('provider_cost_exceeded_envelope')")
                raise NpcLiveError("npc_live_cost_envelope_fault")
        choices=data.get("choices",[])
        _require(len(choices)==1 and choices[0].get("finish_reason") in {"stop","tool_calls"},"npc_live_response_invalid")
        answer=choices[0].get("message",{})
        _require(answer.get("role")=="assistant" and not answer.get("refusal") and not answer.get("function_call"),"npc_live_response_invalid")
        calls=[]
        for call in answer.get("tool_calls",[]):
            _require(call.get("type")=="function" and len(calls)<1,"npc_live_response_invalid")
            function=call.get("function",{})
            calls.append({"name":function.get("name"),"args":json.loads(function.get("arguments","")),"id":call.get("id")})
        message=AIMessage(content=answer.get("content") or "",tool_calls=calls)
        self.check()
        self.db.execute("UPDATE live_attempts SET state='responded',actual_nanos=? WHERE event_key=?",(actual,self.event_key))
        return message

    def model(self):
        from langchain_core.language_models.chat_models import BaseChatModel
        from langchain_core.outputs import ChatGeneration,ChatResult
        session=self
        class LiveNpcModel(BaseChatModel):
            model_name:str=session.config.model
            max_retries:int=0
            @property
            def _llm_type(self):return "helix-explicit-openrouter"
            def _generate(self,messages,stop=None,run_manager=None,**kwargs):
                return ChatResult(generations=[ChatGeneration(message=session.generate(messages,**kwargs))])
        return LiveNpcModel()
