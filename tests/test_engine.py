"""Integration tests for the engine module.

Uses in-memory SQLite to test the full pipeline:
candles -> module.compute -> batch save -> verify in DB.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from sqlalchemy import create_engine, text

from market_analysis.modules.base_module import BaseModule, IndicatorOutput
from market_analysis.modules.engine import (
    _candles_to_arrays,
    _save_composite_outputs,
    _save_outputs,
    run_correlation_module,
    run_module,
    run_module_all,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

INDICATORS_DDL = """
CREATE TABLE IF NOT EXISTS indicators (
    indicator_name TEXT NOT NULL,
    module_name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    timestamp INTEGER NOT NULL,
    value REAL,
    value_secondary REAL,
    value_tertiary REAL,
    metadata TEXT,
    PRIMARY KEY (indicator_name, symbol, interval, timestamp)
)
"""

COMPOSITE_DDL = """
CREATE TABLE IF NOT EXISTS composite_indicators (
    indicator_name TEXT NOT NULL,
    module_name TEXT NOT NULL,
    symbol_a TEXT NOT NULL,
    symbol_b TEXT NOT NULL,
    interval TEXT NOT NULL,
    timestamp INTEGER NOT NULL,
    value REAL,
    metadata TEXT,
    PRIMARY KEY (indicator_name, symbol_a, symbol_b, interval, timestamp)
)
"""


def _make_candle(open_time: int, o: float, h: float, l: float, c: float, v: float):
    """Return a SimpleNamespace that looks like OHLCVCandleRow."""
    return SimpleNamespace(
        open_time=open_time, open=o, high=h, low=l, close=c, volume=v,
    )


def _make_candle_dict(open_time: int, o: float, h: float, l: float, c: float, v: float):
    """Return a dict matching get_mark_price_candles output."""
    return {
        "open_time": open_time, "open": o, "high": h, "low": l, "close": c, "volume": v,
    }


def _make_candles(n: int, base_time: int = 1_000_000, base_price: float = 100.0):
    """Generate n candle-like objects with incrementing timestamps and prices."""
    candles = []
    for i in range(n):
        price = base_price + i * 0.5
        candles.append(_make_candle(
            open_time=base_time + i * 60_000,
            o=price,
            h=price + 1.0,
            l=price - 1.0,
            c=price + 0.25,
            v=1000.0 + i,
        ))
    return candles


def _make_mark_candles(n: int, base_time: int = 1_000_000, base_price: float = 100.0):
    """Generate n mark price candle dicts."""
    candles = []
    for i in range(n):
        price = base_price + i * 0.5
        candles.append(_make_candle_dict(
            open_time=base_time + i * 60_000,
            o=price,
            h=price + 1.0,
            l=price - 1.0,
            c=price + 0.25,
            v=1000.0 + i,
        ))
    return candles


def _create_memory_engine():
    """Create an in-memory SQLite engine with indicators + composite tables."""
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text(INDICATORS_DDL))
        conn.execute(text(COMPOSITE_DDL))
    return engine


class _ExplodingModule(BaseModule):
    """Module that always raises on compute()."""

    @property
    def module_name(self) -> str:
        return "exploding"

    @property
    def indicators_provided(self) -> list[str]:
        return ["boom"]

    @property
    def min_candles(self) -> int:
        return 1

    def compute(self, open_times, opens, highs, lows, closes, volumes):
        raise RuntimeError("boom")


class _TinyModule(BaseModule):
    """Minimal module that emits one indicator per candle."""

    @property
    def module_name(self) -> str:
        return "tiny"

    @property
    def indicators_provided(self) -> list[str]:
        return ["tiny_val"]

    @property
    def min_candles(self) -> int:
        return 2

    def compute(self, open_times, opens, highs, lows, closes, volumes):
        return [
            IndicatorOutput(name="tiny_val", timestamp=int(open_times[i]), value=closes[i])
            for i in range(len(closes))
        ]


class _TinyCorrelationModule(BaseModule):
    """Minimal module with compute_correlation for testing run_correlation_module."""

    @property
    def module_name(self) -> str:
        return "tiny_corr"

    @property
    def indicators_provided(self) -> list[str]:
        return ["corr_test"]

    @property
    def min_candles(self) -> int:
        return 3

    def compute(self, open_times, opens, highs, lows, closes, volumes):
        return []

    def compute_correlation(self, open_times, benchmark_closes, symbol_closes):
        return [
            IndicatorOutput(
                name="corr_test",
                timestamp=int(open_times[i]),
                value=round(float(benchmark_closes[i] - symbol_closes[i]), 6),
            )
            for i in range(len(open_times))
        ]


# ===========================================================================
# TestCandlesToArrays
# ===========================================================================


class TestCandlesToArrays(unittest.TestCase):

    def test_basic_conversion(self):
        candles = _make_candles(5)
        times, opens, highs, lows, closes, volumes = _candles_to_arrays(candles)

        self.assertEqual(len(times), 5)
        self.assertEqual(times.dtype, np.int64)
        self.assertEqual(opens.dtype, np.float64)
        self.assertEqual(highs.dtype, np.float64)
        self.assertEqual(lows.dtype, np.float64)
        self.assertEqual(closes.dtype, np.float64)
        self.assertEqual(volumes.dtype, np.float64)

        # Verify first candle values
        self.assertEqual(times[0], 1_000_000)
        self.assertAlmostEqual(opens[0], 100.0)
        self.assertAlmostEqual(highs[0], 101.0)
        self.assertAlmostEqual(lows[0], 99.0)
        self.assertAlmostEqual(closes[0], 100.25)
        self.assertAlmostEqual(volumes[0], 1000.0)

    def test_empty_list(self):
        times, opens, highs, lows, closes, volumes = _candles_to_arrays([])
        self.assertEqual(len(times), 0)
        self.assertEqual(len(opens), 0)
        self.assertEqual(times.dtype, np.int64)
        self.assertEqual(closes.dtype, np.float64)

    def test_single_candle(self):
        candle = _make_candle(999, 10.0, 11.0, 9.0, 10.5, 500.0)
        times, opens, highs, lows, closes, volumes = _candles_to_arrays([candle])
        self.assertEqual(times[0], 999)
        self.assertAlmostEqual(closes[0], 10.5)


# ===========================================================================
# TestSaveOutputs
# ===========================================================================


class TestSaveOutputs(unittest.TestCase):

    def setUp(self):
        self._mem_engine = _create_memory_engine()
        self._patcher = patch(
            "market_analysis.modules.engine.get_db_engine",
            return_value=self._mem_engine,
        )
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self._mem_engine.dispose()

    def test_empty_outputs_returns_zero(self):
        result = _save_outputs([], "mod", "BTC/USDT", "1h")
        self.assertEqual(result, 0)

    def test_save_and_read_back(self):
        outputs = [
            IndicatorOutput(name="sma_20", timestamp=1000, value=50.0),
            IndicatorOutput(name="sma_20", timestamp=2000, value=51.0, value_secondary=1.5),
        ]
        saved = _save_outputs(outputs, "moving_averages", "BTC/USDT", "1h")
        self.assertEqual(saved, 2)

        with self._mem_engine.connect() as conn:
            rows = conn.execute(text("SELECT * FROM indicators ORDER BY timestamp")).fetchall()

        self.assertEqual(len(rows), 2)
        # Check first row fields
        row0 = rows[0]
        self.assertEqual(row0[0], "sma_20")         # indicator_name
        self.assertEqual(row0[1], "moving_averages") # module_name
        self.assertEqual(row0[2], "BTC/USDT")        # symbol
        self.assertEqual(row0[3], "1h")              # interval
        self.assertEqual(row0[4], 1000)              # timestamp
        self.assertAlmostEqual(row0[5], 50.0)        # value

    def test_upsert_no_duplicate(self):
        """INSERT OR REPLACE should overwrite on same PK, not duplicate."""
        out1 = [IndicatorOutput(name="rsi_14", timestamp=1000, value=70.0)]
        out2 = [IndicatorOutput(name="rsi_14", timestamp=1000, value=72.0)]

        _save_outputs(out1, "rsi", "ETH/USDT", "1d")
        _save_outputs(out2, "rsi", "ETH/USDT", "1d")

        with self._mem_engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT value FROM indicators "
                "WHERE indicator_name='rsi_14' AND symbol='ETH/USDT' AND timestamp=1000"
            )).fetchall()

        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0][0], 72.0)

    def test_batch_saving_over_500(self):
        """Outputs > 500 should be split into multiple batches."""
        outputs = [
            IndicatorOutput(name="x", timestamp=i, value=float(i))
            for i in range(750)
        ]
        saved = _save_outputs(outputs, "big_mod", "SOL/USDT", "5m")
        self.assertEqual(saved, 750)

        with self._mem_engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM indicators")).scalar()
        self.assertEqual(count, 750)

    def test_value_secondary_and_tertiary(self):
        outputs = [
            IndicatorOutput(
                name="macd", timestamp=5000,
                value=1.0, value_secondary=0.5, value_tertiary=0.5,
            ),
        ]
        _save_outputs(outputs, "macd_mod", "BTC/USDT", "1h")

        with self._mem_engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM indicators WHERE timestamp=5000")).fetchone()

        self.assertAlmostEqual(row[5], 1.0)    # value
        self.assertAlmostEqual(row[6], 0.5)    # value_secondary
        self.assertAlmostEqual(row[7], 0.5)    # value_tertiary


# ===========================================================================
# TestSaveCompositeOutputs
# ===========================================================================


class TestSaveCompositeOutputs(unittest.TestCase):

    def setUp(self):
        self._mem_engine = _create_memory_engine()
        self._patcher = patch(
            "market_analysis.modules.engine.get_db_engine",
            return_value=self._mem_engine,
        )
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self._mem_engine.dispose()

    def test_empty_returns_zero(self):
        result = _save_composite_outputs([], "corr", "BTC/USDT", "ETH/USDT", "1h")
        self.assertEqual(result, 0)

    def test_save_and_verify_columns(self):
        outputs = [
            IndicatorOutput(name="corr_btc_30", timestamp=3000, value=0.85),
        ]
        saved = _save_composite_outputs(outputs, "correlation", "ETH/USDT", "BTC/USDT", "1d")
        self.assertEqual(saved, 1)

        with self._mem_engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM composite_indicators")).fetchone()

        self.assertEqual(row[0], "corr_btc_30")   # indicator_name
        self.assertEqual(row[1], "correlation")    # module_name
        self.assertEqual(row[2], "ETH/USDT")       # symbol_a
        self.assertEqual(row[3], "BTC/USDT")       # symbol_b
        self.assertEqual(row[4], "1d")             # interval
        self.assertEqual(row[5], 3000)             # timestamp
        self.assertAlmostEqual(row[6], 0.85)       # value

    def test_upsert_no_duplicate(self):
        out1 = [IndicatorOutput(name="corr_btc_30", timestamp=3000, value=0.80)]
        out2 = [IndicatorOutput(name="corr_btc_30", timestamp=3000, value=0.90)]

        _save_composite_outputs(out1, "correlation", "ETH/USDT", "BTC/USDT", "1d")
        _save_composite_outputs(out2, "correlation", "ETH/USDT", "BTC/USDT", "1d")

        with self._mem_engine.connect() as conn:
            rows = conn.execute(text("SELECT value FROM composite_indicators")).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0][0], 0.90)

    def test_batch_over_500(self):
        outputs = [
            IndicatorOutput(name="corr", timestamp=i, value=float(i) / 1000)
            for i in range(600)
        ]
        saved = _save_composite_outputs(outputs, "corr_mod", "X/USDT", "Y/USDT", "1h")
        self.assertEqual(saved, 600)

        with self._mem_engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM composite_indicators")).scalar()
        self.assertEqual(count, 600)


# ===========================================================================
# TestRunModule
# ===========================================================================


class TestRunModule(unittest.TestCase):

    def setUp(self):
        self._mem_engine = _create_memory_engine()

    def tearDown(self):
        self._mem_engine.dispose()

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_saves_indicators_with_real_module(self, mock_engine, mock_mark):
        from market_analysis.modules.moving_averages import MovingAveragesModule

        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(250)

        module = MovingAveragesModule()
        saved = run_module(module, "BTC/USDT", "1h")

        self.assertGreater(saved, 0)

        with self._mem_engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM indicators")).scalar()
        self.assertEqual(count, saved)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_too_few_candles_returns_zero(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(1)  # TinyModule needs >=2

        saved = run_module(_TinyModule(), "BTC/USDT", "1h")
        self.assertEqual(saved, 0)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_module_exception_returns_zero(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(5)

        saved = run_module(_ExplodingModule(), "BTC/USDT", "1h")
        self.assertEqual(saved, 0)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_tiny_module_correct_values(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(5)

        saved = run_module(_TinyModule(), "ETH/USDT", "5m")
        self.assertEqual(saved, 5)

        with self._mem_engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT symbol, interval, indicator_name FROM indicators LIMIT 1"
            )).fetchone()
        self.assertEqual(rows[0], "ETH/USDT")
        self.assertEqual(rows[1], "5m")
        self.assertEqual(rows[2], "tiny_val")

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_empty_candles_returns_zero(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = []

        saved = run_module(_TinyModule(), "BTC/USDT", "1h")
        self.assertEqual(saved, 0)


# ===========================================================================
# TestRunModuleAll
# ===========================================================================


class TestRunModuleAll(unittest.TestCase):

    def setUp(self):
        self._mem_engine = _create_memory_engine()

    def tearDown(self):
        self._mem_engine.dispose()

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_iterates_symbols_and_intervals(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(5)

        symbols = ["BTC/USDT", "ETH/USDT"]
        intervals = ["1h", "1d"]

        total = run_module_all(_TinyModule(), symbols=symbols, intervals=intervals)

        # 5 candles per run, 2 symbols x 2 intervals = 4 runs => 20
        self.assertEqual(total, 20)
        # get_mark_price_candles called 4 times
        self.assertEqual(mock_mark.call_count, 4)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_total_is_sum(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(3)

        total = run_module_all(_TinyModule(), symbols=["A"], intervals=["1h"])
        self.assertEqual(total, 3)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_too_few_candles_all_skipped(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        mock_mark.return_value = _make_mark_candles(1)  # needs 2

        total = run_module_all(_TinyModule(), symbols=["A"], intervals=["1h"])
        self.assertEqual(total, 0)


# ===========================================================================
# TestRunCorrelationModule
# ===========================================================================


class TestRunCorrelationModule(unittest.TestCase):

    def setUp(self):
        self._mem_engine = _create_memory_engine()

    def tearDown(self):
        self._mem_engine.dispose()

    def _mark_candles_with_times(self, times, base_price=100.0):
        """Create mark price candle dicts with specific open_time values."""
        return [
            _make_candle_dict(
                open_time=t, o=base_price + i, h=base_price + i + 1,
                l=base_price + i - 1, c=base_price + i + 0.5, v=1000.0,
            )
            for i, t in enumerate(times)
        ]

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_skips_benchmark_symbol(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        times = list(range(100, 110))
        mock_mark.return_value = self._mark_candles_with_times(times)

        module = _TinyCorrelationModule()
        total = run_correlation_module(
            module,
            benchmark_symbol="BTC/USDT",
            symbols=["BTC/USDT"],
            intervals=["1h"],
        )
        self.assertEqual(total, 0)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_saves_to_composite_table(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        times = list(range(1000, 1010))

        btc_candles = self._mark_candles_with_times(times, base_price=40000.0)
        eth_candles = self._mark_candles_with_times(times, base_price=2000.0)

        def side_effect(symbol, interval, limit):
            if symbol == "BTC/USDT":
                return btc_candles
            return eth_candles

        mock_mark.side_effect = side_effect

        module = _TinyCorrelationModule()
        total = run_correlation_module(
            module,
            benchmark_symbol="BTC/USDT",
            symbols=["BTC/USDT", "ETH/USDT"],
            intervals=["1h"],
        )
        self.assertGreater(total, 0)

        with self._mem_engine.connect() as conn:
            rows = conn.execute(text("SELECT * FROM composite_indicators")).fetchall()

        self.assertGreater(len(rows), 0)
        # symbol_a = "ETH/USDT" (the non-benchmark), symbol_b = "BTC/USDT" (benchmark)
        self.assertEqual(rows[0][2], "ETH/USDT")
        self.assertEqual(rows[0][3], "BTC/USDT")

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_insufficient_aligned_candles(self, mock_engine, mock_mark):
        """When aligned timestamps are fewer than min_candles, skip."""
        mock_engine.return_value = self._mem_engine

        # BTC timestamps: 100..104, ETH timestamps: 200..204 — no overlap
        btc_candles = self._mark_candles_with_times([100, 101, 102, 103, 104])
        eth_candles = self._mark_candles_with_times([200, 201, 202, 203, 204])

        def side_effect(symbol, interval, limit):
            if symbol == "BTC/USDT":
                return btc_candles
            return eth_candles

        mock_mark.side_effect = side_effect

        module = _TinyCorrelationModule()
        total = run_correlation_module(
            module,
            benchmark_symbol="BTC/USDT",
            symbols=["BTC/USDT", "ETH/USDT"],
            intervals=["1d"],
        )
        self.assertEqual(total, 0)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_insufficient_benchmark_candles(self, mock_engine, mock_mark):
        """When benchmark has fewer candles than min_candles, skip entire interval."""
        mock_engine.return_value = self._mem_engine
        # Only 2 candles, module needs 3
        mock_mark.return_value = self._mark_candles_with_times([100, 101])

        module = _TinyCorrelationModule()
        total = run_correlation_module(
            module,
            benchmark_symbol="BTC/USDT",
            symbols=["BTC/USDT", "ETH/USDT"],
            intervals=["1h"],
        )
        self.assertEqual(total, 0)

    @patch("market_analysis.modules.engine.get_mark_price_candles")
    @patch("market_analysis.modules.engine.get_db_engine")
    def test_multiple_symbols_and_intervals(self, mock_engine, mock_mark):
        mock_engine.return_value = self._mem_engine
        times = list(range(1000, 1010))
        candles = self._mark_candles_with_times(times)
        mock_mark.return_value = candles

        module = _TinyCorrelationModule()
        total = run_correlation_module(
            module,
            benchmark_symbol="BTC/USDT",
            symbols=["BTC/USDT", "ETH/USDT", "SOL/USDT"],
            intervals=["1h", "1d"],
        )
        # 2 non-benchmark symbols x 2 intervals x 10 outputs each = 40
        self.assertEqual(total, 40)


if __name__ == "__main__":
    unittest.main()
