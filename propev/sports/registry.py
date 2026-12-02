"""
Central registry for supported sports.

This module is the single source of truth for sport-specific orchestration
metadata such as Odds API keys, market lists, stats adapters, and updater
functions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from propev.config import (
    INCLUDE_ALTERNATE_MARKETS,
    MLB_ALTERNATE_MARKETS,
    MLB_DAYS_AHEAD,
    MLB_MARKETS,
    MLB_SPORT_KEY,
    NCAAB_ALTERNATE_MARKETS,
    NCAAB_DAYS_AHEAD,
    NCAAB_MARKETS,
    NCAAB_SPORT_KEY,
    NBA_ALTERNATE_MARKETS,
    NBA_DAYS_AHEAD,
    NBA_MARKETS,
    NBA_SPORT_KEY,
    WNBA_ALTERNATE_MARKETS,
    WNBA_DAYS_AHEAD,
    WNBA_MARKETS,
    WNBA_SPORT_KEY,
    NHL_ALTERNATE_MARKETS,
    NHL_DAYS_AHEAD,
    NHL_MARKETS,
    NHL_SPORT_KEY,
    NFL_ALTERNATE_MARKETS,
    NFL_DAYS_AHEAD,
    NFL_MARKETS,
    NFL_SPORT_KEY,
)
from propev.data.stats_updater import update_nba_stats, update_nfl_stats
from propev.models.market import MarketDefinition, is_alternate_market
from propev.models.sport_data import (
    BaseSportData,
    MLBData,
    NBAData,
    NCAABData,
    NFLData,
    WNBAData,
    NHLData,
)


def _nfl_default_result_seasons(now: datetime) -> list[int]:
    season_year = now.year if now.month >= 8 else now.year - 1
    return [season_year]


def _nba_default_result_seasons(now: datetime) -> list[int]:
    if now.month >= 10:
        return [now.year, now.year + 1]
    return [now.year - 1, now.year]


def _ncaab_placeholder_stats_updater() -> int:
    # Placeholder: no dedicated NCAAB stats updater source yet.
    return 0


def _wnba_placeholder_stats_updater() -> int:
    # Placeholder: WNBA uses static market variance in v1 and has no stats ingestion yet.
    return 0


def _mlb_placeholder_stats_updater() -> int:
    # Placeholder: MLB uses static market variance in v1 and has no stats ingestion yet.
    return 0


def _nhl_placeholder_stats_updater() -> int:
    # Placeholder: NHL uses static market variance in v1 and has no stats ingestion yet.
    return 0


def _mlb_default_result_seasons(now: datetime) -> list[int]:
    return [now.year]


def _wnba_default_result_seasons(now: datetime) -> list[int]:
    return [now.year]


def _nhl_default_result_seasons(now: datetime) -> list[int]:
    season_year = now.year if now.month >= 10 else now.year - 1
    return [season_year]


@dataclass(frozen=True)
class SportSpec:
    slug: str
    sport_key: str
    sport_title: str
    base_markets: str
    alternate_markets: str
    days_ahead: int
    sport_data_class: type[BaseSportData]
    stats_updater: Callable[[], int]
    default_result_seasons_factory: Callable[[datetime], list[int]]

    @property
    def market_definitions(self) -> tuple[MarketDefinition, ...]:
        return self.sport_data_class.market_definitions

    @property
    def enabled_market_definitions(self) -> tuple[MarketDefinition, ...]:
        return tuple(
            definition
            for definition in self.market_definitions
            if definition.enabled
            and (INCLUDE_ALTERNATE_MARKETS or not is_alternate_market(definition.key))
        )

    @property
    def markets(self) -> str:
        if INCLUDE_ALTERNATE_MARKETS and self.alternate_markets:
            return f"{self.base_markets},{self.alternate_markets}"
        return self.base_markets

    @property
    def sport_key_like(self) -> str:
        return self.sport_data_class.result_sport_key_like

    @property
    def supports_result_filling(self) -> bool:
        return self.sport_data_class.supports_result_filling

    def default_result_seasons(self, now: datetime | None = None) -> list[int]:
        current_time = now or datetime.now()
        return list(self.default_result_seasons_factory(current_time))


SPORTS_BY_SLUG: dict[str, SportSpec] = {
    "nfl": SportSpec(
        slug="nfl",
        sport_key=NFL_SPORT_KEY,
        sport_title="NFL",
        base_markets=NFL_MARKETS,
        alternate_markets=NFL_ALTERNATE_MARKETS,
        days_ahead=NFL_DAYS_AHEAD,
        sport_data_class=NFLData,
        stats_updater=update_nfl_stats,
        default_result_seasons_factory=_nfl_default_result_seasons,
    ),
    "nba": SportSpec(
        slug="nba",
        sport_key=NBA_SPORT_KEY,
        sport_title="NBA",
        base_markets=NBA_MARKETS,
        alternate_markets=NBA_ALTERNATE_MARKETS,
        days_ahead=NBA_DAYS_AHEAD,
        sport_data_class=NBAData,
        stats_updater=update_nba_stats,
        default_result_seasons_factory=_nba_default_result_seasons,
    ),
    "ncaab": SportSpec(
        slug="ncaab",
        sport_key=NCAAB_SPORT_KEY,
        sport_title="NCAAB",
        base_markets=NCAAB_MARKETS,
        alternate_markets=NCAAB_ALTERNATE_MARKETS,
        days_ahead=NCAAB_DAYS_AHEAD,
        sport_data_class=NCAABData,
        stats_updater=_ncaab_placeholder_stats_updater,
        default_result_seasons_factory=_nba_default_result_seasons,
    ),
    "wnba": SportSpec(
        slug="wnba",
        sport_key=WNBA_SPORT_KEY,
        sport_title="WNBA",
        base_markets=WNBA_MARKETS,
        alternate_markets=WNBA_ALTERNATE_MARKETS,
        days_ahead=WNBA_DAYS_AHEAD,
        sport_data_class=WNBAData,
        stats_updater=_wnba_placeholder_stats_updater,
        default_result_seasons_factory=_wnba_default_result_seasons,
    ),
    "mlb": SportSpec(
        slug="mlb",
        sport_key=MLB_SPORT_KEY,
        sport_title="MLB",
        base_markets=MLB_MARKETS,
        alternate_markets=MLB_ALTERNATE_MARKETS,
        days_ahead=MLB_DAYS_AHEAD,
        sport_data_class=MLBData,
        stats_updater=_mlb_placeholder_stats_updater,
        default_result_seasons_factory=_mlb_default_result_seasons,
    ),
    "nhl": SportSpec(
        slug="nhl",
        sport_key=NHL_SPORT_KEY,
        sport_title="NHL",
        base_markets=NHL_MARKETS,
        alternate_markets=NHL_ALTERNATE_MARKETS,
        days_ahead=NHL_DAYS_AHEAD,
        sport_data_class=NHLData,
        stats_updater=_nhl_placeholder_stats_updater,
        default_result_seasons_factory=_nhl_default_result_seasons,
    ),
}


def list_sports() -> list[SportSpec]:
    return list(SPORTS_BY_SLUG.values())


def get_sport(slug: str) -> SportSpec:
    normalized = slug.lower()
    try:
        return SPORTS_BY_SLUG[normalized]
    except KeyError as exc:
        supported = ", ".join(SPORTS_BY_SLUG)
        raise ValueError(f"Unknown sport '{slug}'. Supported sports: {supported}") from exc


def resolve_sports(requested_sport: str | None = None) -> list[SportSpec]:
    normalized = normalize_requested_sport(requested_sport)
    if normalized is None:
        return list_sports()
    return [get_sport(normalized)]


def normalize_requested_sport(requested_sport: str | None) -> str | None:
    if requested_sport is None:
        return None

    normalized = requested_sport.lower()
    if normalized in {"all", "both"}:
        return None
    return normalized


def get_cli_sport_choices(include_all: bool = True) -> list[str]:
    choices = list(SPORTS_BY_SLUG)
    if include_all:
        choices.extend(["both", "all"])
    return choices


def get_sport_titles(specs: list[SportSpec] | None = None) -> list[str]:
    return [spec.sport_title for spec in (specs or list_sports())]
