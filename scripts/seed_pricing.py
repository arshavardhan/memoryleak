"""Seed the `pricing` table from pricing.yaml (entries filled in by hand; empty ones are skipped).

python scripts/seed_pricing.py        # `memoryleak init` does the same
"""

from __future__ import annotations

from event_store import SqlPricingRepository, create_engine_for, load_pricing, migrate
from shared import Settings


def main() -> None:
    settings = Settings()
    engine = create_engine_for(settings)
    migrate(engine, settings.EMBEDDING_DIMENSIONS)
    prices = load_pricing()
    repo = SqlPricingRepository(engine)
    for p in prices:
        repo.upsert(p)
    print(f"seeded {len(prices)} model price(s)" if prices else "pricing.yaml has no complete entries; nothing seeded")


if __name__ == "__main__":
    main()
