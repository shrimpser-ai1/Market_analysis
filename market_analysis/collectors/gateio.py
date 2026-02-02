import logging
import time as _time

from market_analysis.core.base_collector import BaseOHLCVCollector, INTERVAL_MS
from market_analysis.core.types import OHLCVCandle

log = logging.getLogger(__name__)


class GateIOCollector(BaseOHLCVCollector):
    """Gate.io spot candlesticks collector.

    GET /api/v4/spot/candlesticks
    Params: currency_pair, interval, from (unix sec), to (unix sec), limit (max 1000)
    Response rows: [unix_seconds_str, quote_volume, close, high, low, open, volume, is_window_closed]
    Note: timestamps in SECONDS, not milliseconds.
    """

    exchange = "gateio"

    async def fetch_candles(
        self,
        symbol: str,
        interval: str,
        start_time: int,
        end_time: int | None = None,
        limit: int = 1000,
    ) -> list[OHLCVCandle]:
        url = f"{self.base_url}/api/v4/spot/candlesticks"

        # Gate.io enforces max 1000 data points per request.
        # Range [from, to] is inclusive on both ends, so 1000*interval covers
        # 1001 points. Use (batch_size - 1) to stay within the limit.
        interval_ms = INTERVAL_MS.get(interval, 3_600_000)
        max_range_ms = (self.batch_size - 1) * interval_ms
        if end_time is None:
            end_time = int(_time.time() * 1000)
        end_time = min(end_time, start_time + max_range_ms)

        # Gate.io uses seconds, input is milliseconds
        from_sec = start_time // 1000
        params: dict[str, str | int] = {
            "currency_pair": self.normalize_symbol(symbol),
            "interval": self.normalize_interval(interval),
            "limit": min(limit, self.batch_size),
            "from": from_sec,
            "to": end_time // 1000,
        }

        data = await self._request(url, params=params)
        if not data or not isinstance(data, list):
            return []

        candles: list[OHLCVCandle] = []
        for row in data:
            try:
                # row: [ts_sec_str, quote_vol, close, high, low, open, volume, is_closed]
                open_time_sec = int(row[0])
                open_time_ms = open_time_sec * 1000
                is_closed = str(row[7]).lower() == "true" if len(row) > 7 else True

                candles.append(
                    self._parse_candle(
                        symbol=symbol,
                        interval=interval,
                        open_time=open_time_ms,
                        close_time=self.compute_close_time(open_time_ms, interval),
                        o=float(row[5]),
                        h=float(row[3]),
                        l=float(row[4]),
                        c=float(row[2]),
                        volume=float(row[6]),
                        quote_volume=float(row[1]) if row[1] else None,
                        is_closed=is_closed,
                    )
                )
            except (IndexError, ValueError, TypeError) as exc:
                log.warning("gateio: failed to parse candle row: %s — %s", row, exc)

        return candles
