#!/usr/bin/env python3
"""
Consolidated script to reset and refill bet results.
Replaces reset_and_refill_bets.py and refill_all_bets.py.

Usage:
    python scripts/refill_bets.py                        # interactive (asks for confirmation)
    python scripts/refill_bets.py --yes                   # non-interactive
    python scripts/refill_bets.py --no-reset              # only fill NULLs, skip reset
    python scripts/refill_bets.py --sport nfl --seasons 2025
"""

import os
import sys
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from propev.logging_config import setup_logging
from propev.config import DATABASE_URL
from propev.db.database import Database
from propev.services.result_filler import fill_bet_results
from propev.sports.registry import (
    get_cli_sport_choices,
    get_sport,
    normalize_requested_sport,
    resolve_sports,
)

setup_logging()

import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def reset_bet_results(sport: str | None = None) -> int:
    with Database() as db:
        with db.conn.cursor() as cur:
            params: tuple[str, ...] = ()
            if sport is None:
                where = "WHERE win IS NOT NULL"
            else:
                sport_spec = get_sport(sport)
                where = (
                    "WHERE win IS NOT NULL "
                    "AND game_id IN (SELECT id FROM games WHERE sport_key LIKE %s)"
                )
                params = (sport_spec.sport_key_like,)

            cur.execute(f"UPDATE ev_bets SET win = NULL, actual_value = NULL {where}", params)
            db.conn.commit()
            rows = cur.rowcount
            sport_str = sport.upper() if sport else "all"
            logger.info("Reset %d %s bet results", rows, sport_str)
            return rows


def main():
    parser = argparse.ArgumentParser(description="Reset and refill bet results")
    parser.add_argument("--seasons", type=int, nargs="+", default=[datetime.now().year])
    parser.add_argument("--sport", choices=get_cli_sport_choices(), default="both")
    parser.add_argument("--no-reset", action="store_true", help="Skip reset step")
    parser.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompts")
    args = parser.parse_args()

    if not DATABASE_URL:
        logger.error("DATABASE_URL environment variable is not set!")
        sys.exit(1)

    logger.info("Refill bets: seasons=%s sport=%s reset=%s", args.seasons, args.sport, not args.no_reset)

    reset_count = 0

    if not args.no_reset:
        if not args.yes:
            resp = input("This will reset bet results to NULL. Continue? (yes/no): ")
            if resp.lower() != "yes":
                print("Cancelled.")
                return

        sport_filter = normalize_requested_sport(args.sport)
        reset_count = reset_bet_results(sport=sport_filter)

    selected_sports = resolve_sports(args.sport)
    results_by_sport: dict[str, dict] = {}
    for sport_spec in selected_sports:
        if not sport_spec.supports_result_filling:
            logger.info("%s result filling is not supported yet; skipping.", sport_spec.sport_title)
            results_by_sport[sport_spec.slug] = {
                "updated": 0,
                "not_found": 0,
                "errors": 0,
                "already_filled": 0,
            }
            continue
        results_by_sport[sport_spec.slug] = fill_bet_results(sport_spec.slug, args.seasons)

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    if reset_count:
        print(f"Total bets reset:           {reset_count}")

    total_updated = 0
    for sport_spec in selected_sports:
        sport_results = results_by_sport[sport_spec.slug]
        total_updated += sport_results["updated"]
        print(
            f"\n{sport_spec.sport_title}:  "
            f"updated={sport_results['updated']}  "
            f"not_found={sport_results['not_found']}  "
            f"errors={sport_results['errors']}"
        )

    print(f"\nTotal updated: {total_updated}")
    if reset_count > 0:
        still_null = reset_count - total_updated
        if still_null > 0:
            print(f"Bets still NULL: {still_null} (may be from different seasons or future games)")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
