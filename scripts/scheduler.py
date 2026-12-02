#!/usr/bin/env python3
"""
Entry point: EV Bet Scheduler -- continuously fetches and updates EV bets.
"""

import os
import sys
import argparse
import time

# Ensure the project root is on sys.path so ``import propev`` works
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import schedule

from propev.logging_config import setup_logging
from propev.config import DATABASE_URL, ODDS_API_KEY, UPDATE_INTERVAL_MINUTES
from propev.db.database import Database
from propev.db.init_db import init_database
from propev.services.bet_finder import update_ev_bets
from propev.sports.registry import get_cli_sport_choices, normalize_requested_sport

setup_logging()

import logging

logger = logging.getLogger(__name__)


def check_and_initialize_database() -> bool:
    """Check if database is initialized, and initialize if needed."""
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM ev_bets LIMIT 1")
        logger.info("Database is already initialized.")
        return True
    except Exception as e:
        if "does not exist" in str(e):
            logger.info("Database not initialized. Initializing now...")
            try:
                if init_database():
                    logger.info("Database initialized successfully!")
                    return True
                else:
                    logger.error("Failed to initialize database.")
                    return False
            except Exception as init_err:
                logger.error("Error initializing database: %s", init_err)
                return False
        else:
            logger.error("Database connection error: %s", e)
            return False


def main():
    parser = argparse.ArgumentParser(
        description="EV Bet Scheduler - Update registered sports betting data"
    )
    parser.add_argument(
        "--sport",
        type=str,
        choices=get_cli_sport_choices(),
        default="both",
        help="Which sport to update: a registered sport slug, or both/all (default: both)",
    )
    args = parser.parse_args()

    if not DATABASE_URL:
        logger.error("DATABASE_URL environment variable is not set!")
        sys.exit(1)
    if not ODDS_API_KEY:
        logger.error("API_KEY environment variable is not set!")
        sys.exit(1)

    sport_param = normalize_requested_sport(args.sport)
    sport_display = args.sport.upper()

    logger.info("EV Bet Scheduler Starting (%s)...", sport_display)

    if not check_and_initialize_database():
        logger.error("Could not initialize database. Exiting.")
        sys.exit(1)

    # Run immediately on startup
    update_ev_bets(sport=sport_param)

    # Schedule recurring updates
    schedule.every(UPDATE_INTERVAL_MINUTES).minutes.do(
        update_ev_bets, sport=sport_param
    )

    logger.info(
        "Scheduler active (%s). Updates every %d minutes.",
        sport_display,
        UPDATE_INTERVAL_MINUTES,
    )

    while True:
        schedule.run_pending()
        time.sleep(20)


if __name__ == "__main__":
    main()
