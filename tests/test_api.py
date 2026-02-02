"""Tests for the Market Analysis FastAPI endpoints.

Overrides MA_DATABASE_URL to use a temporary SQLite database before importing
any project modules. If the api module does not exist yet, all tests
are gracefully skipped.
"""

import os
import tempfile
import unittest

# --- override DB URL BEFORE any project imports ---
_tmp_dir = tempfile.mkdtemp()
os.environ["MA_DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp_dir, "test_api.db")

from market_analysis.core.types import OHLCVCandle, IndicatorResult
from market_analysis.core.models import Base

try:
    from market_analysis.core.database import (
        get_engine,
        upsert_candles,
        upsert_collection_state,
        upsert_indicator,
    )
    _db_available = True
except ImportError:
    _db_available = False

try:
    from market_analysis.api import app  # FastAPI application instance
    _api_available = True
except ImportError:
    try:
        from market_analysis.api import router
        from fastapi import FastAPI
        app = FastAPI()
        app.include_router(router)
        _api_available = True
    except ImportError:
        app = None
        _api_available = False

if _api_available:
    from fastapi.testclient import TestClient


def _make_candle(
    exchange: str = "binance",
    symbol: str = "BTC/USDT",
    interval: str = "1h",
    open_time: int = 1700000000000,
    price: float = 45000.0,
) -> OHLCVCandle:
    return OHLCVCandle(
        exchange=exchange,
        symbol=symbol,
        interval=interval,
        open_time=open_time,
        close_time=open_time + 3600000,
        open=price,
        high=price * 1.01,
        low=price * 0.99,
        close=price * 1.005,
        volume=100.5,
        quote_volume=4525000.0,
        trades_count=5000,
    )


@unittest.skipUnless(_api_available and _db_available, "api or database module not available yet")
class TestHealthEndpoint(unittest.TestCase):
    """GET /health must return 200 with status ok."""

    @classmethod
    def setUpClass(cls) -> None:
        _engine = get_engine()
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)
        cls.client = TestClient(app)

    def test_health_status_code(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)

    def test_health_body(self) -> None:
        resp = self.client.get("/health")
        data = resp.json()
        self.assertIn("status", data)
        self.assertEqual(data["status"], "ok")


@unittest.skipUnless(_api_available and _db_available, "api or database module not available yet")
class TestStatusEndpoint(unittest.TestCase):
    """GET /status returns collection state information."""

    @classmethod
    def setUpClass(cls) -> None:
        _engine = get_engine()
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)
        upsert_collection_state(
            exchange="binance",
            symbol="BTC/USDT",
            interval="1h",
            oldest=1700000000000,
            newest=1700036000000,
            total=10,
            status="complete",
        )
        cls.client = TestClient(app)

    def test_status_returns_200(self) -> None:
        resp = self.client.get("/status")
        self.assertEqual(resp.status_code, 200)

    def test_status_contains_states(self) -> None:
        resp = self.client.get("/status")
        body = resp.json()
        # API returns {"status": "ok", "data": [...], "meta": {...}}
        states = body.get("data", [])
        self.assertGreaterEqual(len(states), 1)


@unittest.skipUnless(_api_available and _db_available, "api or database module not available yet")
class TestOHLCVEndpoint(unittest.TestCase):
    """GET /ohlcv/{symbol} returns candle data (requires start & end params)."""

    @classmethod
    def setUpClass(cls) -> None:
        _engine = get_engine()
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)
        candles = [
            _make_candle(open_time=1700000000000 + i * 3600000)
            for i in range(10)
        ]
        upsert_candles(candles)
        cls.client = TestClient(app)

    def test_ohlcv_returns_200(self) -> None:
        resp = self.client.get(
            "/ohlcv/BTC%2FUSDT",
            params={"interval": "1h", "start": 0, "end": 2000000000000},
        )
        self.assertEqual(resp.status_code, 200)

    def test_ohlcv_returns_candles(self) -> None:
        resp = self.client.get(
            "/ohlcv/BTC%2FUSDT",
            params={"interval": "1h", "start": 0, "end": 2000000000000},
        )
        body = resp.json()
        candles = body.get("data", [])
        self.assertEqual(len(candles), 10)

    def test_ohlcv_unknown_symbol_returns_404(self) -> None:
        resp = self.client.get(
            "/ohlcv/FAKE%2FUSDT",
            params={"interval": "1h", "start": 0, "end": 2000000000000},
        )
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertIn("Unknown symbol", body["detail"])

    def test_ohlcv_missing_params_returns_400(self) -> None:
        resp = self.client.get("/ohlcv/BTC%2FUSDT", params={"interval": "1h"})
        self.assertEqual(resp.status_code, 400)


@unittest.skipUnless(_api_available and _db_available, "api or database module not available yet")
class TestOHLCVLatestEndpoint(unittest.TestCase):
    """GET /ohlcv/{symbol}/latest returns latest candles in chronological order."""

    @classmethod
    def setUpClass(cls) -> None:
        _engine = get_engine()
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)
        candles = [
            _make_candle(open_time=1700000000000 + i * 3600000)
            for i in range(10)
        ]
        upsert_candles(candles)
        cls.client = TestClient(app)

    def test_latest_returns_200(self) -> None:
        resp = self.client.get(
            "/ohlcv/BTC%2FUSDT/latest",
            params={"interval": "1h", "limit": 5},
        )
        self.assertEqual(resp.status_code, 200)

    def test_latest_limit_respected(self) -> None:
        resp = self.client.get(
            "/ohlcv/BTC%2FUSDT/latest",
            params={"interval": "1h", "limit": 5},
        )
        body = resp.json()
        candles = body.get("data", [])
        self.assertEqual(len(candles), 5)

    def test_latest_chronological_order(self) -> None:
        resp = self.client.get(
            "/ohlcv/BTC%2FUSDT/latest",
            params={"interval": "1h", "limit": 3},
        )
        body = resp.json()
        candles = body.get("data", [])
        self.assertEqual(len(candles), 3)
        # get_latest_candles returns chronological order (oldest first)
        for i in range(len(candles) - 1):
            self.assertLess(candles[i]["open_time"], candles[i + 1]["open_time"])

    def test_latest_includes_newest(self) -> None:
        resp = self.client.get(
            "/ohlcv/BTC%2FUSDT/latest",
            params={"interval": "1h", "limit": 3},
        )
        body = resp.json()
        candles = body.get("data", [])
        expected_newest = 1700000000000 + 9 * 3600000
        self.assertEqual(candles[-1]["open_time"], expected_newest)


@unittest.skipUnless(_api_available and _db_available, "api or database module not available yet")
class TestIndicatorsEndpoint(unittest.TestCase):
    """GET /indicators/{symbol} returns indicator data with optional filtering."""

    @classmethod
    def setUpClass(cls) -> None:
        _engine = get_engine()
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)
        for i in range(5):
            upsert_indicator(IndicatorResult(
                indicator_name="rsi_14",
                module_name="rsi",
                symbol="BTC/USDT",
                interval="1h",
                timestamp=1700000000000 + i * 3600000,
                value=50.0 + i,
            ))
            upsert_indicator(IndicatorResult(
                indicator_name="sma_20",
                module_name="moving_averages",
                symbol="BTC/USDT",
                interval="1h",
                timestamp=1700000000000 + i * 3600000,
                value=45000.0 + i * 100,
            ))
        cls.client = TestClient(app)

    def test_indicators_returns_200(self) -> None:
        resp = self.client.get(
            "/indicators/BTC%2FUSDT",
            params={"interval": "1h"},
        )
        self.assertEqual(resp.status_code, 200)

    def test_indicators_returns_all(self) -> None:
        resp = self.client.get(
            "/indicators/BTC%2FUSDT",
            params={"interval": "1h"},
        )
        body = resp.json()
        data = body.get("data", [])
        self.assertEqual(len(data), 10)  # 5 rsi + 5 sma

    def test_indicators_filter_by_name(self) -> None:
        resp = self.client.get(
            "/indicators/BTC%2FUSDT",
            params={"interval": "1h", "indicator_name": "rsi_14"},
        )
        body = resp.json()
        data = body.get("data", [])
        self.assertEqual(len(data), 5)
        for row in data:
            self.assertEqual(row["indicator_name"], "rsi_14")

    def test_indicators_unknown_symbol_returns_404(self) -> None:
        resp = self.client.get(
            "/indicators/FAKE%2FUSDT",
            params={"interval": "1h"},
        )
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Unknown symbol", resp.json()["detail"])

    def test_indicators_unknown_interval_returns_400(self) -> None:
        resp = self.client.get(
            "/indicators/BTC%2FUSDT",
            params={"interval": "2h"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Unknown interval", resp.json()["detail"])

    def test_indicators_unknown_indicator_returns_404(self) -> None:
        resp = self.client.get(
            "/indicators/BTC%2FUSDT",
            params={"interval": "1h", "indicator_name": "fake_99"},
        )
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Unknown indicator", resp.json()["detail"])


@unittest.skipUnless(_api_available and _db_available, "api or database module not available yet")
class TestCorrelationsEndpoint(unittest.TestCase):
    """GET /correlations/{symbol} returns composite indicator data."""

    @classmethod
    def setUpClass(cls) -> None:
        from market_analysis.core.database import get_engine as _ge
        from sqlalchemy import text

        _engine = _ge()
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)
        # Seed composite_indicators directly via raw SQL
        from market_analysis.core.database import _composite_upsert_sql
        with _engine.begin() as conn:
            for i in range(3):
                conn.execute(text(_composite_upsert_sql), {
                    "indicator_name": "corr_btc_30",
                    "module_name": "correlation",
                    "symbol_a": "ETH/USDT",
                    "symbol_b": "BTC/USDT",
                    "interval": "1h",
                    "timestamp": 1700000000000 + i * 3600000,
                    "value": 0.85 + i * 0.01,
                    "metadata": None,
                })
        cls.client = TestClient(app)

    def test_correlations_returns_200(self) -> None:
        resp = self.client.get(
            "/correlations/ETH%2FUSDT",
            params={"interval": "1h"},
        )
        self.assertEqual(resp.status_code, 200)

    def test_correlations_returns_data(self) -> None:
        resp = self.client.get(
            "/correlations/ETH%2FUSDT",
            params={"interval": "1h"},
        )
        body = resp.json()
        data = body.get("data", [])
        self.assertEqual(len(data), 3)

    def test_correlations_filter_by_indicator(self) -> None:
        resp = self.client.get(
            "/correlations/ETH%2FUSDT",
            params={"interval": "1h", "indicator_name": "corr_btc_30"},
        )
        body = resp.json()
        data = body.get("data", [])
        self.assertEqual(len(data), 3)
        self.assertIn("indicator", body["meta"])

    def test_correlations_unknown_symbol_returns_404(self) -> None:
        resp = self.client.get(
            "/correlations/FAKE%2FUSDT",
            params={"interval": "1h"},
        )
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Unknown symbol", resp.json()["detail"])


if __name__ == "__main__":
    unittest.main()
