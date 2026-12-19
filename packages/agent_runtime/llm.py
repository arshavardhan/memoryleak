"""ChatModel implementations: OpenAI-compatible (OpenAI or local Ollama) and a fake for tests.

Both record an `llm_call` span through the same helper, so the event shape is identical.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

import openai
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

import observability
from shared.errors import ProviderError, SchemaInvalidError
from shared.models import EventType, Usage
from shared.settings import Settings

M = TypeVar("M", bound=BaseModel)

_RETRYABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError)

# (raw JSON text, usage or None, model name, retries used)
Completion = tuple[str, Usage | None, str, int]


def _json_instruction(schema: type[BaseModel]) -> dict[str, Any]:
    return {
        "role": "system",
        "content": "Respond with one JSON object that validates against this JSON Schema:\n"
        + json.dumps(schema.model_json_schema(), separators=(",", ":")),
    }


def traced_completion(
    messages: list[dict[str, Any]],
    schema: type[M],
    model_name: str,
    produce: Callable[[list[dict[str, Any]]], Completion],
) -> tuple[M, Usage | None, str]:
    """Call `produce`, validate its JSON against `schema` and record one `llm_call` span."""
    full = [*messages, _json_instruction(schema)]
    with observability.span(
        EventType.LLM_CALL, model_name=model_name, input={"messages": full, "schema": schema.__name__}
    ) as sp:
        text, usage, model, retries = produce(full)
        sp.set_model(model)
        sp.set_usage(usage)
        sp.update_metadata(retries=retries)
        try:
            parsed = schema.model_validate_json(text)
        except PydanticValidationError as exc:
            sp.set_output({"raw": text})
            raise SchemaInvalidError(f"{schema.__name__}: model output failed validation: {exc.errors()[:3]}") from exc
        sp.set_output({"parsed": parsed.model_dump(mode="json")})
        return parsed, usage, model


class OpenAICompatibleChatModel:
    """ChatModel over any OpenAI-compatible endpoint (`LLM_BASE_URL`), temperature 0, JSON mode."""

    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_s: float = 60.0,
        max_attempts: int = 3,
        backoff_s: float = 1.0,
        client: Any | None = None,
    ) -> None:
        self.model = model
        self.timeout_s = timeout_s
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s
        self._client: Any = client or openai.OpenAI(
            base_url=base_url, api_key=api_key or "not-needed-for-local", timeout=timeout_s, max_retries=0
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> OpenAICompatibleChatModel:
        return cls(
            settings.CHAT_MODEL,
            base_url=settings.LLM_BASE_URL,
            api_key=settings.api_key,
            timeout_s=settings.LLM_TIMEOUT_SECONDS,
        )

    def complete_json(
        self, messages: list[dict[str, Any]], schema: type[BaseModel]
    ) -> tuple[BaseModel, Usage | None, str]:
        return traced_completion(messages, schema, self.model, self._call)

    def _call(self, messages: list[dict[str, Any]]) -> Completion:
        last: Exception | None = None
        for attempt in range(self.max_attempts):
            try:
                resp = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=0,
                    response_format={"type": "json_object"},
                    timeout=self.timeout_s,
                )
            except _RETRYABLE as exc:
                last = exc
                if attempt + 1 < self.max_attempts:
                    time.sleep(self.backoff_s * (2**attempt))
                continue
            except openai.OpenAIError as exc:
                raise ProviderError(f"chat provider error: {type(exc).__name__}: {exc}") from exc
            text = resp.choices[0].message.content or ""
            u = getattr(resp, "usage", None)
            usage = (
                Usage(input_tokens=u.prompt_tokens, output_tokens=u.completion_tokens, total_tokens=u.total_tokens)
                if u is not None
                else None
            )
            return text, usage, str(resp.model or self.model), attempt
        raise ProviderError(f"chat provider failed after {self.max_attempts} attempts: {last}")


Responder = Mapping[str, Any] | Callable[[list[dict[str, Any]]], Mapping[str, Any]]


class FakeChatModel:
    """Test ChatModel: canned output per schema name (a dict, or a function of the messages).

    Never presented as a real model: its model name is `fake-chat` unless told otherwise.
    """

    def __init__(
        self,
        responses: Mapping[str, Responder],
        *,
        usage: Usage | None = None,
        model_name: str = "fake-chat",
        raw: Mapping[str, str] | None = None,
    ) -> None:
        self._responses = dict(responses)
        self._raw = dict(raw or {})
        self._usage = usage
        self.model_name = model_name
        self.calls: list[tuple[str, list[dict[str, Any]]]] = []

    def complete_json(
        self, messages: list[dict[str, Any]], schema: type[BaseModel]
    ) -> tuple[BaseModel, Usage | None, str]:
        name = schema.__name__

        def produce(full: list[dict[str, Any]]) -> Completion:
            self.calls.append((name, full))
            if name in self._raw:
                return self._raw[name], self._usage, self.model_name, 0
            if name not in self._responses:
                raise ProviderError(f"FakeChatModel has no response for {name}")
            responder = self._responses[name]
            payload = responder(full) if callable(responder) else responder
            return json.dumps(dict(payload)), self._usage, self.model_name, 0

        return traced_completion(messages, schema, self.model_name, produce)
