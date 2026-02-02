import logging

from market_analysis.core.base_collector import BaseOHLCVCollector
from market_analysis.core.types import OHLCVCandle

log = logging.getLogger(__name__)


class OKXCollector(BaseOHLCVCollector):
    """OKX spot candles collector.

    GET /api/v5/market/candles
    Params: instId, bar, after (return candles newer than), before, limit (max 300)
    Response: {"code":"0", "data":[[ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm], ...]}
    Note: OKX returns newest-first. ``after`` = return candles after this ts (newer).
    """

    exchange = "okx"

    async def fetch_candles(
        self,
        symbol: str,
        interval: str,
        start_time: int,
        end_time: int | None = None,
        limit: int = 300,
    ) -> list[OHLCVCandle]:
        url = f"{self.base_url}/api/v5/market/candles"
        # OKX pagination: "after" returns candles with ts < value (older data),
        # "before" returns candles with ts > value (newer data).
        # To get candles between start_time and end_time:
        #   before = start_time (only candles newer than start_time)
        #   after = end_time (only candles older than end_time)
        params: dict[str, str | int] = {
            "instId": self.normalize_symbol(symbol),
            "bar": self.normalize_interval(interval),
            "limit": min(limit, self.batch_size),
            "before": start_time,
        }
        if end_time is not None:
            params["after"] = end_time

        data = await self._request(url, params=params)
        if not data or not isinstance(data, dict):
            return []

        if data.get("code") != "0":
            log.warning("okx: API error code=%s msg=%s", data.get("code"), data.get("msg"))
            return []

        rows = data.get("data", [])
        if not rows:
            return []

        candles: list[OHLCVCandle] = []
        for row in rows:
            try:
                ts = int(row[0])
                # confirm: "0" = not closed, "1" = closed
                is_closed = row[8] == "1" if len(row) > 8 else True
                candles.append(
                    self._parse_candle(
                        symbol=symbol,
                        interval=interval,
                        open_time=ts,
                        close_time=self.compute_close_time(ts, interval),
                        o=float(row[1]),
                        h=float(row[2]),
                        l=float(row[3]),
                        c=float(row[4]),
                        volume=float(row[5]),
                        quote_volume=float(row[7]) if row[7] else None,
                        is_closed=is_closed,
                    )
                )
            except (IndexError, ValueError, TypeError) as exc:
                log.warning("okx: failed to parse candle row: %s — %s", row, exc)

        # OKX returns newest-first; reverse to oldest-first
        candles.reverse()
        return candles
