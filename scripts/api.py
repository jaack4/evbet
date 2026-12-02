#!/usr/bin/env python3
"""
Entry point: FastAPI REST API for accessing EV betting data.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import logging
from datetime import datetime
from enum import Enum
from typing import List, Optional

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from propev.logging_config import setup_logging
from propev.config import ALLOWED_ORIGINS, APP_API_KEY, DATABASE_URL
from propev.db.database import Database

setup_logging()

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="evbet API",
    description="+EV player prop bets found by evbet",
    version="1.0.0",
    docs_url=None,   # Disable default docs
    redoc_url=None,  # Disable default redoc
    openapi_url=None # Disable default openapi.json
)

# API Key Security
api_key_header = APIKeyHeader(name="X-API-KEY", auto_error=True)


async def verify_api_key(api_key: str = Security(api_key_header)):
    if not APP_API_KEY:
        raise HTTPException(status_code=500, detail="API key not configured")
    if api_key != APP_API_KEY:
        raise HTTPException(status_code=403, detail="Invalid API key")
    return api_key


# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["X-API-Key", "Content-Type"],
)


# ---------------------------------------------------------------------------
# Enums & Pydantic models
# ---------------------------------------------------------------------------

class Bookmaker(str, Enum):
    prizepicks = "prizepicks"
    underdog = "underdog"
    betr = "betr_us_dfs"
    pick6 = "pick6"


def _normalize_bookmakers(bookmakers: Optional[List[str]]) -> List[str]:
    if not bookmakers:
        return []

    normalized: List[str] = []
    aliases = {"betr": "betr_us_dfs"}
    for raw_bookmaker in bookmakers:
        for value in raw_bookmaker.split(","):
            bookmaker = value.strip()
            if bookmaker:
                normalized.append(aliases.get(bookmaker, bookmaker))
    return normalized


class EVBet(BaseModel):
    id: int
    bookmaker: str
    market: str
    player: str
    outcome: str
    betting_line: float
    sharp_mean: float
    std_dev: Optional[float] = None
    implied_means: Optional[dict] = None
    sample_size: Optional[int] = None
    mean_diff: float
    ev_percent: float
    price: float
    true_prob: float
    model_type: Optional[str] = None
    model_params: Optional[dict] = None
    created_at: datetime
    sport_title: str
    home_team: str
    away_team: str
    commence_time: datetime

    class Config:
        from_attributes = True


class ArbitrageOffer(BaseModel):
    selection_label: str
    outcome_name: str
    outcome_description: Optional[str] = None
    bookmaker_key: str
    bookmaker_title: str
    price: float
    implied_probability: float
    point: Optional[float] = None
    bookmaker_link: Optional[str] = None
    market_link: Optional[str] = None
    outcome_link: Optional[str] = None
    link: Optional[str] = None
    bet_limit: Optional[float] = None


class ArbitrageQuote(ArbitrageOffer):
    alternative_quotes: List[ArbitrageOffer] = Field(default_factory=list)


class ArbitrageOpportunityResponse(BaseModel):
    id: int
    game_id: str
    sport_key: str
    sport_title: str
    market_key: str
    market_scope: str
    implied_probability_sum: float
    edge_percent: float
    selection_count: int
    bookmaker_count: int
    quotes: List[ArbitrageQuote]
    home_team: Optional[str] = None
    away_team: Optional[str] = None
    commence_time: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    is_active: bool
    deactivated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class BetStatistics(BaseModel):
    total_bets: int
    active_bets: int
    avg_ev_percent: Optional[float] = None
    max_ev_percent: Optional[float] = None
    oldest_bet: Optional[datetime] = None
    newest_bet: Optional[datetime] = None


class HistoricalBet(BaseModel):
    id: int
    bookmaker: str
    market: str
    player: str
    outcome: str
    betting_line: float
    sharp_mean: float
    ev_percent: float
    price: float
    true_prob: float
    model_type: Optional[str] = None
    model_params: Optional[dict] = None
    sport_title: str
    home_team: str
    away_team: str
    commence_time: datetime
    created_at: datetime
    win: bool
    actual_value: Optional[float] = None
    prediction_diff: Optional[float] = None

    class Config:
        from_attributes = True


class PaginatedHistoricalBets(BaseModel):
    bets: List[HistoricalBet]
    total_count: int
    page: int
    page_size: int
    total_pages: int


class Game(BaseModel):
    id: str
    sport_key: str
    sport_title: str
    commence_time: datetime
    home_team: str
    away_team: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class PaginatedGames(BaseModel):
    games: List[Game]
    total_count: int
    page: int
    page_size: int
    total_pages: int


class HitRateBreakdown(BaseModel):
    category: str
    total_bets: int
    wins: int
    losses: int
    hit_rate: float


class HitRateStatistics(BaseModel):
    overall: HitRateBreakdown
    by_bookmaker: List[HitRateBreakdown]
    by_sport: List[HitRateBreakdown]
    by_market: List[HitRateBreakdown]


# -- User bets & slips request/response models --------------------------

class SaveBetRequest(BaseModel):
    clerk_user_id: str
    ev_bet_id: int


class CreateSlipRequest(BaseModel):
    clerk_user_id: str
    type: str = "parlay"
    stake: Optional[float] = None
    ev_bet_ids: List[int]


class AddBetToSlipRequest(BaseModel):
    clerk_user_id: str
    ev_bet_id: int


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _transform_implied_means(bet: dict) -> dict:
    """Convert implied_means list-of-dicts to a bookmaker-grouped structure."""
    if bet.get("implied_means") and isinstance(bet["implied_means"], list):
        grouped: dict[str, list[dict]] = {}
        for item in bet["implied_means"]:
            if not isinstance(item, dict):
                continue
            bookmaker = item.get("bookmaker")
            if not bookmaker:
                continue
            item_data = {k: v for k, v in item.items() if k != "bookmaker"}
            grouped.setdefault(bookmaker, []).append(item_data)
        bet["implied_means"] = grouped
    return bet


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi

@app.get("/docs", include_in_schema=False)
async def get_documentation(api_key: str = Depends(verify_api_key)):
    """Serve Swagger UI securely behind API Key."""
    return get_swagger_ui_html(openapi_url="/openapi.json", title="EV Betting API Docs")

@app.get("/openapi.json", include_in_schema=False)
async def get_open_api_endpoint(api_key: str = Depends(verify_api_key)):
    """Serve OpenAPI schema securely behind API Key."""
    return get_openapi(title=app.title, version=app.version, routes=app.routes)

@app.get("/")
def root():
    return {
        "message": "EV Betting API",
        "version": "1.0.0",
        "status": "online"
    }


@app.get("/health")
def health_check():
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute("SELECT 1")
        return {"status": "healthy", "database": "connected"}
    except Exception as e:
        return {"status": "unhealthy", "database": "disconnected", "error": str(e)}


@app.get("/games", response_model=PaginatedGames)
def get_games(
    api_key: str = Depends(verify_api_key),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    sport_title: Optional[str] = Query(None, description="Filter by league/sport title"),
    sport_key: Optional[str] = Query(None, description="Filter by sport key"),
    team: Optional[str] = Query(None, description="Filter by home or away team"),
    commence_time_gte: Optional[datetime] = Query(None, description="Filter games starting on or after this time"),
    commence_time_lte: Optional[datetime] = Query(None, description="Filter games starting on or before this time"),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                base_where = "WHERE 1=1"
                params: list = []

                if sport_title:
                    base_where += " AND UPPER(sport_title) LIKE UPPER(%s)"
                    params.append(f"%{sport_title}%")
                if sport_key:
                    base_where += " AND sport_key = %s"
                    params.append(sport_key)
                if team:
                    base_where += " AND (UPPER(home_team) LIKE UPPER(%s) OR UPPER(away_team) LIKE UPPER(%s))"
                    params.extend([f"%{team}%", f"%{team}%"])
                if commence_time_gte:
                    base_where += " AND commence_time >= %s"
                    params.append(commence_time_gte)
                if commence_time_lte:
                    base_where += " AND commence_time <= %s"
                    params.append(commence_time_lte)

                cur.execute(
                    f"SELECT COUNT(*) as count FROM games {base_where}",
                    params,
                )
                total_count = cur.fetchone()["count"]
                total_pages = (total_count + page_size - 1) // page_size
                offset = (page - 1) * page_size

                cur.execute(
                    f"""
                    SELECT * FROM games
                    {base_where}
                    ORDER BY commence_time DESC LIMIT %s OFFSET %s
                    """,
                    params + [page_size, offset],
                )

                return PaginatedGames(
                    games=[dict(r) for r in cur.fetchall()],
                    total_count=total_count,
                    page=page,
                    page_size=page_size,
                    total_pages=total_pages,
                )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/games/active", response_model=List[Game])
def get_active_games(
    api_key: str = Depends(verify_api_key),
    sport_title: Optional[str] = Query(None, description="Filter by league/sport title"),
    sport_key: Optional[str] = Query(None, description="Filter by sport key"),
    team: Optional[str] = Query(None, description="Filter by home or away team"),
    commence_time_gte: Optional[datetime] = Query(None, description="Filter games starting on or after this time"),
    commence_time_lte: Optional[datetime] = Query(None, description="Filter games starting on or before this time"),
    limit: int = Query(100, ge=1, le=500),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                base_where = "WHERE commence_time > NOW()"
                params: list = []

                if sport_title:
                    base_where += " AND UPPER(sport_title) LIKE UPPER(%s)"
                    params.append(f"%{sport_title}%")
                if sport_key:
                    base_where += " AND sport_key = %s"
                    params.append(sport_key)
                if team:
                    base_where += " AND (UPPER(home_team) LIKE UPPER(%s) OR UPPER(away_team) LIKE UPPER(%s))"
                    params.extend([f"%{team}%", f"%{team}%"])
                if commence_time_gte:
                    base_where += " AND commence_time >= %s"
                    params.append(commence_time_gte)
                if commence_time_lte:
                    base_where += " AND commence_time <= %s"
                    params.append(commence_time_lte)

                cur.execute(
                    f"""
                    SELECT * FROM games
                    {base_where}
                    ORDER BY commence_time ASC LIMIT %s
                    """,
                    params + [limit],
                )

                return [dict(r) for r in cur.fetchall()]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets", response_model=List[EVBet])
def get_active_bets(
    api_key: str = Depends(verify_api_key),
    bookmaker: Optional[List[str]] = Query(None),
    sport: Optional[str] = Query(None),
    min_ev: Optional[float] = Query(None, ge=0),
    max_ev: Optional[float] = Query(None),
    player: Optional[str] = Query(None),
    market: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                query = """
                    SELECT eb.*, g.sport_title
                    FROM ev_bets eb JOIN games g ON eb.game_id = g.id
                    WHERE eb.is_active = TRUE
                """
                params: list = []

                bookmaker_filters = _normalize_bookmakers(bookmaker)
                if bookmaker_filters:
                    query += " AND eb.bookmaker = ANY(%s)"
                    params.append(bookmaker_filters)
                if sport:
                    query += " AND UPPER(g.sport_title) LIKE UPPER(%s)"
                    params.append(f"%{sport}%")
                if min_ev is not None:
                    query += " AND eb.ev_percent >= %s"
                    params.append(min_ev)
                if max_ev is not None:
                    query += " AND eb.ev_percent <= %s"
                    params.append(max_ev)
                if player:
                    query += " AND UPPER(eb.player) LIKE UPPER(%s)"
                    params.append(f"%{player}%")
                if market:
                    query += " AND eb.market = %s"
                    params.append(market)

                query += " ORDER BY eb.ev_percent DESC LIMIT %s"
                params.append(limit)

                cur.execute(query, params)
                return [_transform_implied_means(dict(r)) for r in cur.fetchall()]

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/arbs", response_model=List[ArbitrageOpportunityResponse])
def get_active_arbitrage_opportunities(
    api_key: str = Depends(verify_api_key),
    sport: Optional[str] = Query(None, description="Filter by sport title or sport key"),
    market: Optional[str] = Query(None, description="Filter by market key"),
    team: Optional[str] = Query(None, description="Filter by home or away team"),
    min_edge: Optional[float] = Query(None, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                query = """
                    SELECT
                        ao.*,
                        g.sport_key,
                        g.sport_title
                    FROM arbitrage_opportunities ao
                    JOIN games g ON ao.game_id = g.id
                    WHERE ao.is_active = TRUE
                """
                params: list = []

                if sport:
                    query += " AND (UPPER(g.sport_title) LIKE UPPER(%s) OR g.sport_key = %s)"
                    params.extend([f"%{sport}%", sport])
                if market:
                    query += " AND ao.market_key = %s"
                    params.append(market)
                if team:
                    query += " AND (UPPER(ao.home_team) LIKE UPPER(%s) OR UPPER(ao.away_team) LIKE UPPER(%s))"
                    params.extend([f"%{team}%", f"%{team}%"])
                if min_edge is not None:
                    query += " AND ao.edge_percent >= %s"
                    params.append(min_edge)

                query += " ORDER BY ao.edge_percent DESC, ao.commence_time ASC LIMIT %s"
                params.append(limit)

                cur.execute(query, params)
                return [dict(r) for r in cur.fetchall()]

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets/by-bookmaker/{bookmaker}", response_model=List[EVBet])
def get_bets_by_bookmaker(
    bookmaker: Bookmaker,
    api_key: str = Depends(verify_api_key),
    limit: int = Query(100, ge=1, le=500),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT eb.*, g.sport_title
                    FROM ev_bets eb JOIN games g ON eb.game_id = g.id
                    WHERE eb.is_active = TRUE AND eb.bookmaker = %s
                    ORDER BY eb.ev_percent DESC LIMIT %s
                    """,
                    (bookmaker.value, limit),
                )
                return [_transform_implied_means(dict(r)) for r in cur.fetchall()]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets/stats", response_model=BetStatistics)
def get_bet_statistics(api_key: str = Depends(verify_api_key)):
    try:
        with Database() as db:
            return BetStatistics(**db.get_bet_statistics())
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets/bookmakers")
def get_available_bookmakers(api_key: str = Depends(verify_api_key)):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT bookmaker, COUNT(*) as bet_count
                    FROM ev_bets WHERE is_active = TRUE
                    GROUP BY bookmaker ORDER BY bet_count DESC
                    """
                )
                return {"bookmakers": [dict(r) for r in cur.fetchall()]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets/markets")
def get_available_markets(api_key: str = Depends(verify_api_key)):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT market, COUNT(*) as bet_count
                    FROM ev_bets WHERE is_active = TRUE
                    GROUP BY market ORDER BY bet_count DESC
                    """
                )
                return {"markets": [dict(r) for r in cur.fetchall()]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets/historical", response_model=PaginatedHistoricalBets)
def get_historical_bets(
    api_key: str = Depends(verify_api_key),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    bookmaker: Optional[Bookmaker] = Query(None),
    sport: Optional[str] = Query(None),
    market: Optional[str] = Query(None),
    win: Optional[bool] = Query(None),
    min_ev: Optional[float] = Query(None, ge=0),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:
                base_where = "WHERE eb.win IS NOT NULL"
                params: list = []

                if bookmaker:
                    base_where += " AND eb.bookmaker = %s"
                    params.append(bookmaker.value)
                if sport:
                    base_where += " AND UPPER(g.sport_title) LIKE UPPER(%s)"
                    params.append(f"%{sport}%")
                if market:
                    base_where += " AND eb.market = %s"
                    params.append(market)
                if win is not None:
                    base_where += " AND eb.win = %s"
                    params.append(win)
                if min_ev is not None:
                    base_where += " AND eb.ev_percent >= %s"
                    params.append(min_ev)

                cur.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM ev_bets eb JOIN games g ON eb.game_id = g.id
                    {base_where}
                    """,
                    params,
                )
                total_count = cur.fetchone()["count"]
                total_pages = (total_count + page_size - 1) // page_size
                offset = (page - 1) * page_size

                cur.execute(
                    f"""
                    SELECT eb.id, eb.bookmaker, eb.market, eb.player, eb.outcome,
                           eb.betting_line, eb.sharp_mean, eb.ev_percent, eb.price,
                           eb.true_prob, eb.model_type, eb.model_params,
                           eb.home_team, eb.away_team, eb.commence_time,
                           eb.created_at, eb.win, eb.actual_value,
                           (eb.actual_value - eb.sharp_mean) as prediction_diff,
                           g.sport_title
                    FROM ev_bets eb JOIN games g ON eb.game_id = g.id
                    {base_where}
                    ORDER BY eb.commence_time DESC LIMIT %s OFFSET %s
                    """,
                    params + [page_size, offset],
                )

                return PaginatedHistoricalBets(
                    bets=[dict(r) for r in cur.fetchall()],
                    total_count=total_count,
                    page=page,
                    page_size=page_size,
                    total_pages=total_pages,
                )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/bets/hitrate", response_model=HitRateStatistics)
def get_hitrate_statistics(
    api_key: str = Depends(verify_api_key),
    bookmaker: Optional[Bookmaker] = Query(None),
    sport: Optional[str] = Query(None),
    market: Optional[str] = Query(None),
    win: Optional[bool] = Query(None),
    min_ev: Optional[float] = Query(None, ge=0),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
):
    try:
        with Database() as db:
            with db.conn.cursor() as cur:

                def _where(include_sport: bool = True):
                    clause = "WHERE eb.win IS NOT NULL"
                    p: list = []
                    if bookmaker:
                        clause += " AND eb.bookmaker = %s"; p.append(bookmaker.value)
                    if sport and include_sport:
                        clause += " AND UPPER(g.sport_title) LIKE UPPER(%s)"
                        p.append(f"%{sport}%")
                    if market:
                        clause += " AND eb.market = %s"; p.append(market)
                    if win is not None:
                        clause += " AND eb.win = %s"; p.append(win)
                    if min_ev is not None:
                        clause += " AND eb.ev_percent >= %s"; p.append(min_ev)
                    if start_date:
                        clause += " AND eb.commence_time >= %s"; p.append(start_date)
                    if end_date:
                        clause += " AND eb.commence_time <= %s"; p.append(end_date)
                    return clause, p

                needs_join = sport is not None

                def _from(need_join: bool):
                    return (
                        "FROM ev_bets eb JOIN games g ON eb.game_id = g.id"
                        if need_join
                        else "FROM ev_bets eb"
                    )

                def _breakdown(rows):
                    out = []
                    for r in rows:
                        t = r["total_bets"] or 0
                        w = r["wins"] or 0
                        l = r["losses"] or 0
                        out.append(
                            HitRateBreakdown(
                                category=r["category"],
                                total_bets=t,
                                wins=w,
                                losses=l,
                                hit_rate=round(w / t * 100, 2) if t else 0.0,
                            )
                        )
                    return out

                # Overall
                w, p = _where()
                cur.execute(
                    f"""SELECT COUNT(*) as total_bets,
                        SUM(CASE WHEN eb.win THEN 1 ELSE 0 END) as wins,
                        SUM(CASE WHEN NOT eb.win THEN 1 ELSE 0 END) as losses
                    {_from(needs_join)} {w}""",
                    p,
                )
                ov = cur.fetchone()
                t = ov["total_bets"] or 0
                ow = ov["wins"] or 0
                ol = ov["losses"] or 0
                overall = HitRateBreakdown(
                    category="Overall",
                    total_bets=t,
                    wins=ow,
                    losses=ol,
                    hit_rate=round(ow / t * 100, 2) if t else 0.0,
                )

                # By bookmaker
                w, p = _where()
                cur.execute(
                    f"""SELECT eb.bookmaker as category, COUNT(*) as total_bets,
                        SUM(CASE WHEN eb.win THEN 1 ELSE 0 END) as wins,
                        SUM(CASE WHEN NOT eb.win THEN 1 ELSE 0 END) as losses
                    {_from(needs_join)} {w}
                    GROUP BY eb.bookmaker ORDER BY total_bets DESC""",
                    p,
                )
                by_bookmaker = _breakdown(cur.fetchall())

                # By sport (always needs join)
                w, p = _where(include_sport=False)
                cur.execute(
                    f"""SELECT g.sport_title as category, COUNT(*) as total_bets,
                        SUM(CASE WHEN eb.win THEN 1 ELSE 0 END) as wins,
                        SUM(CASE WHEN NOT eb.win THEN 1 ELSE 0 END) as losses
                    FROM ev_bets eb JOIN games g ON eb.game_id = g.id {w}
                    GROUP BY g.sport_title ORDER BY total_bets DESC""",
                    p,
                )
                by_sport = _breakdown(cur.fetchall())

                # By market
                w, p = _where()
                cur.execute(
                    f"""SELECT eb.market as category, COUNT(*) as total_bets,
                        SUM(CASE WHEN eb.win THEN 1 ELSE 0 END) as wins,
                        SUM(CASE WHEN NOT eb.win THEN 1 ELSE 0 END) as losses
                    {_from(needs_join)} {w}
                    GROUP BY eb.market ORDER BY total_bets DESC""",
                    p,
                )
                by_market = _breakdown(cur.fetchall())

                return HitRateStatistics(
                    overall=overall,
                    by_bookmaker=by_bookmaker,
                    by_sport=by_sport,
                    by_market=by_market,
                )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


# ---------------------------------------------------------------------------
# User saved bets
# ---------------------------------------------------------------------------

@app.post("/user/bets")
def save_bet(
    body: SaveBetRequest,
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            result = db.save_bet(body.clerk_user_id, body.ev_bet_id)
            return {"status": "saved", "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.delete("/user/bets")
def unsave_bet(
    body: SaveBetRequest,
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            deleted = db.unsave_bet(body.clerk_user_id, body.ev_bet_id)
            if not deleted:
                raise HTTPException(status_code=404, detail="Saved bet not found")
            return {"status": "removed"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/user/bets")
def get_saved_bets(
    clerk_user_id: str = Query(...),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            bets = db.get_saved_bets(clerk_user_id)
            return {"bets": bets, "count": len(bets)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


# ---------------------------------------------------------------------------
# Slips
# ---------------------------------------------------------------------------

@app.post("/user/slips")
def create_slip(
    body: CreateSlipRequest,
    api_key: str = Depends(verify_api_key),
):
    if not body.ev_bet_ids:
        raise HTTPException(status_code=400, detail="ev_bet_ids must not be empty")
    try:
        with Database() as db:
            slip = db.create_slip(body.clerk_user_id, body.type, body.stake, body.ev_bet_ids)
            # Auto-settle if all legs are already resolved (e.g. historical bets)
            settled = db.settle_slip(slip["id"])
            if settled:
                slip = settled
            return {"status": "created", "data": slip}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/user/slips")
def get_slips(
    clerk_user_id: str = Query(...),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            slips = db.get_slips(clerk_user_id)
            return {"slips": slips, "count": len(slips)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/user/slips/history")
def get_slips_history(
    clerk_user_id: str = Query(...),
    status: Optional[str] = Query(None, regex="^(pending|settled)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            return db.get_slips_history(clerk_user_id, status, page, page_size)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/user/slips/{slip_id}")
def get_slip_detail(
    slip_id: int,
    clerk_user_id: str = Query(...),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            slip = db.get_slip_detail(clerk_user_id, slip_id)
            if not slip:
                raise HTTPException(status_code=404, detail="Slip not found")
            return slip
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.delete("/user/slips/{slip_id}")
def delete_slip(
    slip_id: int,
    clerk_user_id: str = Query(...),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            deleted = db.delete_slip(clerk_user_id, slip_id)
            if not deleted:
                raise HTTPException(status_code=404, detail="Slip not found")
            return {"status": "deleted"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.post("/user/slips/{slip_id}/bets")
def add_bet_to_slip(
    slip_id: int,
    body: AddBetToSlipRequest,
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            result = db.add_bet_to_slip(body.clerk_user_id, slip_id, body.ev_bet_id)
            if result is None:
                raise HTTPException(status_code=404, detail="Slip not found or not owned by user")
            return {"status": "added", "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.delete("/user/slips/{slip_id}/bets/{ev_bet_id}")
def remove_bet_from_slip(
    slip_id: int,
    ev_bet_id: int,
    clerk_user_id: str = Query(...),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            deleted = db.remove_bet_from_slip(clerk_user_id, slip_id, ev_bet_id)
            if not deleted:
                raise HTTPException(status_code=404, detail="Slip or bet leg not found")
            return {"status": "removed"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


# ---------------------------------------------------------------------------
# User stats & slip history
# ---------------------------------------------------------------------------

@app.get("/user/stats")
def get_user_stats(
    clerk_user_id: str = Query(...),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            stats = db.get_user_stats(clerk_user_id)
            return stats
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")




@app.post("/user/slips/{slip_id}/settle")
def settle_slip(
    slip_id: int,
    clerk_user_id: str = Body(..., embed=True),
    api_key: str = Depends(verify_api_key),
):
    try:
        with Database() as db:
            result = db.settle_slip(slip_id)
            if result is None:
                raise HTTPException(
                    status_code=400,
                    detail="Slip not found or not all legs are settled yet",
                )
            return {"status": "settled", "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    if not DATABASE_URL:
        logger.error("DATABASE_URL environment variable is not set!")
        sys.exit(1)

    uvicorn.run("scripts.api:app", host="0.0.0.0", port=8000, reload=True)
