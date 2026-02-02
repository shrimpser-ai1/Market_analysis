"""APScheduler orchestration for OHLCV collection jobs."""

import asyncio
import logging
import time

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import text

from market_analysis.collectors.binance import BinanceCollector
from market_analysis.collectors.bybit import BybitCollector
from market_analysis.collectors.gateio import GateIOCollector
from market_analysis.collectors.okx import OKXCollector
from market_analysis.config import (
    EXCHANGES_ENABLED,
    INDICATOR_INTERVALS,
    INTERVALS,
    MA_BACKFILL_DAYS,
    SYMBOLS,
)
from market_analysis.core.base_collector import BaseOHLCVCollector
from market_analysis.core.database import (
    get_collection_state,
    get_engine,
    upsert_candles,
    upsert_collection_state,
)
from market_analysis.modules import STANDARD_MODULES, CORRELATION_MODULES
from market_analysis.modules.engine import run_module_all, run_correlation_module

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Collector registry
# ---------------------------------------------------------------------------

COLLECTOR_REGISTRY: dict[str, type[BaseOHLCVCollector]] = {
    "binance": BinanceCollector,
    "okx": OKXCollector,
    "gateio": GateIOCollector,
    "bybit": BybitCollector,
}


# ---------------------------------------------------------------------------
# Collection logic
# ---------------------------------------------------------------------------

async def _collect_exchange(exchange: str) -> None:
    """Run a full collection cycle for one exchange across all symbols/intervals."""
    collector_cls = COLLECTOR_REGISTRY.get(exchange)
    if collector_cls is None:
        logger.error("No collector registered for exchange: %s", exchange)
        return

    collector = collector_cls()
    try:
        for symbol in SYMBOLS:
            for interval in INTERVALS:
                try:
                    await _collect_pair(collector, exchange, symbol, interval)
                except Exception:
                    logger.exception(
                        "Collection failed: %s %s %s", exchange, symbol, interval
                    )
    finally:
        await collector.close()


async def _collect_pair(
    collector: BaseOHLCVCollector,
    exchange: str,
    symbol: str,
    interval: str,
) -> None:
    """Fetch and persist candles for a single exchange/symbol/interval triple."""
    state = get_collection_state(exchange, symbol, interval)

    if state and state.newest_candle_time:
        start_time = state.newest_candle_time + 1
    else:
        start_time = _backfill_start_ms()

    candles = await collector.fetch_candles(
        symbol=symbol,
        interval=interval,
        start_time=start_time,
    )

    if not candles:
        return

    inserted = upsert_candles(candles)

    open_times = [c.open_time for c in candles]
    newest = max(open_times)
    oldest = min(open_times)

    prev_total = state.total_candles if state else 0
    new_total = prev_total + inserted

    # Keep the overall oldest if we already had state
    if state and state.oldest_candle_time:
        oldest = min(oldest, state.oldest_candle_time)

    upsert_collection_state(
        exchange=exchange,
        symbol=symbol,
        interval=interval,
        oldest=oldest,
        newest=newest,
        total=new_total,
        status="ok",
        error=None,
    )

    logger.info(
        "Collected %d candles: %s %s %s (newest=%d)",
        inserted, exchange, symbol, interval, newest,
    )


def _backfill_start_ms() -> int:
    """Return a start timestamp in milliseconds for initial backfill."""
    return int((time.time() - MA_BACKFILL_DAYS * 86400) * 1000)


# ---------------------------------------------------------------------------
# Job wrappers (sync, called by BackgroundScheduler in threads)
# ---------------------------------------------------------------------------

def _run_collect(exchange: str) -> None:
    """Synchronous wrapper that runs the async collector via asyncio.run()."""
    try:
        asyncio.run(_collect_exchange(exchange))
    except Exception:
        logger.exception("Collection job failed for %s", exchange)


def collect_binance() -> None:
    _run_collect("binance")


def collect_okx() -> None:
    _run_collect("okx")


def collect_gateio() -> None:
    _run_collect("gateio")


def collect_bybit() -> None:
    _run_collect("bybit")


def compute_indicators() -> None:
    """Run all standard indicator modules across all symbols and indicator intervals."""
    try:
        total = 0
        for module in STANDARD_MODULES:
            saved = run_module_all(module, intervals=INDICATOR_INTERVALS)
            total += saved
        logger.info("Indicator computation complete: %d values saved", total)
    except Exception:
        logger.exception("Indicator computation failed")


def compute_correlations() -> None:
    """Run correlation modules (each symbol vs BTC benchmark) on indicator intervals."""
    try:
        total = 0
        for module in CORRELATION_MODULES:
            saved = run_correlation_module(module, intervals=INDICATOR_INTERVALS)
            total += saved
        logger.info("Correlation computation complete: %d values saved", total)
    except Exception:
        logger.exception("Correlation computation failed")


def db_optimize() -> None:
    """Run VACUUM and ANALYZE on the database.

    PostgreSQL requires VACUUM outside a transaction block, so we use
    autocommit via connection.execution_options(isolation_level="AUTOCOMMIT").
    """
    try:
        engine = get_engine()
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("VACUUM"))
            conn.execute(text("ANALYZE"))
        logger.info("Database optimization complete (VACUUM + ANALYZE)")
    except Exception:
        logger.exception("Database optimization failed")


# ---------------------------------------------------------------------------
# Scheduler factory
# ---------------------------------------------------------------------------

_JOB_SCHEDULE: dict[str, dict] = {
    "binance": {"func": collect_binance, "second": 5},
    "okx": {"func": collect_okx, "second": 15},
    "gateio": {"func": collect_gateio, "second": 25},
    "bybit": {"func": collect_bybit, "second": 35},
}


def create_scheduler() -> BackgroundScheduler:
    """Build and configure the scheduler. Does NOT start it — caller must
    invoke scheduler.start() when ready.

    Returns:
        Configured :class: instance.
    """
    scheduler = BackgroundScheduler(timezone="UTC")

    # Per-exchange collection jobs (cron every minute, staggered seconds)
    for exchange, cfg in _JOB_SCHEDULE.items():
        if exchange not in EXCHANGES_ENABLED:
            logger.info("Skipping disabled exchange: %s", exchange)
            continue

        scheduler.add_job(
            cfg["func"],
            trigger="cron",
            minute="*",
            second=cfg["second"],
            id=f"collect_{exchange}",
            name=f"Collect {exchange} OHLCV",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=30,
        )
        logger.info(
            "Scheduled collection job: %s at second=%d", exchange, cfg["second"]
        )

    # Indicator computation every hour (1h + 1d intervals only)
    scheduler.add_job(
        compute_indicators,
        trigger="cron",
        hour="*",
        minute=5,
        second=0,
        id="compute_indicators",
        name="Compute indicators (MA, RSI, MACD, BB, Vol)",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=120,
    )
    logger.info("Scheduled compute_indicators job every hour")

    # Correlation computation every 4 hours
    scheduler.add_job(
        compute_correlations,
        trigger="cron",
        hour="*/4",
        minute=10,
        second=0,
        id="compute_correlations",
        name="Compute correlations vs BTC",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    logger.info("Scheduled compute_correlations job every 4 hours")

    # Daily database optimization at 03:00 UTC
    scheduler.add_job(
        db_optimize,
        trigger="cron",
        hour=3,
        minute=0,
        id="db_optimize",
        name="Database VACUUM + ANALYZE",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    logger.info("Scheduled db_optimize job at 03:00 UTC")

    return scheduler
