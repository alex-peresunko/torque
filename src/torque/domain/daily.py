"""The daily challenge: one track seed per calendar day (UTC), the same for everyone."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

MAX_SEED = 99_999


def today() -> date:
    return datetime.now(UTC).date()


def daily_seed(day: date) -> int:
    """A stable seed in 1..MAX_SEED for ``day``; it must never change between versions."""
    digest = hashlib.sha256(f"torque-daily:{day.isoformat()}".encode()).digest()
    return 1 + int.from_bytes(digest[:8], "big") % MAX_SEED
