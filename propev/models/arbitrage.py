"""
Data models and calculation logic for bookmaker arbitrage scanning.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
import logging
import math
from typing import Any

import pandas as pd

from propev.data.odds_api import get_odds

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ArbitrageQuote:
    """A normalized price for one outcome at one bookmaker."""

    bookmaker_key: str
    bookmaker_title: str
    outcome_name: str
    price: float
    point: float | None = None
    outcome_description: str | None = None
    bookmaker_link: str | None = None
    market_link: str | None = None
    outcome_link: str | None = None
    link: str | None = None
    bet_limit: float | None = None
    bookmaker_last_update: str | None = None
    market_last_update: str | None = None
    raw_outcome: dict[str, Any] = field(default_factory=dict)

    @property
    def implied_probability(self) -> float:
        return 1.0 / self.price if self.price > 0 else float("inf")

    @property
    def selection_key(self) -> tuple[str, str | None, float | None]:
        return (self.outcome_name, self.outcome_description, self.point)

    @property
    def selection_label(self) -> str:
        if self.outcome_description:
            return f"{self.outcome_description} - {self.outcome_name}"
        return self.outcome_name

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["implied_probability"] = self.implied_probability
        data["selection_label"] = self.selection_label
        return data


@dataclass(slots=True)
class ArbitrageMarket:
    """A normalized market instance for one event."""

    event_id: str
    sport_key: str
    sport_title: str
    commence_time: str
    home_team: str
    away_team: str
    market_key: str
    market_scope: str
    quotes: list[ArbitrageQuote] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "sport_key": self.sport_key,
            "sport_title": self.sport_title,
            "commence_time": self.commence_time,
            "home_team": self.home_team,
            "away_team": self.away_team,
            "market_key": self.market_key,
            "market_scope": self.market_scope,
            "quotes": [quote.as_dict() for quote in self.quotes],
        }


@dataclass(slots=True)
class ArbitrageOpportunity:
    """A detected arbitrage setup across two or more mutually exclusive outcomes."""

    event_id: str
    sport_key: str
    sport_title: str
    commence_time: str
    home_team: str
    away_team: str
    market_key: str
    market_scope: str
    quotes: list[ArbitrageQuote]
    all_quotes: list[ArbitrageQuote]
    implied_probability_sum: float
    edge_percent: float

    @property
    def event_label(self) -> str:
        return f"{self.away_team} @ {self.home_team}"

    @property
    def bookmaker_keys(self) -> list[str]:
        return sorted({quote.bookmaker_key for quote in self.quotes})

    def as_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "sport_key": self.sport_key,
            "sport_title": self.sport_title,
            "commence_time": self.commence_time,
            "home_team": self.home_team,
            "away_team": self.away_team,
            "event_label": self.event_label,
            "market_key": self.market_key,
            "market_scope": self.market_scope,
            "selection_count": len(self.quotes),
            "bookmaker_keys": self.bookmaker_keys,
            "implied_probability_sum": self.implied_probability_sum,
            "edge_percent": self.edge_percent,
            "quotes": [quote.as_dict() for quote in self.quotes],
            "all_quotes": [quote.as_dict() for quote in self.all_quotes],
        }


def _normalize_point(value: Any) -> float | None:
    """Normalize line values so comparable markets group together reliably."""
    if value is None:
        return None
    try:
        return round(float(value), 4)
    except (TypeError, ValueError):
        return None


def _normalize_numeric(value: Any) -> float | None:
    """Convert numeric-like values into floats when possible."""
    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_link(payload: dict[str, Any] | None) -> str | None:
    """Return the link field from an Odds API payload when present."""
    if not isinstance(payload, dict):
        return None

    value = payload.get("link")
    return str(value) if value not in (None, "") else None


def _extract_bet_limit(*payloads: dict[str, Any] | None) -> float | None:
    """Return the first available bet-limit value from quote ancestry."""
    candidate_keys = ("bet_limit", "betLimit", "bet_limits", "betLimits")

    for payload in payloads:
        if not isinstance(payload, dict):
            continue

        for key in candidate_keys:
            if key in payload:
                bet_limit = _normalize_numeric(payload.get(key))
                if bet_limit is not None:
                    return bet_limit

    return None


def _format_point(value: float | None) -> str:
    """Format points for display without noisy trailing zeroes."""
    if value is None:
        return "none"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _split_market_outcomes(market: dict) -> dict[tuple[Any, ...], list[dict]]:
    """
    Split a market into comparable sub-markets.

    This keeps the grouping simple while still supporting the common cases:
    - ``h2h``: one group for the whole market
    - ``spreads`` / ``totals``: one group per absolute point
    - player / team props: one group per description + point
    """
    outcomes = market.get("outcomes") or []
    if not outcomes:
        return {}

    has_description = any(outcome.get("description") for outcome in outcomes)
    has_point = any(outcome.get("point") is not None for outcome in outcomes)
    groups: dict[tuple[Any, ...], list[dict]] = defaultdict(list)

    if has_description:
        for outcome in outcomes:
            description = outcome.get("description")
            point = _normalize_point(outcome.get("point"))
            groups[(description, point)].append(outcome)
        return dict(groups)

    if has_point:
        for outcome in outcomes:
            point = _normalize_point(outcome.get("point"))
            abs_point = abs(point) if point is not None else None
            groups[(abs_point,)].append(outcome)
        return dict(groups)

    return {("main",): outcomes}


def _market_scope_label(group_key: tuple[Any, ...]) -> str:
    """Create a short human-readable label for a grouped market instance."""
    if group_key == ("main",):
        return "main"

    non_null_parts = [part for part in group_key if part not in (None, "", "main")]
    if not non_null_parts:
        return "main"

    formatted_parts = []
    for part in non_null_parts:
        if isinstance(part, float):
            formatted_parts.append(_format_point(part))
        else:
            formatted_parts.append(str(part))
    return " | ".join(formatted_parts)


def normalize_event_markets(event: dict) -> list[ArbitrageMarket]:
    """Flatten raw Odds API bookmaker data into grouped market instances."""
    grouped_markets: dict[tuple[str, tuple[Any, ...]], ArbitrageMarket] = {}

    for bookmaker in event.get("bookmakers", []):
        bookmaker_key = bookmaker.get("key", "")
        bookmaker_title = bookmaker.get("title", bookmaker_key)
        bookmaker_last_update = bookmaker.get("last_update")
        bookmaker_link = _extract_link(bookmaker)

        for market in bookmaker.get("markets", []):
            market_key = market.get("key", "")
            market_last_update = market.get("last_update")
            market_link = _extract_link(market)
            subgroups = _split_market_outcomes(market)

            for group_key, grouped_outcomes in subgroups.items():
                signature = (market_key, group_key)
                if signature not in grouped_markets:
                    grouped_markets[signature] = ArbitrageMarket(
                        event_id=event["id"],
                        sport_key=event["sport_key"],
                        sport_title=event["sport_title"],
                        commence_time=event["commence_time"],
                        home_team=event["home_team"],
                        away_team=event["away_team"],
                        market_key=market_key,
                        market_scope=_market_scope_label(group_key),
                    )

                arbitrage_market = grouped_markets[signature]
                for outcome in grouped_outcomes:
                    arbitrage_market.quotes.append(
                        ArbitrageQuote(
                            bookmaker_key=bookmaker_key,
                            bookmaker_title=bookmaker_title,
                            outcome_name=str(outcome.get("name", "")),
                            price=float(outcome.get("price", 0)),
                            point=_normalize_point(outcome.get("point")),
                            outcome_description=outcome.get("description"),
                            bookmaker_link=bookmaker_link,
                            market_link=market_link,
                            outcome_link=_extract_link(outcome),
                            link=(
                                _extract_link(outcome)
                                or market_link
                                or bookmaker_link
                            ),
                            bet_limit=_extract_bet_limit(outcome, market, bookmaker),
                            bookmaker_last_update=bookmaker_last_update,
                            market_last_update=market_last_update,
                            raw_outcome=dict(outcome),
                        )
                    )

    return list(grouped_markets.values())


def _best_quotes_by_selection(quotes: list[ArbitrageQuote]) -> list[ArbitrageQuote]:
    """Select the highest price available for each outcome."""
    best_quotes: dict[tuple[str, str | None, float | None], ArbitrageQuote] = {}
    for quote in quotes:
        if quote.price <= 0:
            continue
        existing = best_quotes.get(quote.selection_key)
        if existing is None or quote.price > existing.price:
            best_quotes[quote.selection_key] = quote
    return list(best_quotes.values())


def _is_complementary_spread_pair(
    first_quote: ArbitrageQuote,
    second_quote: ArbitrageQuote,
) -> bool:
    """Return whether two spread quotes are opposite sides of the same handicap."""
    if first_quote.outcome_name == second_quote.outcome_name:
        return False

    if first_quote.point is None or second_quote.point is None:
        return False

    if math.isclose(first_quote.point, 0.0, abs_tol=1e-4) and math.isclose(
        second_quote.point,
        0.0,
        abs_tol=1e-4,
    ):
        return True

    return math.isclose(first_quote.point + second_quote.point, 0.0, abs_tol=1e-4)


def _best_spread_pair(quotes: list[ArbitrageQuote]) -> list[ArbitrageQuote]:
    """Select the best valid opposite-side spread pair for arbitrage evaluation."""
    valid_quotes = [quote for quote in quotes if quote.price > 0]
    best_pair: tuple[ArbitrageQuote, ArbitrageQuote] | None = None
    best_implied_probability_sum = float("inf")

    for index, first_quote in enumerate(valid_quotes):
        for second_quote in valid_quotes[index + 1 :]:
            if not _is_complementary_spread_pair(first_quote, second_quote):
                continue

            implied_probability_sum = (
                first_quote.implied_probability + second_quote.implied_probability
            )
            if implied_probability_sum < best_implied_probability_sum:
                best_pair = (first_quote, second_quote)
                best_implied_probability_sum = implied_probability_sum

    if best_pair is None:
        return []

    return list(best_pair)


def _best_quotes_for_market(market: ArbitrageMarket) -> list[ArbitrageQuote]:
    """Select the best mutually exclusive quote set for a market."""
    if market.market_key == "spreads":
        return _best_spread_pair(market.quotes)
    return _best_quotes_by_selection(market.quotes)


def _quote_payload(quote: ArbitrageQuote) -> dict[str, Any]:
    """Serialize the quote fields the API needs for display and fallbacks."""
    return {
        "selection_label": quote.selection_label,
        "outcome_name": quote.outcome_name,
        "outcome_description": quote.outcome_description,
        "bookmaker_key": quote.bookmaker_key,
        "bookmaker_title": quote.bookmaker_title,
        "price": quote.price,
        "implied_probability": quote.implied_probability,
        "point": quote.point,
        "bookmaker_link": quote.bookmaker_link,
        "market_link": quote.market_link,
        "outcome_link": quote.outcome_link,
        "link": quote.link,
        "bet_limit": quote.bet_limit,
    }


def _alternative_quotes_for_selection(
    primary_quote: ArbitrageQuote,
    all_quotes: list[ArbitrageQuote],
) -> list[dict[str, Any]]:
    """Return one fallback quote per other bookmaker for the same selection."""
    fallback_quotes: dict[str, ArbitrageQuote] = {}

    for quote in all_quotes:
        if quote.selection_key != primary_quote.selection_key or quote.price <= 0:
            continue
        if quote.bookmaker_key == primary_quote.bookmaker_key:
            continue

        existing = fallback_quotes.get(quote.bookmaker_key)
        if existing is None or quote.price > existing.price:
            fallback_quotes[quote.bookmaker_key] = quote

    return [
        _quote_payload(quote)
        for quote in sorted(
            fallback_quotes.values(),
            key=lambda quote: (-quote.price, quote.bookmaker_key),
        )
    ]


def build_opportunities(
    odds: list[dict] | None,
    *,
    min_edge_percent: float = 0.0,
) -> list[ArbitrageOpportunity]:
    """Build arbitrage opportunities from raw ``get_odds`` event data."""
    if not odds:
        return []

    opportunities: list[ArbitrageOpportunity] = []

    for event in odds:
        for market in normalize_event_markets(event):
            best_quotes = _best_quotes_for_market(market)
            if len(best_quotes) < 2:
                continue

            implied_probability_sum = sum(
                quote.implied_probability for quote in best_quotes
            )
            if (
                not math.isfinite(implied_probability_sum)
                or implied_probability_sum <= 0
                or implied_probability_sum >= 1
            ):
                continue

            edge_percent = (1 - implied_probability_sum) * 100
            if edge_percent < min_edge_percent:
                continue

            opportunities.append(
                ArbitrageOpportunity(
                    event_id=market.event_id,
                    sport_key=market.sport_key,
                    sport_title=market.sport_title,
                    commence_time=market.commence_time,
                    home_team=market.home_team,
                    away_team=market.away_team,
                    market_key=market.market_key,
                    market_scope=market.market_scope,
                    quotes=sorted(
                        best_quotes,
                        key=lambda quote: (
                            quote.outcome_description or "",
                            quote.outcome_name,
                        ),
                    ),
                    all_quotes=sorted(
                        market.quotes,
                        key=lambda quote: (
                            quote.outcome_description or "",
                            quote.outcome_name,
                            quote.bookmaker_key,
                        ),
                    ),
                    implied_probability_sum=implied_probability_sum,
                    edge_percent=edge_percent,
                )
            )

    opportunities.sort(
        key=lambda opportunity: (
            -opportunity.edge_percent,
            opportunity.implied_probability_sum,
            opportunity.commence_time,
            opportunity.event_id,
        )
    )
    return opportunities


def build_arbitrage_dataframe(
    opportunities: list[ArbitrageOpportunity],
) -> pd.DataFrame:
    """Convert arbitrage opportunities into a flat DataFrame."""
    columns = [
        "event_id",
        "sport_key",
        "sport_title",
        "commence_time",
        "home_team",
        "away_team",
        "event_label",
        "market_key",
        "market_scope",
        "selection_label",
        "outcome_name",
        "outcome_description",
        "bookmaker_key",
        "bookmaker_title",
        "price",
        "implied_probability",
        "point",
        "bookmaker_link",
        "market_link",
        "outcome_link",
        "link",
        "bet_limit",
        "alternative_quotes",
        "selection_count",
        "bookmaker_count",
        "implied_probability_sum",
        "edge_percent",
    ]

    rows: list[dict[str, Any]] = []
    for opportunity in opportunities:
        alternative_quotes_by_selection = {
            quote.selection_key: _alternative_quotes_for_selection(
                quote,
                opportunity.all_quotes,
            )
            for quote in opportunity.quotes
        }

        for quote in opportunity.quotes:
            rows.append(
                {
                    "event_id": opportunity.event_id,
                    "sport_key": opportunity.sport_key,
                    "sport_title": opportunity.sport_title,
                    "commence_time": opportunity.commence_time,
                    "home_team": opportunity.home_team,
                    "away_team": opportunity.away_team,
                    "event_label": opportunity.event_label,
                    "market_key": opportunity.market_key,
                    "market_scope": opportunity.market_scope,
                    "selection_label": quote.selection_label,
                    "outcome_name": quote.outcome_name,
                    "outcome_description": quote.outcome_description,
                    "bookmaker_key": quote.bookmaker_key,
                    "bookmaker_title": quote.bookmaker_title,
                    "price": quote.price,
                    "implied_probability": quote.implied_probability,
                    "point": quote.point,
                    "bookmaker_link": quote.bookmaker_link,
                    "market_link": quote.market_link,
                    "outcome_link": quote.outcome_link,
                    "link": quote.link,
                    "bet_limit": quote.bet_limit,
                    "alternative_quotes": alternative_quotes_by_selection.get(
                        quote.selection_key,
                        [],
                    ),
                    "selection_count": len(opportunity.quotes),
                    "bookmaker_count": len(opportunity.bookmaker_keys),
                    "implied_probability_sum": opportunity.implied_probability_sum,
                    "edge_percent": opportunity.edge_percent,
                }
            )

    if not rows:
        return pd.DataFrame(columns=columns)

    dataframe = pd.DataFrame(rows, columns=columns)
    return dataframe.sort_values(
        by=[
            "edge_percent",
            "implied_probability_sum",
            "commence_time",
            "event_id",
            "selection_label",
        ],
        ascending=[False, True, True, True, True],
    ).reset_index(drop=True)


def find_arbitrage_opportunities(
    odds: list[dict] | None,
    *,
    min_edge_percent: float = 0.0,
) -> pd.DataFrame:
    """Return arbitrage opportunities from raw ``get_odds`` event data as a DataFrame."""
    opportunities = build_opportunities(
        odds,
        min_edge_percent=min_edge_percent,
    )
    return build_arbitrage_dataframe(opportunities)


def fetch_arbitrage_opportunities(
    *,
    sport: str,
    regions: str | None,
    markets: str,
    bookmakers: str | None,
    min_edge_percent: float,
) -> pd.DataFrame:
    """Fetch odds via The Odds API and return arbitrage opportunities as a DataFrame."""
    odds = get_odds(
        sport=sport,
        regions=regions,
        markets=markets,
        bookmakers=bookmakers,
        includeLinks=True,
        includeBetLimits=True,
    )
    return find_arbitrage_opportunities(
        odds,
        min_edge_percent=min_edge_percent,
    )
