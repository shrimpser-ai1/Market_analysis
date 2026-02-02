"""
Collect ALL historical OHLCV data from the very beginning of trading.

Usage:
    python -m scripts.full_history --exchange binance --symbol BTC/USDT --interval 1d
    python -m scripts.full_history --exchange binance --symbol BTC/USDT --all-intervals
    python -m scripts.full_history --all

Starts from each exchange's launch date and fetches forward until now.
Resumes from where it left off if collection_state exists.
"""

import argparse
import asyncio
import time
from datetime import datetime, timezone

from market_analysis.collectors.binance import BinanceCollector
from market_analysis.collectors.bybit import BybitCollector
from market_analysis.collectors.gateio import GateIOCollector
from market_analysis.collectors.okx import OKXCollector
from market_analysis.config import (
    BATCH_SIZES,
    EXCHANGES_ENABLED,
    INTERVALS,
    SYMBOLS,
)
from market_analysis.core.database import (
    count_candles,
    get_collection_state,
    upsert_candles,
    upsert_collection_state,
)

COLLECTOR_MAP = {
    "binance": BinanceCollector,
    "okx": OKXCollector,
    "gateio": GateIOCollector,
    "bybit": BybitCollector,
}

# Exchange launch dates (approximate, unix ms) — earliest possible data
EXCHANGE_ORIGIN_MS: dict[str, int] = {
    "binance": 1_498_867_200_000,   # 2017-07-01
    "okx": 1_514_764_800_000,       # 2018-01-01
    "gateio": 1_514_764_800_000,    # 2018-01-01
    "bybit": 1_553_040_000_000,     # 2019-03-20
}

# Some symbols launched later — override per symbol if needed
# Format: (exchange, symbol) -> start_ms
SYMBOL_OVERRIDES: dict[tuple[str, str], int] = {
    # SOL launched mid-2020 on most exchanges
    # APT launched Oct 2022
    # ARB launched Mar 2023
    # SUI launched May 2023
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ms_to_str(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M"
    )


def _get_origin(exchange: str, symbol: str) -> int:
    """Get the earliest possible start time for this exchange/symbol."""
    override = SYMBOL_OVERRIDES.get((exchange, symbol))
    if override is not None:
        return override
    return EXCHANGE_ORIGIN_MS.get(exchange, 1_498_867_200_000)


async def collect_full_history(
    exchange: str,
    symbol: str,
    interval: str,
) -> int:
    """Collect all available history for one series. Returns total upserted."""
    collector_cls = COLLECTOR_MAP.get(exchange)
    if collector_cls is None:
        print(f"  [SKIP] Unknown exchange: {exchange}")
        return 0

    batch_size = BATCH_SIZES.get(exchange, 1000)
    collector = collector_cls()
    total_upserted = 0
    end_time = _now_ms()
    status = "ok"
    error_msg = None

    # Resume from existing state or start from exchange origin
    state = get_collection_state(exchange, symbol, interval)
    if state and state.newest_candle_time:
        start_time = state.newest_candle_time + 1
        prev_total = state.total_candles or 0
        print(
            f"  [{exchange.upper()}] {symbol} {interval} — "
            f"resuming from {_ms_to_str(state.newest_candle_time)}, "
            f"{prev_total} candles already stored"
        )
    else:
        start_time = _get_origin(exchange, symbol)
        prev_total = 0
        print(
            f"  [{exchange.upper()}] {symbol} {interval} — "
            f"full history from {_ms_to_str(start_time)}"
        )

    oldest_time = start_time
    newest_time = start_time
    batches = 0

    try:
        while start_time < end_time:
            candles = await collector.fetch_candles(
                symbol=symbol,
                interval=interval,
                start_time=start_time,
                end_time=end_time,
                limit=batch_size,
            )

            if not candles:
                break

            count = upsert_candles(candles)
            total_upserted += count
            batches += 1

            open_times = [c.open_time for c in candles]
            batch_oldest = min(open_times)
            batch_newest = max(open_times)

            if batches == 1 and prev_total == 0:
                oldest_time = batch_oldest
            newest_time = batch_newest

            # Advance past the last candle
            start_time = batch_newest + 1

            # Progress every 10 batches
            if batches % 10 == 0:
                print(
                    f"    ... {batches} batches, {total_upserted} upserted, "
                    f"reached {_ms_to_str(batch_newest)}"
                )

            # Incomplete batch = no more data available
            if len(candles) < batch_size:
                break

    except Exception as exc:
        status = "error"
        error_msg = str(exc)[:500]
        print(f"  [ERROR] {exchange} {symbol} {interval}: {exc}")

    finally:
        await collector.close()

    # Update collection state
    # If no new data was fetched, preserve existing state values
    if batches == 0 and state:
        final_oldest = state.oldest_candle_time or oldest_time
        newest_time = state.newest_candle_time or newest_time
    else:
        final_oldest = oldest_time
        if state and state.oldest_candle_time:
            final_oldest = min(final_oldest, state.oldest_candle_time)

    upsert_collection_state(
        exchange=exchange,
        symbol=symbol,
        interval=interval,
        oldest=final_oldest,
        newest=newest_time,
        total=prev_total + total_upserted,
        status=status,
        error=error_msg,
    )

    print(
        f"  [{exchange.upper()}] {symbol} {interval} — "
        f"done: {total_upserted} new candles in {batches} batches "
        f"({_ms_to_str(final_oldest)} → {_ms_to_str(newest_time)})"
    )
    return total_upserted


async def collect_all() -> None:
    """Collect full history for ALL enabled exchanges × symbols × intervals."""
    combos = [
        (ex, sym, iv)
        for ex in EXCHANGES_ENABLED
        for sym in SYMBOLS
        for iv in INTERVALS
    ]
    print(f"Full history collection: {len(combos)} series\n")

    grand_total = 0
    for i, (exchange, symbol, interval) in enumerate(combos, 1):
        print(f"[{i}/{len(combos)}]")
        count = await collect_full_history(exchange, symbol, interval)
        grand_total += count

    total_db = count_candles()
    print(f"\nComplete. {grand_total} new candles upserted. DB total: {total_db}")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect ALL historical OHLCV data from exchange launch dates."
    )
    parser.add_argument("--exchange", type=str, help="Exchange name")
    parser.add_argument("--symbol", type=str, help="Trading pair, e.g. BTC/USDT")
    parser.add_argument("--interval", type=str, help="Candle interval, e.g. 1d")
    parser.add_argument(
        "--all-intervals",
        action="store_true",
        help="Collect all intervals for given exchange/symbol",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Collect everything: all exchanges × symbols × intervals",
    )

    args = parser.parse_args()

    if args.all:
        await collect_all()
    elif args.exchange and args.symbol and args.all_intervals:
        total = 0
        for iv in INTERVALS:
            total += await collect_full_history(args.exchange, args.symbol, iv)
        print(f"\nTotal: {total} candles")
    elif args.exchange and args.symbol and args.interval:
        await collect_full_history(args.exchange, args.symbol, args.interval)
    else:
        parser.error(
            "Provide --all, or --exchange + --symbol + --interval, "
            "or --exchange + --symbol + --all-intervals"
        )


if __name__ == "__main__":
    asyncio.run(main())
