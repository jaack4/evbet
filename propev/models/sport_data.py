"""
Sport data classes for loading player statistics and computing standard deviations.

BaseSportData provides the shared logic; sport-specific classes supply database
loading, fallback variance, and player-name resolution.
"""

import logging
from abc import ABC, abstractmethod
from typing import ClassVar

import numpy as np
import pandas as pd
import psycopg2

from propev.config import (
    DATABASE_URL,
    MIN_SAMPLE_SIZE,
    MLB_MARKET_DISTRIBUTIONS,
    MLB_MARKET_STD_DEVS,
    NBA_LEAGUE_STD_DEV_FALLBACKS,
    NHL_MARKET_DISTRIBUTIONS,
    NHL_MARKET_STD_DEVS,
    ODDS_API_TO_MLB_ALTERNATE_STATS_MAP,
    ODDS_API_TO_MLB_STATS_MAP,
    ODDS_API_TO_NBA_ALTERNATE_STATS_MAP,
    ODDS_API_TO_NBA_STATS_MAP,
    ODDS_API_TO_NHL_ALTERNATE_STATS_MAP,
    ODDS_API_TO_NHL_STATS_MAP,
    ODDS_API_TO_NFL_ALTERNATE_STATS_MAP,
    ODDS_API_TO_NFL_STATS_MAP,
    WNBA_LEAGUE_STD_DEV_FALLBACKS,
    NFL_PLAYER_NAME_MAP,
)
from propev.models.market import MarketDefinition, build_market_definitions

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------

class BaseSportData(ABC):
    """Abstract base for sport-specific player stats."""

    stats_map: ClassVar[dict[str, str | None]] = {}
    market_definitions: ClassVar[tuple[MarketDefinition, ...]] = ()
    result_date_column: ClassVar[str]
    result_sport_key_like: ClassVar[str]
    supports_result_filling: ClassVar[bool] = True

    def __init__(self):
        self.games: list = []
        self.stats_map = self.__class__.stats_map
        self._std_cache: dict[tuple[str, str], tuple[float, int]] = {}
        self.stats: pd.DataFrame = self._load_stats()

    @classmethod
    def get_market_definition(cls, market_key: str) -> MarketDefinition | None:
        for definition in cls.market_definitions:
            if definition.key == market_key:
                return definition
        return None

    @abstractmethod
    def _load_stats(self) -> pd.DataFrame:
        """Query the database and return an indexed DataFrame."""
        ...

    @abstractmethod
    def _normalize_player_name(self, name: str) -> str:
        """Map an Odds-API player name to the name used in the stats data."""
        ...

    @classmethod
    @abstractmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        """Load result-grading stats for the given seasons."""
        ...

    @classmethod
    @abstractmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        """Filter result-grading rows to the matching player and game."""
        ...

    @classmethod
    def get_result_config(cls, seasons: list[int]) -> dict:
        if not cls.supports_result_filling:
            raise ValueError(f"{cls.__name__} does not support result filling")
        return {
            "stats_df": cls.load_results_data(seasons),
            "stats_map": cls.stats_map,
            "sport_key_like": cls.result_sport_key_like,
            "date_column": cls.result_date_column,
            "match_player": cls.match_player_results,
        }

    # -- shared public methods ------------------------------------------------

    def get_stats_for_all_games(
        self, player: str, stat: str
    ) -> tuple[np.ndarray, int]:
        """Return (stat_values_array, sample_size) for *player* / *stat*."""
        player_name = self._normalize_player_name(player)
        try:
            current_stats = self.stats.loc[player_name]
            market_definition = self.get_market_definition(stat)
            stat_name = (
                market_definition.stat_key
                if market_definition is not None
                else self.stats_map.get(stat)
            )

            if stat_name is None:
                logger.warning("Unknown market '%s' not in stats mapping", stat)
                return np.array([]), 0

            if isinstance(current_stats, pd.Series):
                stat_values = np.array([current_stats[stat_name]])
            else:
                stat_values = current_stats[stat_name].values

            stat_values = stat_values[~np.isnan(stat_values)]
            return stat_values, len(stat_values)
        except KeyError:
            logger.warning(
                "Player '%s' (mapped: '%s') not found in stats database",
                player,
                player_name,
            )
            return np.array([]), 0

    def get_std_dev(self, player: str, stat: str) -> tuple[float, int]:
        cache_key = (player, stat)
        if cache_key in self._std_cache:
            return self._std_cache[cache_key]

        stat_values, sample_size = self.get_stats_for_all_games(player, stat)
        result = (np.std(stat_values) if sample_size > 0 else np.nan, sample_size)
        self._std_cache[cache_key] = result
        return result

    def get_mean(self, player: str, stat: str) -> tuple[float, int]:
        stat_values, sample_size = self.get_stats_for_all_games(player, stat)
        return (np.mean(stat_values) if sample_size > 0 else np.nan, sample_size)

    def find_ev_all_games(
        self,
        betting_books: list[str],
        sharp_books: list[str],
        threshold: float = 0.0,
    ) -> pd.DataFrame:
        ev_frames = []
        for game in self.games:
            game_ev = game.find_plus_ev(betting_books, sharp_books, threshold)
            ev_frames.append(game_ev)
        return pd.concat(ev_frames).sort_values("ev_percent", ascending=False)

    def plot_stats_distribution(
        self, player: str, stat: str, bins: int = 100
    ) -> None:
        import matplotlib.pyplot as plt

        stat_values, _ = self.get_stats_for_all_games(player, stat)
        plt.hist(stat_values, bins)
        plt.show()

    def plot_all_stats_distribution(self, stat: str, bins: int = 100) -> None:
        import matplotlib.pyplot as plt

        market_definition = self.get_market_definition(stat)
        stat_name = (
            market_definition.stat_key
            if market_definition is not None and market_definition.stat_key is not None
            else self.stats_map[stat]
        )
        values = self.stats[stat_name].values
        values = values[values != 0]
        plt.hist(values, bins)
        plt.show()


# ---------------------------------------------------------------------------
# NFL
# ---------------------------------------------------------------------------

class NFLData(BaseSportData):
    stats_map = ODDS_API_TO_NFL_STATS_MAP
    market_definitions = build_market_definitions(
        stats_map,
        alternate_stats_map=ODDS_API_TO_NFL_ALTERNATE_STATS_MAP,
    )
    result_date_column = "gameday"
    result_sport_key_like = "%americanfootball_nfl%"

    def _load_stats(self) -> pd.DataFrame:
        columns_needed = ["player_display_name"] + list(self.stats_map.values())
        col_list = ", ".join(columns_needed)
        query = f"SELECT {col_list} FROM nfl_player_stats"

        conn = psycopg2.connect(DATABASE_URL)
        try:
            stats = pd.read_sql_query(query, conn)
        finally:
            conn.close()

        stats.set_index("player_display_name", inplace=True, drop=False)
        stats.sort_index(inplace=True)
        return stats

    def _normalize_player_name(self, name: str) -> str:
        return NFL_PLAYER_NAME_MAP.get(name, name)

    @classmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        stat_columns = list(cls.stats_map.values())
        col_list = ", ".join(["player_display_name", cls.result_date_column] + stat_columns)
        placeholders = ", ".join(["%s"] * len(seasons))
        query = (
            f"SELECT {col_list} FROM nfl_player_stats "
            f"WHERE season IN ({placeholders})"
        )

        conn = psycopg2.connect(DATABASE_URL)
        try:
            df = pd.read_sql_query(query, conn, params=seasons)
        finally:
            conn.close()

        df[cls.result_date_column] = pd.to_datetime(df[cls.result_date_column]).dt.date
        return df

    @classmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        mapped = NFL_PLAYER_NAME_MAP.get(player_name, player_name)
        return stats_df[
            (stats_df["player_display_name"] == mapped)
            & (stats_df[date_column] == game_date)
        ]


# ---------------------------------------------------------------------------
# NBA
# ---------------------------------------------------------------------------

class NBAData(BaseSportData):
    stats_map = ODDS_API_TO_NBA_STATS_MAP
    stats_columns = (
        "points",
        "reboundsTotal",
        "assists",
        "threePointersMade",
        "blocks",
        "steals",
        "turnovers",
        "fieldGoalsMade",
        "freeThrowsMade",
        "freeThrowsAttempted",
    )
    market_definitions = build_market_definitions(
        stats_map,
        alternate_stats_map=ODDS_API_TO_NBA_ALTERNATE_STATS_MAP,
        default_std_devs=NBA_LEAGUE_STD_DEV_FALLBACKS,
    )
    result_date_column = "game_date"
    result_sport_key_like = "%basketball_nba%"

    def _load_stats(self) -> pd.DataFrame:
        quoted_stat_cols = ", ".join(f'"{c}"' for c in self.stats_columns)
        query = f'SELECT "firstName", "lastName", {quoted_stat_cols} FROM nba_player_stats'

        conn = psycopg2.connect(DATABASE_URL)
        try:
            stats = pd.read_sql_query(query, conn)
        finally:
            conn.close()

        stats = self._add_derived_stats(stats)
        stats["full_name"] = stats["firstName"] + " " + stats["lastName"]
        stats.set_index("full_name", inplace=True, drop=False)
        stats.sort_index(inplace=True)
        return stats

    def _normalize_player_name(self, name: str) -> str:
        return name

    @staticmethod
    def _add_derived_stats(df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        numeric_columns = [
            "points",
            "reboundsTotal",
            "assists",
            "threePointersMade",
            "blocks",
            "steals",
            "turnovers",
            "fieldGoalsMade",
            "freeThrowsMade",
            "freeThrowsAttempted",
        ]
        for column in numeric_columns:
            df[column] = pd.to_numeric(df[column], errors="coerce")

        df["blocks_steals"] = df["blocks"] + df["steals"]
        df["points_rebounds_assists"] = (
            df["points"] + df["reboundsTotal"] + df["assists"]
        )
        df["points_rebounds"] = df["points"] + df["reboundsTotal"]
        df["points_assists"] = df["points"] + df["assists"]
        df["rebounds_assists"] = df["reboundsTotal"] + df["assists"]
        df["fantasy_points"] = (
            df["points"]
            + (1.2 * df["reboundsTotal"])
            + (1.5 * df["assists"])
            + (3 * df["blocks"])
            + (3 * df["steals"])
            - df["turnovers"]
        )
        return df

    def get_std_dev(self, player: str, stat: str) -> tuple[float, int]:
        """
        Return player std dev when available; otherwise use hardcoded NBA
        league-wide fallback std dev so EV can still be computed.
        """
        std_dev, sample_size = super().get_std_dev(player, stat)
        if sample_size > 0 and not np.isnan(std_dev) and std_dev > 0:
            return std_dev, sample_size

        market_definition = self.get_market_definition(stat)
        fallback_std_dev = (
            market_definition.default_std_dev
            if market_definition is not None
            else NBA_LEAGUE_STD_DEV_FALLBACKS.get(stat)
        )
        if fallback_std_dev is None:
            return std_dev, sample_size

        logger.warning(
            "Using NBA fallback std_dev %.4f for player '%s' market '%s' (sample_size=%d)",
            fallback_std_dev,
            player,
            stat,
            sample_size,
        )
        # Keep EV flow active even when player history is missing by returning
        # a minimum viable sample size alongside the fallback std dev.
        return fallback_std_dev, MIN_SAMPLE_SIZE

    @classmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        quoted_stat_cols = ", ".join(f'"{c}"' for c in cls.stats_columns)
        placeholders = ", ".join(["%s"] * len(seasons))

        query = (
            f'SELECT "firstName", "lastName", "gameDate"::date AS {cls.result_date_column}, '
            f"{quoted_stat_cols} "
            f'FROM nba_player_stats '
            f'WHERE EXTRACT(YEAR FROM "gameDate") IN ({placeholders})'
        )

        conn = psycopg2.connect(DATABASE_URL)
        try:
            df = pd.read_sql_query(query, conn, params=seasons)
        finally:
            conn.close()

        return cls._add_derived_stats(df)

    @classmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        parts = player_name.split(" ", 1)
        if len(parts) < 2:
            return pd.DataFrame()

        first, last = parts
        return stats_df[
            (stats_df["firstName"] == first)
            & (stats_df["lastName"] == last)
            & (stats_df[date_column] == game_date)
        ]


# ---------------------------------------------------------------------------
# NCAAB
# ---------------------------------------------------------------------------

class NCAABData(BaseSportData):
    """
    NCAAB placeholder adapter.

    We currently do not have dedicated NCAAB player-history stats, so use NBA
    league fallback std dev values for all supported markets to keep EV
    generation active.
    """

    stats_map = ODDS_API_TO_NBA_STATS_MAP
    market_definitions = build_market_definitions(
        stats_map,
        alternate_stats_map=ODDS_API_TO_NBA_ALTERNATE_STATS_MAP,
        default_std_devs=NBA_LEAGUE_STD_DEV_FALLBACKS,
    )
    result_date_column = "game_date"
    result_sport_key_like = "%basketball_ncaab%"

    def _load_stats(self) -> pd.DataFrame:
        # Placeholder: no NCAAB historical stats table yet.
        columns = ["full_name"] + [
            stat_key for stat_key in self.stats_map.values() if stat_key is not None
        ]
        return pd.DataFrame(columns=columns).set_index("full_name", drop=False)

    def _normalize_player_name(self, name: str) -> str:
        return name

    def get_std_dev(self, player: str, stat: str) -> tuple[float, int]:
        market_definition = self.get_market_definition(stat)
        fallback_std_dev = (
            market_definition.default_std_dev
            if market_definition is not None
            else NBA_LEAGUE_STD_DEV_FALLBACKS.get(stat)
        )
        if fallback_std_dev is None:
            return np.nan, 0

        logger.warning(
            "Using NBA placeholder fallback std_dev %.4f for NCAAB player '%s' market '%s'",
            fallback_std_dev,
            player,
            stat,
        )
        return fallback_std_dev, MIN_SAMPLE_SIZE

    @classmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        # Placeholder until dedicated NCAAB results data source is available.
        stat_columns = [
            stat_key for stat_key in cls.stats_map.values() if stat_key is not None
        ]
        return pd.DataFrame(
            columns=["firstName", "lastName", cls.result_date_column] + stat_columns
        )

    @classmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        if stats_df.empty:
            return stats_df

        parts = player_name.split(" ", 1)
        if len(parts) < 2:
            return pd.DataFrame()

        first, last = parts
        return stats_df[
            (stats_df["firstName"] == first)
            & (stats_df["lastName"] == last)
            & (stats_df[date_column] == game_date)
        ]


# ---------------------------------------------------------------------------
# WNBA
# ---------------------------------------------------------------------------

class WNBAData(BaseSportData):
    """
    WNBA placeholder adapter.

    WNBA uses the same Odds API basketball market keys as NBA/NCAAB, but this
    repository does not yet ingest WNBA player-game history. Use WNBA-specific
    league fallback std dev values to keep EV generation active.
    """

    stats_map = ODDS_API_TO_NBA_STATS_MAP
    market_definitions = build_market_definitions(
        stats_map,
        alternate_stats_map=ODDS_API_TO_NBA_ALTERNATE_STATS_MAP,
        default_std_devs=WNBA_LEAGUE_STD_DEV_FALLBACKS,
    )
    result_date_column = "game_date"
    result_sport_key_like = "%basketball_wnba%"
    supports_result_filling = False

    def _load_stats(self) -> pd.DataFrame:
        columns = ["full_name"] + [
            stat_key for stat_key in self.stats_map.values() if stat_key is not None
        ]
        return pd.DataFrame(columns=columns).set_index("full_name", drop=False)

    def _normalize_player_name(self, name: str) -> str:
        return name

    def get_std_dev(self, player: str, stat: str) -> tuple[float, int]:
        market_definition = self.get_market_definition(stat)
        fallback_std_dev = (
            market_definition.default_std_dev
            if market_definition is not None
            else WNBA_LEAGUE_STD_DEV_FALLBACKS.get(stat)
        )
        if fallback_std_dev is None:
            return np.nan, 0

        logger.warning(
            "Using WNBA fallback std_dev %.4f for player '%s' market '%s'",
            fallback_std_dev,
            player,
            stat,
        )
        return fallback_std_dev, MIN_SAMPLE_SIZE

    @classmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        raise ValueError("WNBA result filling is not implemented yet")

    @classmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        return pd.DataFrame()


# ---------------------------------------------------------------------------
# MLB
# ---------------------------------------------------------------------------

MLB_MARKET_DEFINITIONS: tuple[MarketDefinition, ...] = (
    *build_market_definitions(
        ODDS_API_TO_MLB_STATS_MAP,
        alternate_stats_map=ODDS_API_TO_MLB_ALTERNATE_STATS_MAP,
        distribution_family=MLB_MARKET_DISTRIBUTIONS,
        default_std_devs=MLB_MARKET_STD_DEVS,
    ),
)


class MLBData(BaseSportData):
    stats_map = ODDS_API_TO_MLB_STATS_MAP
    market_definitions = MLB_MARKET_DEFINITIONS
    result_date_column = "game_date"
    result_sport_key_like = "%baseball_mlb%"
    supports_result_filling = False

    def _load_stats(self) -> pd.DataFrame:
        columns = ["full_name"] + list(self.stats_map.values())
        return pd.DataFrame(columns=columns).set_index("full_name", drop=False)

    def _normalize_player_name(self, name: str) -> str:
        return name

    def get_std_dev(self, player: str, stat: str) -> tuple[float, int]:
        market_definition = self.get_market_definition(stat)
        if market_definition is None or market_definition.default_std_dev is None:
            logger.warning(
                "No MLB std_dev configured for player '%s' market '%s'",
                player,
                stat,
            )
            return np.nan, 0

        return market_definition.default_std_dev, MIN_SAMPLE_SIZE

    @classmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        raise ValueError("MLB result filling is not implemented yet")

    @classmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        return pd.DataFrame()


# ---------------------------------------------------------------------------
# NHL
# ---------------------------------------------------------------------------

NHL_MARKET_DEFINITIONS: tuple[MarketDefinition, ...] = (
    *build_market_definitions(
        ODDS_API_TO_NHL_STATS_MAP,
        alternate_stats_map=ODDS_API_TO_NHL_ALTERNATE_STATS_MAP,
        distribution_family=NHL_MARKET_DISTRIBUTIONS,
        default_std_devs=NHL_MARKET_STD_DEVS,
    ),
)


class NHLData(BaseSportData):
    stats_map = ODDS_API_TO_NHL_STATS_MAP
    market_definitions = NHL_MARKET_DEFINITIONS
    result_date_column = "game_date"
    result_sport_key_like = "%icehockey_nhl%"
    supports_result_filling = False

    def _load_stats(self) -> pd.DataFrame:
        columns = ["full_name"] + list(self.stats_map.values())
        return pd.DataFrame(columns=columns).set_index("full_name", drop=False)

    def _normalize_player_name(self, name: str) -> str:
        return name

    def get_std_dev(self, player: str, stat: str) -> tuple[float, int]:
        market_definition = self.get_market_definition(stat)
        if market_definition is None or market_definition.default_std_dev is None:
            logger.warning(
                "No NHL std_dev configured for player '%s' market '%s'",
                player,
                stat,
            )
            return np.nan, 0

        return market_definition.default_std_dev, MIN_SAMPLE_SIZE

    @classmethod
    def load_results_data(cls, seasons: list[int]) -> pd.DataFrame:
        raise ValueError("NHL result filling is not implemented yet")

    @classmethod
    def match_player_results(
        cls, stats_df: pd.DataFrame, player_name: str, game_date, date_column: str
    ) -> pd.DataFrame:
        return pd.DataFrame()
