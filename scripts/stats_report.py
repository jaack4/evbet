#!/usr/bin/env python3
"""
Unified CLI for displaying betting performance statistics.
Replaces stats_report.py, nfl_stats_report.py, nba_stats_report.py,
and combined_stats_report.py.
"""

import os
import sys
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from propev.logging_config import setup_logging
from propev.config import DATABASE_URL
from propev.db.database import Database
from propev.sports.registry import (
    get_cli_sport_choices,
    get_sport,
    list_sports,
    normalize_requested_sport,
)

setup_logging()


def display_sport_stats(db, sport, min_ev=None, min_mean_diff=None):
    print(f"\nOVERALL {sport} STATISTICS")
    print("-" * 60)
    stats = db.get_win_loss_stats(sport, min_ev=min_ev, min_mean_diff=min_mean_diff)

    if not stats or stats["total_bets"] == 0:
        print(f"No graded {sport} bets found matching the specified filters.")
        return False

    print(f"Total Bets Graded:    {stats['total_bets']}")
    print(f"Wins:                 {stats['wins']}")
    print(f"Losses:               {stats['losses']}")
    print(f"Win Rate:             {stats['win_rate']}%")
    print(f"Average EV (All):     {stats['total_ev']:.2f}%")
    if stats["avg_ev_won"]:
        print(f"Average EV (Wins):    {stats['avg_ev_won']:.2f}%")
    if stats["avg_ev_lost"]:
        print(f"Average EV (Losses):  {stats['avg_ev_lost']:.2f}%")
    if stats["first_bet_date"]:
        print(f"Date Range:           {stats['first_bet_date']} to {stats['last_bet_date']}")

    print("\n" + "-" * 60)
    print(f"PERFORMANCE BY BOOKMAKER ({sport})")
    print("-" * 60)
    bookmaker_stats = db.get_win_loss_by_bookmaker(
        sport, min_ev=min_ev, min_mean_diff=min_mean_diff
    )
    if bookmaker_stats:
        print(f"{'Bookmaker':<15} {'Bets':>6} {'Wins':>6} {'Losses':>6} {'Win%':>7} {'Avg EV':>8}")
        print("-" * 60)
        for row in bookmaker_stats:
            print(
                f"{row['bookmaker']:<15} {row['total_bets']:>6} {row['wins']:>6} "
                f"{row['losses']:>6} {row['win_rate']:>6}% {row['avg_ev']:>7.2f}%"
            )

    print("\n" + "-" * 60)
    print(f"PERFORMANCE BY MARKET TYPE ({sport})")
    print("-" * 60)
    market_stats = db.get_win_loss_by_market(
        sport, min_ev=min_ev, min_mean_diff=min_mean_diff
    )
    if market_stats:
        print(f"{'Market':<30} {'Bets':>6} {'Wins':>6} {'Losses':>6} {'Win%':>7} {'Avg EV':>8}")
        print("-" * 60)
        for row in market_stats[:15]:
            name = row["market"].replace("player_", "")
            print(
                f"{name:<30} {row['total_bets']:>6} {row['wins']:>6} "
                f"{row['losses']:>6} {row['win_rate']:>6}% {row['avg_ev']:>7.2f}%"
            )

    return True


def display_combined_stats(min_ev=None, min_mean_diff=None):
    filters = []
    if min_ev is not None:
        filters.append(f"EV >= {min_ev}%")
    if min_mean_diff is not None:
        filters.append(f"Mean Diff >= {min_mean_diff}")

    label = f"({', '.join(filters)})" if filters else "(ALL BETS)"

    print("\n" + "=" * 70)
    print(f"COMBINED BETTING PERFORMANCE REPORT {label}")
    print("=" * 70 + "\n")

    with Database() as db:
        sport_rows = []
        for sport_spec in list_sports():
            sport_stats = db.get_win_loss_stats(
                sport_spec.sport_title,
                min_ev=min_ev,
                min_mean_diff=min_mean_diff,
            )
            sport_rows.append((sport_spec, sport_stats))

        print("SPORT COMPARISON")
        print("-" * 70)
        print(f"{'Sport':<10} {'Bets':>8} {'Wins':>8} {'Losses':>8} {'Win%':>8} {'Avg EV':>10}")
        print("-" * 70)

        active_rows = []
        for sport_spec, s in sport_rows:
            if s and s["total_bets"] > 0:
                active_rows.append((sport_spec, s))
                print(
                    f"{sport_spec.sport_title:<10} {s['total_bets']:>8} {s['wins']:>8} "
                    f"{s['losses']:>8} {s['win_rate']:>7}% {s['total_ev']:>9.2f}%"
                )
            else:
                print(
                    f"{sport_spec.sport_title:<10} {'N/A':>8} {'N/A':>8} "
                    f"{'N/A':>8} {'N/A':>8} {'N/A':>10}"
                )

        if active_rows:
            total_bets = sum(stats["total_bets"] for _, stats in active_rows)
            total_wins = sum(stats["wins"] for _, stats in active_rows)
            total_losses = sum(stats["losses"] for _, stats in active_rows)
            combined_wr = round(total_wins / total_bets * 100, 2) if total_bets else 0
            combined_ev = (
                sum(stats["total_ev"] * stats["total_bets"] for _, stats in active_rows)
            ) / total_bets
            print("-" * 70)
            print(
                f"{'COMBINED':<10} {total_bets:>8} {total_wins:>8} "
                f"{total_losses:>8} {combined_wr:>7}% {combined_ev:>9.2f}%"
            )

        print("\n" + "=" * 70 + "\n")

        for sport_spec, s in sport_rows:
            if s and s["total_bets"] > 0:
                print(f"{sport_spec.sport_title} DETAILED STATISTICS")
                print("-" * 70)
                print(f"Total Bets:           {s['total_bets']}")
                print(f"Win Rate:             {s['win_rate']}%")
                if s["avg_ev_won"]:
                    print(f"Average EV (Wins):    {s['avg_ev_won']:.2f}%")
                if s["avg_ev_lost"]:
                    print(f"Average EV (Losses):  {s['avg_ev_lost']:.2f}%")
                print()

        print("=" * 70)
        print("TOP PERFORMING MARKETS (COMBINED)")
        print("-" * 70)

        all_markets = []
        for sport_spec, _ in sport_rows:
            mlist = db.get_win_loss_by_market(
                sport_spec.sport_title,
                min_ev=min_ev,
                min_mean_diff=min_mean_diff,
            )
            for m in mlist:
                if m["total_bets"] >= 10:
                    all_markets.append(
                        {
                            "sport": sport_spec.sport_title,
                            "market": m["market"].replace("player_", ""),
                            "total_bets": m["total_bets"],
                            "win_rate": m["win_rate"],
                            "avg_ev": m["avg_ev"],
                        }
                    )

        all_markets.sort(key=lambda x: x["win_rate"], reverse=True)

        if all_markets:
            print(f"{'Market':<25} {'Sport':<6} {'Bets':>6} {'Win%':>7} {'Avg EV':>8}")
            print("-" * 70)
            for m in all_markets[:20]:
                print(
                    f"{m['market']:<25} {m['sport']:<6} {m['total_bets']:>6} "
                    f"{m['win_rate']:>6}% {m['avg_ev']:>7.2f}%"
                )

        print("\n" + "=" * 70 + "\n")


def main():
    if not DATABASE_URL:
        print("ERROR: DATABASE_URL environment variable is not set!")
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="Display betting performance statistics",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Examples:
  python scripts/stats_report.py
  python scripts/stats_report.py --sport nfl
  python scripts/stats_report.py --min-ev 5
  python scripts/stats_report.py --sport nba --min-mean-diff 0.5
""",
    )
    parser.add_argument(
        "--sport",
        type=str,
        default="both",
        choices=get_cli_sport_choices(),
    )
    parser.add_argument("--min-ev", type=float, default=None)
    parser.add_argument("--min-mean-diff", type=float, default=None)
    args = parser.parse_args()

    sport = normalize_requested_sport(args.sport)
    if sport is None:
        display_combined_stats(min_ev=args.min_ev, min_mean_diff=args.min_mean_diff)
    else:
        sport_spec = get_sport(sport)
        sport_title = sport_spec.sport_title
        print("\n" + "=" * 60)
        print(f"{sport_title} BETTING PERFORMANCE REPORT")
        print("=" * 60 + "\n")
        with Database() as db:
            display_sport_stats(
                db,
                sport_title,
                min_ev=args.min_ev,
                min_mean_diff=args.min_mean_diff,
            )
        print("\n" + "=" * 60 + "\n")


if __name__ == "__main__":
    main()
