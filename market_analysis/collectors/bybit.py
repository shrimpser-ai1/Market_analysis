import logging

from market_analysis.core.base_collector import BaseOHLCVCollector
from market_analysis.core.types import OHLCVCandle

log = logging.getLogger(__name__)


class BybitCollector(BaseOHLCVCollector):
    """Bybit spot kline collector.

    GET /v5/market/kline
    Params: category=spot, symbol, interval, start (unix ms), end (unix ms), limit (max 200)
    Response: {"result":{"list":[[open_time_ms, open, high, low, close, volume, turnover], ...]}}
    Note: Bybit returns newest-first — must reverse.
    """

    exchange = "bybit"

    async def fetch_candles(
        self,
        symbol: str,
        interval: str,
        start_time: int,
        end_time: int | None = None,
        limit: int = 200,
    ) -> list[OHLCVCandle]:
        url = f"{self.base_url}/v5/market/kline"
        params: dict[str, str | int] = {
            "category": "spot",
            "symbol": self.normalize_symbol(symbol),
            "interval": self.normalize_interval(interval),
            "start": start_time,
            "limit": min(limit, self.batch_size),
        }
        if end_time is not None:
            params["end"] = end_time

        data = await self._request(url, params=params)
        if not data or not isinstance(data, dict):
            return []

        result = data.get("result")
        if not result:
            log.warning("bybit: no 'result' key in response")
            return []

        rows = result.get("list", [])
        if not rows:
            return []

        candles: list[OHLCVCandle] = []
        for row in rows:
            try:
                open_time = int(row[0])
                candles.append(
                    self._parse_candle(
                        symbol=symbol,
                        interval=interval,
                        open_time=open_time,
                        close_time=self.compute_close_time(open_time, interval),
                        o=float(row[1]),
                        h=float(row[2]),
                        l=float(row[3]),
                        c=float(row[4]),
                        volume=float(row[5]),
                        quote_volume=float(row[6]) if len(row) > 6 else None,
                    )
                )
            except (IndexError, ValueError, TypeError) as exc:
                log.warning("bybit: failed to parse candle row: %s — %s", row, exc)

        # Bybit returns newest-first; reverse to oldest-first
        candles.reverse()

        # Bybit may return candles with open_time < requested start_time.
        # Filter them out to ensure pagination advances correctly.
        if candles and candles[0].open_time < start_time:
            candles = [c for c in candles if c.open_time >= start_time]

        return candles
