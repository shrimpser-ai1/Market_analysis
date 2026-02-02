import logging

from market_analysis.core.base_collector import BaseOHLCVCollector
from market_analysis.core.types import OHLCVCandle

log = logging.getLogger(__name__)


class BinanceCollector(BaseOHLCVCollector):
    """Binance spot klines collector.

    GET /api/v3/klines
    Response rows: [open_time, open, high, low, close, volume,
                    close_time, quote_volume, trades, taker_buy_base,
                    taker_buy_quote, ignore]
    """

    exchange = "binance"

    async def fetch_candles(
        self,
        symbol: str,
        interval: str,
        start_time: int,
        end_time: int | None = None,
        limit: int = 1000,
    ) -> list[OHLCVCandle]:
        url = f"{self.base_url}/api/v3/klines"
        params: dict[str, str | int] = {
            "symbol": self.normalize_symbol(symbol),
            "interval": self.normalize_interval(interval),
            "startTime": start_time,
            "limit": min(limit, self.batch_size),
        }
        if end_time is not None:
            params["endTime"] = end_time

        data = await self._request(url, params=params)
        if not data or not isinstance(data, list):
            return []

        candles: list[OHLCVCandle] = []
        for row in data:
            try:
                candles.append(
                    self._parse_candle(
                        symbol=symbol,
                        interval=interval,
                        open_time=int(row[0]),
                        close_time=int(row[6]),
                        o=float(row[1]),
                        h=float(row[2]),
                        l=float(row[3]),
                        c=float(row[4]),
                        volume=float(row[5]),
                        quote_volume=float(row[7]),
                        trades_count=int(row[8]),
                        is_closed=True,
                    )
                )
            except (IndexError, ValueError, TypeError) as exc:
                log.warning("binance: failed to parse candle row: %s — %s", row, exc)

        return candles
