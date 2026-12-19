from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    VERSION = version("memory-leak")
except PackageNotFoundError:  # running from a source checkout without `pip install -e .`
    VERSION = "0.4.0"
