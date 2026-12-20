"""Generate synthetic ITSM data and load it into Postgres.  Usage: uv run python scripts/seed.py"""

import logging

from sqlintellect.config import get_settings
from sqlintellect.datagen import generate
from sqlintellect.datagen.loader import load
from sqlintellect.db import admin_engine
from sqlintellect.logging_setup import setup_logging

if __name__ == "__main__":
    setup_logging(get_settings().log_level)
    log = logging.getLogger("seed")
    rows = generate(seed=42)
    counts = load(admin_engine(), rows)
    for table, n in counts.items():
        print(f"{table:22s} {n:>7,}")
    print(f"{'TOTAL':22s} {sum(counts.values()):>7,}")
