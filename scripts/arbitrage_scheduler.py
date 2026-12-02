#!/usr/bin/env python3
"""
Entry point: Arbitrage Scheduler -- continuously scan bookmaker odds for arbitrage.
"""

import argparse
import logging
import os
import sys
import time

# Ensure the project root is on sys.path so ``import propev`` works
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import schedule

from propev.config import DATABASE_URL, ODDS_API_KEY
from propev.data.odds_api import get_sports
from propev.db.database import Database
from propev.db.init_db import init_database
from propev.logging_config import setup_logging
from propev.services.arbitrage_finder import update_arbitrage_for_sports

setup_logging()

logger = logging.getLogger(__name__)

ARBITRAGE_UPDATE_INTERVAL_MINUTES = int(
    os.getenv("ARBITRAGE_UPDATE_INTERVAL_MINUTES", "15")
)


def parse_sports(raw_sports: str) -> list[str]:
    """Parse a comma-separated sports argument into a clean list."""
    sports = [sport.strip() for sport in raw_sports.split(",") if sport.strip()]
    if not sports:
        raise ValueError("At least one sport key must be provided via --sports")
    return sports


def resolve_sports(cli_sports: str | None) -> list[str]:
    """Resolve sports from CLI first, then environment, then live in-season sports."""
    raw_sports = cli_sports or os.getenv("ARBITRAGE_SPORTS")
    if raw_sports:
        return parse_sports(raw_sports)

    sports = get_sports()
    if not sports:
        raise ValueError(
            "No sports configured and failed to fetch in-season sports from The Odds API."
        )

    sport_keys = [sport["key"] for sport in sports if sport.get("key")]
    if not sport_keys:
        raise ValueError("The Odds API returned no usable in-season sport keys.")

    logger.info(
        "No sports configured; using %d in-season sports from The Odds API.",
        len(sport_keys),
    )
    return sport_keys


def resolve_markets(cli_markets: str | None) -> str:
    """Resolve markets from CLI first, then environment."""
    raw_markets = cli_markets or os.getenv("ARBITRAGE_MARKETS")
    if not raw_markets or not raw_markets.strip():
        raise ValueError(
            "No markets configured. Pass --markets or set ARBITRAGE_MARKETS."
        )
    return raw_markets.strip()


def resolve_bookmakers(cli_bookmakers: str | None) -> str | None:
    """Resolve bookmakers from CLI first, then environment."""
    raw_bookmakers = cli_bookmakers or os.getenv("ARBITRAGE_BOOKMAKERS")
    if raw_bookmakers is None:
        return None

    cleaned = raw_bookmakers.strip()
    return cleaned or None


def check_and_initialize_database() -> bool:
    """Check if the arbitrage schema exists, and initialize if needed."""
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM arbitrage_opportunities LIMIT 1")
        logger.info("Database is already initialized for arbitrage.")
        return True
    except Exception as e:
        if "does not exist" in str(e):
            logger.info("Arbitrage schema not initialized. Initializing now...")
            try:
                if init_database():
                    logger.info("Database initialized successfully!")
                    return True
                logger.error("Failed to initialize database.")
                return False
            except Exception as init_err:
                logger.error("Error initializing database: %s", init_err)
                return False

        logger.error("Database connection error: %s", e)
        return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Arbitrage Scheduler - scan bookmaker odds for arbitrage opportunities"
    )
    parser.add_argument(
        "--sports",
        default=None,
        help="Comma-separated Odds API sport keys. Overrides ARBITRAGE_SPORTS if provided.",
    )
    parser.add_argument(
        "--regions",
        default="us",
        help="Comma-separated regions to pass to get_odds (use empty string when relying on bookmakers only)",
    )
    parser.add_argument(
        "--markets",
        default=None,
        help="Comma-separated markets. Overrides ARBITRAGE_MARKETS if provided.",
    )
    parser.add_argument(
        "--bookmakers",
        default=None,
        help="Optional comma-separated bookmaker keys, e.g. pinnacle,kalshi,fliff",
    )
    parser.add_argument(
        "--min-edge",
        type=float,
        default=0.0,
        help="Minimum arbitrage edge percentage required to report an opportunity",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=25,
        help="Maximum number of opportunities to print per scan",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print opportunities as JSON instead of log summaries",
    )
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Run a single scan and exit",
    )
    args = parser.parse_args()

    if not DATABASE_URL:
        logger.error("DATABASE_URL environment variable is not set!")
        sys.exit(1)
    if not ODDS_API_KEY:
        logger.error("API_KEY environment variable is not set!")
        sys.exit(1)

    try:
        sports = resolve_sports(args.sports)
        markets = resolve_markets(args.markets)
        bookmakers = resolve_bookmakers(args.bookmakers)
    except ValueError as e:
        logger.error("%s", e)
        sys.exit(1)

    regions = args.regions or None

    logger.info(
        "Arbitrage Scheduler Starting (sports=%s markets=%s bookmakers=%s regions=%s)...",
        ",".join(sports),
        markets,
        bookmakers or "auto",
        regions or "none",
    )

    if not check_and_initialize_database():
        logger.error("Could not initialize database. Exiting.")
        sys.exit(1)

    scan_kwargs = {
        "sports": sports,
        "regions": regions,
        "markets": markets,
        "bookmakers": bookmakers,
        "min_edge_percent": args.min_edge,
        "max_results": args.max_results,
        "json_output": args.json,
    }

    update_arbitrage_for_sports(**scan_kwargs)

    if args.run_once:
        return

    schedule.every(ARBITRAGE_UPDATE_INTERVAL_MINUTES).minutes.do(
        update_arbitrage_for_sports, **scan_kwargs
    )
    logger.info(
        "Arbitrage scheduler active. Scans every %d minutes.",
        ARBITRAGE_UPDATE_INTERVAL_MINUTES,
    )
    while True:
        schedule.run_pending()
        time.sleep(20)


if __name__ == "__main__":
    main()
