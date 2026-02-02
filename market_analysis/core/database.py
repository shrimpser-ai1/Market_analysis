"""Repository layer for Market Analysis — dual-backend (PostgreSQL / SQLite)."""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from market_analysis.config import MA_DATABASE_URL
from market_analysis.core.models import (
    Base,
    CollectionStateRow,
    CompositeIndicatorRow,
    IndicatorRow,
    ModuleRegistryRow,
    OHLCVCandleRow,
)
from market_analysis.core.types import (
    CompositeIndicatorResult,
    IndicatorResult,
    OHLCVCandle,
)

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None

UPSERT_BATCH_SIZE = 500

_is_sqlite = MA_DATABASE_URL.startswith("sqlite")


# ---------------------------------------------------------------------------
# Upsert SQL helper (dual-backend)
# ---------------------------------------------------------------------------

def _upsert_sql(
    table: str,
    columns: list[str],
    conflict_columns: list[str],
    update_columns: list[str] | None = None,
) -> str:
    """Generate upsert SQL for both SQLite and PostgreSQL.

    Args:
        table: Target table name.
        columns: All columns to insert.
        conflict_columns: Columns forming the unique constraint.
        update_columns: Columns to update on conflict (default: all non-conflict columns).
    """
    if update_columns is None:
        update_columns = [c for c in columns if c not in conflict_columns]

    col_list = ", ".join(columns)
    val_list = ", ".join(f":{c}" for c in columns)

    if _is_sqlite:
        return f"INSERT OR REPLACE INTO {table} ({col_list}) VALUES ({val_list})"

    set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_columns)
    conflict_list = ", ".join(conflict_columns)
    return (
        f"INSERT INTO {table} ({col_list}) VALUES ({val_list}) "
        f"ON CONFLICT ({conflict_list}) DO UPDATE SET {set_clause}"
    )


# ---------------------------------------------------------------------------
# Engine / Session
# ---------------------------------------------------------------------------

def get_engine() -> Engine:
    """Return a singleton engine. Creates tables on first call."""
    global _engine, _session_factory

    if _engine is not None:
        return _engine

    if _is_sqlite:
        # Extract path from sqlite:///path
        db_path = MA_DATABASE_URL.replace("sqlite:///", "")
        db_dir = os.path.dirname(db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

    _engine = create_engine(MA_DATABASE_URL, echo=False, pool_pre_ping=True)

    if _is_sqlite:
        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn: Any, _rec: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    Base.metadata.create_all(_engine)
    _session_factory = sessionmaker(bind=_engine)

    logger.info("Database engine created: %s", MA_DATABASE_URL)
    return _engine


def get_session() -> Session:
    """Return a new SQLAlchemy session."""
    global _session_factory
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# OHLCV Candles
# ---------------------------------------------------------------------------

_CANDLE_COLUMNS = [
    "exchange", "symbol", "interval", "open_time", "close_time",
    "open", "high", "low", "close", "volume", "quote_volume",
    "trades_count", "is_closed", "collected_at",
]
_CANDLE_CONFLICT = ["exchange", "symbol", "interval", "open_time"]

_candle_upsert_sql = _upsert_sql("ohlcv_candles", _CANDLE_COLUMNS, _CANDLE_CONFLICT)


def upsert_candles(candles: list[OHLCVCandle]) -> int:
    """Batch upsert candles. Returns rows affected."""
    if not candles:
        return 0

    engine = get_engine()
    total = 0

    sql = text(_candle_upsert_sql)

    for i in range(0, len(candles), UPSERT_BATCH_SIZE):
        batch = candles[i : i + UPSERT_BATCH_SIZE]
        collected_at = _now_iso()

        rows = [
            {
                "exchange": c.exchange,
                "symbol": c.symbol,
                "interval": c.interval,
                "open_time": c.open_time,
                "close_time": c.close_time,
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
                "quote_volume": c.quote_volume,
                "trades_count": c.trades_count,
                "is_closed": c.is_closed,
                "collected_at": collected_at,
            }
            for c in batch
        ]

        with engine.begin() as conn:
            conn.execute(sql, rows)
            total += len(rows)

    logger.debug("Upserted %d candles", total)
    return total


def get_candles(
    symbol: str,
    interval: str,
    start_time: int,
    end_time: int,
    exchange: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> list[OHLCVCandleRow]:
    """Query candles by symbol/interval/time range."""
    session = get_session()
    try:
        q = (
            session.query(OHLCVCandleRow)
            .filter(
                OHLCVCandleRow.symbol == symbol,
                OHLCVCandleRow.interval == interval,
                OHLCVCandleRow.open_time >= start_time,
                OHLCVCandleRow.open_time <= end_time,
            )
        )
        if exchange is not None:
            q = q.filter(OHLCVCandleRow.exchange == exchange)
        q = q.order_by(OHLCVCandleRow.open_time.asc())
        q = q.offset(offset).limit(limit)
        return q.all()
    finally:
        session.close()


def get_latest_candles(
    symbol: str,
    interval: str,
    limit: int = 100,
    exchange: str | None = None,
) -> list[OHLCVCandleRow]:
    """Return the most recent N candles for a symbol/interval."""
    session = get_session()
    try:
        q = (
            session.query(OHLCVCandleRow)
            .filter(
                OHLCVCandleRow.symbol == symbol,
                OHLCVCandleRow.interval == interval,
            )
        )
        if exchange is not None:
            q = q.filter(OHLCVCandleRow.exchange == exchange)
        q = q.order_by(OHLCVCandleRow.open_time.desc()).limit(limit)
        rows = q.all()
        rows.reverse()  # return in chronological order
        return rows
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Mark Price (aggregated across exchanges)
# ---------------------------------------------------------------------------


def get_mark_price_candles(
    symbol: str,
    interval: str,
    limit: int = 500,
) -> list[dict]:
    """Return mark price candles: AVG(OHLC), SUM(volume) across all exchanges.

    Groups by (symbol, interval, open_time). Returns dicts with keys:
    open_time, open, high, low, close, volume — sorted by open_time ASC.
    """
    engine = get_engine()
    sql = text(
        "SELECT open_time, "
        "  AVG(open) AS open, "
        "  AVG(high) AS high, "
        "  AVG(low) AS low, "
        "  AVG(close) AS close, "
        "  SUM(volume) AS volume "
        "FROM ohlcv_candles "
        "WHERE symbol = :symbol AND interval = :interval "
        "GROUP BY open_time "
        "ORDER BY open_time DESC "
        "LIMIT :limit"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {
            "symbol": symbol,
            "interval": interval,
            "limit": limit,
        }).fetchall()

    # Reverse to chronological order
    rows.reverse()
    return [
        {
            "open_time": r[0],
            "open": r[1],
            "high": r[2],
            "low": r[3],
            "close": r[4],
            "volume": r[5],
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Collection State
# ---------------------------------------------------------------------------

_STATE_COLUMNS = [
    "exchange", "symbol", "interval", "oldest_candle_time", "newest_candle_time",
    "total_candles", "status", "last_error", "updated_at",
]
_STATE_CONFLICT = ["exchange", "symbol", "interval"]

_state_upsert_sql = _upsert_sql("collection_state", _STATE_COLUMNS, _STATE_CONFLICT)


def upsert_collection_state(
    exchange: str,
    symbol: str,
    interval: str,
    oldest: int | None,
    newest: int | None,
    total: int,
    status: str,
    error: str | None = None,
) -> None:
    """Insert or update collection state for an exchange/symbol/interval triple."""
    engine = get_engine()
    sql = text(_state_upsert_sql)
    with engine.begin() as conn:
        conn.execute(sql, {
            "exchange": exchange,
            "symbol": symbol,
            "interval": interval,
            "oldest_candle_time": oldest,
            "newest_candle_time": newest,
            "total_candles": total,
            "status": status,
            "last_error": error,
            "updated_at": _now_iso(),
        })


def get_collection_state(
    exchange: str,
    symbol: str,
    interval: str,
) -> CollectionStateRow | None:
    """Get collection state for a specific exchange/symbol/interval."""
    session = get_session()
    try:
        return (
            session.query(CollectionStateRow)
            .filter(
                CollectionStateRow.exchange == exchange,
                CollectionStateRow.symbol == symbol,
                CollectionStateRow.interval == interval,
            )
            .first()
        )
    finally:
        session.close()


def get_all_collection_states() -> list[CollectionStateRow]:
    """Return all collection state records."""
    session = get_session()
    try:
        return session.query(CollectionStateRow).all()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Candle count
# ---------------------------------------------------------------------------

def count_candles() -> int:
    """Return total number of candle rows."""
    session = get_session()
    try:
        result = session.execute(text("SELECT COUNT(*) FROM ohlcv_candles"))
        row = result.scalar()
        return row or 0
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Indicators
# ---------------------------------------------------------------------------

_INDICATOR_COLUMNS = [
    "indicator_name", "module_name", "symbol", "interval", "timestamp",
    "value", "value_secondary", "value_tertiary", "metadata",
]
_INDICATOR_CONFLICT = ["indicator_name", "symbol", "interval", "timestamp"]

_indicator_upsert_sql = _upsert_sql("indicators", _INDICATOR_COLUMNS, _INDICATOR_CONFLICT)


def upsert_indicator(result: IndicatorResult) -> None:
    """Insert or update a single indicator result."""
    engine = get_engine()
    meta_json = json.dumps(result.metadata) if result.metadata else None

    sql = text(_indicator_upsert_sql)
    with engine.begin() as conn:
        conn.execute(sql, {
            "indicator_name": result.indicator_name,
            "module_name": result.module_name,
            "symbol": result.symbol,
            "interval": result.interval,
            "timestamp": result.timestamp,
            "value": result.value,
            "value_secondary": result.value_secondary,
            "value_tertiary": result.value_tertiary,
            "metadata": meta_json,
        })


def get_indicators(
    symbol: str,
    interval: str,
    indicator_name: str | None = None,
    start: int | None = None,
    end: int | None = None,
    limit: int = 1000,
) -> list[IndicatorRow]:
    """Query indicator rows with optional filters."""
    session = get_session()
    try:
        q = (
            session.query(IndicatorRow)
            .filter(
                IndicatorRow.symbol == symbol,
                IndicatorRow.interval == interval,
            )
        )
        if indicator_name is not None:
            q = q.filter(IndicatorRow.indicator_name == indicator_name)
        if start is not None:
            q = q.filter(IndicatorRow.timestamp >= start)
        if end is not None:
            q = q.filter(IndicatorRow.timestamp <= end)
        q = q.order_by(IndicatorRow.timestamp.asc()).limit(limit)
        return q.all()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Composite Indicators
# ---------------------------------------------------------------------------

_COMPOSITE_COLUMNS = [
    "indicator_name", "module_name", "symbol_a", "symbol_b",
    "interval", "timestamp", "value", "metadata",
]
_COMPOSITE_CONFLICT = ["indicator_name", "symbol_a", "symbol_b", "interval", "timestamp"]

_composite_upsert_sql = _upsert_sql("composite_indicators", _COMPOSITE_COLUMNS, _COMPOSITE_CONFLICT)


def get_composite_indicators(
    symbol: str,
    interval: str,
    indicator_name: str | None = None,
    benchmark: str | None = None,
    start: int | None = None,
    end: int | None = None,
    limit: int = 1000,
) -> list[CompositeIndicatorRow]:
    """Query composite (cross-symbol) indicator rows.

    symbol is matched against symbol_a (the tracked symbol).
    benchmark is matched against symbol_b (default: any).
    """
    session = get_session()
    try:
        q = (
            session.query(CompositeIndicatorRow)
            .filter(
                CompositeIndicatorRow.symbol_a == symbol,
                CompositeIndicatorRow.interval == interval,
            )
        )
        if indicator_name is not None:
            q = q.filter(CompositeIndicatorRow.indicator_name == indicator_name)
        if benchmark is not None:
            q = q.filter(CompositeIndicatorRow.symbol_b == benchmark)
        if start is not None:
            q = q.filter(CompositeIndicatorRow.timestamp >= start)
        if end is not None:
            q = q.filter(CompositeIndicatorRow.timestamp <= end)
        q = q.order_by(CompositeIndicatorRow.timestamp.asc()).limit(limit)
        return q.all()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Row counts
# ---------------------------------------------------------------------------

def count_rows() -> dict[str, int]:
    """Return a dict with row counts per table."""
    session = get_session()
    tables = [
        "ohlcv_candles",
        "collection_state",
        "indicators",
        "composite_indicators",
        "module_registry",
    ]
    counts: dict[str, int] = {}
    try:
        for table in tables:
            result = session.execute(text(f"SELECT COUNT(*) FROM {table}"))
            counts[table] = result.scalar() or 0
        return counts
    finally:
        session.close()
