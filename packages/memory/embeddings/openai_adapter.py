from __future__ import annotations

import time
from typing import Any

import openai

from memory.errors import EmbeddingError
from shared.settings import Settings

_RETRYABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError)


class OpenAIEmbeddingProvider:
    """EmbeddingProvider over any OpenAI-compatible endpoint (OpenAI, or Ollama's /v1)."""

    def __init__(
        self,
        model: str,
        dimensions: int,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_s: float = 30.0,
        max_attempts: int = 3,
        backoff_s: float = 0.5,
        client: Any | None = None,
    ) -> None:
        self._model = model
        self._dimensions = dimensions
        self._max_attempts = max_attempts
        self._backoff_s = backoff_s
        self._client: Any = client or openai.OpenAI(
            base_url=base_url, api_key=api_key or "not-needed-for-local", timeout=timeout_s, max_retries=0
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> OpenAIEmbeddingProvider:
        return cls(
            settings.EMBEDDING_MODEL,
            settings.EMBEDDING_DIMENSIONS,
            base_url=settings.LLM_BASE_URL,
            api_key=settings.api_key,
            timeout_s=settings.LLM_TIMEOUT_SECONDS,
        )

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        kwargs: dict[str, Any] = {"model": self._model, "input": texts}
        if self._model.startswith("text-embedding-3"):
            kwargs["dimensions"] = self._dimensions
        last: Exception | None = None
        for attempt in range(self._max_attempts):
            try:
                resp = self._client.embeddings.create(**kwargs)
            except _RETRYABLE as exc:
                last = exc
                if attempt + 1 < self._max_attempts:
                    time.sleep(self._backoff_s * (2**attempt))
                continue
            except openai.OpenAIError as exc:
                raise EmbeddingError(f"embedding provider error: {type(exc).__name__}: {exc}") from exc
            vectors = [list(map(float, d.embedding)) for d in sorted(resp.data, key=lambda d: d.index)]
            if len(vectors) != len(texts) or any(len(v) != self._dimensions for v in vectors):
                raise EmbeddingError(
                    f"embedding shape mismatch: expected {len(texts)}x{self._dimensions}, "
                    f"got {len(vectors)}x{len(vectors[0]) if vectors else 0}"
                )
            return vectors
        raise EmbeddingError(f"embedding failed after {self._max_attempts} attempts: {last}")
