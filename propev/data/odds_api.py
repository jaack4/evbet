"""
Interaction with The Odds API -- fetching events and game odds.
"""

import logging
from dataclasses import dataclass

import requests

from propev.config import ODDS_API_KEY
from propev.models.game import Game
from propev.models.sport_data import BaseSportData

logger = logging.getLogger(__name__)

_LAST_ODDS_API_USAGE: dict[str, str | None] = {
    "endpoint": None,
    "remaining": None,
    "used": None,
    "last": None,
}
_TOTAL_ODDS_API_REQUESTS = 0
_TOTAL_ODDS_API_COST = 0


@dataclass(frozen=True)
class OddsApiUsageSnapshot:
    """Point-in-time snapshot of accumulated Odds API usage for this process."""

    request_count: int
    total_cost: int


def _parse_usage_int(value: str | None) -> int | None:
    """Parse an Odds API usage header into an integer when possible."""
    if value is None:
        return None

    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _record_odds_api_usage(endpoint: str, response: requests.Response) -> None:
    """Capture the most recent Odds API quota headers for downstream logging."""
    global _TOTAL_ODDS_API_REQUESTS, _TOTAL_ODDS_API_COST
    global _LAST_ODDS_API_USAGE
    _LAST_ODDS_API_USAGE = {
        "endpoint": endpoint,
        "remaining": response.headers.get("x-requests-remaining"),
        "used": response.headers.get("x-requests-used"),
        "last": response.headers.get("x-requests-last"),
    }
    _TOTAL_ODDS_API_REQUESTS += 1
    last_cost = _parse_usage_int(_LAST_ODDS_API_USAGE["last"])
    if last_cost is not None:
        _TOTAL_ODDS_API_COST += last_cost


def get_last_odds_api_usage() -> dict[str, str | None]:
    """Return the most recently recorded Odds API quota header values."""
    return dict(_LAST_ODDS_API_USAGE)


def get_odds_api_usage_snapshot() -> OddsApiUsageSnapshot:
    """Return a snapshot that can be compared with later usage totals."""
    return OddsApiUsageSnapshot(
        request_count=_TOTAL_ODDS_API_REQUESTS,
        total_cost=_TOTAL_ODDS_API_COST,
    )


def get_odds_api_usage_since(
    snapshot: OddsApiUsageSnapshot,
) -> dict[str, int | str | None]:
    """Return aggregate Odds API usage accrued since ``snapshot``."""
    current_usage = get_last_odds_api_usage()
    return {
        "request_count": max(0, _TOTAL_ODDS_API_REQUESTS - snapshot.request_count),
        "total_cost": max(0, _TOTAL_ODDS_API_COST - snapshot.total_cost),
        "endpoint": current_usage.get("endpoint"),
        "remaining": current_usage.get("remaining"),
        "used": current_usage.get("used"),
        "last": current_usage.get("last"),
    }


def get_sports(all_sports: bool = False) -> list[dict] | None:
    """Fetch available sports from The Odds API. If all_sports is false then only in-season returned"""
    params = {"apiKey": ODDS_API_KEY}
    if all_sports:
        params["all"] = "true"

    response = requests.get(
        "https://api.the-odds-api.com/v4/sports",
        params=params,
    )

    if response.status_code != 200:
        logger.error(
            "Failed to get sports: status=%d body=%s",
            response.status_code,
            response.text,
        )
        return None

    _record_odds_api_usage("sports", response)
    logger.info(
        "Sports request headers: remaining=%s used=%s last=%s",
        response.headers.get("x-requests-remaining", "?"),
        response.headers.get("x-requests-used", "?"),
        response.headers.get("x-requests-last", "?"),
    )

    return response.json()


def get_events(sport: str, commence_time_to: str) -> list[dict] | None:
    """Fetch upcoming events for *sport* from The Odds API."""
    response = requests.get(
        f"https://api.the-odds-api.com/v4/sports/{sport}/events",
        params={"apiKey": ODDS_API_KEY, "commenceTimeTo": commence_time_to},
    )

    if response.status_code != 200:
        logger.error(
            "Failed to get events: status=%d body=%s",
            response.status_code,
            response.text,
        )
        return None

    return response.json()


def get_odds(
    sport: str,
    regions: str | None = None,
    markets: str = "h2h",
    date_format: str = "iso",
    odds_format: str = "decimal",
    event_ids: str | None = None,
    bookmakers: str | None = None,
    includeLinks: bool = False,
    includeBetLimits: bool = False,
) -> list[dict] | None:
    """Fetch upcoming and live game odds for a sport from The Odds API."""
    if not regions and not bookmakers:
        logger.error("get_odds requires either regions or bookmakers")
        return None

    params = {
        "apiKey": ODDS_API_KEY,
        "markets": markets,
        "dateFormat": date_format,
        "oddsFormat": odds_format,
    }

    if includeLinks:
        params["includeLinks"] = "true"
    if includeBetLimits:
        params["includeBetLimits"] = "true"

    if regions:
        params["regions"] = regions
    if event_ids:
        params["eventIds"] = event_ids
    if bookmakers:
        params["bookmakers"] = bookmakers

    response = requests.get(
        f"https://api.the-odds-api.com/v4/sports/{sport}/odds",
        params=params,
    )

    if response.status_code != 200:
        logger.error(
            "Failed to get odds list: status=%d body=%s",
            response.status_code,
            response.text,
        )
        return None

    _record_odds_api_usage("odds", response)
    logger.info(
        "Odds request headers: remaining=%s used=%s last=%s",
        response.headers.get("x-requests-remaining", "?"),
        response.headers.get("x-requests-used", "?"),
        response.headers.get("x-requests-last", "?"),
    )

    return response.json()


def get_game(
    sport: str,
    event_id: str,
    regions: str,
    markets: str,
    odds_format: str,
    bookmakers: str,
    sport_data: BaseSportData,
) -> Game | None:
    """Fetch odds for a single event and return a Game object (or None)."""
    response = requests.get(
        f"https://api.the-odds-api.com/v4/sports/{sport}/events/{event_id}/odds",
        params={
            "apiKey": ODDS_API_KEY,
            "regions": regions,
            "markets": markets,
            "oddsFormat": odds_format,
            "bookmakers": bookmakers,
        },
    )

    if response.status_code != 200:
        logger.error(
            "Failed to get odds: status=%d body=%s",
            response.status_code,
            response.text,
        )
        return None

    odds_json = response.json()
    _record_odds_api_usage("event_odds", response)
    logger.info(
        "Remaining requests: %s  Used: %s",
        response.headers.get("x-requests-remaining", "?"),
        response.headers.get("x-requests-used", "?"),
    )

    if not odds_json.get("bookmakers"):
        logger.warning(
            "No bookmakers found for event %s (%s vs %s)",
            odds_json["id"],
            odds_json["home_team"],
            odds_json["away_team"],
        )
        return None

    return Game(
        odds_json["id"],
        odds_json["sport_key"],
        odds_json["sport_title"],
        odds_json["commence_time"],
        odds_json["home_team"],
        odds_json["away_team"],
        odds_json["bookmakers"],
        markets,
        bookmakers,
        sport_data,
    )
