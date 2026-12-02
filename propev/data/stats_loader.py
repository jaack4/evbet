"""
Functions that load raw player statistics for NFL and NBA from external sources
(nflreadpy, Kaggle) and return DataFrames suitable for result-filling.
"""

import logging

import nflreadpy as nfl
import pandas as pd
import kagglehub
from kagglehub import KaggleDatasetAdapter

logger = logging.getLogger(__name__)


def get_nba_data(seasons: list[int]) -> pd.DataFrame:
    """Load NBA player box-score data from Kaggle for the given seasons."""
    df = kagglehub.load_dataset(
        KaggleDatasetAdapter.PANDAS,
        "eoinamoore/historical-nba-data-and-player-box-scores",
        "PlayerStatistics.csv",
        pandas_kwargs={"low_memory": False},
    )
    df["gameDateTimeEst"] = pd.to_datetime(
        df["gameDateTimeEst"], format="ISO8601", utc=True, errors="coerce"
    )
    df["season_year"] = df["gameDateTimeEst"].dt.year
    df = df[df["season_year"].isin(seasons)]
    return df


def get_nfl_data(seasons: list[int]) -> pd.DataFrame:
    """Load NFL player stats + schedule from nflreadpy for the given seasons."""
    df = nfl.load_player_stats(seasons).to_pandas()
    schedule = nfl.load_schedules(seasons).to_pandas()

    schedule_home = schedule[
        ["season", "week", "game_type", "home_team", "away_team", "gameday"]
    ].copy()
    schedule_home = schedule_home.rename(
        columns={
            "home_team": "team",
            "away_team": "opponent_team",
            "game_type": "season_type",
        }
    )

    schedule_away = schedule[
        ["season", "week", "game_type", "away_team", "home_team", "gameday"]
    ].copy()
    schedule_away = schedule_away.rename(
        columns={
            "away_team": "team",
            "home_team": "opponent_team",
            "game_type": "season_type",
        }
    )

    schedule_combined = pd.concat([schedule_home, schedule_away], ignore_index=True)

    df = df.merge(
        schedule_combined,
        on=["season", "week", "season_type", "team", "opponent_team"],
        how="left",
    )
    return df
