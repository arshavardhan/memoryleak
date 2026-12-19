"""Load `pricing.yaml` (filled in by hand from the provider's pricing page; never guessed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from shared.errors import ValidationFailed
from shared.models import Pricing

DEFAULT_PRICING_FILE = Path(__file__).resolve().parents[2] / "pricing.yaml"
_REQUIRED = ("input_usd_per_1m", "output_usd_per_1m", "version", "effective_date", "source_url")


def load_pricing(path: Path = DEFAULT_PRICING_FILE) -> list[Pricing]:
    """Return only complete entries. An entry with any empty value is skipped (it is not a price)."""
    if not path.exists():
        return []
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    models = raw.get("models") or {}
    if not isinstance(models, dict):
        raise ValidationFailed(f"{path}: `models` must be a mapping of model name to prices")
    out = []
    for name, entry in models.items():
        entry = entry or {}
        if any(entry.get(k) in (None, "") for k in _REQUIRED):
            continue
        out.append(Pricing(model_name=str(name), **{k: entry[k] for k in _REQUIRED}))
    return out
