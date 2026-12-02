#!/usr/bin/env python3
"""
Entry point: Results Scheduler -- periodically updates bet outcomes based on
actual game results.
"""

import os
import sys
import argparse
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import schedule

from propev.logging_config import setup_logging
from propev.config import DATABASE_URL, RESULTS_UPDATE_INTERVAL_MINUTES
from propev.db.database import Database
from propev.services.result_filler import fill_bet_results
from propev.sports.registry import (
    get_cli_sport_choices,
    normalize_requested_sport,
    resolve_sports,
)

setup_logging()

import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def update_bet_results(sport: str | None = None) -> None:
    sport_name = sport.upper() if sport else "ALL"
    logger.info("Starting %s Bet Results Update at %s", sport_name, datetime.now())

    try:
        for sport_spec in resolve_sports(sport):
            if not sport_spec.supports_result_filling:
                logger.info(
                    "%s result filling is not supported yet; skipping.",
                    sport_spec.sport_title,
                )
                continue
            results = fill_bet_results(
                sport_spec.slug, sport_spec.default_result_seasons()
            )
            logger.info(
                "%s: %d updated, %d not found, %d errors",
                sport_spec.sport_title,
                results["updated"],
                results["not_found"],
                results["errors"],
            )

        logger.info("%s bet results update completed successfully!", sport_name)

    except Exception as e:
        logger.error("Error in update_bet_results: %s", e, exc_info=True)


def check_database_connection() -> bool:
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM ev_bets LIMIT 1")
        logger.info("Database connection successful.")
        return True
    except Exception as e:
        logger.error("Database connection error: %s", e)
        return False


def main():
    parser = argparse.ArgumentParser(
        description="Bet Results Scheduler - Update bet results for registered sports"
    )
    parser.add_argument(
        "--sport",
        type=str,
        choices=get_cli_sport_choices(),
        default="both",
        help="Which sport to update (default: both)",
    )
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
    sport_display = args.sport.upper()

    logger.info("Bet Results Scheduler Starting (%s)...", sport_display)

    if not check_database_connection():
        logger.error("Could not connect to database. Exiting.")
        sys.exit(1)

    update_bet_results(sport=sport_param)

    if args.run_once:
        logger.info("Run-once mode: exiting after single execution.")
        sys.exit(0)

    schedule.every(RESULTS_UPDATE_INTERVAL_MINUTES).minutes.do(
        update_bet_results, sport=sport_param
    )

    logger.info(
        "Scheduler active (%s). Updates every %d minutes.",
        sport_display,
        RESULTS_UPDATE_INTERVAL_MINUTES,
    )

    while True:
        schedule.run_pending()
        time.sleep(20)


if __name__ == "__main__":
    main()
