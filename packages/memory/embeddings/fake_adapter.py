"""Deterministic test embedder (hashed bag of words). Never used outside tests and fixtures."""

from __future__ import annotations

import hashlib
import math

from memory.errors import EmbeddingError
from memory.ranking import tokenize


class FakeEmbeddingProvider:
    def __init__(self, dimensions: int = 16, *, fail: bool = False, model_name: str = "fake-embedding") -> None:
        self._dimensions = dimensions
        self._model = model_name
        self.fail = fail
        self.calls = 0

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.fail:
            raise EmbeddingError("fake embedder configured to fail")
        return [self._vector(t) for t in texts]

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self._dimensions
        for token in tokenize(text):
            digest = hashlib.sha256(token.encode()).digest()
            vec[digest[0] % self._dimensions] += 1.0 if digest[1] % 2 else -1.0
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]
