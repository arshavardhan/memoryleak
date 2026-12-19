"""The local token: 32 random bytes in $MEMORY_LEAK_HOME/token (mode 600)."""

from __future__ import annotations

import hmac
import os
import secrets

from shared.settings import Settings


def read_token(settings: Settings) -> str | None:
    path = settings.token_path
    if not path.exists():
        return None
    token = path.read_text(encoding="utf-8").strip()
    return token or None


def create_token(settings: Settings, *, rotate: bool = False) -> tuple[str, bool]:
    """Return (token, created). Never overwrites an existing token unless `rotate`."""
    settings.ensure_home()
    existing = read_token(settings)
    if existing and not rotate:
        os.chmod(settings.token_path, 0o600)
        return existing, False
    token = secrets.token_urlsafe(32)
    tmp = settings.token_path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token)
    os.replace(tmp, settings.token_path)
    return token, True


def token_matches(expected: str, presented: str | None) -> bool:
    return presented is not None and hmac.compare_digest(expected.encode(), presented.encode())
