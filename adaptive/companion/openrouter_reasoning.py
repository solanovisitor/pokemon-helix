"""Pinned non-streaming OpenRouter adapter with private reasoning continuity.

Provider reasoning is returned verbatim only to that model's next tool turn.
It is not message content, serialized graph state, a public result or NPC text.
The planner gate still owns consent, routing, token/call limits and currency.
"""
from copy import deepcopy
import importlib.metadata
import json

from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from pydantic import PrivateAttr

from game_agents.deepagents_adapter import OPENAI_ADAPTER_VERSION

MAX_REASONING_BYTES = 262144
REASONING_FIELDS = ('reasoning', 'reasoning_content', 'reasoning_details')


def require(condition, code):
    if not condition:
        raise ValueError(code)


def _reasoning_fields(message):
    fields = {name: message[name] for name in REASONING_FIELDS if name in message}
    require(all(value is None or isinstance(value, str)
                for name, value in fields.items() if name != 'reasoning_details'),
            'project_provider_reasoning_invalid')
    details = fields.get('reasoning_details')
    require(details is None or type(details) is list and len(details) <= 64
            and all(type(item) is dict for item in details), 'project_provider_reasoning_invalid')
    try:
        encoded = json.dumps(fields, ensure_ascii=False, allow_nan=False)
        size = len(encoded.encode())
    except (TypeError, ValueError, RecursionError, UnicodeError):
        raise ValueError('project_provider_reasoning_invalid') from None
    require(size <= MAX_REASONING_BYTES, 'project_provider_reasoning_bounds')
    return deepcopy(fields)


class _ReasoningMessage(AIMessage):
    # LangGraph retains the actual message during this in-memory run. PrivateAttr
    # prevents repr/model_dump/checkpointer exports from exposing reasoning.
    _provider_reasoning: dict = PrivateAttr(default_factory=dict)


class OpenRouterReasoningChat(ChatOpenAI):
    """Preserve OpenRouter's extra fields using hooks of the exact SDK pin."""

    def __init__(self, **kwargs):
        require(importlib.metadata.version('langchain-openai') == OPENAI_ADAPTER_VERSION,
                'unsupported_project_provider_adapter')
        kwargs.setdefault('use_responses_api', False)
        kwargs.setdefault('n', 1)
        super().__init__(**kwargs)
        require(self.max_retries == 0 and not self.streaming and self.n == 1
                and self.use_responses_api is False, 'project_provider_transport_bounds')

    def _create_chat_result(self, response, generation_info=None):
        raw = response if isinstance(response, dict) else response.model_dump(warnings=False)
        require(type(raw) is dict and type(raw.get('choices')) is list
                and len(raw['choices']) == 1, 'project_provider_response_shape')
        source = raw['choices'][0].get('message')
        require(type(source) is dict, 'project_provider_response_shape')
        fields = _reasoning_fields(source)
        result = super()._create_chat_result(response, generation_info)
        if fields:
            original = result.generations[0].message
            require(isinstance(original, AIMessage), 'project_provider_response_shape')
            preserved = _ReasoningMessage(**original.model_dump())
            preserved._provider_reasoning = fields
            result.generations[0].message = preserved
        return result

    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        require(not kwargs.get('stream') and kwargs.get('n', 1) == 1,
                'project_provider_transport_bounds')
        messages = self._convert_input(input_).to_messages()
        payload = super()._get_request_payload(messages, stop=stop, **kwargs)
        require(type(payload.get('messages')) is list
                and len(payload['messages']) == len(messages), 'project_provider_transport_bounds')
        # The pinned OpenAI class renames max_tokens for OpenAI-specific APIs.
        # OpenRouter's qualified endpoint advertises max_tokens for this model.
        if 'max_completion_tokens' in payload:
            payload['max_tokens'] = payload.pop('max_completion_tokens')
        for original, outgoing in zip(messages, payload['messages']):
            if isinstance(original, _ReasoningMessage):
                require(outgoing['role'] == 'assistant', 'project_provider_response_shape')
                outgoing.update(_reasoning_fields(original._provider_reasoning))
        return payload
