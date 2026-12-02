#!/usr/bin/env python3
"""
Entry point to update registered sport stats in PostgreSQL with the latest data.
Runs immediately on startup, then on a recurring schedule.
"""

import os
import sys
import argparse
import time
import gc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import schedule

from propev.logging_config import setup_logging
from propev.config import DATABASE_URL, STATS_UPDATE_INTERVAL_MINUTES
from propev.sports.registry import (
    get_cli_sport_choices,
    normalize_requested_sport,
    resolve_sports,
)

setup_logging()

import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def update_stats(sport: str | None = None) -> None:
    sport_display = sport.upper() if sport else "ALL"
    logger.info("Stats update starting (%s) at %s", sport_display, datetime.now())

    total_added = 0
    try:
        for sport_spec in resolve_sports(sport):
            total_added += sport_spec.stats_updater()
            gc.collect()
        logger.info(
            "Stats update complete (%s): %d total new records added",
            sport_display,
            total_added,
        )
    except Exception as e:
        logger.error("Stats update failed: %s", e, exc_info=True)


def main():
    parser = argparse.ArgumentParser(
        description="Update registered sport stats in PostgreSQL with the most recent data"
    )
    parser.add_argument("--sport", choices=get_cli_sport_choices(), default="both")
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Run once and exit (no scheduling)",
    )
    args = parser.parse_args()

    if not DATABASE_URL:
        logger.error("DATABASE_URL environment variable is not set!")
        sys.exit(1)

    sport_param = normalize_requested_sport(args.sport)

    # Always run immediately on startup
    update_stats(sport=sport_param)

    if args.run_once:
        logger.info("Run-once mode: exiting after single execution.")
        sys.exit(0)

    schedule.every(STATS_UPDATE_INTERVAL_MINUTES).minutes.do(update_stats, sport=sport_param)

    logger.info(
        "Stats scheduler active (%s). Updates every %d minutes.",
        args.sport.upper(),
        STATS_UPDATE_INTERVAL_MINUTES,
    )

    while True:
        schedule.run_pending()
        time.sleep(20)


if __name__ == "__main__":
    main()
