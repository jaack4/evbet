# Architecture

## Overview

propEV is a positive expected value (EV) sports betting tool. It fetches odds from The Odds API, computes true probabilities using sharp-book lines and historical player statistics, identifies +EV bets on DFS platforms, and stores them in PostgreSQL. A FastAPI server exposes the data via REST endpoints.

Supported sports: **NFL**, **NBA**, **NCAAB**, **WNBA**, **MLB**, and **NHL**.

Sport orchestration is registry-driven via `propev/sports/registry.py`, which is
the canonical place to register supported sports.

---

## Directory Structure

```
evbet/
  propev/                              # Core Python package
    __init__.py
    config.py                          # All constants, env vars, mappings
    logging_config.py                  # setup_logging() helper
    models/
      __init__.py                      # Re-exports Game and sport data adapters
      game.py                          # Game class -- EV calculation engine
      sport_data.py                    # BaseSportData ABC and sport-specific adapters
    data/
      __init__.py
      odds_api.py                      # The Odds API client (get_events, get_game)
      stats_loader.py                  # Load historical stats (nflreadpy, Kaggle)
      stats_updater.py                 # Pull latest player stats into PostgreSQL
    db/
      __init__.py                      # Re-exports Database
      database.py                      # PostgreSQL Database class
      init_db.py                       # One-time schema initialization
    sports/
      __init__.py
      registry.py                      # SportSpec registry for supported sports
    services/
      __init__.py
      bet_finder.py                    # Orchestrates fetching + computing + storing EV bets
      result_filler.py                 # Fills win/loss results from actual game stats

  scripts/                             # Entry-point scripts (runnable)
    scheduler.py                       # Continuous EV bet updater
    results_scheduler.py               # Continuous bet results updater
    api.py                             # FastAPI REST server
    stats_report.py                    # CLI: display betting performance stats
    query_bets.py                      # CLI: show active EV bets
    update_stats.py                    # CLI: refresh player stats tables
    refill_bets.py                     # CLI: reset + refill bet results
    remove_invalid_bets.py             # CLI: remove post-game bets

  research/                            # Standalone analysis scripts
    model_tester.py                    # Test EV models against settled outcomes
    bets_sim.py                        # Monte Carlo slip simulator
    backtest_simulation.py             # Bankroll simulation for pick'em slips

  docs/
    ARCHITECTURE.md                    # This file
    API.md                             # REST API endpoint reference

  schema.sql                           # PostgreSQL schema
  requirements.txt                     # Python dependencies
  Procfile                             # worker: python scripts/scheduler.py
  .env.example                         # Environment variable template
```

---

## Configuration (`propev/config.py`)

Shared environment settings and low-level constants live here. Supported sport
registration now flows through `propev/sports/registry.py`.

| Constant                        | Type       | Description                                            |
|---------------------------------|------------|--------------------------------------------------------|
| `ODDS_API_KEY`                  | `str`      | The Odds API key (env: `API_KEY`)                      |
| `APP_API_KEY`                   | `str`      | Internal API key for FastAPI (env: `MY_API_KEY`)       |
| `DATABASE_URL`                  | `str`      | PostgreSQL connection string (env: `DATABASE_URL`)     |
| `ALLOWED_ORIGINS`               | `list`     | CORS origins (env: `ALLOWED_ORIGINS`)                  |
| `NFL_SPORT_KEY`                 | `str`      | `"americanfootball_nfl"`                               |
| `NBA_SPORT_KEY`                 | `str`      | `"basketball_nba"`                                     |
| `NCAAB_SPORT_KEY`               | `str`      | `"basketball_ncaab"`                                   |
| `WNBA_SPORT_KEY`                | `str`      | `"basketball_wnba"`                                    |
| `MLB_SPORT_KEY`                 | `str`      | `"baseball_mlb"`                                       |
| `NHL_SPORT_KEY`                 | `str`      | `"icehockey_nhl"`                                      |
| `NFL_MARKETS`                   | `str`      | Comma-separated NFL prop markets                       |
| `NBA_MARKETS`                   | `str`      | Comma-separated NBA prop markets                       |
| `WNBA_MARKETS`                  | `str`      | Comma-separated WNBA prop markets                      |
| `MLB_MARKETS`                   | `str`      | Comma-separated MLB prop markets                       |
| `NHL_MARKETS`                   | `str`      | Comma-separated NHL prop markets                       |
| `BETTING_BOOKS`                 | `list`     | From `BETTING_BOOKS` env var, falling back to `["prizepicks", "underdog", "betr_us_dfs", "pick6", "bovada"]` |
| `SHARP_BOOKS`                   | `list`     | From `SHARP_BOOKS` env var, falling back to `["fanduel", "draftkings", "pinnacle"]` |
| `ALL_BOOKMAKERS`                | `str`      | Comma-joined betting + sharp books                     |
| `REGIONS`                       | `str`      | `"us,us_dfs"`                                          |
| `ODDS_FORMAT`                   | `str`      | `"decimal"`                                            |
| `FIXED_PRICE_BOOKS`             | `list`     | From `FIXED_PRICE_BOOKS` env var, falling back to `["prizepicks", "underdog", "betr_us_dfs", "pick6"]` |
| `FIXED_BETTING_PRICE_AMERICAN`  | `int`      | Default American odds for fixed-price books, falling back to `-119` |
| `FIXED_BETTING_PRICES_AMERICAN` | `dict`     | Optional per-book American odds overrides from `FIXED_BETTING_PRICES_AMERICAN`; Underdog defaults to `-115`, and other fixed-price books default to `FIXED_BETTING_PRICE_AMERICAN` |
| `EV_THRESHOLD`                  | `float`    | Min EV% to store a bet (`-5`)                          |
| `MIN_SAMPLE_SIZE`               | `int`      | Minimum games required (`2`)                           |
| `UPDATE_INTERVAL_MINUTES`       | `int`      | Scheduler interval (env, default `15`)                 |
| `RESULTS_UPDATE_INTERVAL_MINUTES` | `int`    | Results scheduler interval (env, default `60`)         |
| `INCLUDE_ALTERNATE_MARKETS`     | `bool`     | Include `_alternate` prop markets in scheduler odds requests (env, default `false`) |
| `NFL_DAYS_AHEAD`                | `int`      | NFL registry input: how far ahead to fetch games (`9`) |
| `NBA_DAYS_AHEAD`                | `int`      | NBA registry input: how far ahead to fetch games (`4`) |
| `WNBA_DAYS_AHEAD`               | `int`      | WNBA registry input: how far ahead to fetch games (`4`) |
| `MAX_STATS_FILE_SIZE_KB`        | `int`      | Max CSV size before trimming (`100_000`)               |
| `ODDS_API_TO_NFL_STATS_MAP`     | `dict`     | Maps Odds API market names to NFL CSV columns          |
| `ODDS_API_TO_NFL_ALTERNATE_STATS_MAP` | `dict` | Explicit NFL alternate market keys mapped to NFL CSV columns |
| `ODDS_API_TO_NBA_STATS_MAP`     | `dict`     | Maps Odds API market names to NBA CSV columns          |
| `ODDS_API_TO_NBA_ALTERNATE_STATS_MAP` | `dict` | Explicit NBA/NCAAB/WNBA alternate market keys mapped to stats columns |
| `ODDS_API_TO_MLB_ALTERNATE_STATS_MAP` | `dict` | Explicit MLB alternate market keys mapped to stat columns |
| `ODDS_API_TO_NHL_STATS_MAP`     | `dict`     | Maps NHL Odds API market names to model stat keys      |
| `ODDS_API_TO_NHL_ALTERNATE_STATS_MAP` | `dict` | Explicit NHL alternate market keys mapped to stat keys |
| `NFL_PLAYER_NAME_MAP`           | `dict`     | Normalizes player names (Odds API -> stats CSV)        |

## Sport Registry (`propev/sports/registry.py`)

The sport registry is the main extension point for new sports. Each registered
`SportSpec` defines:

- `slug`
- `sport_key`
- `sport_title`
- `base_markets`
- `alternate_markets`
- `days_ahead`
- `sport_data_class`
- `stats_updater`
- `default_result_seasons_factory`

Most orchestration code now loops over registry entries instead of branching on
hardcoded sport strings.

Scheduler odds-request market strings come directly from explicit lists in
`propev/config.py`, such as `NBA_MARKETS`, `NBA_ALTERNATE_MARKETS`,
`WNBA_MARKETS`, `WNBA_ALTERNATE_MARKETS`, `MLB_MARKETS`, `MLB_ALTERNATE_MARKETS`, `NHL_MARKETS`, and
`NHL_ALTERNATE_MARKETS`. The scheduler appends the alternate list only when
`INCLUDE_ALTERNATE_MARKETS` is enabled. Separately, market definitions map those
same keys to stats, distribution families, and fallback standard deviations for
EV calculation and result grading.

---

## Module Public API

### `propev.models.game.Game`

The core EV calculation engine. One instance per sporting event.

```
Game(id, sport_key, sport_title, commence_time, home_team, away_team,
     bookmakers, markets, bookmaker_keys, sport_data=None)
```

| Method | Returns | Description |
|--------|---------|-------------|
| `find_plus_ev(betting_books, sharp_books, threshold)` | `pd.DataFrame` | Identifies +EV bets. Returns columns: `bookmaker`, `market`, `player`, `outcome`, `betting_line`, `sharp_mean`, `implied_means`, `std_dev`, `sample_size`, `mean_diff`, `ev_percent`, `price`, `true_prob`, `home_team`, `away_team`, `commence_time` |

Internal pipeline: devig odds -> calculate sharp means from sharp-book lines -> normalize configured fixed-price books by bookmaker while leaving variable-price books such as Bovada unchanged -> derive true probabilities using the configured market model -> compute EV% using the betting-book price -> filter by threshold and sample size.

### `propev.models.sport_data.BaseSportData` (ABC)

Abstract base class for sport-specific player stats. Subclassed by the registered
sport data adapters.

| Method | Returns | Description |
|--------|---------|-------------|
| `get_stats_for_all_games(player, stat)` | `(np.ndarray, int)` | All historical values + sample size |
| `get_std_dev(player, stat)` | `(float, int)` | Standard deviation + sample size (cached) |
| `get_mean(player, stat)` | `(float, int)` | Mean + sample size |
| `find_ev_all_games(betting_books, sharp_books, threshold)` | `pd.DataFrame` | Run `find_plus_ev` across all stored games |
| `plot_stats_distribution(player, stat, bins)` | `None` | Histogram of a player's stat values |
| `plot_all_stats_distribution(stat, bins)` | `None` | Histogram of all non-zero values for a stat |

Subclass differences:

| | `NFLData` | `NBAData` |
|---|-----------|-----------|
| Default CSV | `stats/nfl_stats.csv` | `stats/nba_stats.csv` |
| Index column | `player_display_name` | `firstName + lastName` |
| Name normalization | Uses `NFL_PLAYER_NAME_MAP` | Identity (no mapping needed) |
| Stats map | `ODDS_API_TO_NFL_STATS_MAP` | `ODDS_API_TO_NBA_STATS_MAP` |

### `propev.db.database.Database`

Context manager wrapping a psycopg2 connection.

| Method | Returns | Description |
|--------|---------|-------------|
| `insert_game(game_data)` | `None` | Upsert a game record |
| `deactivate_all_bets()` | `None` | Mark all active bets inactive |
| `deactivate_bets_for_sport(sport_title)` | `None` | Deactivate bets for one sport |
| `deactivate_old_bets(hours=24)` | `None` | Deactivate bets older than N hours |
| `deactivate_commenced_bets()` | `None` | Deactivate bets for started games |
| `insert_ev_bets(ev_bets_df, game_id)` | `None` | Insert DataFrame of EV bets (upsert) |
| `get_active_ev_bets(limit=400)` | `list[dict]` | Active bets sorted by EV% desc |
| `get_bet_statistics()` | `dict` | Aggregate stats (total, active, avg EV, etc.) |
| `get_win_loss_stats(sport_title, min_ev, min_mean_diff)` | `dict` | Win/loss/rate for a sport |
| `get_win_loss_by_bookmaker(sport_title, ...)` | `list[dict]` | Stats grouped by bookmaker |
| `get_win_loss_by_market(sport_title, ...)` | `list[dict]` | Stats grouped by market type |
| `remove_invalid_bets()` | `int` | Delete bets created after game start |
| `get_invalid_bets_count()` | `int` | Count of invalid bets |

### `propev.data.odds_api`

| Function | Returns | Description |
|----------|---------|-------------|
| `get_events(sport, commence_time_to)` | `list[dict] \| None` | Fetch upcoming events from The Odds API |
| `get_game(sport, event_id, regions, markets, odds_format, bookmakers, sport_data)` | `Game \| None` | Fetch odds for one event, return a `Game` |

### `propev.data.stats_loader`

| Function | Returns | Description |
|----------|---------|-------------|
| `get_nfl_data(seasons)` | `pd.DataFrame` | Load NFL stats + schedule from nflreadpy |
| `get_nba_data(seasons)` | `pd.DataFrame` | Load NBA box scores from Kaggle |

### `propev.data.stats_updater`

| Function | Returns | Description |
|----------|---------|-------------|
| `update_nfl_stats(csv_path)` | `int` | Append new NFL data to CSV, return count added |
| `update_nba_stats(csv_path)` | `int` | Append new NBA data to CSV, return count added |

### `propev.services.bet_finder`

| Function | Returns | Description |
|----------|---------|-------------|
| `update_ev_bets(sport=None)` | `None` | Main entry: fetch odds, compute EV, store. Pass a registered sport slug or `None` for all sports. |
| `update_bets_for_sport(db, sport)` | `None` | Update bets for one registered `SportSpec` |

### `propev.services.result_filler`

| Function | Returns | Description |
|----------|---------|-------------|
| `fill_bet_results(sport, seasons=None)` | `dict` | Update `win` and `actual_value` for completed bets. Returns `{updated, not_found, errors, already_filled}`. Pass a registered sport slug. |

### `propev.db.init_db`

| Function | Returns | Description |
|----------|---------|-------------|
| `init_database()` | `bool` | Read `schema.sql` and execute it. Returns success. |

### `propev.logging_config`

| Function | Returns | Description |
|----------|---------|-------------|
| `setup_logging(level=logging.INFO)` | `None` | Configure root logger. Call once at entry point. |

---

## Adding A New Sport

For a new sport, the intended workflow is now:

1. Add a new `SportSpec` in `propev/sports/registry.py`.
1. Implement a new `BaseSportData` subclass in `propev/models/sport_data.py`.
1. Add or wire a sport-specific stats updater in `propev/data/stats_updater.py`.
1. Ensure the sport adapter can load result-grading rows and match a player to a game date.
1. Add the sport's stats table/schema and any required name-normalization rules.

Once the sport is registered, the schedulers and CLI entry points automatically
pick it up from the registry instead of needing separate hardcoded branches.

---

## Data Flow

### Bet-Finding Pipeline

```
scheduler.py
  -> bet_finder.update_ev_bets(sport)
       -> Database.deactivate_bets_for_sport()     # clear stale active bets
       -> odds_api.get_events(sport_key)            # list upcoming games
       -> for each event:
            -> Database.insert_game()               # upsert game record
            -> odds_api.get_game()                  # fetch odds -> Game object
                 -> Game.__init__()
                      -> _odds_to_df()              # parse bookmaker JSON to DataFrame
                      -> _devig_odds()              # multiplicative devig
            -> Game.find_plus_ev()
                 -> sport_data.get_std_dev()        # lookup historical std dev
                 -> _calculate_sharp_means()        # mu = L - sigma * z
                 -> _calculate_true_probabilities() # P(over) = 1 - CDF(line, mu, sigma)
                 -> _format_results()               # EV% = (true_prob * price - 1) * 100
            -> Database.insert_ev_bets()            # store results
```

### Result-Filling Pipeline

```
results_scheduler.py
  -> result_filler.fill_bet_results(sport)
       -> stats_loader.get_nfl_data() or get_nba_data()   # load actuals
       -> Database: SELECT unfilled bets WHERE win IS NULL
       -> for each bet:
            -> match player + game date in stats DataFrame
            -> actual_value = stats[stat_column]
            -> win = (actual > line) if Over else (actual < line)
            -> Database: UPDATE ev_bets SET win, actual_value
```

### API Server

```
api.py (FastAPI)
  GET /health         -> Database SELECT 1
  GET /bets           -> active EV bets with filters; `bookmaker` accepts repeated or comma-separated values
  GET /bets/stats     -> Database.get_bet_statistics()
  GET /bets/historical -> paginated query of completed bets
  GET /bets/hitrate   -> win/loss breakdowns by bookmaker/sport/market
  GET /bets/bookmakers -> distinct active bookmakers
  GET /bets/markets    -> distinct active markets
  All protected endpoints require X-API-KEY header.
```

---

## Database Schema

### `games` table

| Column | Type | Description |
|--------|------|-------------|
| `id` | `VARCHAR(255)` PK | The Odds API event ID |
| `sport_key` | `VARCHAR(100)` | e.g. `americanfootball_nfl` |
| `sport_title` | `VARCHAR(100)` | e.g. `NFL` |
| `commence_time` | `TIMESTAMP` | Game start time |
| `home_team` | `VARCHAR(255)` | Home team name |
| `away_team` | `VARCHAR(255)` | Away team name |
| `created_at` | `TIMESTAMP` | Record creation time |
| `updated_at` | `TIMESTAMP` | Last update time |

### `ev_bets` table

| Column | Type | Description |
|--------|------|-------------|
| `id` | `SERIAL` PK | Auto-increment ID |
| `game_id` | `VARCHAR(255)` FK | References `games.id` |
| `bookmaker` | `VARCHAR(100)` | e.g. `prizepicks` |
| `market` | `VARCHAR(100)` | e.g. `player_pass_yds` |
| `player` | `VARCHAR(255)` | Player name |
| `outcome` | `VARCHAR(10)` | `Over` or `Under` |
| `betting_line` | `DECIMAL(10,2)` | The line (e.g. 249.5) |
| `sharp_mean` | `DECIMAL(10,2)` | Implied mean from sharp books |
| `std_dev` | `DECIMAL(10,4)` | Historical standard deviation |
| `implied_means` | `JSON` | Per-bookmaker implied means |
| `sample_size` | `INTEGER` | Number of games in stats |
| `mean_diff` | `DECIMAL(10,2)` | `line - sharp_mean` |
| `ev_percent` | `DECIMAL(10,4)` | Expected value percentage |
| `price` | `DECIMAL(10,4)` | Decimal odds price |
| `true_prob` | `DECIMAL(10,6)` | True probability of winning |
| `home_team` | `VARCHAR(255)` | Denormalized from games |
| `away_team` | `VARCHAR(255)` | Denormalized from games |
| `commence_time` | `TIMESTAMP` | Denormalized from games |
| `created_at` | `TIMESTAMP` | When the bet was recorded |
| `is_active` | `BOOLEAN` | Whether this bet is current |
| `win` | `BOOLEAN` | Outcome (NULL until graded) |
| `actual_value` | `DECIMAL(10,2)` | Actual stat value (NULL until graded) |

Unique constraint: `(game_id, bookmaker, market, player, outcome, betting_line)`

---

## EV Calculation Method

1. **Devig**: Remove bookmaker vig using the multiplicative method.
   `devigged_prob = implied_prob / sum(implied_probs)`

2. **Sharp mean**: Derive the true expected value of a player stat from sharp-book lines.
   `mu = Line - sigma * inverse_normal_cdf(1 - p_over)`
   where `sigma` is the historical standard deviation and `p_over` is the devigged over probability.

3. **True probability**: Using the sharp mean and historical std dev:
   - Over: `P = 1 - CDF(line, mu, sigma)`
   - Under: `P = CDF(line, mu, sigma)`

4. **EV percentage**: `EV% = (true_prob * decimal_price - 1) * 100`, where `decimal_price` is normalized by bookmaker only for books in `FIXED_PRICE_BOOKS`; Underdog defaults to `1.8696` (`-115` American), other fixed-price books default to `1.8403` (`-119` American), and variable-price books use API-returned decimal odds.

5. **Filtering**: Bets must have `sample_size > 1` and meet the `EV_THRESHOLD`.

---

## Entry Points (How to Run)

All scripts are run from the project root directory.

```bash
# Main scheduler (production -- runs continuously)
python scripts/scheduler.py --sport both

# Results updater (production -- runs continuously)
python scripts/results_scheduler.py --sport both

# API server (production)
python scripts/api.py

# One-off utilities
python scripts/stats_report.py --sport nfl --min-ev 3
python scripts/query_bets.py
python scripts/update_stats.py --sport both
python scripts/refill_bets.py --sport both --seasons 2025 2026 --yes
python scripts/remove_invalid_bets.py --confirm
```

For hosts that read a `Procfile` (Railway, Heroku):
```
worker: python scripts/scheduler.py
```

---

## Dependencies

```
requests          # HTTP client for The Odds API
pandas            # DataFrames for stats and odds
numpy             # Numerical operations
scipy             # Normal distribution CDF/PPF for EV calculation
python-dotenv     # Load .env files
psycopg2-binary   # PostgreSQL driver
schedule          # Lightweight task scheduling
nflreadpy         # NFL player statistics
matplotlib        # Plotting (optional, for analysis)
fastapi           # REST API framework
uvicorn           # ASGI server for FastAPI
kagglehub         # NBA statistics from Kaggle datasets
pyarrow           # Parquet support for nflreadpy
```

---

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `API_KEY` | Yes | The Odds API key |
| `DATABASE_URL` | Yes | PostgreSQL connection string |
| `MY_API_KEY` | Yes (for API) | API key clients must send in `X-API-KEY` header |
| `ALLOWED_ORIGINS` | No | Comma-separated CORS origins (default: `http://localhost:3000`) |
| `UPDATE_INTERVAL_MINUTES` | No | Scheduler interval (default: `15`) |
| `RESULTS_UPDATE_INTERVAL_MINUTES` | No | Results scheduler interval (default: `60`) |
| `user`, `password`, `host`, `port`, `dbname` | For init_db only | Individual DB connection params |
