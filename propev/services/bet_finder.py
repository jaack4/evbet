"""
Orchestration logic for finding EV bets: fetch events, compute EV, store results.

Extracted from the original scheduler.py so it can be used from multiple entry points.
"""

import logging
import time
from datetime import datetime, timedelta

from propev.config import (
    ALL_BOOKMAKERS,
    BETTING_BOOKS,
    EV_THRESHOLD,
    ODDS_FORMAT,
    REGIONS,
    SHARP_BOOKS,
)
from propev.data.odds_api import (
    get_events,
    get_game,
    get_odds_api_usage_since,
    get_odds_api_usage_snapshot,
)
from propev.db.database import Database
from propev.sports.registry import SportSpec, resolve_sports

logger = logging.getLogger(__name__)


def update_bets_for_sport(
    db: Database,
    sport: SportSpec,
) -> None:
    """Fetch and update EV bets for a given sport."""
    logger.info("Updating %s bets...", sport.sport_title)

    try:
        commence_time_to = (
            (datetime.now() + timedelta(days=sport.days_ahead)).isoformat(timespec="seconds")
            + "Z"
        )
        events = get_events(sport.sport_key, commence_time_to)
        if not events:
            logger.info("No %s events found", sport.sport_title)
            return

        logger.info("Found %d %s events", len(events), sport.sport_title)
        sport_data = sport.sport_data_class()

        total_ev_bets = 0
        skipped = 0

        for event in events:
            try:
                logger.info(
                    "Processing: %s @ %s  %s",
                    event["away_team"],
                    event["home_team"],
                    event["commence_time"],
                )

                commence_time = datetime.fromisoformat(
                    event["commence_time"].replace("Z", "+00:00")
                )
                now = datetime.now(commence_time.tzinfo)
                if commence_time <= now:
                    logger.info("Skipping: game already commenced at %s", commence_time)
                    skipped += 1
                    continue

                db.insert_game(
                    {
                        "id": event["id"],
                        "sport_key": event["sport_key"],
                        "sport_title": event["sport_title"],
                        "commence_time": event["commence_time"],
                        "home_team": event["home_team"],
                        "away_team": event["away_team"],
                    }
                )

                game = get_game(
                    sport.sport_key,
                    event["id"],
                    REGIONS,
                    sport.markets,
                    ODDS_FORMAT,
                    ALL_BOOKMAKERS,
                    sport_data,
                )

                if game is None:
                    logger.warning("Failed to get game data for %s", event["id"])
                    continue

                ev_bets = game.find_plus_ev(BETTING_BOOKS, SHARP_BOOKS, EV_THRESHOLD)
                db.insert_ev_bets(ev_bets, event["id"])

                bet_count = len(ev_bets)
                total_ev_bets += bet_count
                logger.info("Found %d EV bets", bet_count)

            except Exception as e:
                logger.error("Error processing event %s: %s", event.get("id"), e)

        logger.info(
            "%s update complete: %d total EV bets found",
            sport.sport_title,
            total_ev_bets,
        )
        if skipped:
            logger.info("Skipped %d commenced games", skipped)

    except Exception as e:
        logger.error("Error in update_%s_bets: %s", sport.slug, e)


def update_ev_bets(sport: str | None = None) -> None:
    """
    Main function: fetch and update EV bets.

    Parameters
    ----------
    sport : str or None
        A sport slug such as ``'nfl'`` or ``'nba'``, or ``None`` for all sports.
    """
    selected_sports = resolve_sports(sport)
    sport_name = sport.upper() if sport else "ALL"
    update_started_at = time.perf_counter()
    usage_started_at = get_odds_api_usage_snapshot()
    update_succeeded = False
    sport_timings: list[tuple[str, float]] = []
    logger.info("Starting %s EV Bet Update at %s", sport_name, datetime.now())

    try:
        with Database() as db:
            if len(selected_sports) == 1:
                selected_sport = selected_sports[0]
                db.deactivate_bets_for_sport(selected_sport.sport_title)
                sport_started_at = time.perf_counter()
                update_bets_for_sport(db, selected_sport)
                sport_elapsed_seconds = time.perf_counter() - sport_started_at
                sport_timings.append((selected_sport.sport_title, sport_elapsed_seconds))
                logger.info(
                    "%s EV bet creation/insert took %.2f seconds",
                    selected_sport.sport_title,
                    sport_elapsed_seconds,
                )
            else:
                db.deactivate_all_bets()
                for selected_sport in selected_sports:
                    sport_started_at = time.perf_counter()
                    update_bets_for_sport(db, selected_sport)
                    sport_elapsed_seconds = time.perf_counter() - sport_started_at
                    sport_timings.append((selected_sport.sport_title, sport_elapsed_seconds))
                    logger.info(
                        "%s EV bet creation/insert took %.2f seconds",
                        selected_sport.sport_title,
                        sport_elapsed_seconds,
                    )

            db.commit()

            stats = db.get_bet_statistics()
            logger.info(
                "DB stats: total=%s active=%s avg_ev=%s max_ev=%s",
                stats["total_bets"],
                stats["active_bets"],
                f"{stats['avg_ev_percent']:.2f}" if stats["avg_ev_percent"] else "N/A",
                f"{stats['max_ev_percent']:.2f}" if stats["max_ev_percent"] else "N/A",
            )

        logger.info("%s EV bet update completed successfully!", sport_name)
        update_succeeded = True

    except Exception as e:
        logger.error("Error in update_ev_bets: %s", e, exc_info=True)
    finally:
        elapsed_seconds = time.perf_counter() - update_started_at
        usage = get_odds_api_usage_since(usage_started_at)
        if sport_timings:
            timing_summary = ", ".join(
                f"{sport_title}={sport_seconds:.2f}s"
                for sport_title, sport_seconds in sport_timings
            )
            logger.info("Per-sport EV update timing: %s", timing_summary)
        logger.info(
            "%s EV cycle Odds API usage: requests=%s cost=%s last=%s remaining=%s used=%s",
            sport_name,
            usage["request_count"],
            usage["total_cost"],
            usage.get("last", "?"),
            usage.get("remaining", "?"),
            usage.get("used", "?"),
        )
        logger.info(
            "%s EV bet creation/insert cycle %s in %.2f seconds",
            sport_name,
            "completed" if update_succeeded else "failed",
            elapsed_seconds,
        )
