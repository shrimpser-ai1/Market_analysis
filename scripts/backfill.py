"""
Historical OHLCV data backfill script.

Usage:
    python -m scripts.backfill --exchange binance --symbol BTC/USDT --interval 1h --days 30
    python -m scripts.backfill --all --days 30
"""

import argparse
import asyncio
import time
from datetime import datetime, timezone

from market_analysis.collectors.binance import BinanceCollector
from market_analysis.collectors.okx import OKXCollector
from market_analysis.collectors.gateio import GateIOCollector
from market_analysis.collectors.bybit import BybitCollector
from market_analysis.core.database import (
    get_collection_state,
    upsert_candles,
    upsert_collection_state,
)
from market_analysis.config import (
    EXCHANGES_ENABLED,
    INTERVALS,
    SYMBOLS,
    MA_BACKFILL_DAYS,
    BATCH_SIZES,
)
from market_analysis.core.base_collector import INTERVAL_MS

COLLECTOR_MAP = {
    "binance": BinanceCollector,
    "okx": OKXCollector,
    "gateio": GateIOCollector,
    "bybit": BybitCollector,
}


def now_ms() -> int:
    return int(time.time() * 1000)


async def backfill_single(
    exchange: str,
    symbol: str,
    interval: str,
    days: int,
    force: bool = False,
) -> int:
    """Backfill candles for one exchange/symbol/interval. Returns upserted count."""
    collector_cls = COLLECTOR_MAP.get(exchange)
    if collector_cls is None:
        print(f"  [SKIP] Unknown exchange: {exchange}")
        return 0

    batch_size = BATCH_SIZES.get(exchange, 1000)
    collector = collector_cls()
    total_upserted = 0
    start_time = now_ms() - days * 86_400 * 1000
    end_time = now_ms()
    status = "ok"
    error_msg = None

    # Read existing state to preserve total count on partial errors
    state = get_collection_state(exchange, symbol, interval)
    prev_total = state.total_candles if state and state.total_candles else 0

    # Smart skip: if DB already has data covering part of the range,
    # start from newest_candle_time + 1 to avoid re-fetching.
    if not force and state and state.newest_candle_time:
        if state.newest_candle_time >= end_time:
            print(
                f"  [{exchange.upper()}] {symbol} {interval} -- "
                f"already up to date, skipping (use --force to override)"
            )
            return 0
        if state.newest_candle_time > start_time:
            old_start = datetime.fromtimestamp(
                start_time / 1000, tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M")
            start_time = state.newest_candle_time + 1
            new_start = datetime.fromtimestamp(
                start_time / 1000, tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M")
            print(
                f"  [{exchange.upper()}] {symbol} {interval} -- "
                f"resuming from {new_start} (was {old_start})"
            )

    print(f"  [{exchange.upper()}] {symbol} {interval} -- backfilling {days}d ...")

    # Cap per-request time range so exchanges that enforce max data points
    # (e.g. Gate.io: 1000 per request) don't reject broad ranges.
    # Use (batch_size - 1) because Gate.io's [from, to] range is inclusive,
    # so N*interval covers N+1 data points.
    interval_ms = INTERVAL_MS.get(interval, 3_600_000)
    max_range_ms = (batch_size - 1) * interval_ms

    try:
        while start_time < end_time:
            batch_end = min(start_time + max_range_ms, end_time)
            candles = await collector.fetch_candles(
                symbol=symbol,
                interval=interval,
                start_time=start_time,
                end_time=batch_end,
                limit=batch_size,
            )

            if not candles:
                # No data in this range — skip forward to avoid infinite loop
                start_time = batch_end + 1
                continue

            count = upsert_candles(candles)
            total_upserted += count

            last_open = candles[-1].open_time

            # Guard: if last candle didn't advance past current start,
            # force skip to avoid infinite loop (seen with Bybit).
            if last_open + 1 <= start_time:
                start_time = batch_end + 1
            else:
                start_time = last_open + 1

            ts_str = datetime.fromtimestamp(
                last_open / 1000, tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M")
            print(
                f"    batch: {len(candles)} fetched, "
                f"{count} upserted, last={ts_str}"
            )

            # If fewer candles than requested AND we hit the global end,
            # there's nothing left to fetch.
            if len(candles) < batch_size and batch_end >= end_time:
                break

    except Exception as exc:
        status = "error"
        error_msg = str(exc)[:500]
        print(f"  [ERROR] {exchange} {symbol} {interval}: {exc}")

    finally:
        await collector.close()

    oldest_ts = now_ms() - days * 86_400 * 1000
    upsert_collection_state(
        exchange=exchange,
        symbol=symbol,
        interval=interval,
        oldest=oldest_ts,
        newest=now_ms(),
        total=prev_total + total_upserted,
        status=status,
        error=error_msg,
    )

    print(
        f"  [{exchange.upper()}] {symbol} {interval} -- "
        f"done, {total_upserted} candles upserted"
    )
    return total_upserted


async def backfill_all(days: int, force: bool = False) -> None:
    """Backfill all enabled exchanges x symbols x intervals."""
    grand_total = 0
    combos = [
        (ex, sym, iv)
        for ex in EXCHANGES_ENABLED
        for sym in SYMBOLS
        for iv in INTERVALS
    ]
    print(f"Backfill ALL: {len(combos)} combinations, {days} days\n")

    for i, (exchange, symbol, interval) in enumerate(combos, 1):
        print(f"[{i}/{len(combos)}]")
        count = await backfill_single(exchange, symbol, interval, days, force=force)
        grand_total += count

    print(f"\nBackfill complete. Total candles upserted: {grand_total}")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Backfill historical OHLCV candle data."
    )
    parser.add_argument(
        "--exchange", type=str,
        help="Exchange name (binance, okx, gateio, bybit)",
    )
    parser.add_argument(
        "--symbol", type=str,
        help="Trading pair, e.g. BTC/USDT",
    )
    parser.add_argument(
        "--interval", type=str,
        help="Candle interval, e.g. 1h",
    )
    parser.add_argument(
        "--days", type=int, default=MA_BACKFILL_DAYS,
        help=f"Days to backfill (default: {MA_BACKFILL_DAYS})",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="Backfill all enabled exchanges/symbols/intervals",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Force full backfill, ignoring existing collection state",
    )

    args = parser.parse_args()

    if args.all:
        await backfill_all(args.days, force=args.force)
    elif args.exchange and args.symbol and args.interval:
        await backfill_single(args.exchange, args.symbol, args.interval, args.days, force=args.force)
    else:
        parser.error("Provide --all or --exchange + --symbol + --interval")


if __name__ == "__main__":
    asyncio.run(main())
