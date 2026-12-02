# EV Betting API Documentation

## Authentication

All endpoints (except `/` and `/health`) require API key authentication.

**Header:**
```
X-API-KEY: your_api_key_here
```

## Base URL

```
http://localhost:8000
```

## Recent changes

Notes for API clients:

- Sports now include `NCAAB` (`sport_key = basketball_ncaab`), `WNBA` (`sport_key = basketball_wnba`), `MLB` (`sport_key = baseball_mlb`), and `NHL` (`sport_key = icehockey_nhl`).
- `/bets` `sport` filtering should include `MLB`, `NCAAB`, `WNBA`, and `NHL` anywhere you currently support `NFL` / `NBA`.
- `/games` and `/games/active` can now return `MLB`, `NCAAB`, `WNBA`, and `NHL` rows.
- `/arbs` returns active arbitrage opportunities with quote legs embedded in `quotes`.
- `/bets` accepts one or more `bookmaker` query parameters, for example `?bookmaker=prizepicks&bookmaker=underdog`. Comma-separated input such as `?bookmaker=prizepicks,underdog` is also accepted. `betr` maps internally to `betr_us_dfs`.
- `implied_means` in `/bets` responses is a grouped object of arrays (not a simple bookmaker -> number map).
- Bet payloads now include `model_type` and `model_params` so clients can inspect which model family and parameters were used for each EV calculation.
- EV calculations normalize books in `FIXED_PRICE_BOOKS` by bookmaker before calculating and storing `ev_percent`. Underdog defaults to `-115` American odds (`1.8696` decimal), while other fixed-price books default to `-119` (`1.8403` decimal). Variable-price books such as Bovada keep their API-returned decimal odds.

### Supported Basketball Markets

NBA, NCAAB, and WNBA share the same basketball market keys:

- `player_points`
- `player_points_q1`
- `player_rebounds`
- `player_rebounds_q1`
- `player_assists`
- `player_assists_q1`
- `player_threes`
- `player_blocks`
- `player_steals`
- `player_blocks_steals`
- `player_turnovers`
- `player_points_rebounds_assists`
- `player_points_rebounds`
- `player_points_assists`
- `player_rebounds_assists`
- `player_field_goals`
- `player_frees_made`
- `player_frees_attempts`
- `player_fantasy_points`

The `_alternate` keys below are supported and are included in scheduler odds requests when `INCLUDE_ALTERNATE_MARKETS=true`.

- `player_points_alternate`
- `player_rebounds_alternate`
- `player_assists_alternate`
- `player_blocks_alternate`
- `player_steals_alternate`
- `player_turnovers_alternate`
- `player_threes_alternate`
- `player_points_assists_alternate`
- `player_points_rebounds_alternate`
- `player_rebounds_assists_alternate`
- `player_points_rebounds_assists_alternate`
- `player_fantasy_points_alternate`

### Supported MLB Markets

Current MLB support is limited to `Over` / `Under` player props. The supported market keys are:

- `batter_hits`
- `batter_total_bases`
- `batter_rbis`
- `batter_runs_scored`
- `batter_hits_runs_rbis`
- `batter_singles`
- `batter_doubles`
- `batter_triples`
- `batter_walks`
- `batter_strikeouts`
- `batter_stolen_bases`
- `pitcher_strikeouts`
- `pitcher_hits_allowed`
- `pitcher_walks`
- `pitcher_earned_runs`
- `pitcher_outs`

### Supported NHL Markets

Current NHL support is limited to `Over` / `Under` player props. The supported market keys are:

- `player_points`
- `player_power_play_points`
- `player_assists`
- `player_blocked_shots`
- `player_shots_on_goal`
- `player_goals`
- `player_total_saves`

The `_alternate` keys below are supported and are included in scheduler odds requests when `INCLUDE_ALTERNATE_MARKETS=true`.

- `player_points_alternate`
- `player_assists_alternate`
- `player_power_play_points_alternate`
- `player_goals_alternate`
- `player_shots_on_goal_alternate`
- `player_blocked_shots_alternate`
- `player_total_saves_alternate`

---

## Endpoints

### 1. Root Information
**GET** `/`

Returns basic API information.

**Response:**
```json
{
  "message": "EV Betting API",
  "version": "1.0.0"
}
```

---

### 2. Health Check
**GET** `/health`

Check API and database status.

**Response:**
```json
{
  "status": "healthy",
  "database": "connected"
}
```

---

### 3. Get Active Bets
**GET** `/bets`

Retrieve active EV betting opportunities with optional filters.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `bookmaker` | string[] | Filter by one or more bookmakers. Repeat the parameter for multiple values, e.g. `?bookmaker=prizepicks&bookmaker=underdog`, or pass comma-separated values, e.g. `?bookmaker=prizepicks,underdog`. `betr` maps to `betr_us_dfs`. | - |
| `sport` | string | Filter by sport title (e.g., `NFL`, `NBA`, `NCAAB`, `WNBA`, `MLB`, `NHL`) | - |
| `min_ev` | float | Minimum EV percentage | - |
| `max_ev` | float | Maximum EV percentage | - |
| `player` | string | Player name (partial match) | - |
| `market` | string | Market type (e.g., `player_pass_yds`, `batter_hits`) | - |
| `limit` | integer | Max results (1-500) | 100 |

**Examples:**
```http
GET /bets?bookmaker=prizepicks
GET /bets?bookmaker=prizepicks&bookmaker=underdog
GET /bets?bookmaker=prizepicks,underdog
GET /bets?bookmaker=betr
```

**Response:** Array of bet objects
```json
[
  {
    "id": 123,
    "bookmaker": "prizepicks",
    "market": "player_pass_yds",
    "player": "Patrick Mahomes",
    "outcome": "Over",
    "betting_line": 275.5,
    "sharp_mean": 285.3,
    "std_dev": 48.12,
    "implied_means": {
      "fanduel": [
        {
          "implied_mean": 286.1,
          "line": 275.5,
          "price": 1.91,
          "devigged_prob": 0.52,
          "devigged_price": 1.92,
          "offers": [
            {
              "line": 275.5,
              "outcomes": [
                {
                  "outcome": "Over",
                  "price": 1.91,
                  "devigged_prob": 0.52,
                  "devigged_price": 1.92
                },
                {
                  "outcome": "Under",
                  "price": 1.91,
                  "devigged_prob": 0.48,
                  "devigged_price": 2.08
                }
              ]
            }
          ]
        }
      ],
      "draftkings": [
        {
          "implied_mean": 284.5,
          "line": 274.5,
          "price": 1.90,
          "devigged_prob": 0.51,
          "devigged_price": 1.96,
          "offers": []
        }
      ]
    },
    "sample_size": 17,
    "mean_diff": -9.8,
    "ev_percent": 12.5,
    "price": 1.82,
    "true_prob": 0.5879,
    "model_type": "normal",
    "model_params": {
      "std_dev": 48.12,
      "sample_size": 17
    },
    "created_at": "2026-01-11T10:30:00Z",
    "sport_title": "NFL",
    "home_team": "Kansas City Chiefs",
    "away_team": "Buffalo Bills",
    "commence_time": "2026-01-15T20:00:00Z"
  }
]
```

**Bet Object Fields:**
| Field | Type | Description |
|-------|------|-------------|
| `id` | integer | Unique bet ID |
| `bookmaker` | string | Betting platform (e.g. `prizepicks`) |
| `market` | string | Prop market (e.g. `player_pass_yds`, `batter_hits`) |
| `player` | string | Player name |
| `outcome` | string | `Over` or `Under` |
| `betting_line` | float | The line being bet (e.g. 275.5) |
| `sharp_mean` | float | Implied mean from sharp books |
| `std_dev` | float or null | Historical standard deviation |
| `implied_means` | object or null | Grouped by bookmaker, each value is a list of implied-mean entries with line/price/probability and optional `offers` context |
| `sample_size` | integer or null | Number of games in historical stats |
| `mean_diff` | float | `betting_line - sharp_mean` (negative = edge for Over) |
| `ev_percent` | float | Expected value percentage |
| `price` | float | Decimal odds price used for EV. Books in `FIXED_PRICE_BOOKS` are normalized by bookmaker: Underdog defaults to `1.8696` (`-115` American), while other fixed-price books default to `1.8403` (`-119` American). Variable-price books keep API-returned odds. |
| `true_prob` | float | Calculated true probability of winning |
| `model_type` | string or null | Model family used for the calculation (e.g. `normal`, `poisson`, `negative_binomial`) |
| `model_params` | object or null | Parameters used by the model for this bet (currently includes values like `std_dev` and `sample_size`) |
| `created_at` | datetime | When the bet was recorded |
| `sport_title` | string | Sport name (e.g. `NFL`, `NBA`, `NCAAB`, `WNBA`, `MLB`, `NHL`) |
| `home_team` | string | Home team name |
| `away_team` | string | Away team name |
| `commence_time` | datetime | Game start time |

---

### 4. Get Bets by Bookmaker
**GET** `/bets/by-bookmaker/{bookmaker}`

Get active bets for a specific bookmaker.

**Path Parameters:**
- `bookmaker`: `prizepicks`, `underdog`, `betr`, or `pick6`

**Query Parameters:**
- `limit`: Max results (1-500), default: 100

**Response:** Same as `/bets`

---

### 3A. Get Active Arbitrage Opportunities
**GET** `/arbs`

Retrieve active arbitrage opportunities with optional filters.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `sport` | string | Filter by sport title or exact sport key (e.g. `NHL` or `icehockey_nhl`) | - |
| `market` | string | Filter by market key (e.g. `h2h`, `spreads`, `totals`) | - |
| `team` | string | Filter by home or away team (partial match) | - |
| `min_edge` | float | Minimum arbitrage edge percentage | - |
| `limit` | integer | Max results (1-500) | 100 |

**Response:** Array of arbitrage opportunity objects
```json
[
  {
    "id": 42,
    "game_id": "85518e9fa7d88ada5c7ef6acc3fb06fc",
    "sport_key": "baseball_mlb",
    "sport_title": "MLB",
    "market_key": "h2h",
    "market_scope": "main",
    "implied_probability_sum": 0.949565,
    "edge_percent": 5.0435,
    "selection_count": 2,
    "bookmaker_count": 2,
    "quotes": [
      {
        "selection_label": "Arizona Diamondbacks",
        "outcome_name": "Arizona Diamondbacks",
        "outcome_description": null,
        "bookmaker_key": "kalshi",
        "bookmaker_title": "Kalshi",
        "price": 12.5,
        "implied_probability": 0.08,
        "point": null,
        "bookmaker_link": "https://kalshi.com/markets/KXNBAGAME/professional-basketball-game/KXNBAGAME-26MAR31PHXORL",
        "market_link": "https://kalshi.com/markets/KXNBAGAME/professional-basketball-game/KXNBAGAME-26MAR31PHXORL",
        "outcome_link": null,
        "link": "https://kalshi.com/markets/KXNBAGAME/professional-basketball-game/KXNBAGAME-26MAR31PHXORL",
        "bet_limit": 250.0,
        "alternative_quotes": [
          {
            "selection_label": "Arizona Diamondbacks",
            "outcome_name": "Arizona Diamondbacks",
            "outcome_description": null,
            "bookmaker_key": "draftkings",
            "bookmaker_title": "DraftKings",
            "price": 10.5,
            "implied_probability": 0.095238,
            "point": null,
            "bookmaker_link": "https://sportsbook.draftkings.com/",
            "market_link": null,
            "outcome_link": null,
            "link": "https://sportsbook.draftkings.com/",
            "bet_limit": null
          }
        ]
      },
      {
        "selection_label": "Detroit Tigers",
        "outcome_name": "Detroit Tigers",
        "outcome_description": null,
        "bookmaker_key": "pinnacle",
        "bookmaker_title": "Pinnacle",
        "price": 1.15,
        "implied_probability": 0.869565,
        "point": null,
        "bookmaker_link": "https://www.pinnacle.com/en/baseball/mlb/arizona-diamondbacks-vs-detroit-tigers/",
        "market_link": null,
        "outcome_link": null,
        "link": "https://www.pinnacle.com/en/baseball/mlb/arizona-diamondbacks-vs-detroit-tigers/",
        "bet_limit": null,
        "alternative_quotes": []
      }
    ],
    "home_team": "Arizona Diamondbacks",
    "away_team": "Detroit Tigers",
    "commence_time": "2026-04-01T01:40:57Z",
    "created_at": "2026-03-31T22:15:00Z",
    "updated_at": "2026-03-31T22:15:00Z",
    "is_active": true,
    "deactivated_at": null
  }
]
```

**Arbitrage Opportunity Fields:**
| Field | Type | Description |
|-------|------|-------------|
| `id` | integer | Unique arbitrage row ID |
| `game_id` | string | Linked Odds API event ID |
| `sport_key` | string | Exact sport key (e.g. `icehockey_nhl`) |
| `sport_title` | string | Sport title (e.g. `NHL`) |
| `market_key` | string | Market key such as `h2h`, `spreads`, or `totals` |
| `market_scope` | string | Grouping scope for the market, such as `main` or a line value |
| `implied_probability_sum` | float | Sum of implied probabilities across the selected best prices |
| `edge_percent` | float | Arbitrage edge percentage, where higher is better |
| `selection_count` | integer | Number of mutually exclusive outcomes in the arb |
| `bookmaker_count` | integer | Number of distinct bookmakers represented in `quotes` |
| `quotes` | array | Selected quote legs used to form the arbitrage opportunity |
| `quotes[].point` | float or null | Line/point for this leg when the market uses one |
| `quotes[].bookmaker_link` | string or null | Bookmaker-level link returned by The Odds API when `includeLinks` is enabled |
| `quotes[].market_link` | string or null | Market-level link returned by The Odds API when available |
| `quotes[].outcome_link` | string or null | Outcome-level link returned by The Odds API when available |
| `quotes[].link` | string or null | Best available click-through link for the leg (`outcome_link`, else `market_link`, else `bookmaker_link`) |
| `quotes[].bet_limit` | float or null | Bet limit returned by The Odds API when `includeBetLimits` is enabled |
| `quotes[].alternative_quotes` | array | Backup offers for the same selection from other books, sorted best-to-worst |
| `home_team` | string or null | Home team name |
| `away_team` | string or null | Away team name |
| `commence_time` | datetime or null | Game start time |
| `created_at` | datetime | When the arb row was last refreshed |
| `updated_at` | datetime | Last update timestamp |
| `is_active` | boolean | Whether the arb is currently active |
| `deactivated_at` | datetime or null | When the arb was deactivated, if applicable |

---

### 5. Get Bet Statistics
**GET** `/bets/stats`

Get aggregate statistics for all bets.

**Response:**
```json
{
  "total_bets": 1250,
  "active_bets": 89,
  "avg_ev_percent": 8.3,
  "max_ev_percent": 15.7,
  "oldest_bet": "2026-01-01T12:00:00Z",
  "newest_bet": "2026-01-11T10:30:00Z"
}
```

---

### 6. Get Available Bookmakers
**GET** `/bets/bookmakers`

List all bookmakers with active bets.

**Response:**
```json
{
  "bookmakers": [
    {
      "bookmaker": "prizepicks",
      "bet_count": 45
    },
    {
      "bookmaker": "underdog",
      "bet_count": 32
    }
  ]
}
```

---

### 7. Get Available Markets
**GET** `/bets/markets`

List all markets with active bets.

**Response:**
```json
{
  "markets": [
    {
      "market": "player_pass_yds",
      "bet_count": 28
    },
    {
      "market": "player_points",
      "bet_count": 25
    }
  ]
}
```

---

### 8. Get Historical Bets
**GET** `/bets/historical`

Retrieve completed bets with pagination.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `page` | integer | Page number (min: 1) | 1 |
| `page_size` | integer | Items per page (1-100) | 50 |
| `bookmaker` | string | Filter by bookmaker | - |
| `sport` | string | Filter by sport title (e.g., `NFL`, `NBA`, `NCAAB`, `WNBA`, `MLB`, `NHL`) | - |
| `market` | string | Filter by market | - |
| `win` | boolean | Filter by outcome (true=wins, false=losses) | - |
| `min_ev` | float | Minimum EV percentage | - |

**Response:**
```json
{
  "bets": [
    {
      "id": 123,
      "bookmaker": "prizepicks",
      "market": "player_pass_yds",
      "player": "Patrick Mahomes",
      "outcome": "over",
      "betting_line": 275.5,
      "sharp_mean": 285.3,
      "ev_percent": 12.5,
      "price": 1.91,
      "true_prob": 0.52,
      "model_type": "normal",
      "model_params": {
        "std_dev": 48.12,
        "sample_size": 17
      },
      "sport_title": "NFL",
      "home_team": "Kansas City Chiefs",
      "away_team": "Buffalo Bills",
      "commence_time": "2026-01-10T20:00:00Z",
      "created_at": "2026-01-09T10:30:00Z",
      "win": true,
      "actual_value": 290.0,
      "prediction_diff": 4.7
    }
  ],
  "total_count": 150,
  "page": 1,
  "page_size": 50,
  "total_pages": 3
}
```

---

### 9. Get Hit Rate Statistics
**GET** `/bets/hitrate`

Get win/loss statistics broken down by category. Supports the same filtering parameters as `/bets/historical` endpoint.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `bookmaker` | string | Filter by bookmaker | - |
| `sport` | string | Filter by sport title (e.g., `NFL`, `NBA`, `NCAAB`, `WNBA`, `MLB`, `NHL`) | - |
| `market` | string | Filter by market | - |
| `win` | boolean | Filter by outcome (true=wins, false=losses) | - |
| `min_ev` | float | Minimum EV percentage | - |
| `start_date` | datetime | Filter from date (ISO 8601 format) | - |
| `end_date` | datetime | Filter to date (ISO 8601 format) | - |

**Response:**
```json
{
  "overall": {
    "category": "Overall",
    "total_bets": 150,
    "wins": 82,
    "losses": 68,
    "hit_rate": 54.67
  },
  "by_bookmaker": [
    {
      "category": "prizepicks",
      "total_bets": 75,
      "wins": 43,
      "losses": 32,
      "hit_rate": 57.33
    }
  ],
  "by_sport": [
    {
      "category": "NFL",
      "total_bets": 90,
      "wins": 50,
      "losses": 40,
      "hit_rate": 55.56
    }
  ],
  "by_market": [
    {
      "category": "player_pass_yds",
      "total_bets": 45,
      "wins": 25,
      "losses": 20,
      "hit_rate": 55.56
    }
  ]
}
```

---

### 10. Get Games
**GET** `/games`

Retrieve all games with filtering and pagination.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `page` | integer | Page number (min: 1) | 1 |
| `page_size` | integer | Items per page (1-100) | 50 |
| `sport_title` | string | Filter by league/sport title (e.g. `NFL`, `NBA`, `NCAAB`, `WNBA`, `MLB`, `NHL`) | - |
| `sport_key` | string | Filter by exact sport key (e.g. `americanfootball_nfl`, `basketball_nba`, `basketball_ncaab`, `basketball_wnba`, `baseball_mlb`, `icehockey_nhl`) | - |
| `team` | string | Filter by home or away team | - |
| `commence_time_gte` | datetime | Games starting on or after this time (ISO 8601) | - |
| `commence_time_lte` | datetime | Games starting on or before this time (ISO 8601) | - |

**Response:**
```json
{
  "games": [
    {
      "id": "5dc57bc2b9e6fc413fcc5c12efda7c1a",
      "sport_key": "americanfootball_nfl",
      "sport_title": "NFL",
      "commence_time": "2026-09-06T00:20:00Z",
      "home_team": "Kansas City Chiefs",
      "away_team": "Baltimore Ravens",
      "created_at": "2026-02-20T10:00:00Z",
      "updated_at": "2026-02-20T10:00:00Z"
    }
  ],
  "total_count": 100,
  "page": 1,
  "page_size": 50,
  "total_pages": 2
}
```

---

### 11. Get Active Games
**GET** `/games/active`

Retrieve upcoming active games (commence_time > NOW()) ordered soonest to furthest.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `sport_title` | string | Filter by league/sport title (e.g. `NFL`, `NBA`, `NCAAB`, `WNBA`, `MLB`, `NHL`) | - |
| `sport_key` | string | Filter by exact sport key (e.g. `americanfootball_nfl`, `basketball_nba`, `basketball_ncaab`, `basketball_wnba`, `baseball_mlb`, `icehockey_nhl`) | - |
| `team` | string | Filter by home or away team | - |
| `commence_time_gte` | datetime | Games starting on or after this time (ISO 8601) | - |
| `commence_time_lte` | datetime | Games starting on or before this time (ISO 8601) | - |
| `limit` | integer | Max results (1-500) | 100 |

**Response:** Array of game objects
```json
[
  {
    "id": "5dc57bc2b9e6fc413fcc5c12efda7c1a",
    "sport_key": "americanfootball_nfl",
    "sport_title": "NFL",
    "commence_time": "2026-09-06T00:20:00Z",
    "home_team": "Kansas City Chiefs",
    "away_team": "Baltimore Ravens",
    "created_at": "2026-02-20T10:00:00Z",
    "updated_at": "2026-02-20T10:00:00Z"
  }
]
```

---

## User Saved Bets

> All `/user/*` endpoints require the same `X-API-KEY` header. The `clerk_user_id` is the Clerk user ID from your auth session.

---

### 12. Save a Bet
**POST** `/user/bets`

Save an EV bet to a user's account.

**Request Body:**
```json
{
  "clerk_user_id": "user_abc123",
  "ev_bet_id": 456
}
```

**Response:**
```json
{
  "status": "saved",
  "data": {
    "id": 1,
    "clerk_user_id": "user_abc123",
    "ev_bet_id": 456,
    "saved_at": "2026-02-20T10:00:00Z"
  }
}
```

> Idempotent — saving an already-saved bet returns the existing row.

---

### 13. Unsave a Bet
**DELETE** `/user/bets`

Remove a saved bet from a user's account.

**Request Body:**
```json
{
  "clerk_user_id": "user_abc123",
  "ev_bet_id": 456
}
```

**Response:**
```json
{ "status": "removed" }
```

**Errors:** `404` if the bet was not saved.

---

### 14. Get Saved Bets
**GET** `/user/bets`

Retrieve all saved bets for a user, with full bet and game details.

**Query Parameters:**
| Parameter | Type | Description | Required |
|-----------|------|-------------|----------|
| `clerk_user_id` | string | Clerk user ID | ✅ |

**Response:**
```json
{
  "bets": [
    {
      "saved_id": 1,
      "saved_at": "2026-02-20T10:00:00Z",
      "id": 456,
      "bookmaker": "prizepicks",
      "market": "player_points",
      "player": "LeBron James",
      "outcome": "Over",
      "betting_line": 24.5,
      "sharp_mean": 27.1,
      "ev_percent": 9.8,
      "price": 1.82,
      "true_prob": 0.5494,
      "model_type": "normal",
      "model_params": {
        "std_dev": 7.3,
        "sample_size": 24
      },
      "home_team": "LA Lakers",
      "away_team": "Golden State Warriors",
      "commence_time": "2026-02-21T02:00:00Z",
      "is_active": true,
      "win": null,
      "sport_title": "NBA"
    }
  ],
  "count": 1
}
```

---

## Slips

A slip is a named collection of bet legs (parlay, single, or round robin).

---

### 15. Create a Slip
**POST** `/user/slips`

Create a new slip with one or more bet legs.

**Request Body:**
```json
{
  "clerk_user_id": "user_abc123",
  "type": "parlay",
  "stake": 25.00,
  "ev_bet_ids": [456, 789]
}
```

| Field | Type | Description | Default |
|-------|------|-------------|---------|
| `clerk_user_id` | string | Clerk user ID | required |
| `type` | string | `parlay`, `single`, or `round_robin` | `"parlay"` |
| `stake` | float or null | Dollar amount staked | `null` |
| `ev_bet_ids` | integer[] | List of bet IDs to add as legs | required |

**Response:**
```json
{
  "status": "created",
  "data": {
    "id": 10,
    "clerk_user_id": "user_abc123",
    "type": "parlay",
    "stake": 25.00,
    "created_at": "2026-02-20T10:00:00Z",
    "updated_at": "2026-02-20T10:00:00Z",
    "legs": [
      { "id": 1, "slip_id": 10, "ev_bet_id": 456, "added_at": "2026-02-20T10:00:00Z" },
      { "id": 2, "slip_id": 10, "ev_bet_id": 789, "added_at": "2026-02-20T10:00:00Z" }
    ]
  }
}
```

**Errors:** `400` if `ev_bet_ids` is empty.

---

### 16. List Slips
**GET** `/user/slips`

Get all slips for a user (summary view with leg count).

**Query Parameters:**
| Parameter | Type | Description | Required |
|-----------|------|-------------|----------|
| `clerk_user_id` | string | Clerk user ID | ✅ |

**Response:**
```json
{
  "slips": [
    {
      "id": 10,
      "type": "parlay",
      "stake": 25.00,
      "outcome": null,
      "payout": null,
      "legs_won": null,
      "legs_lost": null,
      "created_at": "2026-02-20T10:00:00Z",
      "updated_at": "2026-02-20T10:00:00Z",
      "leg_count": 2
    }
  ],
  "count": 1
}
```

---

### 17. Get Slip Detail
**GET** `/user/slips/{slip_id}`

Get a single slip with full bet details for each leg.

**Path Parameters:**
- `slip_id`: integer — Slip ID

**Query Parameters:**
| Parameter | Type | Description | Required |
|-----------|------|-------------|----------|
| `clerk_user_id` | string | Clerk user ID | ✅ |

**Response:**
```json
{
  "id": 10,
  "type": "parlay",
  "stake": 25.00,
  "created_at": "2026-02-20T10:00:00Z",
  "updated_at": "2026-02-20T10:00:00Z",
  "legs": [
    {
      "leg_id": 1,
      "added_at": "2026-02-20T10:00:00Z",
      "id": 456,
      "bookmaker": "prizepicks",
      "market": "player_points",
      "player": "LeBron James",
      "outcome": "Over",
      "betting_line": 24.5,
      "sharp_mean": 27.1,
      "ev_percent": 9.8,
      "price": 1.82,
      "true_prob": 0.5494,
      "model_type": "normal",
      "model_params": {
        "std_dev": 7.3,
        "sample_size": 24
      },
      "home_team": "LA Lakers",
      "away_team": "Golden State Warriors",
      "commence_time": "2026-02-21T02:00:00Z",
      "is_active": true,
      "win": null,
      "sport_title": "NBA"
    }
  ]
}
```

**Errors:** `404` if the slip doesn't exist or belongs to a different user.

---

### 18. Delete a Slip
**DELETE** `/user/slips/{slip_id}`

Delete a slip and all its legs (cascaded automatically).

**Path Parameters:**
- `slip_id`: integer — Slip ID

**Query Parameters:**
| Parameter | Type | Description | Required |
|-----------|------|-------------|----------|
| `clerk_user_id` | string | Clerk user ID | ✅ |

**Response:**
```json
{ "status": "deleted" }
```

**Errors:** `404` if slip not found or not owned by the user.

---

### 19. Add a Bet to a Slip
**POST** `/user/slips/{slip_id}/bets`

Add one more leg to an existing slip.

**Path Parameters:**
- `slip_id`: integer — Slip ID

**Request Body:**
```json
{
  "clerk_user_id": "user_abc123",
  "ev_bet_id": 999
}
```

**Response:**
```json
{
  "status": "added",
  "data": {
    "id": 3,
    "slip_id": 10,
    "ev_bet_id": 999,
    "added_at": "2026-02-20T10:05:00Z"
  }
}
```

**Errors:** `404` if slip not found or not owned by the user. Idempotent if the leg already exists.

---

### 20. Remove a Bet from a Slip
**DELETE** `/user/slips/{slip_id}/bets/{ev_bet_id}`

Remove a single leg from a slip.

**Path Parameters:**
- `slip_id`: integer — Slip ID
- `ev_bet_id`: integer — Bet ID to remove

**Query Parameters:**
| Parameter | Type | Description | Required |
|-----------|------|-------------|----------|
| `clerk_user_id` | string | Clerk user ID | ✅ |

**Response:**
```json
{ "status": "removed" }
```

**Errors:** `404` if slip or leg not found.

---

### 21. Settle a Slip
**POST** `/user/slips/{slip_id}/settle`

Compute the outcome and flex payout for a slip once all legs are settled.

**Path Parameters:**
- `slip_id`: integer — Slip ID

**Request Body:**
```json
{
  "clerk_user_id": "user_abc123"
}
```

**Response:**
```json
{
  "status": "settled",
  "data": {
    "id": 10,
    "clerk_user_id": "user_abc123",
    "type": "parlay",
    "stake": 25.00,
    "outcome": "partial",
    "payout": 37.50,
    "legs_won": 2,
    "legs_lost": 1
  }
}
```

**Outcome values:** `won` (all legs hit), `partial` (some legs hit), `lost` (no legs hit)

**Flex Payout Multipliers:**
| Legs | All Hit | −1 | −2 |
|------|---------|-----|-----|
| 2 | 3x | 1x | — |
| 3 | 5x | 1.5x | — |
| 4 | 10x | 2x | — |
| 5 | 20x | 3x | 0.5x |
| 6 | 40x | 5x | 1x |

**Errors:** `400` if slip not found or not all legs are settled yet.

---

### 22. Get User Stats
**GET** `/user/stats`

Get aggregated betting statistics for a user.

**Query Parameters:**
| Parameter | Type | Description | Required |
|-----------|------|-------------|----------|
| `clerk_user_id` | string | Clerk user ID | ✅ |

**Response:**
```json
{
  "total_slips": 15,
  "slips_won": 4,
  "slips_lost": 6,
  "slips_partial": 3,
  "slips_pending": 2,
  "total_staked": 375.00,
  "total_payout": 412.50,
  "net_profit": 37.50,
  "total_legs_won": 28,
  "total_legs_lost": 12,
  "hit_rate": 53.85
}
```

> `hit_rate` counts slips with outcome `won` or `partial` as hits, divided by all settled slips.

---

### 23. Get Slip History
**GET** `/user/slips/history`

Get paginated slip history with outcome and payout data.

**Query Parameters:**
| Parameter | Type | Description | Default |
|-----------|------|-------------|---------|
| `clerk_user_id` | string | Clerk user ID | required |
| `status` | string | `pending` or `settled` | all |
| `page` | integer | Page number (min: 1) | 1 |
| `page_size` | integer | Items per page (1-100) | 20 |

**Response:**
```json
{
  "slips": [
    {
      "id": 10,
      "type": "parlay",
      "stake": 25.00,
      "outcome": "won",
      "payout": 125.00,
      "legs_won": 5,
      "legs_lost": 0,
      "created_at": "2026-02-20T10:00:00Z",
      "updated_at": "2026-02-20T10:00:00Z",
      "leg_count": 5
    }
  ],
  "total_count": 15,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

## Error Responses

All endpoints may return these error codes:

- **403 Forbidden**: Invalid API key
- **500 Internal Server Error**: Database or server error

**Error Response Format:**
```json
{
  "detail": "Error message here"
}
```

---

## Date Format

All dates use ISO 8601 format: `YYYY-MM-DDTHH:MM:SSZ`

## CORS

Allowed origins are configured via environment variables. Ensure your frontend domain is whitelisted.

