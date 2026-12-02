"""
Unified result-filling logic for NFL and NBA bets.

The two original functions (fill_nfl_bet_results / fill_nba_bet_results) shared
~90 % of their code. This module replaces them with a single parameterized
``fill_bet_results(sport)`` backed by small sport-specific helpers.
"""

import logging
from datetime import timedelta

import pandas as pd

from propev.db.database import Database
from propev.sports.registry import get_sport

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Unified filler
# ---------------------------------------------------------------------------

def fill_bet_results(sport: str, seasons: list[int] | None = None) -> dict:
    """
    Update ``win`` and ``actual_value`` in the ``ev_bets`` table based on
    actual game results.

    Parameters
    ----------
    sport : str
        ``'nfl'`` or ``'nba'``.
    seasons : list[int] or None
        Seasons to load data for. Defaults to ``[current_year]``.

    Returns
    -------
    dict
        ``{updated, not_found, errors, already_filled}``
    """
    spec = get_sport(sport)
    if not spec.supports_result_filling:
        logger.info("%s result filling is not supported yet; skipping.", spec.sport_title)
        return {"updated": 0, "not_found": 0, "errors": 0, "already_filled": 0}

    if seasons is None:
        seasons = spec.default_result_seasons()

    logger.info(
        "Loading %s stats from database for seasons %s ...",
        spec.sport_title,
        seasons,
    )
    cfg = spec.sport_data_class.get_result_config(seasons)
    stats_df = cfg["stats_df"]
    sport_key_like = cfg["sport_key_like"]
    date_col = cfg["date_column"]
    match_fn = cfg["match_player"]
    logger.info("Loaded %d %s player rows from DB", len(stats_df), spec.sport_title)

    results = {"updated": 0, "not_found": 0, "errors": 0, "already_filled": 0}

    with Database() as db:
        with db.conn.cursor() as cur:
            cur.execute(
                """
                SELECT eb.id, eb.player, eb.market, eb.betting_line, eb.outcome,
                       eb.home_team, eb.away_team, eb.commence_time
                FROM ev_bets eb
                JOIN games g ON eb.game_id = g.id
                WHERE eb.win IS NULL
                  AND eb.commence_time < NOW()
                  AND g.sport_key LIKE %s
                """,
                (sport_key_like,),
            )
            unfilled = cur.fetchall()

        logger.info(
            "Found %d unfilled %s bets to process",
            len(unfilled),
            spec.sport_title,
        )

        for bet in unfilled:
            try:
                bet_id = bet["id"]
                player_name = bet["player"]
                market = bet["market"]
                betting_line = float(bet["betting_line"])
                outcome = bet["outcome"]
                commence_time = bet["commence_time"]

                market_definition = spec.sport_data_class.get_market_definition(market)
                if market_definition is None or market_definition.stat_key is None:
                    logger.warning("Unknown market '%s' for bet %s", market, bet_id)
                    results["errors"] += 1
                    continue

                stat_column = market_definition.stat_key

                adjusted_time = commence_time - timedelta(hours=8)
                game_date = adjusted_time.date()

                player_stats = match_fn(stats_df, player_name, game_date, date_col)

                if player_stats.empty:
                    logger.debug(
                        "No stats for '%s' on %s (bet %s)", player_name, game_date, bet_id
                    )
                    results["not_found"] += 1
                    continue

                actual_value = player_stats[stat_column].iloc[0]
                actual_value = 0.0 if pd.isna(actual_value) else float(actual_value)

                if outcome.lower() == "over":
                    win = actual_value > betting_line
                elif outcome.lower() == "under":
                    win = actual_value < betting_line
                else:
                    logger.warning("Unknown outcome '%s' for bet %s", outcome, bet_id)
                    results["errors"] += 1
                    continue

                with db.conn.cursor() as cur:
                    cur.execute(
                        "UPDATE ev_bets SET win = %s, actual_value = %s, settled_at = NOW() WHERE id = %s",
                        (win, actual_value, bet_id),
                    )
                db.conn.commit()
                results["updated"] += 1

                logger.debug(
                    "Bet %d: %s %s %s %s -> %s (%s)",
                    bet_id,
                    player_name,
                    outcome,
                    betting_line,
                    market,
                    actual_value,
                    "WON" if win else "LOST",
                )

            except Exception as e:
                logger.error("Error processing bet %s: %s", bet.get("id", "?"), e)
                results["errors"] += 1

    logger.info(
        "%s results: %d updated, %d not found, %d errors",
        spec.sport_title,
        results["updated"],
        results["not_found"],
        results["errors"],
    )
    return results
