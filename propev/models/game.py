"""
Core EV calculation engine.

The Game class holds odds data for a single sporting event and exposes
find_plus_ev() to identify positive expected-value bets.
"""

import logging
import math

import numpy as np
import pandas as pd
from scipy import stats

from propev.config import FIXED_BETTING_PRICES_DECIMAL, FIXED_PRICE_BOOKS

logger = logging.getLogger(__name__)


class Game:
    def __init__(
        self,
        id,
        sport_key,
        sport_title,
        commence_time,
        home_team,
        away_team,
        bookmakers,
        markets,
        bookmaker_keys,
        sport_data=None,
    ):
        self.id = id
        self.sport_key = sport_key
        self.sport_title = sport_title
        self.commence_time = commence_time
        self.home_team = home_team
        self.away_team = away_team
        self.bookmakers = bookmakers
        self.markets = markets
        self.bookmaker_keys = bookmaker_keys
        self.sport_data = sport_data

        self.odds_df = self._odds_to_df(bookmakers)
        self._devig_odds()

    # ------------------------------------------------------------------
    # Data preparation
    # ------------------------------------------------------------------

    def _odds_to_df(self, bookmakers):
        rows = []
        for bookmaker in bookmakers:
            for market in bookmaker["markets"]:
                for outcome in market["outcomes"]:
                    rows.append(
                        {
                            "bookmaker": bookmaker["key"],
                            "market": market["key"],
                            "player": outcome["description"],
                            "outcome": outcome["name"],
                            "line": outcome["point"],
                            "price": outcome["price"],
                            "last_update": market["last_update"],
                        }
                    )
        return pd.DataFrame(rows)

    def _devig_odds(self):
        """Remove vig where a two-sided Over/Under market is available."""
        self.odds_df["implied_prob"] = 1 / self.odds_df["price"]

        grouped = self.odds_df.groupby(["bookmaker", "market", "player", "line"])
        self.odds_df["total_prob"] = grouped["implied_prob"].transform("sum")
        self.odds_df["has_two_sided_pair"] = grouped["outcome"].transform(
            lambda outcomes: {"Over", "Under"}.issubset(set(outcomes))
        )

        self.odds_df["devigged_prob"] = self.odds_df["implied_prob"]
        paired_mask = self.odds_df["has_two_sided_pair"]
        self.odds_df.loc[paired_mask, "devigged_prob"] = (
            self.odds_df["implied_prob"] / self.odds_df["total_prob"]
        )
        self.odds_df["devigged_prob"] = self.odds_df["devigged_prob"].clip(
            lower=1e-6,
            upper=1 - 1e-6,
        )
        self.odds_df["devigged_price"] = 1 / self.odds_df["devigged_prob"]
        self.odds_df["probability_source"] = np.where(
            paired_mask,
            "devigged",
            "raw_implied",
        )
        unpaired_count = (~paired_mask).sum()
        if unpaired_count > 0:
            logger.info(
                "Using raw implied probability for %d one-sided odds rows",
                unpaired_count,
            )
        self.odds_df.drop(columns=["total_prob"], inplace=True)

    def _get_market_definition(self, market: str):
        if self.sport_data is None:
            return None
        return self.sport_data.get_market_definition(market)

    def _filter_supported_market_rows(
        self, df: pd.DataFrame, *, books_label: str
    ) -> pd.DataFrame:
        if df.empty:
            return df

        supported_mask = df["market"].map(
            lambda market: (
                (definition := self._get_market_definition(market)) is not None
                and definition.enabled
            )
        )
        outcome_mask = df["outcome"].isin(["Over", "Under"])
        line_mask = df["line"].notna()

        filtered_df = df[supported_mask & outcome_mask & line_mask].copy()
        dropped = len(df) - len(filtered_df)
        if dropped > 0:
            logger.info(
                "Excluded %d unsupported or non-line %s market rows",
                dropped,
                books_label,
            )
        return filtered_df

    # ------------------------------------------------------------------
    # Standard-deviation helpers
    # ------------------------------------------------------------------

    def _get_std_dev_batch(self, player_market_pairs: pd.DataFrame) -> dict:
        """Batch-fetch std_dev for all unique player/market combinations."""
        cache: dict = {}
        unique_pairs = player_market_pairs[["player", "market"]].drop_duplicates()

        failed_lookups: list[str] = []
        low_sample_size: list[str] = []

        for _, row in unique_pairs.iterrows():
            key = (row["player"], row["market"])
            if key not in cache:
                std, sample_size = self.sport_data.get_std_dev(
                    row["player"], row["market"]
                )
                cache[key] = (std, sample_size)

                if np.isnan(std) or std == 0:
                    failed_lookups.append(f"{row['player']} - {row['market']}")
                elif sample_size <= 1:
                    low_sample_size.append(
                        f"{row['player']} - {row['market']} (n={sample_size})"
                    )

        if failed_lookups:
            logger.warning(
                "Failed to get valid std_dev for %d player/market combinations",
                len(failed_lookups),
            )
            for item in failed_lookups[:5]:
                logger.warning("  - %s", item)
            if len(failed_lookups) > 5:
                logger.warning("  ... and %d more", len(failed_lookups) - 5)

        if low_sample_size:
            logger.warning(
                "Low sample size for %d player/market combinations",
                len(low_sample_size),
            )
            for item in low_sample_size[:5]:
                logger.warning("  - %s", item)
            if len(low_sample_size) > 5:
                logger.warning("  ... and %d more", len(low_sample_size) - 5)

        return cache

    def _add_std_dev_to_dataframe(
        self, df: pd.DataFrame, std_cache: dict
    ) -> pd.DataFrame:
        """Add std_dev and sample_size columns using cached values."""
        df["_key"] = list(zip(df["player"], df["market"]))
        df["std_dev"] = df["_key"].map(lambda k: std_cache.get(k, (np.nan, 0))[0])
        df["sample_size"] = df["_key"].map(lambda k: std_cache.get(k, (np.nan, 0))[1])
        df.drop(columns=["_key"], inplace=True)
        return df

    # ------------------------------------------------------------------
    # Market model helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _strict_under_cutoff(line: float) -> int:
        rounded = round(float(line), 6)
        if rounded.is_integer():
            return int(rounded) - 1
        return math.floor(rounded)

    def _strict_over_probability_from_cdf(self, cdf_value_fn, line: float) -> float:
        return float(1 - cdf_value_fn(math.floor(round(float(line), 6))))

    def _strict_under_probability_from_cdf(self, cdf_value_fn, line: float) -> float:
        return float(cdf_value_fn(self._strict_under_cutoff(line)))

    @staticmethod
    def _bounded_probability(probability: float) -> float:
        return float(min(max(probability, 1e-6), 1 - 1e-6))

    def _poisson_cdf(
        self,
        value: int,
        mean: float,
    ) -> float:
        if value < 0:
            return 0.0

        mean = max(float(mean), 1e-6)
        return float(stats.poisson.cdf(value, mean))

    def _negative_binomial_cdf(
        self,
        value: int,
        mean: float,
        std_dev: float,
    ) -> float:
        if value < 0:
            return 0.0

        mean = max(float(mean), 1e-6)
        variance = (
            float(std_dev) ** 2 if std_dev is not None and not np.isnan(std_dev) else np.nan
        )
        variance = max(variance, mean + 1e-6)
        dispersion = (mean ** 2) / max(variance - mean, 1e-6)
        success_prob = dispersion / (dispersion + mean)
        return float(stats.nbinom.cdf(value, dispersion, success_prob))

    def _market_over_probability(
        self,
        distribution_family: str,
        line: float,
        mean: float,
        std_dev: float,
    ) -> float:
        if distribution_family == "normal":
            return float(
                1
                - stats.norm.cdf(
                    line,
                    loc=mean,
                    scale=std_dev,
                )
            )

        if distribution_family == "poisson":
            return self._strict_over_probability_from_cdf(
                lambda value: self._poisson_cdf(value, mean),
                line,
            )

        if distribution_family == "negative_binomial":
            return self._strict_over_probability_from_cdf(
                lambda value: self._negative_binomial_cdf(value, mean, std_dev),
                line,
            )

        raise ValueError(f"Unsupported distribution family '{distribution_family}'")

    def _market_under_probability(
        self,
        distribution_family: str,
        line: float,
        mean: float,
        std_dev: float,
    ) -> float:
        if distribution_family == "normal":
            return float(
                stats.norm.cdf(
                    line,
                    loc=mean,
                    scale=std_dev,
                )
            )

        if distribution_family == "poisson":
            return self._strict_under_probability_from_cdf(
                lambda value: self._poisson_cdf(value, mean),
                line,
            )

        if distribution_family == "negative_binomial":
            return self._strict_under_probability_from_cdf(
                lambda value: self._negative_binomial_cdf(value, mean, std_dev),
                line,
            )

        raise ValueError(f"Unsupported distribution family '{distribution_family}'")

    def _implied_mean_from_sharp_probability(
        self,
        market: str,
        line: float,
        probability_over: float,
        std_dev: float,
    ) -> float:
        market_definition = self._get_market_definition(market)
        distribution_family = (
            market_definition.distribution_family if market_definition else "normal"
        )
        probability_over = self._bounded_probability(probability_over)

        if distribution_family == "normal":
            z_score = stats.norm.ppf(1 - probability_over)
            return float(line - (std_dev * z_score))

        if distribution_family in {"poisson", "negative_binomial"}:
            lower_bound = 0.0
            upper_bound = max(float(line) + (6 * max(float(std_dev), 1.0)) + 8, 8.0)

            while (
                self._market_over_probability(
                    distribution_family,
                    line,
                    upper_bound,
                    std_dev,
                )
                < probability_over
                and upper_bound < 100
            ):
                upper_bound *= 2

            for _ in range(40):
                midpoint = (lower_bound + upper_bound) / 2
                midpoint_probability = self._market_over_probability(
                    distribution_family,
                    line,
                    midpoint,
                    std_dev,
                )
                if midpoint_probability < probability_over:
                    lower_bound = midpoint
                else:
                    upper_bound = midpoint

            return float((lower_bound + upper_bound) / 2)

        raise ValueError(f"Unsupported distribution family '{distribution_family}'")

    # ------------------------------------------------------------------
    # EV calculation pipeline
    # ------------------------------------------------------------------

    def _calculate_sharp_means(
        self, betting_df: pd.DataFrame, sharp_over_df: pd.DataFrame
    ) -> pd.DataFrame:
        """
        Calculate implied means from the closest sharp-book line for each bet.
        """
        sharp_over_df = sharp_over_df.copy()
        valid_std_mask = (sharp_over_df["std_dev"] > 0) & (
            ~sharp_over_df["std_dev"].isna()
        )
        invalid_std_count = (~valid_std_mask).sum()

        if invalid_std_count > 0:
            invalid_players = sharp_over_df[~valid_std_mask][
                ["player", "market"]
            ].drop_duplicates()
            logger.info(
                "%d sharp lines using fallback (line value) due to invalid std_dev",
                invalid_std_count,
            )
            for _, row in invalid_players.head(10).iterrows():
                logger.info("  - %s (%s)", row["player"], row["market"])
            if len(invalid_players) > 10:
                logger.info("  ... and %d more", len(invalid_players) - 10)

        sharp_over_df["implied_mean"] = sharp_over_df["line"]
        sharp_over_df["distribution_family"] = sharp_over_df["market"].map(
            lambda market: (
                market_definition.distribution_family
                if (market_definition := self._get_market_definition(market)) is not None
                else "normal"
            )
        )
        prob_half_mask = np.isclose(sharp_over_df["devigged_prob"], 0.5)
        normal_half_mask = prob_half_mask & (
            sharp_over_df["distribution_family"] == "normal"
        )

        if normal_half_mask.any():
            logger.info(
                "%d normal-model sharp lines at exactly 50%% probability (using line value)",
                normal_half_mask.sum(),
            )

        # For symmetric normal markets, a 50/50 over price implies mean == line.
        # Count-based MLB markets are not symmetric, so they must still solve for
        # the implied mean numerically even when the sharp price is exactly 50/50.
        calc_mask = valid_std_mask & ~normal_half_mask
        calculated_count = calc_mask.sum()

        if calc_mask.any():
            sharp_over_df.loc[calc_mask, "implied_mean"] = sharp_over_df.loc[
                calc_mask
            ].apply(
                lambda row: self._implied_mean_from_sharp_probability(
                    row["market"],
                    float(row["line"]),
                    float(row["devigged_prob"]),
                    float(row["std_dev"]),
                ),
                axis=1,
            )
            logger.info(
                "Calculated implied means for %d sharp lines using market models",
                calculated_count,
            )

        betting_lines = betting_df[["_bet_row_id", "player", "market", "line"]].rename(
            columns={"line": "betting_line"}
        )
        candidates = betting_lines.merge(
            sharp_over_df,
            on=["player", "market"],
            how="left",
        )
        candidates = candidates[candidates["bookmaker"].notna()].copy()

        if candidates.empty:
            return pd.DataFrame(
                columns=[
                    "_bet_row_id",
                    "player",
                    "market",
                    "sharp_mean",
                    "implied_means",
                    "matched_sharp_book_count",
                ]
            )

        candidates["line_distance"] = (
            candidates["line"] - candidates["betting_line"]
        ).abs()
        closest = (
            candidates.sort_values(
                ["_bet_row_id", "bookmaker", "line_distance", "line"],
                kind="mergesort",
            )
            .drop_duplicates(["_bet_row_id", "bookmaker"], keep="first")
            .copy()
        )

        closest["implied_mean_entry"] = closest.apply(
            lambda row: {
                "bookmaker": row["bookmaker"],
                "implied_mean": float(row["implied_mean"]),
                "line": float(row["line"]),
                "betting_line": float(row["betting_line"]),
                "line_distance": float(row["line_distance"]),
                "price": float(row["price"]),
                "implied_prob": float(row["implied_prob"]),
                "devigged_prob": float(row["devigged_prob"]),
                "devigged_price": float(row["devigged_price"]),
                "probability_source": row["probability_source"],
            },
            axis=1,
        )

        sharp_agg = (
            closest.groupby("_bet_row_id")
            .agg(
                player=("player", "first"),
                market=("market", "first"),
                sharp_mean=("implied_mean", "mean"),
                implied_means=("implied_mean_entry", list),
                matched_sharp_book_count=("bookmaker", "nunique"),
            )
            .reset_index()
        )
        return sharp_agg

    def _attach_sharp_market_offers(
        self, sharp_df: pd.DataFrame, sharp_agg: pd.DataFrame
    ) -> pd.DataFrame:
        """
        Attach full sharp-book market offers (all available outcomes per line)
        to each implied-mean entry so downstream consumers can inspect complete
        line/odds context, not only the implied mean.
        """
        offer_map: dict[tuple[str, str, str], list[dict]] = {}

        grouped = sharp_df.groupby(["player", "market", "bookmaker", "line"], sort=False)
        for (player, market, bookmaker, line), line_group in grouped:
            outcomes = [
                {
                    "outcome": row["outcome"],
                    "price": float(row["price"]),
                    "implied_prob": float(row["implied_prob"]),
                    "devigged_prob": float(row["devigged_prob"]),
                    "devigged_price": float(row["devigged_price"]),
                    "probability_source": row["probability_source"],
                }
                for _, row in line_group.iterrows()
            ]
            key = (player, market, bookmaker)
            offer_map.setdefault(key, []).append(
                {
                    "line": float(line),
                    "outcomes": outcomes,
                }
            )

        def _enrich_entries(row: pd.Series) -> list[dict]:
            enriched_entries = []
            for entry in row["implied_means"]:
                key = (row["player"], row["market"], entry["bookmaker"])
                entry_copy = dict(entry)
                entry_copy["offers"] = offer_map.get(key, [])
                enriched_entries.append(entry_copy)
            return enriched_entries

        sharp_agg = sharp_agg.copy()
        sharp_agg["implied_means"] = sharp_agg.apply(_enrich_entries, axis=1)
        return sharp_agg

    def _calculate_true_probabilities(self, merged: pd.DataFrame) -> pd.DataFrame:
        """Calculate true probabilities using market model or mean comparison."""
        valid_std = (merged["std_dev"] > 0) & (~merged["std_dev"].isna())
        merged["true_prob"] = np.nan
        merged["distribution_family"] = merged["market"].map(
            lambda market: (
                market_definition.distribution_family
                if (market_definition := self._get_market_definition(market)) is not None
                else "normal"
            )
        )

        valid_count = valid_std.sum()

        if valid_std.any():
            merged.loc[valid_std, "true_prob"] = merged.loc[valid_std].apply(
                lambda row: self._market_over_probability(
                    row["distribution_family"],
                    float(row["line"]),
                    float(row["sharp_mean"]),
                    float(row["std_dev"]),
                )
                if row["outcome"] == "Over"
                else self._market_under_probability(
                    row["distribution_family"],
                    float(row["line"]),
                    float(row["sharp_mean"]),
                    float(row["std_dev"]),
                ),
                axis=1,
            )

            logger.info(
                "Calculated probabilities using market models for %d bets",
                valid_count,
            )

        invalid_std = ~valid_std
        if invalid_std.any():
            invalid_count = invalid_std.sum()
            over_invalid = invalid_std & (merged["outcome"] == "Over")
            under_invalid = invalid_std & (merged["outcome"] == "Under")

            merged.loc[over_invalid, "true_prob"] = (
                merged.loc[over_invalid, "sharp_mean"]
                > merged.loc[over_invalid, "line"]
            ).astype(float)
            merged.loc[under_invalid, "true_prob"] = (
                merged.loc[under_invalid, "sharp_mean"]
                < merged.loc[under_invalid, "line"]
            ).astype(float)

            logger.warning(
                "Using mean comparison fallback for %d bets (no valid std_dev)",
                invalid_count,
            )
            invalid_players = merged[invalid_std][
                ["player", "market", "bookmaker"]
            ].drop_duplicates()
            for _, row in invalid_players.head(10).iterrows():
                logger.warning(
                    "  - %s (%s) on %s", row["player"], row["market"], row["bookmaker"]
                )
            if len(invalid_players) > 10:
                logger.warning("  ... and %d more", len(invalid_players) - 10)

        return merged

    def _format_results(self, merged: pd.DataFrame, threshold: float) -> pd.DataFrame:
        """Calculate EV, filter by threshold and sample size, and format output."""
        merged["ev_percent"] = ((merged["true_prob"] * merged["price"]) - 1) * 100
        merged["mean_diff"] = merged["line"] - merged["sharp_mean"]
        merged["model_type"] = merged["distribution_family"]
        merged["model_params"] = merged.apply(
            lambda row: {
                "std_dev": (
                    float(row["std_dev"])
                    if pd.notna(row["std_dev"])
                    else None
                ),
                "sample_size": (
                    int(row["sample_size"])
                    if pd.notna(row["sample_size"])
                    else None
                ),
                "matched_sharp_book_count": (
                    int(row["matched_sharp_book_count"])
                    if "matched_sharp_book_count" in row
                    and pd.notna(row["matched_sharp_book_count"])
                    else None
                ),
            },
            axis=1,
        )

        total_bets = len(merged)
        above_threshold = (merged["ev_percent"] >= threshold).sum()

        low_sample_mask = merged["sample_size"] <= 1
        low_sample = low_sample_mask.sum()

        result_df = merged[
            (merged["ev_percent"] >= threshold) & (merged["sample_size"] > 1)
        ].copy()

        final_count = len(result_df)

        logger.info("Filtering summary:")
        logger.info("  Total bets evaluated: %d", total_bets)
        logger.info("  Bets meeting EV threshold (>=%s%%): %d", threshold, above_threshold)
        logger.info("  Bets filtered due to low sample size (<=1): %d", low_sample)

        if low_sample > 0:
            low_sample_players = merged[low_sample_mask][
                ["player", "market", "sample_size"]
            ].drop_duplicates()
            for _, row in low_sample_players.head(10).iterrows():
                logger.info(
                    "    - %s (%s) n=%s", row["player"], row["market"], row["sample_size"]
                )
            if len(low_sample_players) > 10:
                logger.info("    ... and %d more", len(low_sample_players) - 10)

        logger.info("  Final EV bets: %d", final_count)

        if final_count == 0:
            below_threshold = total_bets - above_threshold
            if below_threshold > 0:
                logger.info("%d bets were below EV threshold", below_threshold)
            return pd.DataFrame()

        result_df["sport_key"] = self.sport_key
        result_df["home_team"] = self.home_team
        result_df["away_team"] = self.away_team
        result_df["commence_time"] = self.commence_time

        result_df = result_df.rename(columns={"line": "betting_line"})
        result_df = result_df[
            [
                "bookmaker",
                "sport_key",
                "market",
                "player",
                "outcome",
                "betting_line",
                "sharp_mean",
                "implied_means",
                "std_dev",
                "sample_size",
                "mean_diff",
                "ev_percent",
                "price",
                "true_prob",
                "model_type",
                "model_params",
                "home_team",
                "away_team",
                "commence_time",
            ]
        ]
        result_df = result_df.sort_values("ev_percent", ascending=False)
        return result_df

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def find_plus_ev(
        self,
        betting_books: list[str],
        sharp_books: list[str],
        threshold: float = 0.0,
    ) -> pd.DataFrame:
        """
        Find positive expected value bets using vectorized operations.

        Parameters
        ----------
        betting_books : list[str]
            Bookmakers the user bets on.
        sharp_books : list[str]
            Bookmakers whose lines are used to derive the true mean.
        threshold : float
            Minimum EV percentage to include in results (default 0.0).

        Returns
        -------
        pd.DataFrame
            Plus-EV bets sorted by EV percentage.
        """
        logger.info(
            "Finding EV bets for %s vs %s | betting=%s sharp=%s threshold=%s%%",
            self.home_team,
            self.away_team,
            betting_books,
            sharp_books,
            threshold,
        )

        sharp_df = self.odds_df[self.odds_df["bookmaker"].isin(sharp_books)].copy()
        betting_df = self.odds_df[self.odds_df["bookmaker"].isin(betting_books)].copy()
        sharp_df = self._filter_supported_market_rows(sharp_df, books_label="sharp")
        betting_df = self._filter_supported_market_rows(betting_df, books_label="betting")
        fixed_price_mask = betting_df["bookmaker"].isin(FIXED_PRICE_BOOKS)
        fixed_prices = betting_df.loc[fixed_price_mask, "bookmaker"].map(
            FIXED_BETTING_PRICES_DECIMAL
        )
        betting_df.loc[fixed_price_mask, "price"] = fixed_prices

        logger.info(
            "Found %d betting lines and %d sharp lines",
            len(betting_df),
            len(sharp_df),
        )

        if betting_df.empty:
            logger.warning("No betting lines found for specified betting books")
            return pd.DataFrame()

        if sharp_df.empty:
            logger.warning("No sharp lines found for specified sharp books")
            return pd.DataFrame()

        sharp_over_df = sharp_df[sharp_df["outcome"] == "Over"].copy()
        logger.info(
            "Found %d sharp 'Over' lines for mean calculation", len(sharp_over_df)
        )

        if sharp_over_df.empty:
            logger.warning("No 'Over' outcomes found in sharp books")
            return pd.DataFrame()

        logger.info("Fetching standard deviations...")
        std_cache = self._get_std_dev_batch(betting_df)

        betting_df = self._add_std_dev_to_dataframe(betting_df, std_cache)
        sharp_over_df = self._add_std_dev_to_dataframe(sharp_over_df, std_cache)

        logger.info("Calculating sharp means...")
        betting_df = betting_df.copy()
        betting_df["_bet_row_id"] = np.arange(len(betting_df))

        sharp_agg = self._calculate_sharp_means(betting_df, sharp_over_df)
        sharp_agg = self._attach_sharp_market_offers(sharp_df, sharp_agg)
        logger.info(
            "Calculated closest-line sharp means for %d betting lines",
            len(sharp_agg),
        )

        merged = betting_df.merge(
            sharp_agg[
                [
                    "_bet_row_id",
                    "sharp_mean",
                    "implied_means",
                    "matched_sharp_book_count",
                ]
            ],
            on="_bet_row_id",
            how="inner",
        )

        unmatched = len(betting_df) - len(merged)
        if unmatched > 0:
            logger.warning(
                "%d betting lines had no matching sharp data and were excluded",
                unmatched,
            )

        if merged.empty:
            logger.warning("No betting lines matched with sharp data")
            return pd.DataFrame()

        logger.info("%d betting lines matched with sharp data", len(merged))

        logger.info("Calculating true probabilities...")
        merged = self._calculate_true_probabilities(merged)

        logger.info("Filtering and formatting results...")
        result_df = self._format_results(merged, threshold)

        return result_df

    def __str__(self):
        return (
            f"Game(id={self.id}, sport_key={self.sport_key}, "
            f"sport_title={self.sport_title}, commence_time={self.commence_time}, "
            f"home_team={self.home_team}, away_team={self.away_team}, "
            f"bookmakers={self.bookmaker_keys}, markets={self.markets})"
        )
