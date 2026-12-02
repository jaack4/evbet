# evbet

Finds positive expected value (+EV) player prop bets on pick'em apps like PrizePicks, Underdog, Betr and Pick6. It compares their lines against sharp sportsbooks such as FanDuel, DraftKings and Pinnacle.

It supports NFL, NBA, NCAAB, WNBA, MLB and NHL.

## How it works

1. **Fetch odds.** Pull player prop lines from [The Odds API](https://the-odds-api.com) for pick'em apps and sharp books.
2. **Devig.** Remove the sharp books' vig to get fair over/under probabilities.
3. **Find the true mean.** Combine the sharp line with the player's historical variance to estimate where the sharp market thinks the stat will land.
4. **Price the pick'em line.** Estimate the probability of hitting the pick'em app's line, which is often a different number. Uses a normal, Poisson or negative-binomial model, depending on the market.
5. **Calculate EV.** Compare that probability to the app's effective payout (about -119, or -115 for Underdog) and store the +EV bets in PostgreSQL.
6. **Grade results.** Once games finish, settle each bet as a win or loss from actual box scores, so the model's hit rate can be tracked.

A FastAPI server exposes the bets, history and hit rates over REST.

## Quick start

Requires Python 3.10+, PostgreSQL and an Odds API key.

```bash
git clone https://github.com/jaack4/evbet.git
cd evbet
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env              # add your API_KEY and DATABASE_URL
psql "$DATABASE_URL" -f schema.sql

python scripts/update_stats.py --sport both --run-once   # load player stats
python scripts/scheduler.py --sport nba                  # find EV bets every 15 min
```

Check the current bets:

```bash
python scripts/query_bets.py
```

## Running it

| Command | What it does |
|---|---|
| `scripts/scheduler.py` | Fetches odds and stores +EV bets on a loop |
| `scripts/results_scheduler.py` | Grades finished bets |
| `scripts/update_stats.py` | Refreshes player stats (nflreadpy for NFL, Kaggle for NBA) |
| `scripts/arbitrage_scheduler.py` | Finds cross-book arbitrage opportunities |
| `scripts/api.py` | Starts the REST API on `:8000` |
| `scripts/stats_report.py` | Prints win rates by sport, book and market |

Most scripts take `--sport` with a sport name, `both` or `all`, and `--help` lists the options.

## Configuration

Settings are read from environment variables. See [`.env.example`](.env.example). Defaults for markets, books and thresholds are in [`propev/config.py`](propev/config.py).

The Odds API free tier allows 500 requests a month. Player props use roughly one request per game per update, so use a longer `UPDATE_INTERVAL_MINUTES` or a paid plan.

## Project layout

```
propev/      core package: odds client, EV models, DB access, sport registry
scripts/     runnable entry points
research/    standalone model-testing and simulation scripts
docs/        architecture notes and API reference
schema.sql   PostgreSQL schema
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for internals and [docs/API.md](docs/API.md) for the REST endpoints.

## Disclaimer

This is for research and education. It isn't financial advice, and +EV estimates can be wrong. Sports betting and pick'em contests are illegal or restricted in many places, so check your local laws. Bet responsibly.

## License

[MIT](LICENSE)
