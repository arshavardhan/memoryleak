from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared import EmbeddingError, MemoryLeakError, ProviderError, SchemaInvalidError, Settings, redact
from shared.redaction import REDACTED


def test_redact_nested_dicts_lists_and_case_insensitive_keys() -> None:
    payload = {
        "API_KEY": "sk-1",
        "nested": {"Authorization": "Bearer x", "ok": 1, "deeper": [{"refresh_token": "t", "keep": "v"}]},
        "items": [{"Password": "p"}, "plain"],
        "my_secret_value": "s",
        "Cookie": "c",
    }
    out = redact(payload)
    assert out == {
        "API_KEY": REDACTED,
        "nested": {"Authorization": REDACTED, "ok": 1, "deeper": [{"refresh_token": REDACTED, "keep": "v"}]},
        "items": [{"Password": REDACTED}, "plain"],
        "my_secret_value": REDACTED,
        "Cookie": REDACTED,
    }
    assert payload["API_KEY"] == "sk-1"  # input untouched


def test_redact_truncates_long_strings() -> None:
    out = redact({"text": "x" * 50, "short": "y"}, max_chars=10)
    assert out["text"].startswith("x" * 10) and out["text"].endswith("[truncated]") and out["short"] == "y"


def test_settings_defaults_and_derived_paths(tmp_path: Path) -> None:
    s = Settings(MEMORY_LEAK_HOME=tmp_path / "home")
    assert s.database_path == tmp_path / "home" / "memoryleak.db"
    assert s.token_path == tmp_path / "home" / "token"
    assert (s.CHAT_MODEL, s.EMBEDDING_DIMENSIONS, s.API_PORT, s.DEFAULT_PROJECT_ID) == (
        "gpt-4o-mini",
        1536,
        8000,
        "demo",
    )


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", "192.168.1.2"])
def test_settings_refuse_non_localhost(host: str) -> None:
    with pytest.raises(ValidationError, match=r"127\.0\.0\.1"):
        Settings(API_HOST=host)


def test_settings_secret_key_is_hidden() -> None:
    s = Settings(LLM_API_KEY="sk-live-123")
    assert "sk-live-123" not in repr(s) and s.api_key == "sk-live-123" and s.llm_configured


def test_llm_not_configured_without_key_or_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    assert Settings(_env_file=None).llm_configured is False  # type: ignore[call-arg]


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix permission bits")
def test_ensure_home_creates_700(tmp_path: Path) -> None:
    home = tmp_path / "h"
    home.mkdir(mode=0o755)
    Settings(MEMORY_LEAK_HOME=home).ensure_home()
    assert stat.S_IMODE(home.stat().st_mode) == 0o700


def test_error_hierarchy() -> None:
    assert issubclass(EmbeddingError, ProviderError) and issubclass(ProviderError, MemoryLeakError)
    assert SchemaInvalidError.event_flags == ("schema_invalid",)
