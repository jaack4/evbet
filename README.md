<div align="center">

<img src="assets/icon.svg" width="72" height="72" alt="evbet icon">

# evbet

**Open-source +EV player prop & arbitrage backend powering [clearlineodds.com](https://clearlineodds.com).**

[![Website](https://img.shields.io/badge/Live-clearlineodds.com-0f172a)](https://clearlineodds.com)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-REST_API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

---

`evbet` is the backend engine behind **[clearlineodds.com](https://clearlineodds.com)**. It pulls live player prop lines from [The Odds API](https://the-odds-api.com), devigs sharp sportsbooks (FanDuel, DraftKings, Pinnacle), models true hit probabilities using historical player variance, and identifies positive expected value (+EV) picks on DFS pick'em platforms like PrizePicks, Underdog, Betr, and Pick6.

It also includes a cross-book arbitrage scanner, automated box-score result grading, and a FastAPI server that powers the Clearline Odds web app.

```text
TOP ACTIVE EV BETS
───────────────────────────────────────────────────────────────────────────────
1. Patrick Mahomes — player_pass_yds (NFL)
   Buffalo Bills @ Kansas City Chiefs · PrizePicks · Over 275.5
   Price: 1.84 (-119) | True Prob: 58.8% | EV: +8.2% | Sharp Mean: 285.3

2. LeBron James — player_points (NBA)
   Golden State Warriors @ LA Lakers · Underdog · Over 24.5
   Price: 1.87 (-115) | True Prob: 56.1% | EV: +4.9% | Sharp Mean: 26.8
```

## Features

- **Multi-sport coverage** — Supports **NFL**, **NBA**, **NCAAB**, **WNBA**, **MLB**, and **NHL** through a central sport registry (`propev/sports/registry.py`).
- **Statistical EV modeling** — Multiplicatively devigs sharp-book lines, infers the market's true mean using historical player standard deviations, and prices pick'em lines with normal, Poisson, or negative-binomial distributions depending on the market.
- **Pick'em & book normalization** — Normalizes fixed-payout DFS apps (`prizepicks`, `underdog`, `betr_us_dfs`, `pick6`) to their effective American odds (`-115` for Underdog, `-119` default) while keeping variable-price books (like Bovada) as quoted.
- **Cross-book arbitrage scanner** — Scans sportsbook markets for risk-free arbitrage opportunities (`scripts/arbitrage_scheduler.py`) and exposes active arbs with direct deep links and bet limits.
- **Automated grading & hit-rate tracking** — Pulls completed player box scores (`nflreadpy` for NFL, Kaggle datasets for NBA), settles stored bets as wins or losses, and tracks hit rates by sport, bookmaker, and market.
- **FastAPI REST API** — Serves active bets, arbitrage opportunities, games, historical hit rates, saved bets, and user slip tracking behind `X-API-KEY` auth.

## How It Works

```text
The Odds API ──▶ Devig sharp books ──▶ Implied true mean (μ, σ)
                                              │
PostgreSQL ◀── Calculate EV% ◀── Price pick'em line (Normal / Poisson / NegBin)
    │
    ├──▶ FastAPI REST API (clearlineodds.com)
    └──▶ Results scheduler (grades finished bets from box scores)
```

## Quick Start

Requires **Python 3.10+**, **PostgreSQL**, and an API key from [The Odds API](https://the-odds-api.com).

```bash
git clone https://github.com/jaack4/evbet.git
cd evbet
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env              # add API_KEY and DATABASE_URL
psql "$DATABASE_URL" -f schema.sql

python scripts/update_stats.py --sport both --run-once   # load player stats
python scripts/scheduler.py --sport nba                  # scan +EV bets on a loop
```

Inspect active bets in the terminal or launch the REST API:

```bash
python scripts/query_bets.py
python scripts/api.py              # starts FastAPI on :8000
```

## Scripts

| Command | Description |
| :--- | :--- |
| `scripts/scheduler.py` | Fetches odds and stores +EV bets on a schedule |
| `scripts/arbitrage_scheduler.py` | Scans bookmakers for cross-book arbitrage opportunities |
| `scripts/results_scheduler.py` | Grades finished bets against actual player box scores |
| `scripts/update_stats.py` | Refreshes NFL (`nflreadpy`) and NBA (Kaggle) player stats tables |
| `scripts/api.py` | Runs the FastAPI REST server (`:8000`) |
| `scripts/query_bets.py` | Prints top active +EV bets from PostgreSQL |
| `scripts/stats_report.py` | Displays graded win rates by sport, bookmaker, and market |

Most scripts accept `--sport <slug|both|all>` and `--help` for full options.

## Configuration

Runtime settings are loaded from environment variables — see [`.env.example`](.env.example). Market lists, default bookmakers, and EV thresholds live in [`propev/config.py`](propev/config.py).

> **Odds API usage:** The free tier includes 500 requests/month, and player props cost roughly one request per game per scan. Increase `UPDATE_INTERVAL_MINUTES` or use a paid plan for continuous operation.

## Project Layout

```text
evbet/
├── propev/        # Core package: Odds API client, EV & arb models, DB layer, sport registry
├── scripts/       # Schedulers, FastAPI server, and CLI utilities
├── research/      # Standalone backtesting, EV model evaluation, and Monte Carlo slip sims
├── docs/          # Architecture guide and REST API reference
├── schema.sql     # PostgreSQL schema
└── .env.example   # Environment variable template
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for pipeline internals and [`docs/API.md`](docs/API.md) for the full REST API reference.

## Disclaimer

For educational and research purposes only. Nothing here is financial or betting advice, and +EV model estimates carry uncertainty. Sports betting and DFS pick'em contests are restricted in many jurisdictions — check your local laws and bet responsibly.

## License

[MIT](LICENSE)
