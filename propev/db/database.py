"""
PostgreSQL database operations for the propEV application.

The Database class is a context manager that wraps a psycopg2 connection.
Sport-specific win/loss helpers have been unified into parameterized methods.
"""

import logging
import os
from datetime import datetime

import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor, Json

from propev.config import DATABASE_URL

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Flex payout multiplier table
# Keys: total_legs -> {legs_won: multiplier}
# Multiplier is applied to stake to compute payout.
# ---------------------------------------------------------------------------
FLEX_PAYOUT_MULTIPLIERS = {
    2: {2: 3.0, 1: 1.0},
    3: {3: 5.0, 2: 1.5},
    4: {4: 10.0, 3: 2.0},
    5: {5: 20.0, 4: 3.0, 3: 0.5},
    6: {6: 40.0, 5: 5.0, 4: 1.0},
}


def compute_flex_payout(stake: float, total_legs: int, legs_won: int) -> float:
    """Compute flex payout based on the multiplier table.

    For single-leg slips, payout = stake * price (handled by caller).
    Returns 0.0 if no matching multiplier is found (i.e. too few wins).
    """
    multipliers = FLEX_PAYOUT_MULTIPLIERS.get(total_legs)
    if multipliers is None:
        # Legs outside the table (1 or 7+): treat like a parlay (all-or-nothing)
        if legs_won == total_legs:
            return stake * (2.0 ** total_legs)  # rough fallback
        return 0.0
    multiplier = multipliers.get(legs_won, 0.0)
    return round(stake * multiplier, 2)


class Database:
    """Context-manager wrapper around a psycopg2 connection."""

    def __init__(self):
        self.conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.conn.rollback()
        self.close()

    def close(self):
        if self.conn:
            self.conn.close()

    def commit(self) -> None:
        self.conn.commit()

    # ------------------------------------------------------------------
    # Game operations
    # ------------------------------------------------------------------

    def insert_game(self, game_data: dict) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO games (id, sport_key, sport_title, commence_time, home_team, away_team)
                VALUES (%(id)s, %(sport_key)s, %(sport_title)s, %(commence_time)s, %(home_team)s, %(away_team)s)
                ON CONFLICT (id) DO UPDATE SET
                    commence_time = EXCLUDED.commence_time,
                    home_team = EXCLUDED.home_team,
                    away_team = EXCLUDED.away_team,
                    updated_at = CURRENT_TIMESTAMP
                """,
                game_data,
            )

    # ------------------------------------------------------------------
    # Bet activation / deactivation
    # ------------------------------------------------------------------

    def deactivate_all_bets(self) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE ev_bets SET is_active = FALSE, deactivated_at = NOW() WHERE is_active = TRUE"
            )
            rows = cur.rowcount
            if rows > 0:
                logger.info("Deactivated %d previously active bets", rows)

    def deactivate_bets_for_sport(self, sport_title: str) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ev_bets SET is_active = FALSE, deactivated_at = NOW()
                WHERE is_active = TRUE
                  AND game_id IN (SELECT id FROM games WHERE sport_title = %s)
                """,
                (sport_title,),
            )
            rows = cur.rowcount
            if rows > 0:
                logger.info("Deactivated %d previously active %s bets", rows, sport_title)

    def deactivate_old_bets(self, hours: int = 24) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ev_bets SET is_active = FALSE, deactivated_at = NOW()
                WHERE created_at < NOW() - INTERVAL '%s hours'
                  AND is_active = TRUE
                """
                % hours,
            )
            rows = cur.rowcount
            self.conn.commit()
            logger.info("Deactivated %d old bets (older than %d hours)", rows, hours)

    def deactivate_commenced_bets(self) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ev_bets SET is_active = FALSE, deactivated_at = NOW()
                WHERE game_id IN (SELECT id FROM games WHERE commence_time < NOW())
                  AND is_active = TRUE
                """
            )
            rows = cur.rowcount
            self.conn.commit()
            if rows > 0:
                logger.info("Deactivated %d bets for commenced games", rows)

    def deactivate_all_arbitrage_opportunities(self) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE arbitrage_opportunities
                SET is_active = FALSE, deactivated_at = NOW()
                WHERE is_active = TRUE
                """
            )
            rows = cur.rowcount
            if rows > 0:
                logger.info("Deactivated %d previously active arbitrage opportunities", rows)

    def deactivate_arbitrage_for_sport(self, sport_title: str) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE arbitrage_opportunities
                SET is_active = FALSE, deactivated_at = NOW()
                WHERE is_active = TRUE
                  AND game_id IN (SELECT id FROM games WHERE sport_title = %s)
                """,
                (sport_title,),
            )
            rows = cur.rowcount
            if rows > 0:
                logger.info(
                    "Deactivated %d previously active %s arbitrage opportunities",
                    rows,
                    sport_title,
                )

    def deactivate_arbitrage_for_sport_key(self, sport_key: str) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE arbitrage_opportunities
                SET is_active = FALSE, deactivated_at = NOW()
                WHERE is_active = TRUE
                  AND game_id IN (SELECT id FROM games WHERE sport_key = %s)
                """,
                (sport_key,),
            )
            rows = cur.rowcount
            if rows > 0:
                logger.info(
                    "Deactivated %d previously active arbitrage opportunities for sport_key=%s",
                    rows,
                    sport_key,
                )

    # ------------------------------------------------------------------
    # Inserting EV bets
    # ------------------------------------------------------------------

    def insert_ev_bets(self, ev_bets_df: pd.DataFrame, game_id: str) -> None:
        if len(ev_bets_df) == 0:
            logger.info("No EV bets to insert for game %s", game_id)
            return

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT home_team, away_team, commence_time FROM games WHERE id = %s",
                (game_id,),
            )
            game_info = cur.fetchone()

            if not game_info:
                logger.warning("Game %s not found in database. Cannot insert bets.", game_id)
                return

            if game_info["commence_time"] <= datetime.now(
                game_info["commence_time"].tzinfo
            ):
                logger.warning(
                    "Game %s has already commenced. Skipping bet insertion.", game_id
                )
                return

        rows = []
        for _, bet in ev_bets_df.iterrows():
            rows.append(
                {
                    "game_id": game_id,
                    "bookmaker": bet["bookmaker"],
                    "market": bet["market"],
                    "player": bet["player"],
                    "outcome": bet["outcome"],
                    "betting_line": float(bet["betting_line"]),
                    "sharp_mean": float(bet["sharp_mean"]),
                    "std_dev": (
                        float(bet["std_dev"])
                        if "std_dev" in bet and bet["std_dev"] is not None
                        else None
                    ),
                    "implied_means": (
                        Json(bet["implied_means"])
                        if "implied_means" in bet and bet["implied_means"] is not None
                        else None
                    ),
                    "sample_size": (
                        int(bet["sample_size"])
                        if "sample_size" in bet and bet["sample_size"] is not None
                        else None
                    ),
                    "mean_diff": float(bet["mean_diff"]),
                    "ev_percent": float(bet["ev_percent"]),
                    "price": float(bet["price"]),
                    "true_prob": float(bet["true_prob"]),
                    "model_type": bet.get("model_type"),
                    "model_params": (
                        Json(bet["model_params"])
                        if "model_params" in bet and bet["model_params"] is not None
                        else None
                    ),
                    "home_team": game_info["home_team"],
                    "away_team": game_info["away_team"],
                    "commence_time": game_info["commence_time"],
                }
            )

        inserted = 0
        with self.conn.cursor() as cur:
            for row in rows:
                try:
                    cur.execute(
                        """
                        INSERT INTO ev_bets
                            (game_id, bookmaker, market, player, outcome, betting_line,
                             sharp_mean, std_dev, implied_means, sample_size, mean_diff,
                             ev_percent, price, true_prob, model_type, model_params,
                             home_team, away_team, commence_time)
                        VALUES
                            (%(game_id)s, %(bookmaker)s, %(market)s, %(player)s,
                             %(outcome)s, %(betting_line)s, %(sharp_mean)s, %(std_dev)s,
                             %(implied_means)s, %(sample_size)s, %(mean_diff)s,
                             %(ev_percent)s, %(price)s, %(true_prob)s, %(model_type)s,
                             %(model_params)s, %(home_team)s, %(away_team)s, %(commence_time)s)
                        ON CONFLICT (game_id, bookmaker, market, player, outcome, betting_line)
                        DO UPDATE SET
                            sharp_mean = EXCLUDED.sharp_mean,
                            std_dev = EXCLUDED.std_dev,
                            implied_means = EXCLUDED.implied_means,
                            sample_size = EXCLUDED.sample_size,
                            mean_diff = EXCLUDED.mean_diff,
                            ev_percent = EXCLUDED.ev_percent,
                            price = EXCLUDED.price,
                            true_prob = EXCLUDED.true_prob,
                            model_type = EXCLUDED.model_type,
                            model_params = EXCLUDED.model_params,
                            is_active = TRUE,
                            created_at = CURRENT_TIMESTAMP
                        """,
                        row,
                    )
                    inserted += 1
                except Exception as e:
                    logger.error(
                        "Error inserting bet for %s: %s", row.get("player", "unknown"), e
                    )

        logger.info("Inserted %d EV bets for game %s", inserted, game_id)

    def insert_arbitrage_opportunities(self, arbitrage_df: pd.DataFrame) -> None:
        """Insert or update arbitrage opportunities from the scan DataFrame."""
        if len(arbitrage_df) == 0:
            logger.info("No arbitrage opportunities to insert")
            return

        required_columns = {
            "event_id",
            "market_key",
            "market_scope",
            "selection_label",
            "outcome_name",
            "outcome_description",
            "bookmaker_key",
            "bookmaker_title",
            "price",
            "implied_probability",
            "selection_count",
            "bookmaker_count",
            "implied_probability_sum",
            "edge_percent",
            "home_team",
            "away_team",
            "commence_time",
        }
        missing_columns = required_columns.difference(arbitrage_df.columns)
        if missing_columns:
            raise ValueError(
                "Arbitrage DataFrame missing required columns: "
                + ", ".join(sorted(missing_columns))
            )

        grouped = arbitrage_df.groupby(
            ["event_id", "market_key", "market_scope"], sort=False, dropna=False
        )

        rows: list[dict] = []
        with self.conn.cursor() as cur:
            for (event_id, market_key, market_scope), group in grouped:
                cur.execute(
                    "SELECT id, commence_time FROM games WHERE id = %s",
                    (event_id,),
                )
                game_info = cur.fetchone()
                if not game_info:
                    logger.warning(
                        "Game %s not found in database. Cannot insert arbitrage opportunity.",
                        event_id,
                    )
                    continue

                quotes = []
                for _, quote in group.sort_values(
                    by=["selection_label", "bookmaker_key"], ascending=[True, True]
                ).iterrows():
                    quotes.append(
                        {
                            "selection_label": quote["selection_label"],
                            "outcome_name": quote["outcome_name"],
                            "outcome_description": quote["outcome_description"],
                            "bookmaker_key": quote["bookmaker_key"],
                            "bookmaker_title": quote["bookmaker_title"],
                            "price": float(quote["price"]),
                            "implied_probability": float(quote["implied_probability"]),
                            "point": (
                                float(quote["point"])
                                if "point" in quote and pd.notna(quote["point"])
                                else None
                            ),
                            "bookmaker_link": (
                                str(quote["bookmaker_link"])
                                if "bookmaker_link" in quote
                                and pd.notna(quote["bookmaker_link"])
                                else None
                            ),
                            "market_link": (
                                str(quote["market_link"])
                                if "market_link" in quote
                                and pd.notna(quote["market_link"])
                                else None
                            ),
                            "outcome_link": (
                                str(quote["outcome_link"])
                                if "outcome_link" in quote
                                and pd.notna(quote["outcome_link"])
                                else None
                            ),
                            "link": (
                                str(quote["link"])
                                if "link" in quote and pd.notna(quote["link"])
                                else None
                            ),
                            "bet_limit": (
                                float(quote["bet_limit"])
                                if "bet_limit" in quote and pd.notna(quote["bet_limit"])
                                else None
                            ),
                            "alternative_quotes": (
                                quote["alternative_quotes"]
                                if "alternative_quotes" in quote
                                and quote["alternative_quotes"] is not None
                                else []
                            ),
                        }
                    )

                first_row = group.iloc[0]
                rows.append(
                    {
                        "game_id": event_id,
                        "market_key": market_key,
                        "market_scope": market_scope,
                        "implied_probability_sum": float(
                            first_row["implied_probability_sum"]
                        ),
                        "edge_percent": float(first_row["edge_percent"]),
                        "selection_count": int(first_row["selection_count"]),
                        "bookmaker_count": int(first_row["bookmaker_count"]),
                        "quotes": Json(quotes),
                        "home_team": first_row["home_team"],
                        "away_team": first_row["away_team"],
                        "commence_time": first_row["commence_time"],
                    }
                )

        inserted = 0
        with self.conn.cursor() as cur:
            for row in rows:
                try:
                    cur.execute(
                        """
                        INSERT INTO arbitrage_opportunities
                            (game_id, market_key, market_scope, implied_probability_sum,
                             edge_percent, selection_count, bookmaker_count, quotes,
                             home_team, away_team, commence_time)
                        VALUES
                            (%(game_id)s, %(market_key)s, %(market_scope)s,
                             %(implied_probability_sum)s, %(edge_percent)s,
                             %(selection_count)s, %(bookmaker_count)s, %(quotes)s,
                             %(home_team)s, %(away_team)s, %(commence_time)s)
                        ON CONFLICT (game_id, market_key, market_scope)
                        DO UPDATE SET
                            implied_probability_sum = EXCLUDED.implied_probability_sum,
                            edge_percent = EXCLUDED.edge_percent,
                            selection_count = EXCLUDED.selection_count,
                            bookmaker_count = EXCLUDED.bookmaker_count,
                            quotes = EXCLUDED.quotes,
                            home_team = EXCLUDED.home_team,
                            away_team = EXCLUDED.away_team,
                            commence_time = EXCLUDED.commence_time,
                            is_active = TRUE,
                            deactivated_at = NULL,
                            created_at = CURRENT_TIMESTAMP
                        """,
                        row,
                    )
                    inserted += 1
                except Exception as e:
                    logger.error(
                        "Error inserting arbitrage opportunity for %s (%s/%s): %s",
                        row["game_id"],
                        row["market_key"],
                        row["market_scope"],
                        e,
                    )

        logger.info("Inserted %d arbitrage opportunities", inserted)

    # ------------------------------------------------------------------
    # Querying bets
    # ------------------------------------------------------------------

    def get_active_ev_bets(self, limit: int = 400) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT eb.*, g.sport_title
                FROM ev_bets eb
                JOIN games g ON eb.game_id = g.id
                WHERE eb.is_active = TRUE
                ORDER BY eb.ev_percent DESC
                LIMIT %s
                """,
                (limit,),
            )
            return cur.fetchall()

    def get_active_arbitrage_opportunities(
        self,
        limit: int = 400,
        min_edge_percent: float | None = None,
        sport_title: str | None = None,
        market_key: str | None = None,
    ) -> list[dict]:
        """Return active arbitrage opportunities ordered by edge descending."""
        where_clauses = ["ao.is_active = TRUE"]
        params: list = []

        if min_edge_percent is not None:
            where_clauses.append("ao.edge_percent >= %s")
            params.append(min_edge_percent)
        if sport_title is not None:
            where_clauses.append("g.sport_title = %s")
            params.append(sport_title)
        if market_key is not None:
            where_clauses.append("ao.market_key = %s")
            params.append(market_key)

        where_sql = " AND ".join(where_clauses)

        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    ao.*,
                    g.sport_key,
                    g.sport_title
                FROM arbitrage_opportunities ao
                JOIN games g ON ao.game_id = g.id
                WHERE {where_sql}
                ORDER BY ao.edge_percent DESC, ao.commence_time ASC
                LIMIT %s
                """,
                (*params, limit),
            )
            return cur.fetchall()

    def get_bet_statistics(self) -> dict:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) as total_bets,
                    COUNT(CASE WHEN is_active THEN 1 END) as active_bets,
                    AVG(ev_percent) as avg_ev_percent,
                    MAX(ev_percent) as max_ev_percent,
                    MIN(created_at) as oldest_bet,
                    MAX(created_at) as newest_bet
                FROM ev_bets
                """
            )
            return cur.fetchone()

    # ------------------------------------------------------------------
    # Win / loss statistics  (unified -- sport_title is a parameter)
    # ------------------------------------------------------------------

    def _build_filter_clause(
        self, min_ev: float | None, min_mean_diff: float | None
    ) -> tuple[str, list]:
        """Return (SQL fragment, params) for optional EV / mean-diff filters."""
        filters: list[str] = []
        params: list = []
        if min_ev is not None:
            filters.append("eb.ev_percent >= %s")
            params.append(min_ev)
        if min_mean_diff is not None:
            filters.append("ABS(eb.mean_diff) >= %s")
            params.append(min_mean_diff)
        clause = ("AND " + " AND ".join(filters)) if filters else ""
        return clause, params

    def get_win_loss_stats(
        self,
        sport_title: str,
        min_ev: float | None = None,
        min_mean_diff: float | None = None,
    ) -> dict:
        """Get aggregate win/loss statistics for a sport."""
        filter_clause, params = self._build_filter_clause(min_ev, min_mean_diff)
        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    COUNT(*) as total_bets,
                    COUNT(CASE WHEN eb.win = TRUE THEN 1 END) as wins,
                    COUNT(CASE WHEN eb.win = FALSE THEN 1 END) as losses,
                    ROUND(COUNT(CASE WHEN eb.win = TRUE THEN 1 END)::numeric
                          / NULLIF(COUNT(*), 0) * 100, 2) as win_rate,
                    AVG(CASE WHEN eb.win = TRUE THEN eb.ev_percent END) as avg_ev_won,
                    AVG(CASE WHEN eb.win = FALSE THEN eb.ev_percent END) as avg_ev_lost,
                    AVG(eb.ev_percent) as total_ev,
                    MIN(eb.commence_time) as first_bet_date,
                    MAX(eb.commence_time) as last_bet_date
                FROM ev_bets eb
                JOIN games g ON eb.game_id = g.id
                WHERE g.sport_title = %s AND eb.win IS NOT NULL
                {filter_clause}
                """,
                (sport_title, *params),
            )
            return cur.fetchone()

    def get_win_loss_by_bookmaker(
        self,
        sport_title: str,
        min_ev: float | None = None,
        min_mean_diff: float | None = None,
    ) -> list[dict]:
        """Get win/loss statistics grouped by bookmaker for a sport."""
        filter_clause, params = self._build_filter_clause(min_ev, min_mean_diff)
        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    eb.bookmaker,
                    COUNT(*) as total_bets,
                    COUNT(CASE WHEN eb.win = TRUE THEN 1 END) as wins,
                    COUNT(CASE WHEN eb.win = FALSE THEN 1 END) as losses,
                    ROUND(COUNT(CASE WHEN eb.win = TRUE THEN 1 END)::numeric
                          / NULLIF(COUNT(*), 0) * 100, 2) as win_rate,
                    AVG(eb.ev_percent) as avg_ev
                FROM ev_bets eb
                JOIN games g ON eb.game_id = g.id
                WHERE g.sport_title = %s AND eb.win IS NOT NULL
                {filter_clause}
                GROUP BY eb.bookmaker
                ORDER BY total_bets DESC
                """,
                (sport_title, *params),
            )
            return cur.fetchall()

    def get_win_loss_by_market(
        self,
        sport_title: str,
        min_ev: float | None = None,
        min_mean_diff: float | None = None,
    ) -> list[dict]:
        """Get win/loss statistics grouped by market for a sport."""
        filter_clause, params = self._build_filter_clause(min_ev, min_mean_diff)
        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    eb.market,
                    COUNT(*) as total_bets,
                    COUNT(CASE WHEN eb.win = TRUE THEN 1 END) as wins,
                    COUNT(CASE WHEN eb.win = FALSE THEN 1 END) as losses,
                    ROUND(COUNT(CASE WHEN eb.win = TRUE THEN 1 END)::numeric
                          / NULLIF(COUNT(*), 0) * 100, 2) as win_rate,
                    AVG(eb.ev_percent) as avg_ev
                FROM ev_bets eb
                JOIN games g ON eb.game_id = g.id
                WHERE g.sport_title = %s AND eb.win IS NOT NULL
                {filter_clause}
                GROUP BY eb.market
                ORDER BY total_bets DESC
                """,
                (sport_title, *params),
            )
            return cur.fetchall()

    # ------------------------------------------------------------------
    # Invalid bet removal
    # ------------------------------------------------------------------

    def remove_invalid_bets(self) -> int:
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM ev_bets WHERE created_at > commence_time")
            self.conn.commit()
            return cur.rowcount

    def get_invalid_bets_count(self) -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) as count FROM ev_bets WHERE created_at > commence_time"
            )
            return cur.fetchone()["count"]

    # ------------------------------------------------------------------
    # User saved bets
    # ------------------------------------------------------------------

    def save_bet(self, clerk_user_id: str, ev_bet_id: int) -> dict:
        """Save a bet for a user. Returns the saved row."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_bets (clerk_user_id, ev_bet_id)
                VALUES (%s, %s)
                ON CONFLICT (clerk_user_id, ev_bet_id) DO NOTHING
                RETURNING id, clerk_user_id, ev_bet_id, saved_at
                """,
                (clerk_user_id, ev_bet_id),
            )
            row = cur.fetchone()
            self.conn.commit()
            if row is None:
                # Already saved – fetch existing
                cur.execute(
                    "SELECT id, clerk_user_id, ev_bet_id, saved_at FROM user_bets WHERE clerk_user_id = %s AND ev_bet_id = %s",
                    (clerk_user_id, ev_bet_id),
                )
                row = cur.fetchone()
            return dict(row)

    def unsave_bet(self, clerk_user_id: str, ev_bet_id: int) -> bool:
        """Remove a saved bet. Returns True if a row was deleted."""
        with self.conn.cursor() as cur:
            cur.execute(
                "DELETE FROM user_bets WHERE clerk_user_id = %s AND ev_bet_id = %s",
                (clerk_user_id, ev_bet_id),
            )
            self.conn.commit()
            return cur.rowcount > 0

    def get_saved_bets(self, clerk_user_id: str) -> list[dict]:
        """Return all saved bets for a user with full bet + game details."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT ub.id as saved_id, ub.saved_at,
                       eb.id, eb.bookmaker, eb.market, eb.player, eb.outcome,
                       eb.betting_line, eb.sharp_mean, eb.std_dev, eb.implied_means,
                       eb.sample_size, eb.mean_diff, eb.ev_percent, eb.price,
                       eb.true_prob, eb.model_type, eb.model_params,
                       eb.home_team, eb.away_team, eb.commence_time,
                       eb.is_active, eb.win, eb.created_at,
                       g.sport_title
                FROM user_bets ub
                JOIN ev_bets eb ON ub.ev_bet_id = eb.id
                JOIN games g ON eb.game_id = g.id
                WHERE ub.clerk_user_id = %s
                ORDER BY ub.saved_at DESC
                """,
                (clerk_user_id,),
            )
            return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------
    # Slips
    # ------------------------------------------------------------------

    def create_slip(
        self, clerk_user_id: str, slip_type: str, stake: float | None, ev_bet_ids: list[int]
    ) -> dict:
        """Create a slip and attach bet legs. Returns the slip with its legs."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO slips (clerk_user_id, type, stake)
                VALUES (%s, %s, %s)
                RETURNING id, clerk_user_id, type, stake, created_at, updated_at
                """,
                (clerk_user_id, slip_type, stake),
            )
            slip = dict(cur.fetchone())

            legs = []
            for bet_id in ev_bet_ids:
                cur.execute(
                    """
                    INSERT INTO slip_bets (slip_id, ev_bet_id)
                    VALUES (%s, %s)
                    ON CONFLICT (slip_id, ev_bet_id) DO NOTHING
                    RETURNING id, slip_id, ev_bet_id, added_at
                    """,
                    (slip["id"], bet_id),
                )
                row = cur.fetchone()
                if row:
                    legs.append(dict(row))

            self.conn.commit()
            slip["legs"] = legs
            return slip

    def get_slips(self, clerk_user_id: str) -> list[dict]:
        """Return all slips for a user with leg count and outcome info."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.id, s.type, s.stake, s.outcome, s.payout,
                       s.legs_won, s.legs_lost,
                       s.created_at, s.updated_at,
                       COUNT(sb.id) as leg_count
                FROM slips s
                LEFT JOIN slip_bets sb ON s.id = sb.slip_id
                WHERE s.clerk_user_id = %s
                GROUP BY s.id
                ORDER BY s.created_at DESC
                """,
                (clerk_user_id,),
            )
            return [dict(r) for r in cur.fetchall()]

    def get_slip_detail(self, clerk_user_id: str, slip_id: int) -> dict | None:
        """Return a single slip with full bet details for each leg."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT id, type, stake, outcome, payout, legs_won, legs_lost, created_at, updated_at FROM slips WHERE id = %s AND clerk_user_id = %s",
                (slip_id, clerk_user_id),
            )
            slip = cur.fetchone()
            if not slip:
                return None
            slip = dict(slip)

            cur.execute(
                """
                SELECT sb.id as leg_id, sb.added_at,
                       eb.id, eb.bookmaker, eb.market, eb.player, eb.outcome,
                       eb.betting_line, eb.sharp_mean, eb.ev_percent, eb.price,
                       eb.true_prob, eb.model_type, eb.model_params,
                       eb.home_team, eb.away_team, eb.commence_time,
                       eb.is_active, eb.win, eb.created_at,
                       g.sport_title
                FROM slip_bets sb
                JOIN ev_bets eb ON sb.ev_bet_id = eb.id
                JOIN games g ON eb.game_id = g.id
                WHERE sb.slip_id = %s
                ORDER BY sb.added_at
                """,
                (slip_id,),
            )
            slip["legs"] = [dict(r) for r in cur.fetchall()]
            return slip

    def delete_slip(self, clerk_user_id: str, slip_id: int) -> bool:
        """Delete a slip. Returns True if a row was deleted."""
        with self.conn.cursor() as cur:
            cur.execute(
                "DELETE FROM slips WHERE id = %s AND clerk_user_id = %s",
                (slip_id, clerk_user_id),
            )
            self.conn.commit()
            return cur.rowcount > 0

    def add_bet_to_slip(self, clerk_user_id: str, slip_id: int, ev_bet_id: int) -> dict | None:
        """Add a bet leg to a slip. Returns the new leg row or None if slip not owned."""
        with self.conn.cursor() as cur:
            # Verify ownership
            cur.execute(
                "SELECT id FROM slips WHERE id = %s AND clerk_user_id = %s",
                (slip_id, clerk_user_id),
            )
            if not cur.fetchone():
                return None

            cur.execute(
                """
                INSERT INTO slip_bets (slip_id, ev_bet_id)
                VALUES (%s, %s)
                ON CONFLICT (slip_id, ev_bet_id) DO NOTHING
                RETURNING id, slip_id, ev_bet_id, added_at
                """,
                (slip_id, ev_bet_id),
            )
            row = cur.fetchone()
            self.conn.commit()
            if row is None:
                # Already exists
                cur.execute(
                    "SELECT id, slip_id, ev_bet_id, added_at FROM slip_bets WHERE slip_id = %s AND ev_bet_id = %s",
                    (slip_id, ev_bet_id),
                )
                row = cur.fetchone()
            return dict(row)

    def remove_bet_from_slip(self, clerk_user_id: str, slip_id: int, ev_bet_id: int) -> bool:
        """Remove a bet leg from a slip. Returns True if deleted."""
        with self.conn.cursor() as cur:
            # Verify ownership
            cur.execute(
                "SELECT id FROM slips WHERE id = %s AND clerk_user_id = %s",
                (slip_id, clerk_user_id),
            )
            if not cur.fetchone():
                return False

            cur.execute(
                "DELETE FROM slip_bets WHERE slip_id = %s AND ev_bet_id = %s",
                (slip_id, ev_bet_id),
            )
            self.conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Slip settlement & user stats
    # ------------------------------------------------------------------

    def settle_slip(self, slip_id: int) -> dict | None:
        """Settle a slip: compute outcome and flex payout from leg results.

        Returns the updated slip dict or None if slip not found or not
        all legs are settled yet.
        """
        with self.conn.cursor() as cur:
            # Get slip info
            cur.execute(
                "SELECT id, clerk_user_id, type, stake FROM slips WHERE id = %s",
                (slip_id,),
            )
            slip = cur.fetchone()
            if not slip:
                return None
            slip = dict(slip)

            # Get leg outcomes
            cur.execute(
                """
                SELECT eb.win, eb.price
                FROM slip_bets sb
                JOIN ev_bets eb ON sb.ev_bet_id = eb.id
                WHERE sb.slip_id = %s
                """,
                (slip_id,),
            )
            legs = cur.fetchall()
            if not legs:
                return None

            total_legs = len(legs)
            # Check all legs are settled
            unsettled = [l for l in legs if l["win"] is None]
            if unsettled:
                return None  # Not all legs settled yet

            legs_won = sum(1 for l in legs if l["win"] is True)
            legs_lost = total_legs - legs_won
            stake = float(slip["stake"]) if slip["stake"] else 0.0

            # Determine outcome
            if legs_won == total_legs:
                outcome = "won"
            elif legs_won == 0:
                outcome = "lost"
            else:
                outcome = "partial"

            # Compute payout
            if slip["type"] == "single":
                # Single: payout = stake * price if won
                if legs_won == 1:
                    price = float(legs[0]["price"])
                    payout = round(stake * price, 2)
                else:
                    payout = 0.0
            else:
                # Parlay / flex: use multiplier table
                payout = compute_flex_payout(stake, total_legs, legs_won)

            # Update slip
            cur.execute(
                """
                UPDATE slips
                SET outcome = %s, payout = %s, legs_won = %s, legs_lost = %s
                WHERE id = %s
                """,
                (outcome, payout, legs_won, legs_lost, slip_id),
            )
            self.conn.commit()

            slip.update(
                outcome=outcome,
                payout=payout,
                legs_won=legs_won,
                legs_lost=legs_lost,
            )
            return slip

    def get_user_stats(self, clerk_user_id: str) -> dict:
        """Return aggregated betting stats for a user."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*)                                                AS total_slips,
                    COUNT(CASE WHEN outcome = 'won' THEN 1 END)             AS slips_won,
                    COUNT(CASE WHEN outcome = 'lost' THEN 1 END)            AS slips_lost,
                    COUNT(CASE WHEN outcome = 'partial' THEN 1 END)         AS slips_partial,
                    COUNT(CASE WHEN outcome IS NULL THEN 1 END)             AS slips_pending,
                    COALESCE(SUM(stake), 0)                                 AS total_staked,
                    COALESCE(SUM(payout), 0)                                AS total_payout,
                    COALESCE(SUM(payout) - SUM(stake), 0)                   AS net_profit,
                    COALESCE(SUM(legs_won), 0)                              AS total_legs_won,
                    COALESCE(SUM(legs_lost), 0)                             AS total_legs_lost,
                    ROUND(
                        COUNT(CASE WHEN outcome IN ('won', 'partial') THEN 1 END)::numeric
                        / NULLIF(COUNT(CASE WHEN outcome IS NOT NULL THEN 1 END), 0) * 100, 2
                    )                                                       AS hit_rate
                FROM slips
                WHERE clerk_user_id = %s
                """,
                (clerk_user_id,),
            )
            row = cur.fetchone()
            return dict(row) if row else {}

    def get_slips_history(
        self,
        clerk_user_id: str,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Return paginated slip history with outcome and payout.

        status: 'pending' (outcome IS NULL), 'settled' (outcome IS NOT NULL), or None (all).
        """
        where = "WHERE s.clerk_user_id = %s"
        params: list = [clerk_user_id]

        if status == "pending":
            where += " AND s.outcome IS NULL"
        elif status == "settled":
            where += " AND s.outcome IS NOT NULL"

        with self.conn.cursor() as cur:
            # Total count
            cur.execute(f"SELECT COUNT(*) as cnt FROM slips s {where}", params)
            total_count = cur.fetchone()["cnt"]

            total_pages = max(1, -(-total_count // page_size))  # ceil division
            offset = (page - 1) * page_size

            cur.execute(
                f"""
                SELECT s.id, s.type, s.stake, s.outcome, s.payout,
                       s.legs_won, s.legs_lost,
                       s.created_at, s.updated_at,
                       COUNT(sb.id) as leg_count
                FROM slips s
                LEFT JOIN slip_bets sb ON s.id = sb.slip_id
                {where}
                GROUP BY s.id
                ORDER BY s.created_at DESC
                LIMIT %s OFFSET %s
                """,
                (*params, page_size, offset),
            )
            slips = [dict(r) for r in cur.fetchall()]

            # Fetch leg details for all slips in one query
            slip_ids = [s["id"] for s in slips]
            legs_by_slip: dict[int, list[dict]] = {sid: [] for sid in slip_ids}

            if slip_ids:
                cur.execute(
                    """
                    SELECT sb.slip_id,
                           eb.id, eb.bookmaker, eb.market, eb.player, eb.outcome,
                           eb.betting_line, eb.ev_percent, eb.price, eb.win,
                           eb.model_type, eb.model_params,
                           eb.home_team, eb.away_team, eb.commence_time,
                           g.sport_title
                    FROM slip_bets sb
                    JOIN ev_bets eb ON sb.ev_bet_id = eb.id
                    JOIN games g ON eb.game_id = g.id
                    WHERE sb.slip_id = ANY(%s)
                    ORDER BY sb.added_at
                    """,
                    (slip_ids,),
                )
                for row in cur.fetchall():
                    r = dict(row)
                    sid = r.pop("slip_id")
                    legs_by_slip[sid].append(r)

            for slip in slips:
                slip["legs"] = legs_by_slip.get(slip["id"], [])

        return {
            "slips": slips,
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
