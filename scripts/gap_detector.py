"""
Gap detector for OHLCV candle data.

Usage:
    python -m scripts.gap_detector --symbol BTC/USDT --interval 1h
    python -m scripts.gap_detector --symbol BTC/USDT --interval 1h --exchange binance
    python -m scripts.gap_detector --all
"""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone

from market_analysis.core.database import get_candles
from market_analysis.config import EXCHANGES_ENABLED, INTERVALS, SYMBOLS

INTERVAL_MS = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "8h": 28_800_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
    "1w": 604_800_000,
}


@dataclass
class Gap:
    start_time: int
    end_time: int
    missing_count: int


def ms_to_str(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M"
    )


def detect_gaps(
    symbol: str,
    interval: str,
    exchange: str | None = None,
) -> list[Gap]:
    """Fetch all candles for the series and find temporal gaps."""
    interval_ms = INTERVAL_MS.get(interval)
    if interval_ms is None:
        print(f"  [WARN] Unknown interval '{interval}', cannot compute expected step")
        return []

    threshold = int(interval_ms * 1.5)

    # Fetch all candles in pages
    all_candles = []
    offset = 0
    page_size = 5000
    end_ts = int(datetime.now(timezone.utc).timestamp() * 1000)

    while True:
        batch = get_candles(
            symbol=symbol,
            interval=interval,
            start_time=0,
            end_time=end_ts,
            exchange=exchange,
            limit=page_size,
            offset=offset,
        )
        if not batch:
            break
        all_candles.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size

    if len(all_candles) < 2:
        return []

    # Sort by open_time
    all_candles.sort(key=lambda c: c.open_time)

    gaps: list[Gap] = []
    for i in range(1, len(all_candles)):
        prev_open = all_candles[i - 1].open_time
        curr_open = all_candles[i].open_time
        diff = curr_open - prev_open

        if diff > threshold:
            missing = (diff // interval_ms) - 1
            gaps.append(Gap(
                start_time=prev_open + interval_ms,
                end_time=curr_open - interval_ms,
                missing_count=max(int(missing), 1),
            ))

    return gaps


def print_gaps(
    symbol: str,
    interval: str,
    exchange: str | None,
    gaps: list[Gap],
) -> None:
    label = f"{symbol} {interval}"
    if exchange:
        label = f"{exchange.upper()} {label}"

    if not gaps:
        print(f"  {label}: no gaps found")
        return

    total_missing = sum(g.missing_count for g in gaps)
    print(f"  {label}: {len(gaps)} gap(s), ~{total_missing} missing candle(s)")
    print(f"    {'Start':<20} {'End':<20} {'Missing':>8}")
    print(f"    {'-'*20} {'-'*20} {'-'*8}")
    for g in gaps:
        print(
            f"    {ms_to_str(g.start_time):<20} "
            f"{ms_to_str(g.end_time):<20} "
            f"{g.missing_count:>8}"
        )


def run_all() -> None:
    """Detect gaps for all enabled exchanges x symbols x intervals."""
    combos = [
        (ex, sym, iv)
        for ex in EXCHANGES_ENABLED
        for sym in SYMBOLS
        for iv in INTERVALS
    ]
    print(f"Gap detection: {len(combos)} series\n")

    total_gaps = 0
    for exchange, symbol, interval in combos:
        gaps = detect_gaps(symbol, interval, exchange)
        print_gaps(symbol, interval, exchange, gaps)
        total_gaps += len(gaps)

    print(f"\nTotal: {total_gaps} gap(s) found across all series")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Detect gaps in OHLCV candle data."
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
        "--exchange", type=str, default=None,
        help="Filter by exchange",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="Check all enabled exchanges/symbols/intervals",
    )

    args = parser.parse_args()

    if args.all:
        run_all()
    elif args.symbol and args.interval:
        gaps = detect_gaps(args.symbol, args.interval, args.exchange)
        print_gaps(args.symbol, args.interval, args.exchange, gaps)
        total_missing = sum(g.missing_count for g in gaps)
        if gaps:
            print(f"\nSummary: {len(gaps)} gap(s), ~{total_missing} missing candle(s)")
        else:
            print("\nNo gaps detected.")
    else:
        parser.error("Provide --all or --symbol + --interval")


if __name__ == "__main__":
    main()
