"""FastAPI router for Market Analysis OHLCV service."""

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from market_analysis.config import MA_API_KEY, SYMBOLS, INTERVALS
from market_analysis.core.database import (
    count_rows,
    get_all_collection_states,
    get_candles,
    get_composite_indicators,
    get_indicators,
    get_latest_candles,
    get_session,
)
from market_analysis.core.models import ModuleRegistryRow
from market_analysis.modules import ALL_MODULES

router = APIRouter()

_start_time = time.time()

# Known symbols, intervals, and indicator names for validation
_KNOWN_SYMBOLS: set[str] = set(SYMBOLS)
_KNOWN_INTERVALS: set[str] = set(INTERVALS)
_KNOWN_INDICATORS: set[str] = {
    name
    for module in ALL_MODULES
    for name in module.indicators_provided
}


def _validate_symbol(symbol: str) -> None:
    if symbol not in _KNOWN_SYMBOLS:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown symbol: {symbol!r}. "
            f"Available: {sorted(_KNOWN_SYMBOLS)}",
        )


def _validate_interval(interval: str) -> None:
    if interval not in _KNOWN_INTERVALS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown interval: {interval!r}. "
            f"Available: {sorted(_KNOWN_INTERVALS)}",
        )


def _validate_indicator(indicator_name: str) -> None:
    if indicator_name not in _KNOWN_INDICATORS:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown indicator: {indicator_name!r}. "
            f"Available: {sorted(_KNOWN_INDICATORS)}",
        )

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_api_key(key: str | None = Security(_api_key_header)) -> None:
    """Validate API key if MA_API_KEY is configured."""
    if not MA_API_KEY:
        return
    if key != MA_API_KEY:
        raise HTTPException(status_code=403, detail="Invalid or missing API key")


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class ApiResponse(BaseModel):
    status: str = "ok"
    data: Any = None
    meta: dict[str, Any] | None = None


class HealthData(BaseModel):
    uptime_seconds: float
    db_rows: dict[str, int]


class CandleOut(BaseModel):
    exchange: str
    symbol: str
    interval: str
    open_time: int
    close_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float | None = None
    trades_count: int | None = None
    is_closed: bool = True
    collected_at: str

class CollectionStateOut(BaseModel):
    exchange: str
    symbol: str
    interval: str
    oldest_candle_time: int | None = None
    newest_candle_time: int | None = None
    total_candles: int = 0
    status: str = "idle"
    last_error: str | None = None
    updated_at: str


class IndicatorOut(BaseModel):
    indicator_name: str
    module_name: str
    symbol: str
    interval: str
    timestamp: int
    value: float
    value_secondary: float | None = None
    value_tertiary: float | None = None
    metadata: dict[str, Any] | None = None


class CompositeIndicatorOut(BaseModel):
    indicator_name: str
    module_name: str
    symbol_a: str
    symbol_b: str
    interval: str
    timestamp: int
    value: float
    metadata: dict[str, Any] | None = None


class AvailableIndicator(BaseModel):
    module_name: str
    version: str
    indicators_provided: list[str]
    schedule: str
    is_enabled: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _candle_to_dict(row) -> dict[str, Any]:
    return CandleOut(
        exchange=row.exchange,
        symbol=row.symbol,
        interval=row.interval,
        open_time=row.open_time,
        close_time=row.close_time,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close,
        volume=row.volume,
        quote_volume=row.quote_volume,
        trades_count=row.trades_count,
        is_closed=row.is_closed,
        collected_at=row.collected_at,
    ).model_dump()


def _state_to_dict(row) -> dict[str, Any]:
    return CollectionStateOut(
        exchange=row.exchange,
        symbol=row.symbol,
        interval=row.interval,
        oldest_candle_time=row.oldest_candle_time,
        newest_candle_time=row.newest_candle_time,
        total_candles=row.total_candles,
        status=row.status,
        last_error=row.last_error,
        updated_at=row.updated_at,
    ).model_dump()


def _indicator_to_dict(row) -> dict[str, Any]:
    meta = row.get_metadata() if hasattr(row, "get_metadata") else None
    return IndicatorOut(
        indicator_name=row.indicator_name,
        module_name=row.module_name,
        symbol=row.symbol,
        interval=row.interval,
        timestamp=row.timestamp,
        value=row.value,
        value_secondary=row.value_secondary,
        value_tertiary=row.value_tertiary,
        metadata=meta,
    ).model_dump()


def _composite_to_dict(row) -> dict[str, Any]:
    meta = row.get_metadata() if hasattr(row, "get_metadata") else None
    return CompositeIndicatorOut(
        indicator_name=row.indicator_name,
        module_name=row.module_name,
        symbol_a=row.symbol_a,
        symbol_b=row.symbol_b,
        interval=row.interval,
        timestamp=row.timestamp,
        value=row.value,
        metadata=meta,
    ).model_dump()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/health", response_model=ApiResponse)
async def health(
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Health check with DB row counts and uptime."""
    rows = count_rows()
    uptime = round(time.time() - _start_time, 2)
    return ApiResponse(
        data=HealthData(uptime_seconds=uptime, db_rows=rows).model_dump(),
    )


@router.get("/status", response_model=ApiResponse)
async def status(
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Collection status for all exchange/symbol/interval series."""
    states = get_all_collection_states()
    return ApiResponse(
        data=[_state_to_dict(s) for s in states],
        meta={"total": len(states)},
    )


@router.get("/ohlcv/{symbol:path}/latest", response_model=ApiResponse)
async def ohlcv_latest(
    symbol: str,
    interval: str = Query("1h"),
    limit: int = Query(100, ge=1, le=5000),
    exchange: str | None = Query(None),
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Get latest N candles for a symbol."""
    _validate_symbol(symbol)
    _validate_interval(interval)
    rows = get_latest_candles(
        symbol=symbol,
        interval=interval,
        limit=limit,
        exchange=exchange,
    )
    return ApiResponse(
        data=[_candle_to_dict(r) for r in rows],
        meta={"symbol": symbol, "interval": interval, "count": len(rows)},
    )


@router.get("/ohlcv/{symbol:path}", response_model=ApiResponse)
async def ohlcv(
    symbol: str,
    interval: str = Query("1h"),
    start: int | None = Query(None, description="start open_time unix ms"),
    end: int | None = Query(None, description="end open_time unix ms"),
    exchange: str | None = Query(None),
    limit: int = Query(1000, ge=1, le=10000),
    offset: int = Query(0, ge=0),
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Get OHLCV candles for a symbol."""
    _validate_symbol(symbol)
    _validate_interval(interval)
    if start is None or end is None:
        raise HTTPException(
            status_code=400,
            detail="Both start and end query params are required.",
        )
    rows = get_candles(
        symbol=symbol,
        interval=interval,
        start_time=start,
        end_time=end,
        exchange=exchange,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=[_candle_to_dict(r) for r in rows],
        meta={"symbol": symbol, "interval": interval, "count": len(rows)},
    )


@router.get("/correlations/{symbol:path}", response_model=ApiResponse)
async def correlations(
    symbol: str,
    interval: str = Query("1h"),
    indicator_name: str | None = Query(None, description="filter by indicator name"),
    benchmark: str = Query("BTC/USDT"),
    start: int | None = Query(None, description="start timestamp unix ms"),
    end: int | None = Query(None, description="end timestamp unix ms"),
    limit: int = Query(1000, ge=1, le=10000),
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Get composite indicators for a symbol vs benchmark.

    Use ?indicator_name=corr_btc_30 to filter by specific indicator.
    """
    _validate_symbol(symbol)
    _validate_interval(interval)
    if indicator_name:
        _validate_indicator(indicator_name)
    rows = get_composite_indicators(
        symbol=symbol,
        interval=interval,
        indicator_name=indicator_name,
        benchmark=benchmark,
        start=start,
        end=end,
        limit=limit,
    )
    meta: dict = {
        "symbol": symbol,
        "benchmark": benchmark,
        "interval": interval,
        "count": len(rows),
    }
    if indicator_name:
        meta["indicator"] = indicator_name
    return ApiResponse(data=[_composite_to_dict(r) for r in rows], meta=meta)


@router.get("/indicators/available", response_model=ApiResponse)
async def indicators_available(
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """List all registered indicator modules."""
    session = get_session()
    try:
        modules = session.query(ModuleRegistryRow).all()
        data = [
            AvailableIndicator(
                module_name=m.module_name,
                version=m.version,
                indicators_provided=m.get_indicators_provided(),
                schedule=m.schedule,
                is_enabled=m.is_enabled,
            ).model_dump()
            for m in modules
        ]
        return ApiResponse(data=data, meta={"total": len(data)})
    finally:
        session.close()


@router.get("/indicators/{symbol:path}", response_model=ApiResponse)
async def indicators(
    symbol: str,
    interval: str = Query("1h"),
    indicator_name: str | None = Query(None, description="filter by indicator name"),
    start: int | None = Query(None, description="start timestamp unix ms"),
    end: int | None = Query(None, description="end timestamp unix ms"),
    limit: int = Query(1000, ge=1, le=10000),
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Get indicators for a symbol.

    Use ?indicator_name=rsi_14 to filter by specific indicator.
    Without indicator_name returns all indicators.
    """
    _validate_symbol(symbol)
    _validate_interval(interval)
    if indicator_name:
        _validate_indicator(indicator_name)
    rows = get_indicators(
        symbol=symbol,
        interval=interval,
        indicator_name=indicator_name,
        start=start,
        end=end,
        limit=limit,
    )
    meta: dict = {"symbol": symbol, "interval": interval, "count": len(rows)}
    if indicator_name:
        meta["indicator"] = indicator_name
    return ApiResponse(data=[_indicator_to_dict(r) for r in rows], meta=meta)

