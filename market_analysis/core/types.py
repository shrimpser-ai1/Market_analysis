from dataclasses import dataclass, field
from typing import Any


@dataclass
class OHLCVCandle:
    """Unified OHLCV candle representation."""
    exchange: str
    symbol: str           # normalized: BTC/USDT
    interval: str         # 1m, 5m, 15m, 1h
    open_time: int        # unix ms
    close_time: int       # unix ms
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float | None = None
    trades_count: int | None = None
    is_closed: bool = True


@dataclass
class IndicatorResult:
    """Result from an analytics module computation."""
    indicator_name: str   # e.g. sma_20, rsi_14
    module_name: str      # e.g. moving_averages, rsi
    symbol: str
    interval: str
    timestamp: int        # unix ms
    value: float
    value_secondary: float | None = None
    value_tertiary: float | None = None
    metadata: dict[str, Any] | None = None


@dataclass
class CompositeIndicatorResult:
    """Result for cross-symbol indicators (e.g. correlation)."""
    indicator_name: str
    module_name: str
    symbol_a: str
    symbol_b: str
    interval: str
    timestamp: int
    value: float
    metadata: dict[str, Any] | None = None


@dataclass
class CollectionState:
    """Tracks collection progress per exchange/symbol/interval."""
    exchange: str
    symbol: str
    interval: str
    oldest_candle_time: int | None = None
    newest_candle_time: int | None = None
    total_candles: int = 0
    status: str = "idle"   # idle, collecting, error, complete
    last_error: str | None = None
