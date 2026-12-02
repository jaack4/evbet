"""
Orchestration logic for finding arbitrage opportunities and storing them.
"""

from __future__ import annotations

import json
import logging
import time

import pandas as pd

from propev.data.odds_api import (
    get_last_odds_api_usage,
    get_odds,
    get_odds_api_usage_since,
    get_odds_api_usage_snapshot,
)
from propev.db.database import Database
from propev.models.arbitrage import (
    ArbitrageOpportunity,
    build_arbitrage_dataframe,
    build_opportunities,
)

logger = logging.getLogger(__name__)


def _log_opportunity_summary(opportunity: ArbitrageOpportunity) -> None:
    """Emit a concise summary of an arbitrage opportunity."""
    logger.info(
        "[%.2f%% edge | implied sum %.4f] %s @ %s | %s (%s) | %s",
        opportunity.edge_percent,
        opportunity.implied_probability_sum,
        opportunity.away_team,
        opportunity.home_team,
        opportunity.market_key,
        opportunity.market_scope,
        opportunity.commence_time,
    )
    for quote in opportunity.quotes:
        logger.info(
            "  %s at %s (%s): price=%.4f implied=%.4f",
            quote.selection_label,
            quote.bookmaker_title,
            quote.bookmaker_key,
            quote.price,
            quote.implied_probability,
        )


def _upsert_games(db: Database, odds: list[dict]) -> None:
    """Ensure every arbitrage event exists in the games table."""
    for event in odds:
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


def _deactivate_scan_scope(db: Database, sport: str) -> None:
    """Deactivate active arbitrage rows that are being refreshed by this scan."""
    db.deactivate_arbitrage_for_sport_key(sport)


def _with_opportunity_count(
    dataframe: pd.DataFrame,
    opportunity_count: int,
) -> pd.DataFrame:
    """Attach the full opportunity count to a returned DataFrame."""
    dataframe.attrs["opportunity_count"] = opportunity_count
    return dataframe


def update_arbitrage_opportunities(
    *,
    sport: str,
    regions: str | None,
    markets: str,
    bookmakers: str | None,
    min_edge_percent: float = 0.0,
    max_results: int = 25,
    json_output: bool = False,
) -> pd.DataFrame:
    """
    Fetch odds, compute arbitrage opportunities, persist them, and return a DataFrame.
    """
    started_at = time.perf_counter()
    odds = get_odds(
        sport=sport,
        regions=regions,
        markets=markets,
        bookmakers=bookmakers,
        includeLinks=True,
        includeBetLimits=True,
    )

    if odds is None:
        logger.error("Arbitrage odds fetch failed; leaving existing database rows unchanged")
        return _with_opportunity_count(pd.DataFrame(), 0)

    usage = get_last_odds_api_usage()
    if usage.get("last") is not None:
        logger.info(
            "Odds API usage for %s update: last=%s remaining=%s used=%s",
            sport,
            usage.get("last", "?"),
            usage.get("remaining", "?"),
            usage.get("used", "?"),
        )

    opportunities = build_opportunities(
        odds,
        min_edge_percent=min_edge_percent,
    )
    opportunities_df = build_arbitrage_dataframe(opportunities)

    with Database() as db:
        _deactivate_scan_scope(db, sport)

        if odds:
            _upsert_games(db, odds)

        db.insert_arbitrage_opportunities(opportunities_df)
        db.commit()

    shown_opportunities = opportunities[:max_results]
    elapsed_seconds = time.perf_counter() - started_at
    logger.info(
        "Arbitrage update complete for %s: %d opportunities found (%d shown) in %.2f seconds",
        sport,
        len(opportunities),
        len(shown_opportunities),
        elapsed_seconds,
    )

    if json_output:
        print(
            json.dumps(
                [opportunity.as_dict() for opportunity in shown_opportunities],
                indent=2,
            )
        )
    else:
        for opportunity in shown_opportunities:
            _log_opportunity_summary(opportunity)

    if max_results <= 0 or opportunities_df.empty:
        return _with_opportunity_count(opportunities_df, len(opportunities))

    shown_keys = {
        (opportunity.event_id, opportunity.market_key, opportunity.market_scope)
        for opportunity in shown_opportunities
    }
    shown_df = opportunities_df[
        opportunities_df.apply(
            lambda row: (row["event_id"], row["market_key"], row["market_scope"])
            in shown_keys,
            axis=1,
        )
    ].copy()
    shown_df = shown_df.reset_index(drop=True)
    return _with_opportunity_count(shown_df, len(opportunities))


def update_arbitrage_for_sports(
    *,
    sports: list[str],
    regions: str | None,
    markets: str,
    bookmakers: str | None,
    min_edge_percent: float = 0.0,
    max_results: int = 25,
    json_output: bool = False,
) -> pd.DataFrame:
    """Run arbitrage scans sequentially for multiple sports and combine the results."""
    if not sports:
        logger.warning("No sports provided for arbitrage scan")
        return pd.DataFrame()

    total_started_at = time.perf_counter()
    usage_started_at = get_odds_api_usage_snapshot()
    result_frames: list[pd.DataFrame] = []
    sport_timings: list[tuple[str, float]] = []
    sport_opportunity_counts: dict[str, int] = {}
    per_sport_max_results = max_results if max_results > 0 else 10_000
    for sport in sports:
        sport_started_at = time.perf_counter()
        sport_df = update_arbitrage_opportunities(
            sport=sport,
            regions=regions,
            markets=markets,
            bookmakers=bookmakers,
            min_edge_percent=min_edge_percent,
            max_results=per_sport_max_results,
            json_output=False,
        )
        sport_opportunity_counts[sport] = int(sport_df.attrs.get("opportunity_count", 0))
        sport_elapsed_seconds = time.perf_counter() - sport_started_at
        sport_timings.append((sport, sport_elapsed_seconds))
        logger.info(
            "Arbitrage scan for %s completed in %.2f seconds",
            sport,
            sport_elapsed_seconds,
        )
        if not sport_df.empty:
            result_frames.append(sport_df)

    if not result_frames:
        total_elapsed_seconds = time.perf_counter() - total_started_at
        usage = get_odds_api_usage_since(usage_started_at)
        if sport_timings:
            timing_summary = ", ".join(
                f"{sport}={seconds:.2f}s" for sport, seconds in sport_timings
            )
            logger.info("Per-sport arbitrage timing: %s", timing_summary)
        if sport_opportunity_counts:
            count_summary = ", ".join(
                f"{sport}={count}" for sport, count in sport_opportunity_counts.items()
            )
            logger.info("Per-sport arbitrage counts this cycle: %s", count_summary)
        logger.info(
            "Arbitrage cycle Odds API usage: requests=%s cost=%s last=%s remaining=%s used=%s",
            usage["request_count"],
            usage["total_cost"],
            usage.get("last", "?"),
            usage.get("remaining", "?"),
            usage.get("used", "?"),
        )
        logger.info(
            "Arbitrage multi-sport cycle completed in %.2f seconds with no opportunities found",
            total_elapsed_seconds,
        )
        return pd.DataFrame()

    combined = pd.concat(result_frames, ignore_index=True)
    combined = combined.sort_values(
        by=[
            "edge_percent",
            "implied_probability_sum",
            "commence_time",
            "event_id",
            "selection_label",
        ],
        ascending=[False, True, True, True, True],
    ).reset_index(drop=True)

    if max_results > 0:
        combined = combined.head(max_results)

    total_elapsed_seconds = time.perf_counter() - total_started_at
    usage = get_odds_api_usage_since(usage_started_at)
    if sport_timings:
        timing_summary = ", ".join(
            f"{sport}={seconds:.2f}s" for sport, seconds in sport_timings
        )
        logger.info("Per-sport arbitrage timing: %s", timing_summary)
    if sport_opportunity_counts:
        count_summary = ", ".join(
            f"{sport}={count}" for sport, count in sport_opportunity_counts.items()
        )
        logger.info("Per-sport arbitrage counts this cycle: %s", count_summary)
    logger.info(
        "Arbitrage cycle Odds API usage: requests=%s cost=%s last=%s remaining=%s used=%s",
        usage["request_count"],
        usage["total_cost"],
        usage.get("last", "?"),
        usage.get("remaining", "?"),
        usage.get("used", "?"),
    )
    logger.info(
        "Arbitrage multi-sport cycle completed in %.2f seconds",
        total_elapsed_seconds,
    )

    if json_output:
        print(combined.to_json(orient="records", indent=2))

    return combined
