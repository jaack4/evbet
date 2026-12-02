-- Database schema for EV betting application

-- Table for storing games
CREATE TABLE IF NOT EXISTS games (
    id VARCHAR(255) PRIMARY KEY,
    sport_key VARCHAR(100) NOT NULL,
    sport_title VARCHAR(100) NOT NULL,
    commence_time TIMESTAMP NOT NULL,
    home_team VARCHAR(255) NOT NULL,
    away_team VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing EV bets
CREATE TABLE IF NOT EXISTS ev_bets (
    id SERIAL PRIMARY KEY,
    game_id VARCHAR(255) REFERENCES games(id) ON DELETE CASCADE,
    bookmaker VARCHAR(100) NOT NULL,
    market VARCHAR(100) NOT NULL,
    player VARCHAR(255) NOT NULL,
    outcome VARCHAR(10) NOT NULL,
    betting_line DECIMAL(10, 2) NOT NULL,
    sharp_mean DECIMAL(10, 2) NOT NULL,
    std_dev DECIMAL(10, 4),
    implied_means JSON,
    sample_size INTEGER,
    mean_diff DECIMAL(10, 2) NOT NULL,
    ev_percent DECIMAL(10, 4) NOT NULL,
    price DECIMAL(10, 4) NOT NULL,
    true_prob DECIMAL(10, 6) NOT NULL,
    model_type VARCHAR(100),
    model_params JSON,
    home_team VARCHAR(255),
    away_team VARCHAR(255),
    commence_time TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE,
    deactivated_at TIMESTAMP DEFAULT NULL,
    win BOOLEAN DEFAULT NULL,
    actual_value DECIMAL(10, 2) DEFAULT NULL,
    settled_at TIMESTAMP DEFAULT NULL,
    CONSTRAINT unique_bet_per_bookmaker UNIQUE (game_id, bookmaker, market, player, outcome, betting_line)
);

-- Table for storing arbitrage opportunities
CREATE TABLE IF NOT EXISTS arbitrage_opportunities (
    id SERIAL PRIMARY KEY,
    game_id VARCHAR(255) NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    market_key VARCHAR(100) NOT NULL,
    market_scope VARCHAR(255) NOT NULL DEFAULT 'main',
    implied_probability_sum DECIMAL(10, 6) NOT NULL,
    edge_percent DECIMAL(10, 4) NOT NULL,
    selection_count INTEGER NOT NULL,
    bookmaker_count INTEGER NOT NULL,
    quotes JSONB NOT NULL,
    home_team VARCHAR(255),
    away_team VARCHAR(255),
    commence_time TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE,
    deactivated_at TIMESTAMP DEFAULT NULL,
    CONSTRAINT unique_arb_per_market UNIQUE (game_id, market_key, market_scope)
);

-- Create indexes for faster queries
CREATE INDEX IF NOT EXISTS idx_games_commence_time ON games(commence_time);
CREATE INDEX IF NOT EXISTS idx_games_sport_key ON games(sport_key);
CREATE INDEX IF NOT EXISTS idx_ev_bets_game_id ON ev_bets(game_id);
CREATE INDEX IF NOT EXISTS idx_ev_bets_created_at ON ev_bets(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ev_bets_ev_percent ON ev_bets(ev_percent DESC);
CREATE INDEX IF NOT EXISTS idx_ev_bets_active ON ev_bets(is_active);
CREATE INDEX IF NOT EXISTS idx_ev_bets_player ON ev_bets(player);
CREATE INDEX IF NOT EXISTS idx_ev_bets_bookmaker ON ev_bets(bookmaker);
CREATE INDEX IF NOT EXISTS idx_ev_bets_commence_time ON ev_bets(commence_time);
CREATE INDEX IF NOT EXISTS idx_ev_bets_home_team ON ev_bets(home_team);
CREATE INDEX IF NOT EXISTS idx_ev_bets_away_team ON ev_bets(away_team);
CREATE INDEX IF NOT EXISTS idx_ev_bets_win_not_null ON ev_bets(win) WHERE win IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_arb_game_id ON arbitrage_opportunities(game_id);
CREATE INDEX IF NOT EXISTS idx_arb_created_at ON arbitrage_opportunities(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_arb_edge_percent ON arbitrage_opportunities(edge_percent DESC);
CREATE INDEX IF NOT EXISTS idx_arb_active ON arbitrage_opportunities(is_active);
CREATE INDEX IF NOT EXISTS idx_arb_commence_time ON arbitrage_opportunities(commence_time);
CREATE INDEX IF NOT EXISTS idx_arb_market_key ON arbitrage_opportunities(market_key);
CREATE INDEX IF NOT EXISTS idx_arb_home_team ON arbitrage_opportunities(home_team);
CREATE INDEX IF NOT EXISTS idx_arb_away_team ON arbitrage_opportunities(away_team);

-- Create a view for easy querying of active bets with game info
CREATE OR REPLACE VIEW active_ev_bets AS
SELECT 
    eb.*,
    g.sport_title
FROM ev_bets eb
JOIN games g ON eb.game_id = g.id
WHERE eb.is_active = TRUE
ORDER BY eb.ev_percent DESC;

-- Create a view for easy querying of active arbitrage opportunities with game info
CREATE OR REPLACE VIEW active_arbitrage_opportunities AS
SELECT
    ao.*,
    g.sport_title
FROM arbitrage_opportunities ao
JOIN games g ON ao.game_id = g.id
WHERE ao.is_active = TRUE
ORDER BY ao.edge_percent DESC;

-- ============================================================
-- Shared trigger function
-- ============================================================

-- Trigger function to keep updated_at current
CREATE OR REPLACE FUNCTION handle_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = timezone('utc', now());
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Auto-update updated_at on games and ev_bets
CREATE OR REPLACE TRIGGER games_updated_at
    BEFORE UPDATE ON games
    FOR EACH ROW EXECUTE FUNCTION handle_updated_at();

CREATE OR REPLACE TRIGGER ev_bets_updated_at
    BEFORE UPDATE ON ev_bets
    FOR EACH ROW EXECUTE FUNCTION handle_updated_at();

CREATE OR REPLACE TRIGGER arbitrage_opportunities_updated_at
    BEFORE UPDATE ON arbitrage_opportunities
    FOR EACH ROW EXECUTE FUNCTION handle_updated_at();

-- ============================================================
-- Subscriptions (Stripe + Clerk)
-- ============================================================

-- Table for storing user subscription data
CREATE TABLE IF NOT EXISTS subscriptions (
    id                     UUID                     NOT NULL DEFAULT gen_random_uuid(),
    clerk_user_id          TEXT                     NOT NULL,
    stripe_customer_id     TEXT,
    stripe_subscription_id TEXT,
    stripe_price_id        TEXT,
    status                 TEXT                     NOT NULL DEFAULT 'inactive',
    current_period_start   TIMESTAMP WITH TIME ZONE,
    current_period_end     TIMESTAMP WITH TIME ZONE,
    cancel_at_period_end   BOOLEAN                           DEFAULT FALSE,
    created_at             TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT timezone('utc', now()),
    updated_at             TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT timezone('utc', now()),
    user_name              TEXT,
    user_email             TEXT,

    CONSTRAINT subscriptions_pkey PRIMARY KEY (id),
    CONSTRAINT subscriptions_clerk_user_id_key UNIQUE (clerk_user_id),
    CONSTRAINT subscriptions_stripe_customer_id_key UNIQUE (stripe_customer_id),
    CONSTRAINT subscriptions_stripe_subscription_id_key UNIQUE (stripe_subscription_id)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_subscriptions_clerk_user_id           ON subscriptions(clerk_user_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_status                  ON subscriptions(status);
CREATE INDEX IF NOT EXISTS idx_subscriptions_stripe_subscription_id  ON subscriptions(stripe_subscription_id);

-- Helper function to check if a user has an active subscription
CREATE OR REPLACE FUNCTION has_active_subscription(clerk_id TEXT)
RETURNS BOOLEAN AS $$
  SELECT EXISTS (
    SELECT 1
    FROM subscriptions
    WHERE clerk_user_id = clerk_id
    AND status = 'active'
    AND current_period_end > NOW()
  );
$$ LANGUAGE sql;

-- Trigger to auto-update updated_at
CREATE OR REPLACE TRIGGER subscriptions_updated_at
    BEFORE UPDATE ON subscriptions
    FOR EACH ROW
    EXECUTE FUNCTION handle_updated_at();

-- ============================================================
-- User Saved Bets
-- ============================================================

-- Individual bets saved by a user
CREATE TABLE IF NOT EXISTS user_bets (
    id          SERIAL PRIMARY KEY,
    clerk_user_id TEXT NOT NULL,
    ev_bet_id   INTEGER NOT NULL REFERENCES ev_bets(id) ON DELETE CASCADE,
    saved_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT unique_user_bet UNIQUE (clerk_user_id, ev_bet_id)
);

CREATE INDEX IF NOT EXISTS idx_user_bets_clerk_user_id ON user_bets(clerk_user_id);
CREATE INDEX IF NOT EXISTS idx_user_bets_ev_bet_id     ON user_bets(ev_bet_id);

-- ============================================================
-- Slips
-- ============================================================

-- A slip is a named collection of bets belonging to a user
CREATE TABLE IF NOT EXISTS slips (
    id            SERIAL PRIMARY KEY,
    clerk_user_id TEXT                     NOT NULL,
    type          TEXT                     NOT NULL DEFAULT 'parlay', -- e.g. 'parlay', 'single', 'round_robin'
    stake         DECIMAL(10, 2),
    outcome       TEXT                     DEFAULT NULL,              -- 'won', 'lost', 'partial', 'pending'
    payout        DECIMAL(10, 2)           DEFAULT NULL,
    legs_won      INTEGER                  DEFAULT NULL,
    legs_lost     INTEGER                  DEFAULT NULL,
    created_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT timezone('utc', now()),
    updated_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_slips_clerk_user_id ON slips(clerk_user_id);
CREATE INDEX IF NOT EXISTS idx_slips_outcome ON slips(outcome);

CREATE OR REPLACE TRIGGER slips_updated_at
    BEFORE UPDATE ON slips
    FOR EACH ROW
    EXECUTE FUNCTION handle_updated_at();

-- ============================================================
-- Slip Bets (junction: slips <-> ev_bets)
-- ============================================================

-- Each row is one leg of a slip
CREATE TABLE IF NOT EXISTS slip_bets (
    id         SERIAL PRIMARY KEY,
    slip_id    INTEGER NOT NULL REFERENCES slips(id) ON DELETE CASCADE,
    ev_bet_id  INTEGER NOT NULL REFERENCES ev_bets(id) ON DELETE CASCADE,
    added_at   TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT unique_slip_bet UNIQUE (slip_id, ev_bet_id)
);

CREATE INDEX IF NOT EXISTS idx_slip_bets_slip_id    ON slip_bets(slip_id);
CREATE INDEX IF NOT EXISTS idx_slip_bets_ev_bet_id  ON slip_bets(ev_bet_id);

-- ============================================================
-- NBA Player Stats
-- ============================================================

CREATE TABLE IF NOT EXISTS nba_player_stats (
    "firstName"                TEXT NOT NULL,
    "lastName"                 TEXT NOT NULL,
    "personId"                 BIGINT NOT NULL,
    "gameId"                   TEXT NOT NULL,
    "gameDate"                 TIMESTAMPTZ,
    "playerteamCity"           TEXT,
    "playerteamName"           TEXT,
    "opponentteamCity"         TEXT,
    "opponentteamName"         TEXT,
    "gameType"                 TEXT,
    "gameLabel"                TEXT,
    "gameSubLabel"             TEXT,
    "seriesGameNumber"         TEXT,
    win                        NUMERIC,
    home                       NUMERIC,
    "numMinutes"               NUMERIC,
    points                     NUMERIC,
    assists                    NUMERIC,
    blocks                     NUMERIC,
    steals                     NUMERIC,
    "fieldGoalsAttempted"      NUMERIC,
    "fieldGoalsMade"           NUMERIC,
    "fieldGoalsPercentage"     NUMERIC,
    "threePointersAttempted"   NUMERIC,
    "threePointersMade"        NUMERIC,
    "threePointersPercentage"  NUMERIC,
    "freeThrowsAttempted"      NUMERIC,
    "freeThrowsMade"           NUMERIC,
    "freeThrowsPercentage"     NUMERIC,
    "reboundsDefensive"        NUMERIC,
    "reboundsOffensive"        NUMERIC,
    "reboundsTotal"            NUMERIC,
    "foulsPersonal"            NUMERIC,
    turnovers                  NUMERIC,
    "plusMinusPoints"           NUMERIC,

    PRIMARY KEY ("personId", "gameId")
);

CREATE INDEX IF NOT EXISTS idx_nba_stats_player_name
    ON nba_player_stats ("firstName", "lastName");
CREATE INDEX IF NOT EXISTS idx_nba_stats_game_date
    ON nba_player_stats ("gameDate");

-- ============================================================
-- NFL Player Stats
-- ============================================================

CREATE TABLE IF NOT EXISTS nfl_player_stats (
    player_id                   TEXT NOT NULL,
    player_name                 TEXT,
    player_display_name         TEXT,
    position                    TEXT,
    position_group              TEXT,
    headshot_url                TEXT,
    season                      INTEGER NOT NULL,
    week                        INTEGER NOT NULL,
    season_type                 TEXT NOT NULL,
    team                        TEXT,
    opponent_team               TEXT,
    gameday                     DATE,

    -- Passing
    completions                 NUMERIC,
    attempts                    NUMERIC,
    passing_yards               NUMERIC,
    passing_tds                 NUMERIC,
    passing_interceptions       NUMERIC,
    sacks_suffered              NUMERIC,
    sack_yards_lost             NUMERIC,
    sack_fumbles                NUMERIC,
    sack_fumbles_lost           NUMERIC,
    passing_air_yards           NUMERIC,
    passing_yards_after_catch   NUMERIC,
    passing_first_downs         NUMERIC,
    passing_epa                 NUMERIC,
    passing_cpoe                NUMERIC,
    passing_2pt_conversions     NUMERIC,
    pacr                        NUMERIC,

    -- Rushing
    carries                     NUMERIC,
    rushing_yards               NUMERIC,
    rushing_tds                 NUMERIC,
    rushing_fumbles             NUMERIC,
    rushing_fumbles_lost        NUMERIC,
    rushing_first_downs         NUMERIC,
    rushing_epa                 NUMERIC,
    rushing_2pt_conversions     NUMERIC,

    -- Receiving
    receptions                  NUMERIC,
    targets                     NUMERIC,
    receiving_yards             NUMERIC,
    receiving_tds               NUMERIC,
    receiving_fumbles           NUMERIC,
    receiving_fumbles_lost      NUMERIC,
    receiving_air_yards         NUMERIC,
    receiving_yards_after_catch NUMERIC,
    receiving_first_downs       NUMERIC,
    receiving_epa               NUMERIC,
    receiving_2pt_conversions   NUMERIC,
    racr                        NUMERIC,
    target_share                NUMERIC,
    air_yards_share             NUMERIC,
    wopr                        NUMERIC,

    -- Special teams
    special_teams_tds           NUMERIC,

    -- Defense
    def_tackles_solo            NUMERIC,
    def_tackles_with_assist     NUMERIC,
    def_tackle_assists          NUMERIC,
    def_tackles_for_loss        NUMERIC,
    def_tackles_for_loss_yards  NUMERIC,
    def_fumbles_forced          NUMERIC,
    def_sacks                   NUMERIC,
    def_sack_yards              NUMERIC,
    def_qb_hits                 NUMERIC,
    def_interceptions           NUMERIC,
    def_interception_yards      NUMERIC,
    def_pass_defended           NUMERIC,
    def_tds                     NUMERIC,
    def_fumbles                 NUMERIC,
    def_safeties                NUMERIC,

    -- Misc
    misc_yards                  NUMERIC,
    fumble_recovery_own         NUMERIC,
    fumble_recovery_yards_own   NUMERIC,
    fumble_recovery_opp         NUMERIC,
    fumble_recovery_yards_opp   NUMERIC,
    fumble_recovery_tds         NUMERIC,
    penalties                   NUMERIC,
    penalty_yards               NUMERIC,

    -- Returns
    punt_returns                NUMERIC,
    punt_return_yards           NUMERIC,
    kickoff_returns             NUMERIC,
    kickoff_return_yards        NUMERIC,

    -- Field goals
    fg_made                     NUMERIC,
    fg_att                      NUMERIC,
    fg_missed                   NUMERIC,
    fg_blocked                  NUMERIC,
    fg_long                     NUMERIC,
    fg_pct                      NUMERIC,
    fg_made_0_19                NUMERIC,
    fg_made_20_29               NUMERIC,
    fg_made_30_39               NUMERIC,
    fg_made_40_49               NUMERIC,
    fg_made_50_59               NUMERIC,
    fg_made_60_                 NUMERIC,
    fg_missed_0_19              NUMERIC,
    fg_missed_20_29             NUMERIC,
    fg_missed_30_39             NUMERIC,
    fg_missed_40_49             NUMERIC,
    fg_missed_50_59             NUMERIC,
    fg_missed_60_               NUMERIC,
    fg_made_list                TEXT,
    fg_missed_list              TEXT,
    fg_blocked_list             TEXT,
    fg_made_distance            NUMERIC,
    fg_missed_distance          NUMERIC,
    fg_blocked_distance         NUMERIC,

    -- PAT
    pat_made                    NUMERIC,
    pat_att                     NUMERIC,
    pat_missed                  NUMERIC,
    pat_blocked                 NUMERIC,
    pat_pct                     NUMERIC,

    -- Game-winning FG
    gwfg_made                   NUMERIC,
    gwfg_att                    NUMERIC,
    gwfg_missed                 NUMERIC,
    gwfg_blocked                NUMERIC,
    gwfg_distance               NUMERIC,

    -- Fantasy
    fantasy_points              NUMERIC,
    fantasy_points_ppr          NUMERIC,

    PRIMARY KEY (player_id, season, week, season_type)
);

CREATE INDEX IF NOT EXISTS idx_nfl_stats_display_name
    ON nfl_player_stats (player_display_name);
CREATE INDEX IF NOT EXISTS idx_nfl_stats_season_week
    ON nfl_player_stats (season, week);
CREATE INDEX IF NOT EXISTS idx_nfl_stats_gameday
    ON nfl_player_stats (gameday);
