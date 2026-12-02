"""
Utilities for updating player stats in PostgreSQL with the latest data
from Kaggle (NBA) and nflreadpy (NFL).
"""

import gc
import io
import logging
from datetime import datetime

import pandas as pd
import nflreadpy as nfl
import kagglehub
import polars as pl

from propev.config import DATABASE_URL, DB_INSERT_BATCH_SIZE, NBA_STATS_CHUNK_SIZE

logger = logging.getLogger(__name__)


# -- Column lists (must match schema.sql table definitions) ----------------

NBA_DB_COLUMNS = [
    '"firstName"', '"lastName"', '"personId"', '"gameId"', '"gameDate"',
    '"playerteamCity"', '"playerteamName"', '"opponentteamCity"', '"opponentteamName"',
    '"gameType"', '"gameLabel"', '"gameSubLabel"', '"seriesGameNumber"',
    'win', 'home', '"numMinutes"',
    'points', 'assists', 'blocks', 'steals',
    '"fieldGoalsAttempted"', '"fieldGoalsMade"', '"fieldGoalsPercentage"',
    '"threePointersAttempted"', '"threePointersMade"', '"threePointersPercentage"',
    '"freeThrowsAttempted"', '"freeThrowsMade"', '"freeThrowsPercentage"',
    '"reboundsDefensive"', '"reboundsOffensive"', '"reboundsTotal"',
    '"foulsPersonal"', 'turnovers', '"plusMinusPoints"',
]

NBA_DF_COLUMNS = [
    "firstName", "lastName", "personId", "gameId", "gameDate",
    "playerteamCity", "playerteamName", "opponentteamCity", "opponentteamName",
    "gameType", "gameLabel", "gameSubLabel", "seriesGameNumber",
    "win", "home", "numMinutes",
    "points", "assists", "blocks", "steals",
    "fieldGoalsAttempted", "fieldGoalsMade", "fieldGoalsPercentage",
    "threePointersAttempted", "threePointersMade", "threePointersPercentage",
    "freeThrowsAttempted", "freeThrowsMade", "freeThrowsPercentage",
    "reboundsDefensive", "reboundsOffensive", "reboundsTotal",
    "foulsPersonal", "turnovers", "plusMinusPoints",
]

NFL_DB_COLUMNS = [
    'player_id', 'player_name', 'player_display_name', 'position', 'position_group',
    'headshot_url', 'season', 'week', 'season_type', 'team', 'opponent_team', 'gameday',
    'completions', 'attempts', 'passing_yards', 'passing_tds', 'passing_interceptions',
    'sacks_suffered', 'sack_yards_lost', 'sack_fumbles', 'sack_fumbles_lost',
    'passing_air_yards', 'passing_yards_after_catch', 'passing_first_downs',
    'passing_epa', 'passing_cpoe', 'passing_2pt_conversions', 'pacr',
    'carries', 'rushing_yards', 'rushing_tds', 'rushing_fumbles', 'rushing_fumbles_lost',
    'rushing_first_downs', 'rushing_epa', 'rushing_2pt_conversions',
    'receptions', 'targets', 'receiving_yards', 'receiving_tds',
    'receiving_fumbles', 'receiving_fumbles_lost', 'receiving_air_yards',
    'receiving_yards_after_catch', 'receiving_first_downs', 'receiving_epa',
    'receiving_2pt_conversions', 'racr', 'target_share', 'air_yards_share', 'wopr',
    'special_teams_tds',
    'def_tackles_solo', 'def_tackles_with_assist', 'def_tackle_assists',
    'def_tackles_for_loss', 'def_tackles_for_loss_yards',
    'def_fumbles_forced', 'def_sacks', 'def_sack_yards', 'def_qb_hits',
    'def_interceptions', 'def_interception_yards', 'def_pass_defended',
    'def_tds', 'def_fumbles', 'def_safeties',
    'misc_yards', 'fumble_recovery_own', 'fumble_recovery_yards_own',
    'fumble_recovery_opp', 'fumble_recovery_yards_opp', 'fumble_recovery_tds',
    'penalties', 'penalty_yards',
    'punt_returns', 'punt_return_yards', 'kickoff_returns', 'kickoff_return_yards',
    'fg_made', 'fg_att', 'fg_missed', 'fg_blocked', 'fg_long', 'fg_pct',
    'fg_made_0_19', 'fg_made_20_29', 'fg_made_30_39', 'fg_made_40_49',
    'fg_made_50_59', 'fg_made_60_',
    'fg_missed_0_19', 'fg_missed_20_29', 'fg_missed_30_39', 'fg_missed_40_49',
    'fg_missed_50_59', 'fg_missed_60_',
    'fg_made_list', 'fg_missed_list', 'fg_blocked_list',
    'fg_made_distance', 'fg_missed_distance', 'fg_blocked_distance',
    'pat_made', 'pat_att', 'pat_missed', 'pat_blocked', 'pat_pct',
    'gwfg_made', 'gwfg_att', 'gwfg_missed', 'gwfg_blocked', 'gwfg_distance',
    'fantasy_points', 'fantasy_points_ppr',
]


def _bulk_insert(
    conn,
    df: pd.DataFrame,
    table: str,
    db_columns: list[str],
    batch_size: int = DB_INSERT_BATCH_SIZE,
):
    """
    Bulk-insert a DataFrame into a table using COPY into a temp table,
    then INSERT ... ON CONFLICT DO NOTHING to skip any duplicates.
    """
    df_col_names = [c.strip('"') for c in db_columns]
    df = df[df_col_names]

    col_list = ", ".join(db_columns)
    tmp = f"_tmp_{table}"

    with conn.cursor() as cur:
        cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE {table} INCLUDING DEFAULTS) ON COMMIT DROP")
        for start in range(0, len(df), batch_size):
            batch_df = df.iloc[start : start + batch_size]
            buf = io.StringIO()
            batch_df.to_csv(buf, index=False, header=False, na_rep="")
            buf.seek(0)
            cur.copy_expert(
                f"COPY {tmp} ({col_list}) FROM STDIN WITH (FORMAT CSV, NULL '')",
                buf,
            )
            cur.execute(
                f"INSERT INTO {table} ({col_list}) "
                f"SELECT {col_list} FROM {tmp} ON CONFLICT DO NOTHING"
            )
            cur.execute(f"TRUNCATE {tmp}")
    conn.commit()


def update_nba_stats() -> int:
    """
    Update nba_player_stats with the most recent data from Kaggle.
    Returns number of new records added.
    """
    import psycopg2

    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT MAX("gameDate") FROM nba_player_stats')
            row = cur.fetchone()
            latest_date = row[0] if row else None

        logger.info("Latest NBA date in database: %s", latest_date)

        logger.info("Downloading latest NBA data from Kaggle...")
        csv_path = kagglehub.dataset_download(
            "eoinamoore/historical-nba-data-and-player-box-scores",
            "PlayerStatistics.csv",
        )

        if latest_date is not None:
            latest_ts = pd.Timestamp(latest_date)
            if latest_ts.tzinfo is None:
                latest_ts = latest_ts.tz_localize("UTC")
            else:
                latest_ts = latest_ts.tz_convert("UTC")
        else:
            latest_ts = None

        csv_columns = [
            "gameDateTimeEst" if column == "gameDate" else column
            for column in NBA_DF_COLUMNS
        ]

        total_added = 0
        min_game_date = None
        max_game_date = None

        for chunk_number, chunk in enumerate(
            pd.read_csv(
                csv_path,
                usecols=csv_columns,
                low_memory=False,
                chunksize=NBA_STATS_CHUNK_SIZE,
            ),
            start=1,
        ):
            chunk = chunk.rename(columns={"gameDateTimeEst": "gameDate"})
            chunk["gameDate"] = pd.to_datetime(
                chunk["gameDate"], format="ISO8601", utc=True, errors="coerce"
            )

            if latest_ts is not None:
                new_games = chunk[chunk["gameDate"] > latest_ts]
            else:
                new_games = chunk

            if new_games.empty:
                del chunk, new_games
                continue

            insert_df = new_games[NBA_DF_COLUMNS].copy()
            for col in ("personId", "gameId"):
                insert_df[col] = insert_df[col].astype("Int64")
            insert_df = insert_df.drop_duplicates(subset=["personId", "gameId"])

            if insert_df.empty:
                del chunk, new_games, insert_df
                continue

            _bulk_insert(conn, insert_df, "nba_player_stats", NBA_DB_COLUMNS)

            chunk_min = insert_df["gameDate"].min()
            chunk_max = insert_df["gameDate"].max()
            min_game_date = (
                chunk_min if min_game_date is None else min(min_game_date, chunk_min)
            )
            max_game_date = (
                chunk_max if max_game_date is None else max(max_game_date, chunk_max)
            )
            total_added += len(insert_df)

            logger.info(
                "Processed NBA chunk %d: +%d candidate rows",
                chunk_number,
                len(insert_df),
            )

            del chunk, new_games, insert_df
            gc.collect()

        if total_added == 0:
            logger.info("No new NBA games to add. Database is up to date!")
            return 0

        logger.info(
            "Found %d new NBA records (%s to %s)",
            total_added,
            min_game_date,
            max_game_date,
        )
        logger.info("NBA stats updated: +%d records", total_added)
        return total_added
    finally:
        conn.close()


def update_nfl_stats() -> int:
    """
    Update nfl_player_stats with the most recent data from nflreadpy.
    Returns number of new records added.
    """
    import psycopg2

    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT MAX(season) FROM nfl_player_stats")
            row = cur.fetchone()
            latest_season = row[0] if row and row[0] is not None else 0

            if latest_season > 0:
                cur.execute(
                    "SELECT MAX(week) FROM nfl_player_stats WHERE season = %s",
                    (latest_season,),
                )
                row = cur.fetchone()
                latest_week = row[0] if row and row[0] is not None else 0
            else:
                latest_week = 0

        logger.info("Latest NFL data: Season %d, Week %d", latest_season, latest_week)

        season_year = datetime.utcnow().year
        current_season = season_year if datetime.utcnow().month >= 8 else season_year - 1
        seasons_to_fetch = sorted({current_season, latest_season} - {0})
        logger.info("Fetching data for seasons: %s", seasons_to_fetch)

        df_columns = [c.strip('"') for c in NFL_DB_COLUMNS]
        player_columns = [column for column in df_columns if column != "gameday"]

        player_stats = nfl.load_player_stats(seasons_to_fetch)
        player_stats = player_stats.select(
            [column for column in player_columns if column in player_stats.columns]
        )
        new_games = player_stats.filter(
            (pl.col("season") > latest_season)
            | (
                (pl.col("season") == latest_season)
                & (pl.col("week") > latest_week)
            )
        )

        if new_games.height == 0:
            logger.info("No new NFL games to add. Database is up to date!")
            return 0

        schedule = nfl.load_schedules(seasons_to_fetch).select(
            ["season", "week", "game_type", "home_team", "away_team", "gameday"]
        )

        # Duplicate schedule rows for home/away so each player stat row can join on team/opponent.
        sched_home = schedule.rename(
            {
                "game_type": "season_type",
                "home_team": "team",
                "away_team": "opponent_team",
            }
        )
        sched_away = schedule.rename(
            {
                "game_type": "season_type",
                "away_team": "team",
                "home_team": "opponent_team",
            }
        )
        sched_combined = pl.concat([sched_home, sched_away], rechunk=False)

        new_games = new_games.join(
            sched_combined,
            on=["season", "week", "season_type", "team", "opponent_team"],
            how="left",
        ).with_columns(
            pl.col("gameday").cast(pl.Date, strict=False).dt.strftime("%Y-%m-%d")
        )

        logger.info("Found %d new NFL records", new_games.height)

        # Ensure DataFrame columns match the DB column order
        insert_df = new_games.select(
            [column for column in df_columns if column in new_games.columns]
        ).to_pandas()
        insert_df = insert_df.reindex(columns=df_columns)
        insert_df = insert_df.dropna(subset=["player_id"])
        _bulk_insert(conn, insert_df, "nfl_player_stats", NFL_DB_COLUMNS)

        added_count = len(insert_df)
        logger.info("NFL stats updated: +%d records", added_count)

        del schedule, sched_home, sched_away, sched_combined, player_stats, new_games, insert_df
        gc.collect()

        return added_count
    finally:
        conn.close()
