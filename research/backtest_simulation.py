import random
import statistics
from math import comb

import matplotlib.pyplot as plt


def _percentile(values, p):
    if not values:
        return None
    if p <= 0:
        return min(values)
    if p >= 100:
        return max(values)

    sorted_values = sorted(values)
    k = (len(sorted_values) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] + (k - f) * (sorted_values[c] - sorted_values[f])


def _max_drawdown(bankroll_history):
    peak = bankroll_history[0]
    max_dd_abs = 0.0
    max_dd_pct = 0.0
    for bankroll in bankroll_history:
        if bankroll > peak:
            peak = bankroll
        dd_abs = peak - bankroll
        if dd_abs > max_dd_abs:
            max_dd_abs = dd_abs
        if peak > 0:
            dd_pct = dd_abs / peak
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct
    return max_dd_abs, max_dd_pct


def _summarize_runs(run_details):
    finals = [d["final_bankroll"] for d in run_details]
    max_dd_pcts = [d["max_drawdown_pct"] for d in run_details]
    positive_rates = [
        d["positive_return_rate"]
        for d in run_details
        if d["positive_return_rate"] is not None
    ]
    bets_placed = [d["bets_placed"] for d in run_details]
    avg_stakes = [d["avg_stake"] for d in run_details if d["avg_stake"] is not None]
    ruined = sum(1 for d in run_details if d["ruined"])

    return {
        "n": len(run_details),
        "bets_mean": statistics.mean(bets_placed) if bets_placed else None,
        "avg_stake_mean": statistics.mean(avg_stakes) if avg_stakes else None,
        "final_mean": statistics.mean(finals) if finals else None,
        "final_median": statistics.median(finals) if finals else None,
        "final_p05": _percentile(finals, 5),
        "final_p95": _percentile(finals, 95),
        "final_min": min(finals) if finals else None,
        "final_max": max(finals) if finals else None,
        "final_std": statistics.pstdev(finals) if len(finals) > 1 else 0.0,
        "dd_pct_mean": statistics.mean(max_dd_pcts) if max_dd_pcts else None,
        "dd_pct_median": statistics.median(max_dd_pcts) if max_dd_pcts else None,
        "positive_rate_mean": statistics.mean(positive_rates) if positive_rates else None,
        "ruined": ruined,
        "ruin_rate": ruined / len(run_details) if run_details else None,
    }


class Sim:
    def __init__(
        self,
        bankroll,
        unit_size,
        win_rate,
        *,
        unit_pct_of_bankroll=None,
        min_bet=None,
        two_power_total_payout=3.5,
        three_power_total_payout=6.0,
        five_flex_total_payout_by_hits=None,
        verbose=False,
    ):
        self.bankroll = float(bankroll)
        self.orig_bankroll = float(bankroll)
        self.win_rate = float(win_rate)

        self.unit_size = None if unit_size is None else float(unit_size)
        self.unit_pct_of_bankroll = (
            None if unit_pct_of_bankroll is None else float(unit_pct_of_bankroll)
        )

        if self.unit_size is None and self.unit_pct_of_bankroll is None:
            raise ValueError("Provide either unit_size or unit_pct_of_bankroll")
        if self.unit_size is not None and self.unit_size <= 0:
            raise ValueError("unit_size must be > 0")
        if self.unit_pct_of_bankroll is not None and not (0 < self.unit_pct_of_bankroll <= 1):
            raise ValueError("unit_pct_of_bankroll must be in (0, 1]")

        self.min_bet = None if min_bet is None else float(min_bet)
        if self.min_bet is not None and self.min_bet < 0:
            raise ValueError("min_bet must be >= 0")

        self.two_power_total_payout = float(two_power_total_payout)
        self.three_power_total_payout = float(three_power_total_payout)

        if five_flex_total_payout_by_hits is None:
            five_flex_total_payout_by_hits = {5: 10.0, 4: 2.0, 3: 0.4}
        self.five_flex_total_payout_by_hits = {
            int(k): float(v) for k, v in five_flex_total_payout_by_hits.items()
        }

        self.verbose = verbose
        self._last_stake = 0.0

    def _stake_size(self):
        if self.unit_pct_of_bankroll is not None:
            stake = self.bankroll * self.unit_pct_of_bankroll
            if self.min_bet is not None:
                stake = max(stake, self.min_bet)
            return max(stake, 0.0)
        return max(self.unit_size, 0.0)

    def stake_description(self):
        if self.unit_pct_of_bankroll is not None:
            desc = f"{self.unit_pct_of_bankroll * 100:.2f}% of bankroll"
            if self.min_bet is not None:
                desc += f" (min ${self.min_bet:.2f})"
            return desc
        return f"${self.unit_size:.2f} fixed"

    def _count_hits(self, legs):
        hits = 0
        for _ in range(legs):
            if random.random() < self.win_rate:
                hits += 1
        return hits

    def _apply_total_payout(self, total_payout, label, hits):
        stake = self._stake_size()
        self._last_stake = stake

        self.bankroll += stake * (total_payout - 1)

        if self.verbose:
            result = "positive" if total_payout > 1 else "negative"
            print(
                f"{label} {result}, hits={hits}, payout={total_payout:.2f}x, "
                f"stake={stake:.2f}, bankroll: {self.bankroll:.2f}"
            )

        return total_payout > 1

    def two_power(self):
        hits = self._count_hits(2)
        total_payout = self.two_power_total_payout if hits == 2 else 0.0
        return self._apply_total_payout(total_payout, "2 power", hits)

    def three_power(self):
        hits = self._count_hits(3)
        total_payout = self.three_power_total_payout if hits == 3 else 0.0
        return self._apply_total_payout(total_payout, "3 power", hits)

    def five_flex(self):
        hits = self._count_hits(5)
        total_payout = self.five_flex_total_payout_by_hits.get(hits, 0.0)
        return self._apply_total_payout(total_payout, "5 flex", hits)

    def get_slip_profile(self, slip_type):
        if slip_type == "2_power":
            return {
                "legs": 2,
                "payout_by_hits": {2: self.two_power_total_payout},
            }
        if slip_type == "3_power":
            return {
                "legs": 3,
                "payout_by_hits": {3: self.three_power_total_payout},
            }
        if slip_type == "5_flex":
            return {
                "legs": 5,
                "payout_by_hits": dict(self.five_flex_total_payout_by_hits),
            }
        raise ValueError(f"Unknown slip_type: {slip_type!r}")

    def run_sim(self, slip_type, num_bets, *, return_details=False):
        bankroll_history = [self.bankroll]
        positive_returns = 0
        bets_placed = 0
        total_staked = 0.0

        for _ in range(num_bets):
            if slip_type == "2_power":
                positive = self.two_power()
            elif slip_type == "3_power":
                positive = self.three_power()
            elif slip_type == "5_flex":
                positive = self.five_flex()
            else:
                raise ValueError(f"Unknown slip_type: {slip_type!r}")

            if positive:
                positive_returns += 1

            bets_placed += 1
            total_staked += self._last_stake
            bankroll_history.append(self.bankroll)

            if self.bankroll <= 0:
                break

        non_positive = bets_placed - positive_returns
        self.bankroll = self.orig_bankroll

        if not return_details:
            return bankroll_history

        max_dd_abs, max_dd_pct = _max_drawdown(bankroll_history)
        details = {
            "slip_type": slip_type,
            "bets_placed": bets_placed,
            "positive_returns": positive_returns,
            "non_positive_returns": non_positive,
            "positive_return_rate": positive_returns / bets_placed if bets_placed else None,
            "avg_stake": total_staked / bets_placed if bets_placed else None,
            "final_bankroll": bankroll_history[-1],
            "min_bankroll": min(bankroll_history),
            "max_bankroll": max(bankroll_history),
            "max_drawdown_abs": max_dd_abs,
            "max_drawdown_pct": max_dd_pct,
            "ruined": min(bankroll_history) <= 0,
        }
        return bankroll_history, details


def _theoretical_metrics(sim, slip_type):
    profile = sim.get_slip_profile(slip_type)
    legs = profile["legs"]
    payout_by_hits = profile["payout_by_hits"]

    expected_total_payout = 0.0
    positive_prob = 0.0

    for hits in range(legs + 1):
        prob = comb(legs, hits) * (sim.win_rate**hits) * ((1 - sim.win_rate) ** (legs - hits))
        payout = payout_by_hits.get(hits, 0.0)
        expected_total_payout += prob * payout
        if payout > 1:
            positive_prob += prob

    ev_units = expected_total_payout - 1.0

    if sim.unit_pct_of_bankroll is not None:
        start_stake = sim.orig_bankroll * sim.unit_pct_of_bankroll
    else:
        start_stake = sim.unit_size

    ev_dollars_at_start = ev_units * start_stake

    return {
        "legs": legs,
        "expected_total_payout": expected_total_payout,
        "positive_prob": positive_prob,
        "ev_units": ev_units,
        "ev_dollars_at_start": ev_dollars_at_start,
        "payout_by_hits": payout_by_hits,
    }


def _print_summary(sim, slip_type, num_bets, num_sims, run_details):
    summary = _summarize_runs(run_details)
    theory = _theoretical_metrics(sim, slip_type)

    payout_map = ", ".join(
        f"{hits}/{theory['legs']}={payout:.2f}x"
        for hits, payout in sorted(theory["payout_by_hits"].items(), reverse=True)
    )

    print("---- Simulation Summary ----")
    print(f"slip_type: {slip_type} | bets/sim: {num_bets} | sims: {num_sims}")
    print(f"start_bankroll: {sim.orig_bankroll:.2f} | stake: {sim.stake_description()}")
    print(f"leg win_rate (assumed independent): {sim.win_rate:.4f}")
    print(f"payouts: {payout_map}")
    print(f"theoretical positive-return prob: {theory['positive_prob']:.4f}")
    print(
        f"theoretical EV/bet: {theory['ev_units']:+.4f} units ({theory['ev_dollars_at_start']:+.2f} $ at start stake)"
    )
    if summary["positive_rate_mean"] is not None:
        print(f"observed positive-return rate (mean): {summary['positive_rate_mean']:.4f}")
    if summary["avg_stake_mean"] is not None:
        print(f"average stake used (mean): {summary['avg_stake_mean']:.2f}")
    print(f"mean bets placed (ruin stops early): {summary['bets_mean']:.1f}")
    print(
        "final bankroll: "
        f"mean={summary['final_mean']:.2f}, median={summary['final_median']:.2f}, "
        f"p05={summary['final_p05']:.2f}, p95={summary['final_p95']:.2f}, "
        f"min={summary['final_min']:.2f}, max={summary['final_max']:.2f}, sd={summary['final_std']:.2f}"
    )
    print(
        f"max drawdown: mean={summary['dd_pct_mean']:.2%}, median={summary['dd_pct_median']:.2%}"
    )
    print(f"ruin: {summary['ruined']}/{summary['n']} ({summary['ruin_rate']:.2%})")
    print()


if __name__ == "__main__":
    slip_types = ["2_power", "3_power", "5_flex"]
    num_bets = 500
    num_sims = 500

    sim = Sim(
        bankroll=1250,
        unit_size=25,
        win_rate=0.555,
        unit_pct_of_bankroll=.02,
        min_bet=25,
        two_power_total_payout=3.5,
        three_power_total_payout=6.5,
        five_flex_total_payout_by_hits={5: 10.0, 4: 2.5},
        verbose=False,
    )

    fig, axes = plt.subplots(len(slip_types), 1, sharex=True, figsize=(10, 10))
    if len(slip_types) == 1:
        axes = [axes]

    for axis, slip_type in zip(axes, slip_types):
        run_details = []
        for _ in range(num_sims):
            history, details = sim.run_sim(slip_type, num_bets, return_details=True)
            run_details.append(details)
            axis.plot(history, linewidth=0.5)

        _print_summary(sim, slip_type, num_bets, num_sims, run_details)

        theory = _theoretical_metrics(sim, slip_type)
        axis.set_title(
            f"{slip_type}: {num_sims} sims, {num_bets} bets, stake={sim.stake_description()}, "
            f"win%={sim.win_rate*100:.2f}, EV={theory['ev_units']:+.3f}u"
        )
        axis.set_ylabel("Bankroll $")
        axis.axhline(sim.orig_bankroll, color="black")
        axis.axhline(0, color="red")

    axes[-1].set_xlabel("# Bets")
    plt.tight_layout()
    plt.show()
