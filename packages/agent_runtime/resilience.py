"""Production controls around a run (ADR 0005):

- `RunGuard`: per-run limits (wall-clock deadline, LLM calls, tokens) and cancellation, checked at
  every node start and before every model call. Breaking one raises `RunLimitExceeded` /
  `RunCancelled`, which the trace records on the step that was stopped.
- `GuardedChatModel`: a ChatModel that asks the guard before each call and counts the usage after.
- `FallbackChatModel`: primary model, then a smaller fallback when the primary fails (provider
  errors only; schema errors are the gates' job), with a circuit breaker so a dead primary is not
  retried on every call.
- `ModelPreflight`: before a run, check the model server answers and has the models pulled, and fail
  fast with a message that says what to do.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
from pydantic import BaseModel

import observability
from shared.errors import ProviderError, RunCancelled, RunLimitExceeded, SchemaInvalidError
from shared.models import Usage
from shared.ports import ChatModel, RunRepository


@dataclass(frozen=True)
class RunLimits:
    deadline_s: float = 1800.0
    max_llm_calls: int = 12
    max_tokens: int = 120_000


class RunGuard:
    """Shared by every node of one run invocation (thread-safe: parallel workers check it too)."""

    def __init__(
        self,
        run_id: UUID,
        runs: RunRepository,
        limits: RunLimits,
        *,
        clock: Callable[[], float] = time.monotonic,
        cancel_poll_s: float = 0.0,  # each check reads the flag (one indexed row; ~20 checks per run)
    ) -> None:
        self.run_id = run_id
        self.limits = limits
        self._runs = runs
        self._clock = clock
        self._started = clock()
        self._lock = threading.Lock()
        self._calls = 0
        self._tokens = 0
        self._cancel_poll_s = cancel_poll_s
        self._last_poll = -1e18
        self._cancelled = False

    @property
    def usage(self) -> dict[str, Any]:
        with self._lock:
            return {
                "elapsed_s": round(self._clock() - self._started, 3),
                "llm_calls": self._calls,
                "tokens": self._tokens,
            }

    def _cancel_requested(self) -> bool:
        now = self._clock()
        if self._cancelled or now - self._last_poll < self._cancel_poll_s:
            return self._cancelled
        self._last_poll = now
        run = self._runs.get(self.run_id)
        self._cancelled = bool(run and run.cancel_requested)
        return self._cancelled

    def check(self, where: str, *, before_llm_call: bool = False) -> None:
        if self._cancel_requested():
            raise RunCancelled(f"run cancelled by request (stopped before {where})")
        elapsed = self._clock() - self._started
        if elapsed > self.limits.deadline_s:
            raise RunLimitExceeded(
                f"deadline of {self.limits.deadline_s:.0f}s reached after {elapsed:.0f}s (stopped before {where})"
            )
        with self._lock:
            if before_llm_call and self._calls >= self.limits.max_llm_calls:
                raise RunLimitExceeded(
                    f"limit of {self.limits.max_llm_calls} LLM calls reached (stopped before {where})"
                )
            if self._tokens >= self.limits.max_tokens:
                raise RunLimitExceeded(f"token budget of {self.limits.max_tokens} reached ({self._tokens} used)")

    def count(self, usage: Usage | None) -> None:
        with self._lock:
            self._calls += 1
            if usage is not None and usage.total_tokens is not None:
                self._tokens += usage.total_tokens


class GuardedChatModel:
    def __init__(self, inner: ChatModel, guard: RunGuard) -> None:
        self._inner = inner
        self._guard = guard

    def complete_json(
        self, messages: list[dict[str, Any]], schema: type[BaseModel]
    ) -> tuple[BaseModel, Usage | None, str]:
        self._guard.check(f"a {schema.__name__} model call", before_llm_call=True)
        try:
            result = self._inner.complete_json(messages, schema)
        except SchemaInvalidError:
            self._guard.count(None)  # it was a call; its usage is unknown here
            raise
        self._guard.count(result[1])
        return result


class FallbackChatModel:
    """Primary, then fallback on `ProviderError` (not on schema errors). After `threshold`
    consecutive primary failures the breaker opens and calls go straight to the fallback for
    `cooldown_s`; then the primary is tried again."""

    def __init__(
        self,
        primary: ChatModel,
        fallback: ChatModel,
        *,
        threshold: int = 2,
        cooldown_s: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until = 0.0

    @property
    def breaker_open(self) -> bool:
        with self._lock:
            return self._clock() < self._open_until

    def complete_json(
        self, messages: list[dict[str, Any]], schema: type[BaseModel]
    ) -> tuple[BaseModel, Usage | None, str]:
        if not self.breaker_open:
            try:
                with observability.recoverable("fallback_model"):
                    result = self.primary.complete_json(messages, schema)
            except SchemaInvalidError:
                raise
            except ProviderError:
                with self._lock:
                    self._failures += 1
                    if self._failures >= self.threshold:
                        self._open_until = self._clock() + self.cooldown_s
            else:
                with self._lock:
                    self._failures = 0
                return result
        return self.fallback.complete_json(messages, schema)


class ModelPreflight:
    """GET {base_url}/models (OpenAI-compatible; Ollama lists the models it has pulled) and check
    that the chat model (or its fallback) and the embedding model are there. A success is cached
    for `ttl_s`, so back-to-back runs do not pay for it."""

    def __init__(
        self,
        base_url: str | None,
        api_key: str | None,
        chat_model: str,
        embedding_model: str,
        *,
        fallback_model: str | None = None,
        timeout_s: float = 5.0,
        ttl_s: float = 30.0,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.fallback_model = fallback_model
        self._client = client or httpx.Client(timeout=timeout_s)
        self._ttl = ttl_s
        self._clock = clock
        self._ok_until = 0.0
        self.warnings: list[str] = []

    def __call__(self) -> None:
        if self._clock() < self._ok_until:
            return
        url = f"{self.base_url}/models"
        try:
            resp = self._client.get(url, headers=self._headers)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"model server not reachable at {self.base_url} ({type(exc).__name__}). "
                "Is `ollama serve` running? Check LLM_BASE_URL."
            ) from exc
        if resp.status_code in (401, 403):
            raise ProviderError(f"model server at {self.base_url} refused the API key (HTTP {resp.status_code})")
        if resp.status_code >= 400:
            raise ProviderError(f"model server at {self.base_url} answered HTTP {resp.status_code} for /models")
        try:
            listed = {str(m.get("id")) for m in resp.json().get("data", []) if isinstance(m, dict)}
        except ValueError as exc:
            raise ProviderError(f"model server at {self.base_url} returned a non-JSON /models answer") from exc

        def has(name: str) -> bool:
            return name in listed or f"{name}:latest" in listed or (":" not in name and any(
                m.startswith(f"{name}:") for m in listed))  # fmt: skip

        self.warnings = []
        if not has(self.embedding_model):
            raise ProviderError(
                f"embedding model {self.embedding_model!r} is not available; run `ollama pull {self.embedding_model}`"
            )
        if not has(self.chat_model):
            if self.fallback_model and has(self.fallback_model):
                self.warnings.append(
                    f"chat model {self.chat_model!r} is not pulled; runs will use the fallback {self.fallback_model!r}"
                )
            else:
                raise ProviderError(
                    f"chat model {self.chat_model!r} is not available; run `ollama pull {self.chat_model}`"
                )
        self._ok_until = self._clock() + self._ttl
