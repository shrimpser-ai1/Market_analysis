"""Tests for market_analysis.core.database repository layer."""

import os
import tempfile
import unittest

_tmp_dir = tempfile.mkdtemp()
os.environ["MA_DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp_dir, "test_market.db")

from market_analysis.core.types import OHLCVCandle
from market_analysis.core.models import Base
from market_analysis.core.database import (
    get_engine,
    upsert_candles,
    get_candles,
    get_latest_candles,
    upsert_collection_state,
    get_collection_state,
    count_candles,
    count_rows,
)


def _make_candle(
    exchange="binance", symbol="BTC/USDT", interval="1h",
    open_time=1700000000000, price=45000.0,
) -> OHLCVCandle:
    return OHLCVCandle(
        exchange=exchange, symbol=symbol, interval=interval,
        open_time=open_time, close_time=open_time + 3600000,
        open=price, high=price * 1.01, low=price * 0.99, close=price * 1.005,
        volume=100.5, quote_volume=4525000.0, trades_count=5000,
    )


def _reset():
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


class TestUpsertCandles(unittest.TestCase):
    def setUp(self):
        _reset()

    def test_insert_single_candle(self):
        upsert_candles([_make_candle()])
        self.assertEqual(count_candles(), 1)

    def test_insert_multiple_candles(self):
        candles = [
            _make_candle(open_time=1700000000000 + i * 3600000, price=45000 + i * 100)
            for i in range(5)
        ]
        upsert_candles(candles)
        self.assertEqual(count_candles(), 5)

    def test_upsert_dedup(self):
        candle = _make_candle()
        upsert_candles([candle])
        upsert_candles([candle])
        self.assertEqual(count_candles(), 1)

    def test_upsert_updates_price(self):
        upsert_candles([_make_candle(price=45000.0)])
        upsert_candles([_make_candle(price=46000.0)])
        rows = get_candles("BTC/USDT", "1h", start_time=0, end_time=2000000000000)
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0].close, 46000.0 * 1.005, places=1)


class TestGetCandles(unittest.TestCase):
    def setUp(self):
        _reset()
        candles = [
            _make_candle(open_time=1700000000000 + i * 3600000)
            for i in range(10)
        ]
        upsert_candles(candles)

    def test_get_all_for_symbol_interval(self):
        rows = get_candles("BTC/USDT", "1h", start_time=0, end_time=2000000000000)
        self.assertEqual(len(rows), 10)

    def test_filter_by_time_range(self):
        start = 1700000000000 + 2 * 3600000
        end = 1700000000000 + 5 * 3600000
        rows = get_candles("BTC/USDT", "1h", start_time=start, end_time=end)
        for r in rows:
            self.assertGreaterEqual(r.open_time, start)
            self.assertLessEqual(r.open_time, end)

    def test_filter_wrong_symbol_returns_empty(self):
        rows = get_candles("DOGE/USDT", "1h", start_time=0, end_time=2000000000000)
        self.assertEqual(len(rows), 0)


class TestGetLatestCandles(unittest.TestCase):
    def setUp(self):
        _reset()
        candles = [
            _make_candle(open_time=1700000000000 + i * 3600000)
            for i in range(10)
        ]
        upsert_candles(candles)

    def test_returns_limited(self):
        rows = get_latest_candles("BTC/USDT", "1h", limit=3)
        self.assertEqual(len(rows), 3)

    def test_returns_chronological(self):
        rows = get_latest_candles("BTC/USDT", "1h", limit=5)
        for i in range(len(rows) - 1):
            self.assertLess(rows[i].open_time, rows[i + 1].open_time)

    def test_latest_is_newest(self):
        rows = get_latest_candles("BTC/USDT", "1h", limit=3)
        expected_newest = 1700000000000 + 9 * 3600000
        self.assertEqual(rows[-1].open_time, expected_newest)


class TestCollectionState(unittest.TestCase):
    def setUp(self):
        _reset()

    def test_upsert_and_get(self):
        upsert_collection_state(
            exchange="binance", symbol="BTC/USDT", interval="1h",
            oldest=1700000000000, newest=1700036000000,
            total=10, status="complete",
        )
        result = get_collection_state("binance", "BTC/USDT", "1h")
        self.assertIsNotNone(result)
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.total_candles, 10)

    def test_upsert_updates(self):
        upsert_collection_state(
            exchange="binance", symbol="BTC/USDT", interval="1h",
            oldest=None, newest=None, total=5, status="collecting",
        )
        upsert_collection_state(
            exchange="binance", symbol="BTC/USDT", interval="1h",
            oldest=None, newest=None, total=15, status="complete",
        )
        result = get_collection_state("binance", "BTC/USDT", "1h")
        self.assertEqual(result.total_candles, 15)

    def test_get_missing_returns_none(self):
        result = get_collection_state("okx", "ETH/USDT", "5m")
        self.assertIsNone(result)


class TestCountRows(unittest.TestCase):
    def setUp(self):
        _reset()

    def test_count_rows_empty(self):
        result = count_rows()
        self.assertIsInstance(result, dict)
        self.assertEqual(result["ohlcv_candles"], 0)

    def test_count_rows_after_insert(self):
        upsert_candles([_make_candle()])
        result = count_rows()
        self.assertEqual(result["ohlcv_candles"], 1)


if __name__ == "__main__":
    unittest.main()
