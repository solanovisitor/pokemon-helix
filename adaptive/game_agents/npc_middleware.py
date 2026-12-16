"""Shared, one-model-call Deep Agents harness for selected NPC dialogue.

Middleware injects context and intrinsic personality. The existing host adapter
owns fresh snapshot validation, durable replay, public lore and ROM encoding.
No model/client/key is selected implicitly. Optional project tools only queue
ideas or inspect jobs; native equipment and acceptance retain gameplay authority.
The reviewed fixture assay remains a separate built-in HITL path.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import importlib.metadata
import json
from typing import Annotated, Any, Literal

from deepagents import create_deep_agent, GeneralPurposeSubagentProfile, HarnessProfile, register_harness_profile
from deepagents.backends import StateBackend
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain.agents.middleware import (AgentMiddleware, HumanInTheLoopMiddleware,
                                        ModelCallLimitMiddleware, hook_config)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain.tools import tool, ToolRuntime
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field, model_validator

from companion.openrouter_policy import openrouter_options, openrouter_cache_headers
from game_agents.player_context import (
    ContextualNpcRuntime, PlayerContextError, SCHEMA, SYSTEM_TEXT, GROUNDING_TEXT, DIALOGUE_AUTHORITY, MAX_TEXT_BYTES,
    inspect_human_message, output_language_instruction,
)
from game_agents.public_lore import validate_public_text

SDK_VERSION = "0.7.15"
PROFILE_KEY = "helix-npc:bounded-dialogue-v1"
FORBIDDEN_TOOLS = frozenset({"ls", "read_file", "write_file", "edit_file", "delete", "glob", "grep",
                             "execute", "task", "write_todos"})
TRANSACTION_TOOL = "confirm_indicator_assay"
PROJECT_TOOLS = frozenset({"request_project", "inspect_project_job", "inspect_project_preferences", "correct_project_preferences"})
PROJECT_AUTHORITY = (
    "Available NPC tools: request_project, inspect_project_job, inspect_project_preferences, correct_project_preferences. "
    "You may return ordinary dialogue or call at most one available tool. Its localized status is the final reply. "
    "request_project queues your bounded suggestion, never a declared player preference. It starts no gameplay and spends nothing; "
    "planning requires fresh equipment context and the player chooses native acceptance. "
    "inspect_project_job reads this NPC's scoped job and current verified project status. "
    "inspect_project_preferences reads explicit controls; correct_project_preferences applies only a supported correction "
    "from the original player text. Both preference tools take no arguments; never supply or invent preference values. "
    "A suggestion or job publication does not establish native acceptance, completion or a save."
)
REVIEW_AUTHORITY = (
    "Available NPC tool: confirm_indicator_assay. In this synthetic fixture only, propose this single fixed assay "
    "for explicit player review using the supplied exact arguments and cost. Do not modify them, approve the review, "
    "or select a player answer. The review pauses before any effect; proposal alone proves no execution or save."
)
ProjectStyle = Literal["exploration","combat","care","research","novelty","challenge"]
ProjectLimits = dict[Literal["prepared_sample"],Annotated[int,Field(ge=0,le=999)]]


class RequestProjectArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    goal: str = Field(min_length=1, max_length=160)
    preferred_styles: list[ProjectStyle] = Field(default_factory=list,max_length=3)
    resource_limits: ProjectLimits = Field(default_factory=dict,max_length=1)

    @model_validator(mode="after")
    def bounded(self):
        validate_public_text(self.goal)
        _require(self.goal==self.goal.strip() and "\n" not in self.goal and "\r" not in self.goal
                 and len(set(self.preferred_styles))==len(self.preferred_styles),"npc_project_arguments_invalid")
        return self


class InspectProjectArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    job_id: Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")] | None = None


class PreferenceArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


def _project_arguments(name,values):
    _require(name in PROJECT_TOOLS and type(values) is dict,"npc_project_arguments_invalid")
    model=(RequestProjectArguments if name=="request_project" else InspectProjectArguments
           if name=="inspect_project_job" else PreferenceArguments)
    try:return model.model_validate(values)
    except (ValueError,TypeError):raise PlayerContextError("npc_project_arguments_invalid") from None


def project_status_text(result,language):
    """Render only a bounded status; broker payloads never become model prose."""
    _require(type(result) is dict and language in {"en","pt-BR"},"npc_project_status_invalid")
    rows={
        "awaiting_native_context":("I noted this idea. Review a project at the equipment before deciding.","Anotei essa ideia. Veja o projeto no equipamento antes de decidir."),
        "planning":("Your project is being planned. Check the equipment later.","O projeto está sendo planejado. Consulte o equipamento mais tarde."),
        "ready":("A project is ready to review at the equipment. You choose whether to accept it.","Um projeto está pronto para revisão no equipamento. Você decide se aceita."),
        "active":("That project is active. Visit its equipment to continue.","Esse projeto está em andamento. Volte ao equipamento para continuar."),
        "paused":("That project is paused. Visit its equipment to review resuming it.","Esse projeto está pausado. Visite o equipamento para ver como retomá-lo."),
        "completed":("You completed that project. We can consider another idea.","Você concluiu esse projeto. Podemos pensar em uma nova ideia."),
        "unavailable":("No project is available for this idea now. Try another approach at the equipment.","Nenhum projeto está disponível para essa ideia. Veja outra opção no equipamento."),
        "unknown":("I cannot confirm that project's status. Check at the equipment before deciding.","Não posso confirmar o estado do projeto. Consulte o equipamento antes de decidir."),
        "expired":("That idea needs a fresh look. Visit the equipment to review a new project.","Essa ideia precisa ser revista. Visite o equipamento para ver um novo projeto."),
        "not_found":("There is no project request here yet. We can consider an idea when you are ready.","Ainda não há pedido de projeto aqui. Podemos pensar em uma ideia quando quiser."),
    }
    _require(result.get("status") in rows,"npc_project_status_invalid")
    return rows[result["status"]][int(language=="pt-BR")]


def _require(value, message):
    if not value:
        raise PlayerContextError(message)


def preference_status_text(result, language):
    """Effective explicit controls only; generated suggestions cannot set them."""
    _require(type(result) is dict and language in {"en","pt-BR"}
             and result.get("language")==language,"npc_preference_status_invalid")
    status=result.get("status")
    _require(status in {"preferences","preferences_updated","preferences_reset","preferences_unchanged"},
             "npc_preference_status_invalid")
    values=result.get("explicit",{})
    weights=values.get("style_weights",{})
    names=("exploration","combat","care","research","novelty","challenge")
    _require(type(values.get("avoid_combat")) is bool and set(weights)==set(names)
             and all(type(v) is int and -2<=v<=2 for v in weights.values())
             and (values.get("sample_limit") is None or type(values["sample_limit"]) is int and 0<=values["sample_limit"]<=999)
             and type(values.get("method")) is int and 0<=values["method"]<=3,"npc_preference_status_invalid")
    pt=language=="pt-BR"
    focus=result.get("focus")
    if focus is not None:
        fields={**{"style."+name:(("Exploração","Combate","Cuidado","Pesquisa","Novidade","Desafio")[i]
                    if pt else name.capitalize(),weights[name]) for i,name in enumerate(names)},
                "sample_limit":("Limite de amostras" if pt else "Sample limit",values["sample_limit"]),
                "method":("Método" if pt else "Method",values["method"]),
                "avoid_combat":("Combate" if pt else "Combat",values["avoid_combat"])}
        _require(focus in fields,"npc_preference_focus_invalid")
        label,value=fields[focus]
        if focus=="avoid_combat":value=("evitar" if value else "permitido") if pt else ("avoid" if value else "allowed")
        elif value is None:value="nenhum" if pt else "none"
        source=result.get("provenance",{}).get(focus,{}).get("source")
        sources={None:("default","padrão"),"explicit_player_text":("your declaration","sua declaração"),
                 "native_hns_control":("equipment choice","escolha no equipamento"),
                 "legacy_explicit":("earlier declaration","declaração anterior")}
        _require(source in sources,"npc_preference_source_invalid")
        return f"{label}: {value}. "+("Origem: " if pt else "Source: ")+sources[source][pt]+"."
    lead={"preferences":("Your preferences:","Suas preferências:"),
          "preferences_updated":("Preferences updated.","Preferências atualizadas."),
          "preferences_reset":("Preferences reset.","Preferências redefinidas."),
          "preferences_unchanged":("No supported correction found.","Não encontrei uma correção válida.")}[status][pt]
    combat=("Sem combate." if pt else "No combat.") if values["avoid_combat"] else ("Combate permitido." if pt else "Combat allowed.")
    sample=values["sample_limit"]
    samples=(("Limite de amostras: nenhum." if pt else "Sample limit: none.") if sample is None else
             (f"Limite de amostras: {sample}." if pt else f"Sample limit: {sample}."))
    labels=("exploração","combate","cuidado","pesquisa","novidade","desafio") if pt else names
    method=(f"Método: {values['method']}." if pt else f"Method: {values['method']}.")
    # Native dialogue has four 30-character lines. Keep controls first and show
    # one strongest style, not a truncated list pretending to be a full view.
    ranked=sorted(((name,label) for name,label in zip(names,labels) if weights[name]
                   and not (name=="combat" and weights[name]<0 and values["avoid_combat"])),
                  key=lambda row:(-abs(weights[row[0]]),names.index(row[0])))
    text=" ".join((lead,combat,samples,method))
    if ranked:
        name,label=ranked[0]
        direction=("Mais" if weights[name]>0 else "Menos") if pt else ("More" if weights[name]>0 else "Less")
        candidate=text+f" {direction} {label}."
        from companion.protocol import encode_text,CHARMAP
        reverse={value:key for key,value in CHARMAP.items()}
        rendered=" ".join(''.join(reverse.get(byte,' ') for byte in encode_text(candidate)).split())
        if rendered==candidate:text=candidate
    return text


@dataclass(frozen=True)
class NpcMiddlewareContext:
    """Per-run local data produced by ContextualNpcRuntime, never game authority."""
    human: HumanMessage
    personality: SystemMessage | None
    model_id: str
    openrouter_transport: bool = False
    transaction: dict | None = None
    project: Any | None = None  # Trusted bound adapter; never model-visible data.
    runtime_gate: Any | None = None


def _project_tool_context(runtime):
    context=runtime.context
    _require(isinstance(context,NpcMiddlewareContext) and context.transaction is None
             and context.project is not None,"npc_project_context_required")
    if context.runtime_gate is not None: context.runtime_gate()
    return context,inspect_human_message(context.human)["context"]["binding"]["language"]


def _project_tools():
    @tool("request_project",return_direct=True)
    def request_project(goal:Annotated[str,Field(min_length=1,max_length=160)],runtime:ToolRuntime[NpcMiddlewareContext],
                        preferred_styles:Annotated[list[ProjectStyle],Field(max_length=3)]=[],
                        resource_limits:Annotated[ProjectLimits,Field(max_length=1)]={})->str:
        """Suggest a project idea for later native equipment review. No acceptance, spending or gameplay effect."""
        context,language=_project_tool_context(runtime)
        args=_project_arguments("request_project",dict(goal=goal,preferred_styles=preferred_styles,resource_limits=resource_limits))
        result=context.project.request_project(**args.model_dump(),intent_source="npc_suggestion")
        return project_status_text(result,language)

    @tool("inspect_project_job",return_direct=True)
    def inspect_project_job(runtime:ToolRuntime[NpcMiddlewareContext],job_id:Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]|None=None)->str:
        """Inspect this NPC's latest project request or one scoped job. This cannot start or accept a project."""
        context,language=_project_tool_context(runtime)
        args=_project_arguments("inspect_project_job",dict(job_id=job_id))
        return project_status_text(context.project.inspect_project_job(**args.model_dump()),language)
    @tool("inspect_project_preferences",return_direct=True)
    def inspect_project_preferences(runtime:ToolRuntime[NpcMiddlewareContext])->str:
        """Read this trainer's explicitly declared project preferences. No gameplay effect."""
        context,language=_project_tool_context(runtime)
        return preference_status_text(context.project.inspect_project_preferences(),language)

    @tool("correct_project_preferences",return_direct=True)
    def correct_project_preferences(runtime:ToolRuntime[NpcMiddlewareContext])->str:
        """Apply supported corrections from the original player utterance only. Never supply or infer preference values."""
        context,language=_project_tool_context(runtime)
        return preference_status_text(context.project.correct_project_preferences(),language)
    return [request_project,inspect_project_job,inspect_project_preferences,correct_project_preferences]


def _context(request):
    context = request.runtime.context
    _require(isinstance(context, NpcMiddlewareContext), "npc_middleware_context_required")
    if context.runtime_gate is not None: context.runtime_gate()
    inspection = inspect_human_message(context.human)
    payload = inspection["context"]
    _require(payload.get("schema") == SCHEMA and payload.get("gameplay_authority") == "none"
             and payload.get("delivery") == "generated_unconfirmed", "npc_middleware_context_invalid")
    _require(context.human.id == "context:" + payload["binding"]["context_sha256"], "npc_middleware_context_invalid")
    _require(len(context.human.content[0]["text"].encode()) <= MAX_TEXT_BYTES, "npc_middleware_context_bounds")
    return context, payload


class NpcContextMiddleware(AgentMiddleware):
    """Inject the real HumanMessage at the actual SDK model boundary."""
    def __init__(self, *, transaction_tool=False, project_tools=False):
        self.model_calls = 0
        self.transaction_tool = transaction_tool
        self.project_tools = project_tools

    def _request(self, request):
        context, payload = _context(request)
        settings = dict(request.model_settings)
        if context.openrouter_transport:
            settings.update({"extra_body": openrouter_options(context.model_id, cache_namespace="dialogue",
                cache_scope={"scope_sha256": payload["binding"]["scope_sha256"],
                             "personality_sha256": (payload["npc_personality"] or {}).get("profile_sha256"),
                             "language": payload["binding"]["language"]}),
                "extra_headers": openrouter_cache_headers(), "max_tokens": 128})
        self.model_calls += 1
        human = deepcopy(context.human)
        approved = []
        if self.transaction_tool:
            _require(isinstance(context.transaction, dict)
                     and context.transaction.get("name") == TRANSACTION_TOOL, "npc_transaction_context_required")
            human.content.append({"type": "text", "text": "Fixed synthetic action available for player review: "
                                  + json.dumps(context.transaction, sort_keys=True)})
            approved = [tool for tool in request.tools if getattr(tool, "name", None) == TRANSACTION_TOOL]
            _require(len(approved) == 1, "npc_transaction_tool_required")
        else:
            _require(context.transaction is None, "npc_tools_not_authorized")
            if self.project_tools and context.project is not None:
                approved=[tool for tool in request.tools if getattr(tool,"name",None) in PROJECT_TOOLS]
                _require({tool.name for tool in approved}==PROJECT_TOOLS,"npc_project_tools_required")
        authority = REVIEW_AUTHORITY if self.transaction_tool else PROJECT_AUTHORITY if approved else DIALOGUE_AUTHORITY
        blocks = deepcopy(request.system_message.content_blocks) if request.system_message else []
        blocks.append({"type": "text", "text": authority})
        blocks.append({"type": "text", "text": output_language_instruction(payload["binding"]["language"])})
        return request.override(messages=[human], tools=approved, model_settings=settings,
                                system_message=SystemMessage(content_blocks=blocks))

    def _result(self, response, request):
        _context(request)  # Recheck consent/deadline before tools or publication.
        values = response.result if hasattr(response, "result") else [response]
        _require(len(values) == 1 and isinstance(values[0], AIMessage), "npc_dialogue_only")
        answer = values[0]
        if self.transaction_tool:
            context, _ = _context(request)
            _require(not answer.invalid_tool_calls and not answer.additional_kwargs.get("function_call")
                     and isinstance(answer.content, str) and len(answer.content) <= 1000
                     and len(answer.tool_calls) == 1
                     and answer.tool_calls[0]["name"] == TRANSACTION_TOOL
                     and answer.tool_calls[0]["args"] == context.transaction["arguments"],
                     "npc_transaction_proposal_invalid")
            validate_public_text(answer.content)
            return response
        if answer.tool_calls:
            context,_=_context(request)
            _require(self.project_tools and context.project is not None and not answer.invalid_tool_calls
                     and not answer.additional_kwargs.get("function_call") and len(answer.tool_calls)==1
                     and isinstance(answer.content,str) and len(answer.content)<=1000,"npc_tools_not_authorized")
            call=answer.tool_calls[0]
            _project_arguments(call["name"],call["args"])
            return response
        _require(not answer.tool_calls and not answer.invalid_tool_calls
                 and not answer.additional_kwargs.get("function_call")
                 and isinstance(answer.content, str) and 0 < len(answer.content) <= 1000,
                 "npc_dialogue_only")
        return response

    def wrap_model_call(self, request, handler):
        return self._result(handler(self._request(request)), request)

    async def awrap_model_call(self, request, handler):
        return self._result(await handler(self._request(request)), request)

    def wrap_tool_call(self, request, handler):
        # Capability checks also apply to a forged tool dispatch, independent
        # of model-visible filtering and the backend's ephemeral storage.
        if self.project_tools and request is not None and request.tool_call["name"] in PROJECT_TOOLS:
            _project_tool_context(request.runtime)
            _project_arguments(request.tool_call["name"],request.tool_call["args"])
            return handler(request)
        if not self.transaction_tool:
            raise PlayerContextError("npc_tools_not_authorized")
        context = request.runtime.context
        _require(isinstance(context, NpcMiddlewareContext) and context.transaction is not None
                 and request.tool_call["name"] == TRANSACTION_TOOL
                 and request.tool_call["args"] == context.transaction["arguments"], "npc_tools_not_authorized")
        return handler(request)

    async def awrap_tool_call(self, request, handler):
        if self.project_tools and request is not None and request.tool_call["name"] in PROJECT_TOOLS:
            _project_tool_context(request.runtime)
            _project_arguments(request.tool_call["name"],request.tool_call["args"])
            return await handler(request)
        if not self.transaction_tool:
            raise PlayerContextError("npc_tools_not_authorized")
        context = request.runtime.context
        _require(isinstance(context, NpcMiddlewareContext) and context.transaction is not None
                 and request.tool_call["name"] == TRANSACTION_TOOL
                 and request.tool_call["args"] == context.transaction["arguments"], "npc_tools_not_authorized")
        return await handler(request)


class _TerminalReview(AgentMiddleware):
    """A rejected built-in HITL call ends this turn, without asking the model again."""
    @hook_config(can_jump_to=["end"])
    def after_model(self, state, runtime):
        last = state["messages"][-1]
        if isinstance(last, ToolMessage) and last.name == TRANSACTION_TOOL:
            return {"jump_to": "end"}
        return None


class NpcPersonalityMiddleware(AgentMiddleware):
    """Append one stable per-NPC instruction block without flattening metadata."""
    def _request(self, request):
        context, _ = _context(request)
        if context.personality is None:
            return request
        blocks = deepcopy(request.system_message.content_blocks) if request.system_message else []
        blocks.extend(deepcopy(context.personality.content_blocks))
        return request.override(system_message=SystemMessage(content_blocks=blocks))

    def wrap_model_call(self, request, handler):
        return handler(self._request(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._request(request))


class _IsolatedNpcModel(BaseChatModel):
    """Namespaced SDK profile identity; real provider model stays unchanged."""
    model_name: str = PROFILE_KEY
    wrapped: BaseChatModel = Field(exclude=True, repr=False)
    transaction_tool: bool = False
    project_tools: bool = False

    @property
    def _llm_type(self):
        return "helix-npc-isolated"

    def bind_tools(self, tools, **kwargs):
        if self.project_tools:
            _require({getattr(t,"name",None) for t in tools}<=PROJECT_TOOLS,"npc_tools_not_authorized")
            return self.bind(tools=[convert_to_openai_tool(t) for t in tools],**kwargs)
        if self.transaction_tool:
            _require(len(tools) == 1 and getattr(tools[0], "name", None) == TRANSACTION_TOOL,
                     "npc_tools_not_authorized")
            return self.bind(tools=[convert_to_openai_tool(tools[0])], **kwargs)
        _require(not tools, "npc_tools_not_authorized")
        return self.bind(**kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        result = self.wrapped.invoke(messages, stop=stop, **kwargs)
        return ChatResult(generations=[ChatGeneration(message=result)])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        result = await self.wrapped.ainvoke(messages, stop=stop, **kwargs)
        return ChatResult(generations=[ChatGeneration(message=result)])


class DeepAgentNpcResponder:
    """One shared SDK graph, with immutable selected context on each run.

    Register only the namespaced proxy profile; never change a real provider's
    profile used concurrently by the existing candidate producers.
    """
    def __init__(self, chat_model, *, model_id: str, openrouter_transport=False,
                 transaction_tool: BaseTool | None = None, checkpointer=None,project_tools=False,runtime_gate=None):
        _require(importlib.metadata.version("deepagents") == SDK_VERSION, "npc_sdk_pin_mismatch")
        _require(isinstance(chat_model, BaseChatModel), "npc_explicit_chat_model_required")
        _require(getattr(chat_model, "max_retries", 0) == 0, "npc_model_retries_not_allowed")
        _require(type(openrouter_transport) is bool, "npc_explicit_transport_required")
        if openrouter_transport:
            _require(getattr(chat_model, "model_name", None) == model_id, "npc_model_identity_mismatch")
        self.model_id, self.openrouter_transport = model_id, openrouter_transport
        self.runtime_gate=runtime_gate
        transactional = transaction_tool is not None
        _require(type(project_tools) is bool and not (project_tools and transactional),"npc_project_mode_conflict")
        self.project_tools=project_tools
        _require(not transactional or (isinstance(transaction_tool, BaseTool)
                 and transaction_tool.name == TRANSACTION_TOOL and transaction_tool.return_direct
                 and checkpointer is not None), "npc_reviewed_transaction_required")
        self.context_middleware = NpcContextMiddleware(transaction_tool=transactional,project_tools=project_tools)
        self.personality_middleware = NpcPersonalityMiddleware()
        register_harness_profile(PROFILE_KEY, HarnessProfile(
            excluded_tools=FORBIDDEN_TOOLS,
            excluded_middleware=frozenset({"SummarizationMiddleware"}),
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)))
        backend = StateBackend()
        review = ([_TerminalReview(), HumanInTheLoopMiddleware(interrupt_on={TRANSACTION_TOOL:
            {"allowed_decisions": ["approve", "reject"], "description": "One fictional medium. Player approval required."}})]
                  if transactional else [])
        selected_tools=[transaction_tool] if transactional else _project_tools() if project_tools else []
        self.graph = create_deep_agent(model=_IsolatedNpcModel(wrapped=chat_model, transaction_tool=transactional,project_tools=project_tools), backend=backend,
            system_prompt=SystemMessage(content=GROUNDING_TEXT), tools=selected_tools,
            subagents=[], skills=None, memory=None, checkpointer=checkpointer,
            context_schema=NpcMiddlewareContext,
            middleware=[FilesystemMiddleware(backend=backend, tools=["read_file"],
                            human_message_token_limit_before_evict=None, tool_token_limit_before_evict=None),
                        self.context_middleware, self.personality_middleware,
                        ModelCallLimitMiddleware(run_limit=1, exit_behavior="error"), *review],
            name="helix-shared-npc-dialogue")
        nodes = self.graph.get_graph().nodes
        tool_node = nodes.get("tools")
        exposed = set(tool_node.data.tools_by_name) if tool_node is not None else set()
        _require(exposed <= {"read_file", "write_todos"} | ({TRANSACTION_TOOL} if transactional else set())
                 | (PROJECT_TOOLS if project_tools else set()), "npc_unexpected_sdk_tools")
        self.registered_scaffolding_tools = frozenset(exposed - {TRANSACTION_TOOL} - PROJECT_TOOLS)
        _require(not any("Summarization" in name for name in nodes), "npc_unexpected_inference_channel")
        _require(not any("SkillsMiddleware" in name or "MemoryMiddleware" in name for name in nodes),
                 "npc_unexpected_context_source")

    def __call__(self, messages):
        return self.respond_with_projects(messages,None)

    def respond_with_projects(self,messages,project):
        _require(project is None or self.project_tools,"npc_tools_not_authorized")
        _require(isinstance(messages, list) and len(messages) in {2, 3}
                 and isinstance(messages[0], SystemMessage) and messages[0].content == SYSTEM_TEXT
                 and isinstance(messages[-1], HumanMessage), "npc_validated_messages_required")
        personality = messages[1] if len(messages) == 3 else None
        _require(personality is None or isinstance(personality, SystemMessage), "npc_validated_personality_required")
        context = NpcMiddlewareContext(deepcopy(messages[-1]), deepcopy(personality),
                                       self.model_id, self.openrouter_transport,project=project,runtime_gate=self.runtime_gate)
        with tracing_context(enabled=False):
            result = self.graph.invoke({"messages": [HumanMessage(content="Respond to the selected NPC context.")]},
                                       context=context, config={"recursion_limit": 12})
        answer = result["messages"][-1]
        if isinstance(answer,ToolMessage):
            _require(project is not None and answer.name in PROJECT_TOOLS and answer.status=="success"
                     and isinstance(answer.content,str),"npc_project_result_invalid")
            validate_public_text(answer.content)
            return AIMessage(content=answer.content)
        _require(isinstance(answer, AIMessage), "npc_dialogue_only")
        return answer


def create_shared_npc_runtime(directory, *, chat_model, model_id, openrouter_transport=False, **context_options):
    """Actual Deep Agents middleware inside the existing LangGraph NPC route.

    The caller supplies a configured model explicitly. Fixture tests supply a
    fake; this factory neither resolves credentials nor chooses a live model.
    """
    _require(context_options.get("personality_catalog") is not None, "npc_pinned_personality_required")
    responder = DeepAgentNpcResponder(chat_model, model_id=model_id, openrouter_transport=openrouter_transport,
        project_tools=context_options.get("project_request_broker") is not None,runtime_gate=context_options.get("runtime_gate"))
    return ContextualNpcRuntime(directory, responder=responder, model_id=model_id, **context_options)
