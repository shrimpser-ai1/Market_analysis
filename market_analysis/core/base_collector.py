import asyncio
import logging
from abc import ABC, abstractmethod

import aiohttp

from market_analysis.config import (
    BASE_URLS,
    BATCH_SIZES,
    INTERVAL_MAP,
    RATE_LIMITS,
    SYMBOL_FORMATS,
)
from market_analysis.core.rate_limiter import AsyncRateLimiter
from market_analysis.core.types import OHLCVCandle

log = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

# Interval duration in milliseconds — used to compute close_time
INTERVAL_MS: dict[str, int] = {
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
MAX_RETRIES = 3
BACKOFF_BASE = 1.0


class BaseOHLCVCollector(ABC):
    """Abstract base for exchange OHLCV collectors."""

    exchange: str

    def __init__(self) -> None:
        self.rate_limiter = AsyncRateLimiter(RATE_LIMITS[self.exchange])
        self.base_url = BASE_URLS[self.exchange]
        self.batch_size = BATCH_SIZES[self.exchange]
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=REQUEST_TIMEOUT)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    def normalize_symbol(self, symbol: str) -> str:
        """Convert unified BTC/USDT to exchange-native format."""
        base, quote = symbol.split("/")
        return SYMBOL_FORMATS[self.exchange].format(base=base, quote=quote)

    def normalize_interval(self, interval: str) -> str:
        """Convert unified interval to exchange-native format."""
        return INTERVAL_MAP[self.exchange][interval]

    @staticmethod
    def compute_close_time(open_time: int, interval: str) -> int:
        """Compute close_time as open_time + interval_ms - 1."""
        ms = INTERVAL_MS.get(interval)
        if ms is None:
            return open_time
        return open_time + ms - 1

    async def _request(
        self, url: str, params: dict | None = None
    ) -> dict | list | None:
        """Execute HTTP GET with rate limiting and retry logic.

        Returns parsed JSON on success, None on failure after retries.
        """
        session = await self._get_session()

        for attempt in range(1, MAX_RETRIES + 1):
            await self.rate_limiter.acquire()
            try:
                async with session.get(url, params=params) as resp:
                    if resp.status == 200:
                        return await resp.json()

                    body = await resp.text()
                    log.warning(
                        "%s request failed: HTTP %d — %s (attempt %d/%d)",
                        self.exchange,
                        resp.status,
                        body[:200],
                        attempt,
                        MAX_RETRIES,
                    )

                    # Don't retry client errors that won't resolve on retry
                    if resp.status == 400:
                        log.error(
                            "%s: non-retryable 400 error, skipping",
                            self.exchange,
                        )
                        return None

            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning(
                    "%s request error: %s (attempt %d/%d)",
                    self.exchange,
                    exc,
                    attempt,
                    MAX_RETRIES,
                )

            if attempt < MAX_RETRIES:
                backoff = BACKOFF_BASE * (2 ** (attempt - 1))
                await asyncio.sleep(backoff)

        log.error(
            "%s request to %s failed after %d attempts",
            self.exchange,
            url,
            MAX_RETRIES,
        )
        return None

    def _parse_candle(
        self,
        symbol: str,
        interval: str,
        open_time: int,
        close_time: int,
        o: float,
        h: float,
        l: float,
        c: float,
        volume: float,
        quote_volume: float | None = None,
        trades_count: int | None = None,
        is_closed: bool = True,
    ) -> OHLCVCandle:
        """Build an OHLCVCandle with normalized fields."""
        return OHLCVCandle(
            exchange=self.exchange,
            symbol=symbol,
            interval=interval,
            open_time=open_time,
            close_time=close_time,
            open=o,
            high=h,
            low=l,
            close=c,
            volume=volume,
            quote_volume=quote_volume,
            trades_count=trades_count,
            is_closed=is_closed,
        )

    @abstractmethod
    async def fetch_candles(
        self,
        symbol: str,
        interval: str,
        start_time: int,
        end_time: int | None = None,
        limit: int = 1000,
    ) -> list[OHLCVCandle]:
        """Fetch OHLCV candles from the exchange.

        Args:
            symbol: Unified symbol, e.g. "BTC/USDT".
            interval: Unified interval, e.g. "1m", "1h".
            start_time: Start timestamp in unix milliseconds.
            end_time: Optional end timestamp in unix milliseconds.
            limit: Max candles to return.

        Returns:
            List of OHLCVCandle sorted oldest-first.
        """
        ...
