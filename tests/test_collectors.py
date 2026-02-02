"""Tests for exchange collectors — symbol/interval normalization and response parsing.

All HTTP calls are mocked; no real network requests are made.
Uses unittest.IsolatedAsyncioTestCase for async test methods.
"""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from market_analysis.config import INTERVAL_MAP, SYMBOL_FORMATS
from market_analysis.core.base_collector import BaseOHLCVCollector
from market_analysis.core.types import OHLCVCandle
from market_analysis.collectors.binance import BinanceCollector
from market_analysis.collectors.okx import OKXCollector
from market_analysis.collectors.gateio import GateIOCollector
from market_analysis.collectors.bybit import BybitCollector


# ---------------------------------------------------------------------------
# Normalisation tests (synchronous)
# ---------------------------------------------------------------------------

class TestNormalizeSymbol(unittest.TestCase):
    """Each exchange must convert BTC/USDT to its native format."""

    def test_binance_symbol(self) -> None:
        c = BinanceCollector()
        self.assertEqual(c.normalize_symbol("BTC/USDT"), "BTCUSDT")

    def test_okx_symbol(self) -> None:
        c = OKXCollector()
        self.assertEqual(c.normalize_symbol("BTC/USDT"), "BTC-USDT")

    def test_gateio_symbol(self) -> None:
        c = GateIOCollector()
        self.assertEqual(c.normalize_symbol("BTC/USDT"), "BTC_USDT")

    def test_bybit_symbol(self) -> None:
        c = BybitCollector()
        self.assertEqual(c.normalize_symbol("BTC/USDT"), "BTCUSDT")

    def test_binance_alt_pair(self) -> None:
        c = BinanceCollector()
        self.assertEqual(c.normalize_symbol("ETH/USDT"), "ETHUSDT")

    def test_okx_alt_pair(self) -> None:
        c = OKXCollector()
        self.assertEqual(c.normalize_symbol("SOL/USDT"), "SOL-USDT")


class TestNormalizeInterval(unittest.TestCase):
    """Exchange-specific interval mapping."""

    def test_binance_1h_unchanged(self) -> None:
        c = BinanceCollector()
        self.assertEqual(c.normalize_interval("1h"), "1h")

    def test_okx_1h_uppercase(self) -> None:
        c = OKXCollector()
        self.assertEqual(c.normalize_interval("1h"), "1H")

    def test_gateio_1h_unchanged(self) -> None:
        c = GateIOCollector()
        self.assertEqual(c.normalize_interval("1h"), "1h")

    def test_bybit_1m(self) -> None:
        c = BybitCollector()
        self.assertEqual(c.normalize_interval("1m"), "1")

    def test_bybit_5m(self) -> None:
        c = BybitCollector()
        self.assertEqual(c.normalize_interval("5m"), "5")

    def test_bybit_15m(self) -> None:
        c = BybitCollector()
        self.assertEqual(c.normalize_interval("15m"), "15")

    def test_bybit_1h(self) -> None:
        c = BybitCollector()
        self.assertEqual(c.normalize_interval("1h"), "60")


# ---------------------------------------------------------------------------
# Helpers for mocking aiohttp responses
# ---------------------------------------------------------------------------

def _mock_response(json_data, status: int = 200):
    """Create a mock aiohttp response context manager."""
    resp = AsyncMock()
    resp.status = status
    resp.json = AsyncMock(return_value=json_data)
    resp.text = AsyncMock(return_value=json.dumps(json_data) if json_data else "")
    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(return_value=resp)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _mock_session(json_data, status: int = 200):
    """Create a mock aiohttp.ClientSession with a preset GET response."""
    session = AsyncMock()
    session.get = MagicMock(return_value=_mock_response(json_data, status))
    session.closed = False
    return session


# ---------------------------------------------------------------------------
# Response parsing tests (async)
# ---------------------------------------------------------------------------

class TestBinanceParsing(unittest.IsolatedAsyncioTestCase):
    """Binance returns list-of-lists for kline data."""

    async def test_parse_binance_response(self) -> None:
        # Binance kline: [open_time, o, h, l, c, vol, close_time, quote_vol, trades, ...]
        raw = [
            [1700000000000, "45000.0", "45450.0", "44550.0", "45225.0",
             "100.5", 1700003600000, "4525000.0", 5000,
             "50.0", "2250000.0", "0"],
        ]
        collector = BinanceCollector()
        collector._session = _mock_session(raw)

        candles = await collector.fetch_candles(
            symbol="BTC/USDT",
            interval="1h",
            start_time=1700000000000,
        )
        self.assertIsInstance(candles, list)
        self.assertEqual(len(candles), 1)

        c = candles[0]
        self.assertEqual(c.exchange, "binance")
        self.assertEqual(c.symbol, "BTC/USDT")
        self.assertEqual(c.interval, "1h")
        self.assertEqual(c.open_time, 1700000000000)
        self.assertAlmostEqual(c.open, 45000.0, places=1)
        self.assertAlmostEqual(c.volume, 100.5, places=1)


class TestOKXParsing(unittest.IsolatedAsyncioTestCase):
    """OKX returns {code, data: [[ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]]}."""

    async def test_parse_okx_response(self) -> None:
        raw = {
            "code": "0",
            "data": [
                ["1700000000000", "45000.0", "45450.0", "44550.0", "45225.0",
                 "100.5", "4525000.0", "4525000.0", "1"],
            ],
        }
        collector = OKXCollector()
        collector._session = _mock_session(raw)

        candles = await collector.fetch_candles(
            symbol="BTC/USDT",
            interval="1h",
            start_time=1700000000000,
        )
        self.assertIsInstance(candles, list)
        self.assertEqual(len(candles), 1)

        c = candles[0]
        self.assertEqual(c.exchange, "okx")
        self.assertEqual(c.symbol, "BTC/USDT")
        self.assertAlmostEqual(c.open, 45000.0, places=1)


class TestGateIOParsing(unittest.IsolatedAsyncioTestCase):
    """Gate.io returns [[unix_sec_str, quote_vol, close, high, low, open, vol, is_closed]]."""

    async def test_parse_gateio_response(self) -> None:
        raw = [
            ["1700000000", "4525000.0", "45225.0", "45450.0", "44550.0",
             "45000.0", "100.5", True],
        ]
        collector = GateIOCollector()
        collector._session = _mock_session(raw)

        candles = await collector.fetch_candles(
            symbol="BTC/USDT",
            interval="1h",
            start_time=1700000000000,
        )
        self.assertIsInstance(candles, list)
        self.assertEqual(len(candles), 1)

        c = candles[0]
        self.assertEqual(c.exchange, "gateio")
        self.assertEqual(c.symbol, "BTC/USDT")
        self.assertAlmostEqual(c.open, 45000.0, places=1)


class TestBybitParsing(unittest.IsolatedAsyncioTestCase):
    """Bybit returns {result: {list: [[open_time_ms, o, h, l, c, vol, turnover]]}}."""

    async def test_parse_bybit_response(self) -> None:
        raw = {
            "result": {
                "list": [
                    ["1700000000000", "45000.0", "45450.0", "44550.0",
                     "45225.0", "100.5", "4525000.0"],
                ],
            },
        }
        collector = BybitCollector()
        collector._session = _mock_session(raw)

        candles = await collector.fetch_candles(
            symbol="BTC/USDT",
            interval="1h",
            start_time=1700000000000,
        )
        self.assertIsInstance(candles, list)
        self.assertEqual(len(candles), 1)

        c = candles[0]
        self.assertEqual(c.exchange, "bybit")
        self.assertEqual(c.symbol, "BTC/USDT")
        self.assertAlmostEqual(c.open, 45000.0, places=1)
        self.assertAlmostEqual(c.volume, 100.5, places=1)


class TestEmptyResponse(unittest.IsolatedAsyncioTestCase):
    """Collectors must return an empty list when the exchange returns no data."""

    async def test_binance_empty(self) -> None:
        collector = BinanceCollector()
        collector._session = _mock_session([])
        candles = await collector.fetch_candles("BTC/USDT", "1h", 1700000000000)
        self.assertEqual(candles, [])

    async def test_okx_empty(self) -> None:
        collector = OKXCollector()
        collector._session = _mock_session({"code": "0", "data": []})
        candles = await collector.fetch_candles("BTC/USDT", "1h", 1700000000000)
        self.assertEqual(candles, [])

    async def test_bybit_empty(self) -> None:
        collector = BybitCollector()
        collector._session = _mock_session({"result": {"list": []}})
        candles = await collector.fetch_candles("BTC/USDT", "1h", 1700000000000)
        self.assertEqual(candles, [])


if __name__ == "__main__":
    unittest.main()
