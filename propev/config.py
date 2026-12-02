"""
Centralized configuration for the propEV application.
All constants, environment variables, and shared settings live here.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# API keys and database
# ---------------------------------------------------------------------------
ODDS_API_KEY = os.getenv("API_KEY")
APP_API_KEY = os.getenv("MY_API_KEY")
DATABASE_URL = os.getenv("DATABASE_URL")
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: list[str]) -> list[str]:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    values = [item.strip() for item in raw_value.split(",") if item.strip()]
    return values or default


def _env_int(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return int(raw_value.strip())


def _env_int_map(name: str, default: dict[str, int]) -> dict[str, int]:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default.copy()

    values = default.copy()
    for item in raw_value.split(","):
        if not item.strip():
            continue

        separator = ":" if ":" in item else "=" if "=" in item else None
        if separator is None:
            raise ValueError(f"{name} entries must use book:price or book=price")

        book, american_price = item.split(separator, 1)
        values[book.strip()] = int(american_price.strip())

    return values


def _american_to_decimal(american_price: int) -> float:
    if american_price > 0:
        return 1 + (american_price / 100)
    return 1 + (100 / abs(american_price))

# ---------------------------------------------------------------------------
# Sport identifiers
# ---------------------------------------------------------------------------
NFL_SPORT_KEY = "americanfootball_nfl"
NBA_SPORT_KEY = "basketball_nba"
NCAAB_SPORT_KEY = "basketball_ncaab"
WNBA_SPORT_KEY = "basketball_wnba"
MLB_SPORT_KEY = "baseball_mlb"
NHL_SPORT_KEY = "icehockey_nhl"

NFL_MARKETS = (
    "player_field_goals,player_pass_attempts,player_pass_completions,"
    "player_pass_interceptions,player_pass_tds,player_pass_yds,player_pats,"
    "player_receptions,player_reception_tds,player_reception_yds,"
    "player_rush_attempts,player_rush_yds,player_rush_tds,"
    "player_solo_tackles,player_assists"
)

NFL_ALTERNATE_MARKETS = (
    "player_field_goals_alternate,player_pass_attempts_alternate,"
    "player_pass_completions_alternate,player_pass_interceptions_alternate,"
    "player_pass_tds_alternate,player_pass_yds_alternate,player_pats_alternate,"
    "player_receptions_alternate,player_reception_tds_alternate,"
    "player_reception_yds_alternate,player_rush_attempts_alternate,"
    "player_rush_yds_alternate,player_rush_tds_alternate,"
    "player_solo_tackles_alternate,player_assists_alternate"
)

NBA_MARKETS = (
    "player_points,player_points_q1,player_rebounds,player_rebounds_q1,"
    "player_assists,player_assists_q1,player_threes,player_blocks,"
    "player_steals,player_blocks_steals,player_turnovers,"
    "player_points_rebounds_assists,player_points_rebounds,"
    "player_points_assists,player_rebounds_assists,player_field_goals,"
    "player_frees_made,player_frees_attempts,player_fantasy_points"
)

NBA_ALTERNATE_MARKETS = (
    "player_points_alternate,player_rebounds_alternate,player_assists_alternate,"
    "player_blocks_alternate,player_steals_alternate,player_turnovers_alternate,"
    "player_threes_alternate,player_points_assists_alternate,"
    "player_points_rebounds_alternate,player_rebounds_assists_alternate,"
    "player_points_rebounds_assists_alternate,player_fantasy_points_alternate"
)

NCAAB_MARKETS = NBA_MARKETS
NCAAB_ALTERNATE_MARKETS = NBA_ALTERNATE_MARKETS
WNBA_MARKETS = NBA_MARKETS
WNBA_ALTERNATE_MARKETS = NBA_ALTERNATE_MARKETS

MLB_MARKETS = (
    "batter_hits,batter_total_bases,batter_rbis,"
    "batter_runs_scored,batter_hits_runs_rbis,batter_singles,batter_doubles,"
    "batter_triples,batter_walks,batter_strikeouts,batter_stolen_bases,"
    "batter_fantasy_score,pitcher_strikeouts,pitcher_hits_allowed,"
    "pitcher_walks,pitcher_earned_runs,pitcher_outs"
)

MLB_ALTERNATE_MARKETS = (
    "batter_total_bases_alternate,batter_hits_alternate,"
    "batter_rbis_alternate,batter_walks_alternate,"
    "batter_strikeouts_alternate,batter_runs_scored_alternate,"
    "batter_singles_alternate,batter_doubles_alternate,batter_triples_alternate,"
    "batter_fantasy_score_alternate,pitcher_hits_allowed_alternate,"
    "pitcher_walks_alternate,pitcher_earned_runs_alternate,"
    "pitcher_strikeouts_alternate,pitcher_outs_alternate"
)

NHL_MARKETS = (
    "player_points,player_power_play_points,player_assists,"
    "player_blocked_shots,player_shots_on_goal,player_goals,"
    "player_total_saves"
)

NHL_ALTERNATE_MARKETS = (
    "player_points_alternate,player_assists_alternate,"
    "player_power_play_points_alternate,player_goals_alternate,"
    "player_shots_on_goal_alternate,player_blocked_shots_alternate,"
    "player_total_saves_alternate"
)

# ---------------------------------------------------------------------------
# Bookmakers
# ---------------------------------------------------------------------------
BETTING_BOOKS = _env_list(
    "BETTING_BOOKS",
    ["prizepicks", "underdog", "betr_us_dfs", "pick6", "bovada"],
)
SHARP_BOOKS = _env_list("SHARP_BOOKS", ["fanduel", "draftkings", "pinnacle"])
ALL_BOOKMAKERS = ",".join(BETTING_BOOKS + SHARP_BOOKS)
REGIONS = "us,us_dfs"
ODDS_FORMAT = "decimal"
FIXED_PRICE_BOOKS = _env_list(
    "FIXED_PRICE_BOOKS",
    ["prizepicks", "underdog", "betr_us_dfs", "pick6"],
)
FIXED_BETTING_PRICE_AMERICAN = _env_int("FIXED_BETTING_PRICE_AMERICAN", -119)
DEFAULT_FIXED_BETTING_PRICES_AMERICAN = {
    book: FIXED_BETTING_PRICE_AMERICAN for book in FIXED_PRICE_BOOKS
}
if "underdog" in DEFAULT_FIXED_BETTING_PRICES_AMERICAN:
    DEFAULT_FIXED_BETTING_PRICES_AMERICAN["underdog"] = -115
FIXED_BETTING_PRICES_AMERICAN = _env_int_map(
    "FIXED_BETTING_PRICES_AMERICAN",
    DEFAULT_FIXED_BETTING_PRICES_AMERICAN,
)
FIXED_BETTING_PRICE_DECIMAL = _american_to_decimal(FIXED_BETTING_PRICE_AMERICAN)
FIXED_BETTING_PRICES_DECIMAL = {
    book: _american_to_decimal(price)
    for book, price in FIXED_BETTING_PRICES_AMERICAN.items()
}

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
EV_THRESHOLD = -5  # used by scheduler when finding bets
MIN_SAMPLE_SIZE = 2

# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------
UPDATE_INTERVAL_MINUTES = int(os.getenv("UPDATE_INTERVAL_MINUTES", "15"))
RESULTS_UPDATE_INTERVAL_MINUTES = int(os.getenv("RESULTS_UPDATE_INTERVAL_MINUTES", "60"))
STATS_UPDATE_INTERVAL_MINUTES = int(os.getenv("STATS_UPDATE_INTERVAL_MINUTES", "1440"))  # default: once a day
NBA_STATS_CHUNK_SIZE = int(os.getenv("NBA_STATS_CHUNK_SIZE", "50000"))
DB_INSERT_BATCH_SIZE = int(os.getenv("DB_INSERT_BATCH_SIZE", "25000"))
INCLUDE_ALTERNATE_MARKETS = _env_flag("INCLUDE_ALTERNATE_MARKETS")

NFL_DAYS_AHEAD = 9
NBA_DAYS_AHEAD = 4
NCAAB_DAYS_AHEAD = NBA_DAYS_AHEAD
WNBA_DAYS_AHEAD = NBA_DAYS_AHEAD
MLB_DAYS_AHEAD = 3
NHL_DAYS_AHEAD = 4

# ---------------------------------------------------------------------------
# Stats column mappings (Odds API market -> database column name)
# ---------------------------------------------------------------------------
ODDS_API_TO_NFL_STATS_MAP = {
    "player_field_goals": "fg_made",
    "player_pass_attempts": "attempts",
    "player_pass_completions": "completions",
    "player_pass_interceptions": "passing_interceptions",
    "player_pass_tds": "passing_tds",
    "player_pass_yds": "passing_yards",
    "player_pats": "pat_made",
    "player_receptions": "receptions",
    "player_reception_tds": "receiving_tds",
    "player_reception_yds": "receiving_yards",
    "player_rush_attempts": "carries",
    "player_rush_yds": "rushing_yards",
    "player_rush_tds": "rushing_tds",
    "player_solo_tackles": "def_tackles_solo",
    "player_assists": "def_tackle_assists",
}

ODDS_API_TO_NFL_ALTERNATE_STATS_MAP = {
    "player_field_goals_alternate": "fg_made",
    "player_pass_attempts_alternate": "attempts",
    "player_pass_completions_alternate": "completions",
    "player_pass_interceptions_alternate": "passing_interceptions",
    "player_pass_tds_alternate": "passing_tds",
    "player_pass_yds_alternate": "passing_yards",
    "player_pats_alternate": "pat_made",
    "player_receptions_alternate": "receptions",
    "player_reception_tds_alternate": "receiving_tds",
    "player_reception_yds_alternate": "receiving_yards",
    "player_rush_attempts_alternate": "carries",
    "player_rush_yds_alternate": "rushing_yards",
    "player_rush_tds_alternate": "rushing_tds",
    "player_solo_tackles_alternate": "def_tackles_solo",
    "player_assists_alternate": "def_tackle_assists",
}

ODDS_API_TO_NBA_STATS_MAP = {
    "player_points": "points",
    "player_points_q1": None,
    "player_rebounds": "reboundsTotal",
    "player_rebounds_q1": None,
    "player_assists": "assists",
    "player_assists_q1": None,
    "player_threes": "threePointersMade",
    "player_blocks": "blocks",
    "player_steals": "steals",
    "player_blocks_steals": "blocks_steals",
    "player_turnovers": "turnovers",
    "player_points_rebounds_assists": "points_rebounds_assists",
    "player_points_rebounds": "points_rebounds",
    "player_points_assists": "points_assists",
    "player_rebounds_assists": "rebounds_assists",
    "player_field_goals": "fieldGoalsMade",
    "player_frees_made": "freeThrowsMade",
    "player_frees_attempts": "freeThrowsAttempted",
    "player_fantasy_points": "fantasy_points",
}

ODDS_API_TO_NBA_ALTERNATE_STATS_MAP = {
    "player_points_alternate": "points",
    "player_rebounds_alternate": "reboundsTotal",
    "player_assists_alternate": "assists",
    "player_blocks_alternate": "blocks",
    "player_steals_alternate": "steals",
    "player_turnovers_alternate": "turnovers",
    "player_threes_alternate": "threePointersMade",
    "player_points_assists_alternate": "points_assists",
    "player_points_rebounds_alternate": "points_rebounds",
    "player_rebounds_assists_alternate": "rebounds_assists",
    "player_points_rebounds_assists_alternate": "points_rebounds_assists",
    "player_fantasy_points_alternate": "fantasy_points",
}

ODDS_API_TO_MLB_STATS_MAP = {
    "batter_hits": "hits",
    "batter_total_bases": "total_bases",
    "batter_rbis": "rbis",
    "batter_runs_scored": "runs_scored",
    "batter_hits_runs_rbis": "hits_runs_rbis",
    "batter_singles": "singles",
    "batter_doubles": "doubles",
    "batter_triples": "triples",
    "batter_walks": "walks",
    "batter_strikeouts": "strikeouts",
    "batter_stolen_bases": "stolen_bases",
    "batter_fantasy_score": "batter_fantasy_score",
    "pitcher_strikeouts": "pitcher_strikeouts",
    "pitcher_hits_allowed": "hits_allowed",
    "pitcher_walks": "pitcher_walks",
    "pitcher_earned_runs": "earned_runs",
    "pitcher_outs": "pitcher_outs",
}

ODDS_API_TO_MLB_ALTERNATE_STATS_MAP = {
    "batter_total_bases_alternate": "total_bases",
    "batter_hits_alternate": "hits",
    "batter_rbis_alternate": "rbis",
    "batter_walks_alternate": "walks",
    "batter_strikeouts_alternate": "strikeouts",
    "batter_runs_scored_alternate": "runs_scored",
    "batter_singles_alternate": "singles",
    "batter_doubles_alternate": "doubles",
    "batter_triples_alternate": "triples",
    "batter_fantasy_score_alternate": "batter_fantasy_score",
    "pitcher_hits_allowed_alternate": "hits_allowed",
    "pitcher_walks_alternate": "pitcher_walks",
    "pitcher_earned_runs_alternate": "earned_runs",
    "pitcher_strikeouts_alternate": "pitcher_strikeouts",
    "pitcher_outs_alternate": "pitcher_outs",
}

ODDS_API_TO_NHL_STATS_MAP = {
    "player_points": "points",
    "player_power_play_points": "power_play_points",
    "player_assists": "assists",
    "player_blocked_shots": "blocked_shots",
    "player_shots_on_goal": "shots_on_goal",
    "player_goals": "goals",
    "player_total_saves": "total_saves",
}

ODDS_API_TO_NHL_ALTERNATE_STATS_MAP = {
    "player_points_alternate": "points",
    "player_assists_alternate": "assists",
    "player_power_play_points_alternate": "power_play_points",
    "player_goals_alternate": "goals",
    "player_shots_on_goal_alternate": "shots_on_goal",
    "player_blocked_shots_alternate": "blocked_shots",
    "player_total_saves_alternate": "total_saves",
}

# Hardcoded NBA league-wide fallback std dev by market. These are used only
# when a specific player has no usable historical row in nba_player_stats.
NBA_LEAGUE_STD_DEV_FALLBACKS = {
    "player_points": 8.8,
    "player_points_q1": 3.8,
    "player_rebounds": 3.4897,
    "player_rebounds_q1": 1.6,
    "player_assists": 2.4208,
    "player_assists_q1": 1.2,
    "player_threes": 1.2886,
    "player_blocks": 0.7734,
    "player_steals": 0.9162,
    "player_blocks_steals": 1.2,
    "player_turnovers": 1.3521,
    "player_points_rebounds_assists": 10.5,
    "player_points_rebounds": 9.5,
    "player_points_assists": 9.3,
    "player_rebounds_assists": 4.5,
    "player_field_goals": 3.5,
    "player_frees_made": 2.5,
    "player_frees_attempts": 3.0,
    "player_fantasy_points": 12.0,
}

# WNBA currently has no dedicated player-game stats ingestion in this repo.
# These fallbacks are WNBA-specific league-level estimates, scaled from the NBA
# fallback shape for 40-minute games, lower team totals, and lower possession
# volume while preserving the observed relative volatility between markets.
WNBA_LEAGUE_STD_DEV_FALLBACKS = {
    "player_points": 6.7,
    "player_points_q1": 2.9,
    "player_rebounds": 3.0,
    "player_rebounds_q1": 1.35,
    "player_assists": 2.1,
    "player_assists_q1": 0.95,
    "player_threes": 1.15,
    "player_blocks": 0.70,
    "player_steals": 0.85,
    "player_blocks_steals": 1.10,
    "player_turnovers": 1.20,
    "player_points_rebounds_assists": 8.7,
    "player_points_rebounds": 7.8,
    "player_points_assists": 7.6,
    "player_rebounds_assists": 3.9,
    "player_field_goals": 2.75,
    "player_frees_made": 2.05,
    "player_frees_attempts": 2.45,
    "player_fantasy_points": 10.2,
}

MLB_MARKET_STD_DEVS = {
    "batter_hits": 0.95,
    "batter_total_bases": 1.45,
    "batter_rbis": 0.90,
    "batter_runs_scored": 0.85,
    "batter_hits_runs_rbis": 1.60,
    "batter_singles": 0.85,
    "batter_doubles": 0.40,
    "batter_triples": 0.15,
    "batter_walks": 0.60,
    "batter_strikeouts": 0.90,
    "batter_stolen_bases": 0.25,
    "batter_fantasy_score": 4.50,
    "pitcher_strikeouts": 2.00,
    "pitcher_hits_allowed": 1.80,
    "pitcher_walks": 1.10,
    "pitcher_earned_runs": 1.30,
    "pitcher_outs": 3.80,
}

# NHL does not currently have a dedicated stats table in this repository, so
# these league-level defaults keep the EV model active until live player-game
# ingestion is added.
NHL_MARKET_STD_DEVS = {
    "player_points": 1.05,
    "player_power_play_points": 0.45,
    "player_assists": 0.75,
    "player_blocked_shots": 1.45,
    "player_shots_on_goal": 1.75,
    "player_goals": 0.65,
    "player_total_saves": 5.00,
}

# Fixed distribution family for each MLB market. This keeps the live model
# behavior explicit and stable instead of switching families at runtime.
MLB_MARKET_DISTRIBUTIONS = {
    "batter_hits": "poisson",
    "batter_total_bases": "negative_binomial",
    "batter_rbis": "poisson",
    "batter_runs_scored": "poisson",
    "batter_hits_runs_rbis": "negative_binomial",
    "batter_singles": "poisson",
    "batter_doubles": "poisson",
    "batter_triples": "poisson",
    "batter_walks": "poisson",
    "batter_strikeouts": "poisson",
    "batter_stolen_bases": "poisson",
    "batter_fantasy_score": "negative_binomial",
    "pitcher_strikeouts": "poisson",
    "pitcher_hits_allowed": "poisson",
    "pitcher_walks": "poisson",
    "pitcher_earned_runs": "poisson",
    "pitcher_outs": "negative_binomial",
}

NHL_MARKET_DISTRIBUTIONS = {
    "player_points": "poisson",
    "player_power_play_points": "poisson",
    "player_assists": "poisson",
    "player_blocked_shots": "poisson",
    "player_shots_on_goal": "negative_binomial",
    "player_goals": "poisson",
    "player_total_saves": "normal",
}

# NFL player name normalization (Odds API name -> stats DB name)
NFL_PLAYER_NAME_MAP = {
    "Chris Godwin": "Chris Godwin Jr.",
    "David Sills V": "David Sills",
    "Michael Pittman Jr.": "Michael Pittman",
    "AJ Brown": "A.J. Brown",
    "Brian Robinson Jr.": "Brian Robinson",
    "Brian Thomas Jr": "Brian Thomas Jr.",
    "Travis Etienne Jr.": "Travis Etienne",
}
