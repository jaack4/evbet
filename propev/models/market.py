from __future__ import annotations

from dataclasses import dataclass

ALTERNATE_MARKET_SUFFIX = "_alternate"


@dataclass(frozen=True)
class MarketDefinition:
    key: str
    stat_key: str | None
    distribution_family: str = "normal"
    enabled: bool = True
    default_std_dev: float | None = None


def is_alternate_market(market_key: str) -> bool:
    return market_key.endswith(ALTERNATE_MARKET_SUFFIX)


def base_market_key(market_key: str) -> str:
    if not is_alternate_market(market_key):
        return market_key
    return market_key[: -len(ALTERNATE_MARKET_SUFFIX)]


def _build_market_definition(
    market_key: str,
    stat_key: str | None,
    *,
    distribution_family: str | dict[str, str],
    default_std_devs: dict[str, float] | None,
) -> MarketDefinition:
    config_key = base_market_key(market_key)
    return MarketDefinition(
        key=market_key,
        stat_key=stat_key,
        distribution_family=(
            distribution_family.get(config_key, "normal")
            if isinstance(distribution_family, dict)
            else distribution_family
        ),
        default_std_dev=(default_std_devs or {}).get(config_key),
    )


def build_market_definitions(
    stats_map: dict[str, str | None],
    *,
    alternate_stats_map: dict[str, str | None] | None = None,
    distribution_family: str | dict[str, str] = "normal",
    default_std_devs: dict[str, float] | None = None,
) -> tuple[MarketDefinition, ...]:
    definitions: list[MarketDefinition] = []
    for market_key, stat_key in stats_map.items():
        definitions.append(
            _build_market_definition(
                market_key,
                stat_key,
                distribution_family=distribution_family,
                default_std_devs=default_std_devs,
            )
        )

    for market_key, stat_key in (alternate_stats_map or {}).items():
        definitions.append(
            _build_market_definition(
                market_key,
                stat_key,
                distribution_family=distribution_family,
                default_std_devs=default_std_devs,
            )
        )

    return tuple(definitions)
