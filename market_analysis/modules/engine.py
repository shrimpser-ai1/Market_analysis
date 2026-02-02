"""Analytics module execution engine.

Orchestrates: fetch candles -> run modules -> batch save indicator results.
Designed to be called by scheduler or CLI.
"""

import logging

import numpy as np
from sqlalchemy import text

from market_analysis.config import SYMBOLS, INTERVALS
from market_analysis.core.database import (
    get_engine as get_db_engine,
    get_latest_candles,
    get_mark_price_candles,
    UPSERT_BATCH_SIZE,
)
from market_analysis.modules.base_module import BaseModule, IndicatorOutput

logger = logging.getLogger(__name__)

LOOKBACK_CANDLES = 500


def _candles_to_arrays(candle_rows: list) -> tuple[
    np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray
]:
    """Convert OHLCVCandleRow list to numpy arrays."""
    n = len(candle_rows)
    open_times = np.empty(n, dtype=np.int64)
    opens = np.empty(n, dtype=np.float64)
    highs = np.empty(n, dtype=np.float64)
    lows = np.empty(n, dtype=np.float64)
    closes = np.empty(n, dtype=np.float64)
    volumes = np.empty(n, dtype=np.float64)

    for i, c in enumerate(candle_rows):
        open_times[i] = c.open_time
        opens[i] = c.open
        highs[i] = c.high
        lows[i] = c.low
        closes[i] = c.close
        volumes[i] = c.volume

    return open_times, opens, highs, lows, closes, volumes


def _mark_candles_to_arrays(candle_dicts: list[dict]) -> tuple[
    np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray
]:
    """Convert mark price dicts to numpy arrays."""
    n = len(candle_dicts)
    open_times = np.empty(n, dtype=np.int64)
    opens = np.empty(n, dtype=np.float64)
    highs = np.empty(n, dtype=np.float64)
    lows = np.empty(n, dtype=np.float64)
    closes = np.empty(n, dtype=np.float64)
    volumes = np.empty(n, dtype=np.float64)

    for i, c in enumerate(candle_dicts):
        open_times[i] = c["open_time"]
        opens[i] = c["open"]
        highs[i] = c["high"]
        lows[i] = c["low"]
        closes[i] = c["close"]
        volumes[i] = c["volume"]

    return open_times, opens, highs, lows, closes, volumes


def _save_outputs(
    outputs: list[IndicatorOutput],
    module_name: str,
    symbol: str,
    interval: str,
) -> int:
    """Batch save indicator outputs to database. Returns count saved."""
    if not outputs:
        return 0

    engine = get_db_engine()

    rows = [
        {
            "indicator_name": out.name,
            "module_name": module_name,
            "symbol": symbol,
            "interval": interval,
            "timestamp": out.timestamp,
            "value": out.value,
            "value_secondary": out.value_secondary,
            "value_tertiary": out.value_tertiary,
            "metadata": None,
        }
        for out in outputs
    ]

    sql = text(
        "INSERT OR REPLACE INTO indicators "
        "(indicator_name, module_name, symbol, interval, timestamp, "
        "value, value_secondary, value_tertiary, metadata) "
        "VALUES (:indicator_name, :module_name, :symbol, :interval, :timestamp, "
        ":value, :value_secondary, :value_tertiary, :metadata)"
    )

    saved = 0
    batch_size = UPSERT_BATCH_SIZE
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        with engine.begin() as conn:
            conn.execute(sql, batch)
            saved += len(batch)

    return saved


def _save_composite_outputs(
    outputs: list[IndicatorOutput],
    module_name: str,
    symbol_a: str,
    symbol_b: str,
    interval: str,
) -> int:
    """Save composite (cross-symbol) indicator outputs."""
    if not outputs:
        return 0

    engine = get_db_engine()

    rows = [
        {
            "indicator_name": out.name,
            "module_name": module_name,
            "symbol_a": symbol_a,
            "symbol_b": symbol_b,
            "interval": interval,
            "timestamp": out.timestamp,
            "value": out.value,
            "metadata": None,
        }
        for out in outputs
    ]

    sql = text(
        "INSERT OR REPLACE INTO composite_indicators "
        "(indicator_name, module_name, symbol_a, symbol_b, "
        "interval, timestamp, value, metadata) "
        "VALUES (:indicator_name, :module_name, :symbol_a, :symbol_b, "
        ":interval, :timestamp, :value, :metadata)"
    )

    saved = 0
    batch_size = UPSERT_BATCH_SIZE
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        with engine.begin() as conn:
            conn.execute(sql, batch)
            saved += len(batch)

    return saved


def run_module(
    module: BaseModule,
    symbol: str,
    interval: str,
    lookback: int = LOOKBACK_CANDLES,
) -> int:
    """Run a single module for one symbol/interval using mark price.

    Mark price = AVG(OHLC) across all exchanges, SUM(volume).
    Returns number of indicator values saved.
    """
    candles = get_mark_price_candles(
        symbol=symbol,
        interval=interval,
        limit=lookback,
    )

    if len(candles) < module.min_candles:
        logger.debug(
            "Not enough mark candles for %s on %s %s (%d < %d)",
            module.module_name, symbol, interval, len(candles), module.min_candles,
        )
        return 0

    open_times, opens, highs, lows, closes, volumes = _mark_candles_to_arrays(candles)

    try:
        outputs = module.compute(open_times, opens, highs, lows, closes, volumes)
    except Exception:
        logger.exception(
            "Module %s failed on %s %s", module.module_name, symbol, interval,
        )
        return 0

    saved = _save_outputs(outputs, module.module_name, symbol, interval)
    logger.info(
        "Module %s: %d indicators for %s %s",
        module.module_name, saved, symbol, interval,
    )
    return saved


def run_module_all(
    module: BaseModule,
    symbols: list[str] | None = None,
    intervals: list[str] | None = None,
) -> int:
    """Run a module across all symbols and intervals using mark price."""
    symbols = symbols or SYMBOLS
    intervals = intervals or INTERVALS
    total = 0

    for symbol in symbols:
        for interval in intervals:
            total += run_module(module, symbol, interval)

    return total


def run_correlation_module(
    module: "BaseModule",
    benchmark_symbol: str = "BTC/USDT",
    symbols: list[str] | None = None,
    intervals: list[str] | None = None,
    lookback: int = LOOKBACK_CANDLES,
) -> int:
    """Run correlation module using mark price candles.

    Compares each symbol against benchmark. Skips symbol == benchmark_symbol.
    """
    symbols = symbols or SYMBOLS
    intervals = intervals or INTERVALS
    total = 0

    for interval in intervals:
        bench_candles = get_mark_price_candles(
            symbol=benchmark_symbol,
            interval=interval,
            limit=lookback,
        )
        if len(bench_candles) < module.min_candles:
            continue

        bench_times, _, _, _, bench_closes, _ = _mark_candles_to_arrays(bench_candles)
        bench_map = dict(zip(bench_times.tolist(), bench_closes.tolist()))

        for symbol in symbols:
            if symbol == benchmark_symbol:
                continue

            candles = get_mark_price_candles(
                symbol=symbol,
                interval=interval,
                limit=lookback,
            )
            if len(candles) < module.min_candles:
                continue

            sym_times, _, _, _, sym_closes, _ = _mark_candles_to_arrays(candles)

            # Align: only timestamps present in both
            aligned_times = []
            aligned_bench = []
            aligned_sym = []
            for i, t in enumerate(sym_times.tolist()):
                if t in bench_map:
                    aligned_times.append(t)
                    aligned_bench.append(bench_map[t])
                    aligned_sym.append(sym_closes[i])

            if len(aligned_times) < module.min_candles:
                continue

            times_arr = np.array(aligned_times, dtype=np.int64)
            bench_arr = np.array(aligned_bench, dtype=np.float64)
            sym_arr = np.array(aligned_sym, dtype=np.float64)

            try:
                outputs = module.compute_correlation(times_arr, bench_arr, sym_arr)
            except Exception:
                logger.exception(
                    "Correlation %s failed: %s vs %s %s",
                    module.module_name, symbol, benchmark_symbol, interval,
                )
                continue

            saved = _save_composite_outputs(
                outputs, module.module_name,
                symbol, benchmark_symbol, interval,
            )
            total += saved

    return total
