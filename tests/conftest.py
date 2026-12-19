from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ml_testing import fake_container


@pytest.fixture
def container(tmp_path: Path) -> Iterator[Any]:
    c = fake_container(tmp_path / "home")
    yield c
    c.close()
