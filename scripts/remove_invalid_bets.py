#!/usr/bin/env python3
"""Remove bets where created_at > commence_time (invalid post-game bets)."""

import os
import sys
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from propev.logging_config import setup_logging
from propev.config import DATABASE_URL
from propev.db.database import Database

setup_logging()

import logging

logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(
        description="Remove bets where created_at is after commence_time"
    )
    parser.add_argument("--confirm", action="store_true", help="Actually delete (default is dry-run)")
    args = parser.parse_args()

    if not DATABASE_URL:
        logger.error("DATABASE_URL is not set!")
        sys.exit(1)

    with Database() as db:
        count = db.get_invalid_bets_count()

    if count == 0:
        print("No invalid bets found.")
        return

    print(f"Found {count} invalid bets (created_at > commence_time).")

    if not args.confirm:
        print("DRY RUN -- no bets deleted. Use --confirm to delete.")
        return

    with Database() as db:
        deleted = db.remove_invalid_bets()
    print(f"Deleted {deleted} invalid bets.")


if __name__ == "__main__":
    main()
