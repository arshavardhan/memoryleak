from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest

from agent_runtime.llm import FakeChatModel, OpenAICompatibleChatModel
from agent_runtime.schemas import Plan
from ml_testing import in_agent, traced_run
from shared.errors import ProviderError, SchemaInvalidError
from shared.models import EventType

PLAN = {"tasks": ["a", "b", "c"]}


class FakeCompletions:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = outcomes
        self.kwargs: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.kwargs.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def response(content: str, usage: bool = True) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7, total_tokens=18) if usage else None,
        model="gpt-4o-mini-2024",
    )


def model(outcomes: list[Any]) -> tuple[OpenAICompatibleChatModel, FakeCompletions]:
    completions = FakeCompletions(outcomes)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return OpenAICompatibleChatModel("gpt-4o-mini", client=client, backoff_s=0), completions


def _timeout() -> Exception:
    return openai.APITimeoutError(request=httpx.Request("POST", "http://x"))


def test_complete_json_validates_and_records_llm_call() -> None:
    chat, completions = model([response(json.dumps(PLAN))])
    with traced_run() as run:
        out = in_agent("planner", lambda: {"r": chat.complete_json([{"role": "user", "content": "hi"}], Plan)})["r"]
        parsed, usage, name = out
        assert parsed == Plan(**PLAN) and name == "gpt-4o-mini-2024"
        assert usage is not None and (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (11, 7, 18)
        (call,) = run.events(EventType.LLM_CALL)
        assert call.model_name == "gpt-4o-mini-2024" and call.agent_name == "planner"
        assert call.usage == usage and call.metadata["retries"] == 0
        assert call.output_payload == {"parsed": PLAN}
    sent = completions.kwargs[0]
    assert sent["temperature"] == 0 and sent["response_format"] == {"type": "json_object"} and sent["timeout"] == 60.0


def test_missing_usage_stays_none() -> None:
    chat, _ = model([response(json.dumps(PLAN), usage=False)])
    _, usage, _ = chat.complete_json([], Plan)
    assert usage is None


def test_transient_errors_are_retried_and_counted() -> None:
    chat, completions = model([_timeout(), _timeout(), response(json.dumps(PLAN))])
    with traced_run() as run:
        in_agent("planner", lambda: {"r": chat.complete_json([], Plan)})
        assert run.events(EventType.LLM_CALL)[0].metadata["retries"] == 2
    assert len(completions.kwargs) == 3


def test_retries_are_bounded_then_provider_error() -> None:
    chat, _ = model([_timeout(), _timeout(), _timeout()])
    with traced_run() as run:
        with pytest.raises(ProviderError):
            in_agent("planner", lambda: {"r": chat.complete_json([], Plan)})
        assert run.events(EventType.LLM_CALL)[0].status.value == "failed"


def test_non_retryable_error_is_provider_error() -> None:
    err = openai.AuthenticationError(
        "bad key", response=httpx.Response(401, request=httpx.Request("POST", "http://x")), body=None
    )
    chat, completions = model([err])
    with pytest.raises(ProviderError):
        chat.complete_json([], Plan)
    assert len(completions.kwargs) == 1


def test_schema_invalid_output_flags_the_call() -> None:
    chat, _ = model([response(json.dumps({"tasks": ["only one"]}))])
    with traced_run() as run:
        with pytest.raises(SchemaInvalidError):
            in_agent("planner", lambda: {"r": chat.complete_json([], Plan)})
        (call,) = run.events(EventType.LLM_CALL)
        assert call.status.value == "failed" and "schema_invalid" in call.flags
        assert call.output_payload == {"raw": json.dumps({"tasks": ["only one"]})}
        (completed,) = run.events(EventType.AGENT_COMPLETED)
        assert "schema_invalid" in completed.flags


def test_messages_are_redacted_before_storage() -> None:
    fake = FakeChatModel({"Plan": PLAN})
    with traced_run() as run:
        in_agent(
            "planner", lambda: {"r": fake.complete_json([{"role": "user", "content": "x", "api_key": "sk-1"}], Plan)}
        )
        (call,) = run.events(EventType.LLM_CALL)
        assert call.input_payload is not None
        assert call.input_payload["messages"][0]["api_key"] == "[REDACTED]"


def test_fake_chat_model_unknown_schema_is_an_error() -> None:
    with pytest.raises(ProviderError):
        FakeChatModel({}).complete_json([], Plan)
