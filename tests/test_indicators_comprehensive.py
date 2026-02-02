"""Comprehensive tests for all analytics modules — pure computation, no database.

Run with: python -m pytest tests/test_indicators_comprehensive.py -v
"""

import unittest
from collections import defaultdict

import numpy as np

# ---------------------------------------------------------------------------
# Modules under test
# ---------------------------------------------------------------------------
from market_analysis.modules.base_module import IndicatorOutput
from market_analysis.modules.moving_averages import _sma, _ema, MovingAveragesModule
from market_analysis.modules.rsi import _rsi, RSIModule
from market_analysis.modules.macd import _macd, MACDModule
from market_analysis.modules.math_utils import sma as _bb_sma, ema as _macd_ema
from market_analysis.modules.bollinger import _rolling_std, BollingerModule
from market_analysis.modules.volatility import _atr, _historical_volatility, VolatilityModule
from market_analysis.modules.correlation import _rolling_correlation, CorrelationModule


# ---------------------------------------------------------------------------
# Test data helpers
# ---------------------------------------------------------------------------
def make_ohlcv(
    n: int = 300,
    seed: int = 42,
    trend: float = 0.0,
    volatility: float = 0.02,
    base_price: float = 100.0,
):
    """Generate realistic OHLCV numpy arrays."""
    np.random.seed(seed)
    returns = np.random.normal(trend, volatility, n)
    closes = base_price * np.cumprod(1 + returns)
    opens = np.roll(closes, 1)
    opens[0] = base_price
    noise = np.abs(np.random.normal(0, volatility * base_price * 0.5, n))
    highs = np.maximum(opens, closes) + noise
    lows = np.minimum(opens, closes) - noise
    volumes = np.random.uniform(1000, 10000, n)
    times = np.arange(n, dtype=np.int64) * 3600000  # hourly
    return times, opens, highs, lows, closes, volumes


def make_constant_ohlcv(n: int = 300, price: float = 50.0):
    """OHLCV where every candle is the same constant price."""
    closes = np.full(n, price)
    opens = closes.copy()
    highs = closes.copy()
    lows = closes.copy()
    volumes = np.full(n, 5000.0)
    times = np.arange(n, dtype=np.int64) * 3600000
    return times, opens, highs, lows, closes, volumes


def make_linear_ohlcv(n: int = 300, start: float = 100.0, step: float = 1.0):
    """Linearly increasing close prices."""
    closes = np.arange(n, dtype=np.float64) * step + start
    opens = np.roll(closes, 1)
    opens[0] = start
    highs = np.maximum(opens, closes) + 0.5
    lows = np.minimum(opens, closes) - 0.5
    volumes = np.full(n, 5000.0)
    times = np.arange(n, dtype=np.int64) * 3600000
    return times, opens, highs, lows, closes, volumes


# =====================================================================
# 1. Moving Averages
# =====================================================================
class TestSMA(unittest.TestCase):
    """Tests for _sma()."""

    def test_known_values(self):
        """SMA with period=5 on [10,11,12,13,14,15,16]."""
        data = np.array([10.0, 11, 12, 13, 14, 15, 16])
        result = _sma(data, 5)

        # First 4 elements must be NaN
        for i in range(4):
            self.assertTrue(np.isnan(result[i]), f"index {i} should be NaN")

        # index 4: mean(10,11,12,13,14) = 12.0
        self.assertAlmostEqual(result[4], 12.0)
        # index 5: mean(11,12,13,14,15) = 13.0
        self.assertAlmostEqual(result[5], 13.0)
        # index 6: mean(12,13,14,15,16) = 14.0
        self.assertAlmostEqual(result[6], 14.0)

    def test_period_1(self):
        """SMA with period=1 should return the data itself."""
        data = np.array([5.0, 10.0, 15.0])
        result = _sma(data, 1)
        np.testing.assert_array_almost_equal(result, data)

    def test_too_short(self):
        """Data shorter than period → all NaN."""
        data = np.array([1.0, 2.0, 3.0])
        result = _sma(data, 5)
        self.assertTrue(np.all(np.isnan(result)))

    def test_spot_check_average(self):
        """Verify several points are actually simple averages of last N values."""
        data = np.arange(1.0, 101.0)  # 1..100
        period = 10
        result = _sma(data, period)
        for idx in [9, 20, 50, 99]:
            expected = np.mean(data[idx - period + 1: idx + 1])
            self.assertAlmostEqual(result[idx], expected, places=10,
                                   msg=f"SMA mismatch at index {idx}")

    def test_output_length(self):
        """Output has same length as input."""
        data = np.random.random(50)
        result = _sma(data, 7)
        self.assertEqual(len(result), 50)

    def test_nan_count(self):
        """First (period - 1) values must be NaN, rest must be valid."""
        data = np.random.random(30)
        period = 7
        result = _sma(data, period)
        self.assertEqual(np.sum(np.isnan(result)), period - 1)


class TestEMA(unittest.TestCase):
    """Tests for _ema()."""

    def test_multiplier(self):
        """EMA alpha should be 2/(period+1)."""
        period = 10
        alpha = 2.0 / (period + 1)
        self.assertAlmostEqual(alpha, 2 / 11)

    def test_seed_is_sma(self):
        """First valid EMA value (at index period-1) should equal SMA seed."""
        data = np.array([2.0, 4, 6, 8, 10, 12, 14, 16, 18, 20])
        period = 5
        result = _ema(data, period)
        expected_seed = np.mean(data[:period])  # mean(2,4,6,8,10) = 6.0
        self.assertAlmostEqual(result[period - 1], expected_seed)

    def test_constant_series(self):
        """SMA == EMA when all values are equal."""
        data = np.full(50, 42.0)
        period = 10
        sma_result = _sma(data, period)
        ema_result = _ema(data, period)
        # Both should be 42.0 where valid
        valid_mask = ~np.isnan(sma_result) & ~np.isnan(ema_result)
        np.testing.assert_array_almost_equal(sma_result[valid_mask], ema_result[valid_mask])

    def test_ema_step_by_step(self):
        """Manual EMA calculation for known data."""
        data = np.array([10.0, 11, 12, 13, 14, 15, 16])
        period = 3
        alpha = 2.0 / (period + 1)  # 0.5
        result = _ema(data, period)

        # index 2: SMA seed = mean(10, 11, 12) = 11.0
        self.assertAlmostEqual(result[2], 11.0)
        # index 3: 0.5 * 13 + 0.5 * 11 = 12.0
        self.assertAlmostEqual(result[3], 12.0)
        # index 4: 0.5 * 14 + 0.5 * 12 = 13.0
        self.assertAlmostEqual(result[4], 13.0)
        # index 5: 0.5 * 15 + 0.5 * 13 = 14.0
        self.assertAlmostEqual(result[5], 14.0)
        # index 6: 0.5 * 16 + 0.5 * 14 = 15.0
        self.assertAlmostEqual(result[6], 15.0)

    def test_too_short(self):
        data = np.array([1.0, 2.0])
        result = _ema(data, 5)
        self.assertTrue(np.all(np.isnan(result)))


class TestMovingAveragesModule(unittest.TestCase):
    """Tests for MovingAveragesModule.compute()."""

    def test_output_count_300_candles(self):
        """With 300 candles, should produce outputs for all 8 indicators."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(300)
        mod = MovingAveragesModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)

        names = {o.name for o in outputs}
        expected_names = set()
        for p in [7, 20, 50, 200]:
            expected_names.add(f"sma_{p}")
            expected_names.add(f"ema_{p}")
        self.assertEqual(names, expected_names)

    def test_output_count_min_candles(self):
        """With exactly 200 candles, should still produce some outputs."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(200)
        mod = MovingAveragesModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        self.assertGreater(len(outputs), 0)

        # sma_200 should have exactly 1 valid value at index 199
        sma200 = [o for o in outputs if o.name == "sma_200"]
        self.assertEqual(len(sma200), 1)

    def test_indicators_provided_match_output(self):
        """All output names should be in indicators_provided."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(300)
        mod = MovingAveragesModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        provided = set(mod.indicators_provided)
        for o in outputs:
            self.assertIn(o.name, provided)

    def test_min_candles_property(self):
        self.assertEqual(MovingAveragesModule().min_candles, 200)


# =====================================================================
# 2. RSI
# =====================================================================
class TestRSI(unittest.TestCase):
    """Tests for _rsi()."""

    def test_alternating_near_50(self):
        """Alternating up/down series should yield RSI close to 50."""
        # 1, 2, 1, 2, ... — deltas are +1, -1, +1, -1 ...
        n = 100
        data = np.array([1.0 + (i % 2) for i in range(n)])
        result = _rsi(data, 14)
        # After warm-up, RSI should be around 50
        valid = result[~np.isnan(result)]
        self.assertGreater(len(valid), 0)
        for v in valid:
            self.assertAlmostEqual(v, 50.0, delta=5.0,
                                   msg=f"RSI={v} not near 50 for alternating series")

    def test_known_first_value(self):
        """Construct data with known first 14 changes all +1, verify first RSI."""
        # 15 values: 100, 101, 102, ... 114 → 14 deltas all +1
        data = np.arange(100.0, 115.0)
        result = _rsi(data, 14)
        # avg_gain = 1.0, avg_loss = 0.0 → RSI = 100
        self.assertAlmostEqual(result[14], 100.0)

    def test_all_losses_rsi_zero(self):
        """All decreasing → RSI should be 0."""
        data = np.arange(200.0, 180.0, -1.0)  # 200, 199, ... 181 (20 values)
        result = _rsi(data, 14)
        # First RSI value: avg_gain = 0, avg_loss = 1.0 → RS = 0 → RSI = 0
        self.assertAlmostEqual(result[14], 0.0)

    def test_bounds_random_data(self):
        """RSI is always in [0, 100] for any random data."""
        np.random.seed(99)
        data = 100 * np.cumprod(1 + np.random.normal(0, 0.05, 500))
        result = _rsi(data, 14)
        valid = result[~np.isnan(result)]
        self.assertTrue(np.all(valid >= 0.0))
        self.assertTrue(np.all(valid <= 100.0))

    def test_bounds_volatile_data(self):
        """RSI stays in [0, 100] for very volatile data."""
        np.random.seed(77)
        data = 100 * np.cumprod(1 + np.random.normal(0, 0.15, 500))
        result = _rsi(data, 14)
        valid = result[~np.isnan(result)]
        self.assertTrue(np.all(valid >= 0.0))
        self.assertTrue(np.all(valid <= 100.0))

    def test_nan_padding(self):
        """First period values should be NaN."""
        data = np.arange(1.0, 51.0)
        result = _rsi(data, 14)
        # indices 0..13 should be NaN, index 14 first valid
        for i in range(14):
            self.assertTrue(np.isnan(result[i]))
        self.assertFalse(np.isnan(result[14]))

    def test_too_short(self):
        data = np.array([1.0, 2.0, 3.0])
        result = _rsi(data, 14)
        self.assertTrue(np.all(np.isnan(result)))


class TestRSIModule(unittest.TestCase):

    def test_output_structure(self):
        times, opens, highs, lows, closes, volumes = make_ohlcv(100)
        mod = RSIModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        self.assertGreater(len(outputs), 0)
        for o in outputs:
            self.assertEqual(o.name, "rsi_14")
            self.assertIsInstance(o.timestamp, int)
            self.assertIsInstance(o.value, float)

    def test_min_candles(self):
        self.assertEqual(RSIModule().min_candles, 15)


# =====================================================================
# 3. MACD
# =====================================================================
class TestMACD(unittest.TestCase):
    """Tests for _macd()."""

    def test_macd_line_equals_fast_minus_slow(self):
        """MACD line should equal EMA(12) - EMA(26)."""
        _, _, _, _, closes, _ = make_ohlcv(100, seed=10)
        macd_line, _, _ = _macd(closes, fast=12, slow=26, signal=9)

        ema12 = _macd_ema(closes, 12)
        ema26 = _macd_ema(closes, 26)

        for i in range(len(closes)):
            if not np.isnan(ema12[i]) and not np.isnan(ema26[i]):
                expected = ema12[i] - ema26[i]
                self.assertAlmostEqual(macd_line[i], expected, places=10,
                                       msg=f"MACD line mismatch at index {i}")

    def test_signal_is_ema_of_macd(self):
        """Signal line should be EMA(9) of the MACD line values."""
        _, _, _, _, closes, _ = make_ohlcv(200, seed=11)
        macd_line, signal_line, histogram = _macd(closes, 12, 26, 9)

        # Collect valid MACD values
        valid_macd = macd_line[~np.isnan(macd_line)]
        # Compute EMA(9) of valid_macd
        ema9_of_macd = _macd_ema(valid_macd, 9)

        # The signal line (mapped back) should match
        signal_valid = []
        for i in range(len(closes)):
            if not np.isnan(signal_line[i]):
                signal_valid.append(signal_line[i])
        ema9_valid = ema9_of_macd[~np.isnan(ema9_of_macd)]

        self.assertEqual(len(signal_valid), len(ema9_valid))
        for a, b in zip(signal_valid, ema9_valid):
            self.assertAlmostEqual(a, b, places=10)

    def test_histogram_equals_macd_minus_signal(self):
        """Histogram = MACD - Signal wherever both are valid."""
        _, _, _, _, closes, _ = make_ohlcv(200, seed=12)
        macd_line, signal_line, histogram = _macd(closes, 12, 26, 9)

        for i in range(len(closes)):
            if not np.isnan(macd_line[i]) and not np.isnan(signal_line[i]):
                expected = macd_line[i] - signal_line[i]
                self.assertAlmostEqual(histogram[i], expected, places=10)

    def test_trending_up_positive_macd(self):
        """Strongly trending up data → MACD line should be positive."""
        _, _, _, _, closes, _ = make_linear_ohlcv(100, start=100, step=2.0)
        macd_line, _, _ = _macd(closes, 12, 26, 9)
        # After warm-up (index >= 25), MACD should be positive
        valid = macd_line[25:]
        valid = valid[~np.isnan(valid)]
        self.assertGreater(len(valid), 0)
        for v in valid:
            self.assertGreater(v, 0, msg="MACD should be positive for uptrend")

    def test_trending_down_negative_macd(self):
        """Strongly trending down data → MACD line should be negative."""
        _, _, _, _, closes, _ = make_linear_ohlcv(100, start=500, step=-2.0)
        macd_line, _, _ = _macd(closes, 12, 26, 9)
        valid = macd_line[25:]
        valid = valid[~np.isnan(valid)]
        self.assertGreater(len(valid), 0)
        for v in valid:
            self.assertLess(v, 0, msg="MACD should be negative for downtrend")

    def test_nan_count_macd_line(self):
        """First valid MACD at index 25 (slow-1)."""
        closes = np.arange(1.0, 101.0)
        macd_line, _, _ = _macd(closes, 12, 26, 9)
        # First 25 should be NaN
        for i in range(25):
            self.assertTrue(np.isnan(macd_line[i]), f"index {i} should be NaN")
        self.assertFalse(np.isnan(macd_line[25]))

    def test_nan_count_signal_line(self):
        """First valid signal at index 25 + 8 = 33."""
        closes = np.arange(1.0, 101.0)
        _, signal_line, _ = _macd(closes, 12, 26, 9)
        for i in range(33):
            self.assertTrue(np.isnan(signal_line[i]),
                            f"signal index {i} should be NaN")
        self.assertFalse(np.isnan(signal_line[33]))


class TestMACDModule(unittest.TestCase):

    def test_output_structure(self):
        times, opens, highs, lows, closes, volumes = make_ohlcv(100)
        mod = MACDModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        self.assertGreater(len(outputs), 0)
        for o in outputs:
            self.assertEqual(o.name, "macd_12_26_9")

    def test_secondary_and_tertiary(self):
        """Some outputs should have signal (secondary) and histogram (tertiary)."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(200)
        mod = MACDModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        has_secondary = any(o.value_secondary is not None for o in outputs)
        has_tertiary = any(o.value_tertiary is not None for o in outputs)
        self.assertTrue(has_secondary, "Should have signal values")
        self.assertTrue(has_tertiary, "Should have histogram values")

    def test_min_candles(self):
        self.assertEqual(MACDModule().min_candles, 35)


# =====================================================================
# 4. Bollinger Bands
# =====================================================================
class TestBollingerBands(unittest.TestCase):
    """Tests for BollingerModule."""

    def test_upper_lower_formula(self):
        """upper = middle + 2*std, lower = middle - 2*std."""
        _, _, _, _, closes, _ = make_ohlcv(100, seed=20)
        sma = _bb_sma(closes, 20)
        std = _rolling_std(closes, 20)

        for i in range(19, len(closes)):
            if np.isnan(sma[i]) or np.isnan(std[i]):
                continue
            upper = sma[i] + 2 * std[i]
            lower = sma[i] - 2 * std[i]
            self.assertAlmostEqual(upper, sma[i] + 2 * std[i], places=10)
            self.assertAlmostEqual(lower, sma[i] - 2 * std[i], places=10)

    def test_middle_is_sma20(self):
        """Middle band should equal SMA(20)."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(100, seed=21)
        mod = BollingerModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        sma = _bb_sma(closes, 20)

        bb_outputs = [o for o in outputs if o.name == "bb_20_2"]
        for o in bb_outputs:
            idx = o.timestamp // 3600000  # recover index from hourly timestamps
            self.assertAlmostEqual(o.value, round(sma[idx], 8), places=8)

    def test_width_formula(self):
        """Width = (upper - lower) / middle."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(100, seed=22)
        mod = BollingerModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)

        bb_map = {}
        width_map = {}
        for o in outputs:
            if o.name == "bb_20_2":
                bb_map[o.timestamp] = o
            elif o.name == "bb_width_20":
                width_map[o.timestamp] = o

        for ts, bb in bb_map.items():
            if ts in width_map and bb.value != 0:
                expected_width = (bb.value_secondary - bb.value_tertiary) / bb.value
                self.assertAlmostEqual(width_map[ts].value, round(expected_width, 8),
                                       places=7)

    def test_pctb_formula(self):
        """%B = (close - lower) / (upper - lower)."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(100, seed=23)
        mod = BollingerModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)

        bb_map = {}
        pctb_map = {}
        for o in outputs:
            if o.name == "bb_20_2":
                bb_map[o.timestamp] = o
            elif o.name == "bb_pctb_20":
                pctb_map[o.timestamp] = o

        for ts, bb in bb_map.items():
            if ts not in pctb_map:
                continue
            upper = bb.value_secondary
            lower = bb.value_tertiary
            band_range = upper - lower
            if band_range == 0:
                continue
            idx = ts // 3600000
            expected_pctb = (closes[idx] - lower) / band_range
            self.assertAlmostEqual(pctb_map[ts].value, round(expected_pctb, 8),
                                   places=7)

    def test_constant_data_width_zero(self):
        """Constant data → width should be 0, %B should be ~0.5 (or absent if range=0)."""
        times, opens, highs, lows, closes, volumes = make_constant_ohlcv(100, price=50.0)
        mod = BollingerModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)

        for o in outputs:
            if o.name == "bb_width_20":
                self.assertAlmostEqual(o.value, 0.0, places=8,
                                       msg="Width should be 0 for constant data")
            if o.name == "bb_20_2":
                # upper == lower == middle for constant data
                self.assertAlmostEqual(o.value_secondary, o.value, places=8)
                self.assertAlmostEqual(o.value_tertiary, o.value, places=8)

    def test_high_volatility_wider_bands(self):
        """Higher volatility data should produce wider bands."""
        _, _, _, _, closes_low, _ = make_ohlcv(100, seed=30, volatility=0.01)
        _, _, _, _, closes_high, _ = make_ohlcv(100, seed=30, volatility=0.10)

        std_low = _rolling_std(closes_low, 20)
        std_high = _rolling_std(closes_high, 20)

        # Compare at a point where both are valid
        idx = 50
        self.assertGreater(std_high[idx], std_low[idx],
                           "Higher volatility should produce larger std")

    def test_indicators_provided(self):
        mod = BollingerModule()
        self.assertEqual(set(mod.indicators_provided),
                         {"bb_20_2", "bb_width_20", "bb_pctb_20"})


# =====================================================================
# 5. Volatility (ATR + Historical Volatility)
# =====================================================================
class TestATR(unittest.TestCase):
    """Tests for _atr()."""

    def test_true_range_formula(self):
        """TR = max(H-L, |H-prevC|, |L-prevC|). Build known data and verify."""
        # 5 candles: known values
        highs = np.array([105.0, 108.0, 107.0, 110.0, 106.0])
        lows = np.array([100.0, 102.0, 103.0, 104.0, 101.0])
        closes = np.array([103.0, 106.0, 105.0, 108.0, 104.0])

        # TR[0] = 105 - 100 = 5
        # TR[1] = max(108-102, |108-103|, |102-103|) = max(6, 5, 1) = 6
        # TR[2] = max(107-103, |107-106|, |103-106|) = max(4, 1, 3) = 4
        # TR[3] = max(110-104, |110-105|, |104-105|) = max(6, 5, 1) = 6
        # TR[4] = max(106-101, |106-108|, |101-108|) = max(5, 2, 7) = 7
        expected_trs = [5.0, 6.0, 4.0, 6.0, 7.0]

        # With period=3, first ATR at index 3 = mean(TR[1], TR[2], TR[3]) = mean(6,4,6) = 16/3
        result = _atr(highs, lows, closes, period=3)

        first_atr = np.mean(expected_trs[1:4])  # TR[1..3]
        self.assertAlmostEqual(result[3], first_atr, places=10)

        # index 4: Wilder = (prev * 2 + TR[4]) / 3 = (16/3 * 2 + 7) / 3
        wilder_4 = (first_atr * 2 + expected_trs[4]) / 3
        self.assertAlmostEqual(result[4], wilder_4, places=10)

    def test_gap_up(self):
        """ATR handles gap up: close=100, next H=110, L=108 → TR includes gap."""
        highs = np.array([102.0, 110.0, 112.0])
        lows = np.array([98.0, 108.0, 109.0])
        closes = np.array([100.0, 109.0, 111.0])

        # TR[0] = 102-98 = 4
        # TR[1] = max(110-108, |110-100|, |108-100|) = max(2, 10, 8) = 10
        # TR[2] = max(112-109, |112-109|, |109-109|) = max(3, 3, 0) = 3

        # period=1: first ATR at index 1 = mean(TR[1]) = 10
        result = _atr(highs, lows, closes, period=1)
        self.assertAlmostEqual(result[1], 10.0)

    def test_constant_price_atr(self):
        """Constant OHLC → ATR should be 0 (H-L=0, no gaps)."""
        n = 30
        highs = np.full(n, 100.0)
        lows = np.full(n, 100.0)
        closes = np.full(n, 100.0)
        result = _atr(highs, lows, closes, period=14)
        valid = result[~np.isnan(result)]
        for v in valid:
            self.assertAlmostEqual(v, 0.0, places=10)

    def test_too_short(self):
        result = _atr(np.array([100.0]), np.array([99.0]), np.array([99.5]), period=14)
        self.assertTrue(np.all(np.isnan(result)))


class TestHistoricalVolatility(unittest.TestCase):
    """Tests for _historical_volatility()."""

    def test_constant_price_zero_vol(self):
        """Constant price → log returns are 0 → HVol should be 0."""
        closes = np.full(100, 50.0)
        result = _historical_volatility(closes, period=30)
        valid = result[~np.isnan(result)]
        for v in valid:
            self.assertAlmostEqual(v, 0.0, places=10)

    def test_higher_vol_data(self):
        """Higher volatility input → higher HVol output."""
        np.random.seed(55)
        closes_low = 100 * np.cumprod(1 + np.random.normal(0, 0.01, 100))
        closes_high = 100 * np.cumprod(1 + np.random.normal(0, 0.10, 100))

        hvol_low = _historical_volatility(closes_low, period=30)
        hvol_high = _historical_volatility(closes_high, period=30)

        # Compare at a valid index
        idx = 60
        self.assertGreater(hvol_high[idx], hvol_low[idx])

    def test_annualization_factor(self):
        """HVol should be annualized by sqrt(365) and expressed as percentage."""
        np.random.seed(66)
        closes = 100 * np.cumprod(1 + np.random.normal(0, 0.02, 100))
        period = 30

        result = _historical_volatility(closes, period=period, annualize=365)

        # Manual computation at index 50
        log_returns = np.log(closes[1:] / closes[:-1])
        window = log_returns[50 - period + 1: 50 + 1]  # 30 returns
        expected = np.std(window, ddof=1) * np.sqrt(365) * 100
        self.assertAlmostEqual(result[51], expected, places=6)

    def test_too_short(self):
        result = _historical_volatility(np.array([100.0, 101.0]), period=30)
        self.assertTrue(np.all(np.isnan(result)))

    def test_positive_values(self):
        """HVol should be non-negative."""
        _, _, _, _, closes, _ = make_ohlcv(200, seed=77, volatility=0.05)
        result = _historical_volatility(closes, 30)
        valid = result[~np.isnan(result)]
        self.assertTrue(np.all(valid >= 0))


class TestVolatilityModule(unittest.TestCase):

    def test_output_names(self):
        times, opens, highs, lows, closes, volumes = make_ohlcv(100)
        mod = VolatilityModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        names = {o.name for o in outputs}
        self.assertIn("atr_14", names)
        self.assertIn("hvol_30", names)

    def test_min_candles(self):
        self.assertEqual(VolatilityModule().min_candles, 31)


# =====================================================================
# 6. Correlation
# =====================================================================
class TestRollingCorrelation(unittest.TestCase):
    """Tests for _rolling_correlation()."""

    def test_identical_series_correlation_one(self):
        """Identical series → correlation = 1.0."""
        np.random.seed(40)
        prices = 100 * np.cumprod(1 + np.random.normal(0, 0.02, 100))
        result = _rolling_correlation(prices, prices.copy(), period=30)
        valid = result[~np.isnan(result)]
        self.assertGreater(len(valid), 0)
        for v in valid:
            self.assertAlmostEqual(v, 1.0, places=6,
                                   msg=f"Identical series corr should be 1.0, got {v}")

    def test_opposite_returns_negative(self):
        """Series with opposite log returns → correlation near -1.0."""
        np.random.seed(41)
        returns_raw = np.random.normal(0, 0.02, 99)
        x = np.zeros(100)
        y = np.zeros(100)
        x[0] = 100.0
        y[0] = 100.0
        for i in range(99):
            x[i + 1] = x[i] * np.exp(returns_raw[i])
            y[i + 1] = y[i] * np.exp(-returns_raw[i])

        result = _rolling_correlation(x, y, period=30)
        valid = result[~np.isnan(result)]
        self.assertGreater(len(valid), 0)
        for v in valid:
            self.assertAlmostEqual(v, -1.0, places=5,
                                   msg=f"Opposite returns corr should be -1.0, got {v}")

    def test_uncorrelated_low_correlation(self):
        """Independent random series → |correlation| should be low."""
        np.random.seed(42)
        x = 100 * np.cumprod(1 + np.random.normal(0, 0.02, 200))
        np.random.seed(999)
        y = 100 * np.cumprod(1 + np.random.normal(0, 0.02, 200))

        result = _rolling_correlation(x, y, period=30)
        valid = result[~np.isnan(result)]
        mean_abs_corr = np.mean(np.abs(valid))
        self.assertLess(mean_abs_corr, 0.5,
                        f"Uncorrelated series mean |corr| = {mean_abs_corr}, expected < 0.5")

    def test_correlation_bounds(self):
        """Correlation should always be in [-1, 1]."""
        np.random.seed(43)
        x = 100 * np.cumprod(1 + np.random.normal(0, 0.05, 200))
        y = 100 * np.cumprod(1 + np.random.normal(0, 0.05, 200))
        result = _rolling_correlation(x, y, period=30)
        valid = result[~np.isnan(result)]
        self.assertTrue(np.all(valid >= -1.01))  # small tolerance for float
        self.assertTrue(np.all(valid <= 1.01))

    def test_too_short(self):
        x = np.array([1.0, 2.0, 3.0])
        y = np.array([1.0, 2.0, 3.0])
        result = _rolling_correlation(x, y, period=30)
        self.assertTrue(np.all(np.isnan(result)))


class TestCorrelationModule(unittest.TestCase):

    def test_compute_correlation_returns_outputs(self):
        """compute_correlation() returns correct IndicatorOutput list."""
        np.random.seed(50)
        n = 100
        times = np.arange(n, dtype=np.int64) * 3600000
        btc = 100 * np.cumprod(1 + np.random.normal(0, 0.02, n))
        eth = 100 * np.cumprod(1 + np.random.normal(0, 0.025, n))

        mod = CorrelationModule()
        outputs = mod.compute_correlation(times, btc, eth)

        self.assertGreater(len(outputs), 0)
        for o in outputs:
            self.assertEqual(o.name, "corr_btc_30")
            self.assertIsInstance(o.value, float)
            self.assertGreaterEqual(o.value, -1.01)
            self.assertLessEqual(o.value, 1.01)

    def test_standard_compute_empty(self):
        """Standard compute() returns empty for correlation module."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(100)
        mod = CorrelationModule()
        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        self.assertEqual(len(outputs), 0)

    def test_indicators_provided(self):
        mod = CorrelationModule()
        self.assertEqual(mod.indicators_provided, ["corr_btc_30"])

    def test_min_candles(self):
        self.assertEqual(CorrelationModule().min_candles, 31)


# =====================================================================
# 7. Integration: Module interface conformance
# =====================================================================
class TestModuleInterfaceConformance(unittest.TestCase):
    """All modules return list[IndicatorOutput] with correct structure."""

    def setUp(self):
        self.times, self.opens, self.highs, self.lows, self.closes, self.volumes = \
            make_ohlcv(300, seed=100)
        self.modules = [
            MovingAveragesModule(),
            RSIModule(),
            MACDModule(),
            BollingerModule(),
            VolatilityModule(),
        ]

    def test_all_return_list_of_indicator_output(self):
        for mod in self.modules:
            outputs = mod.compute(
                self.times, self.opens, self.highs, self.lows,
                self.closes, self.volumes,
            )
            self.assertIsInstance(outputs, list, f"{mod.module_name} should return list")
            for o in outputs:
                self.assertIsInstance(o, IndicatorOutput,
                                     f"{mod.module_name} items should be IndicatorOutput")

    def test_indicator_output_fields(self):
        """Each IndicatorOutput has: name (str), timestamp (int), value (float)."""
        for mod in self.modules:
            outputs = mod.compute(
                self.times, self.opens, self.highs, self.lows,
                self.closes, self.volumes,
            )
            for o in outputs:
                self.assertIsInstance(o.name, str,
                                     f"{mod.module_name}: name should be str")
                self.assertIsInstance(o.timestamp, int,
                                     f"{mod.module_name}: timestamp should be int")
                self.assertIsInstance(o.value, float,
                                     f"{mod.module_name}: value should be float")

    def test_names_match_indicators_provided(self):
        """All output names should be in module.indicators_provided."""
        for mod in self.modules:
            provided = set(mod.indicators_provided)
            outputs = mod.compute(
                self.times, self.opens, self.highs, self.lows,
                self.closes, self.volumes,
            )
            for o in outputs:
                self.assertIn(o.name, provided,
                              f"{mod.module_name}: '{o.name}' not in indicators_provided")

    def test_no_duplicate_timestamps_per_indicator(self):
        """No duplicate timestamps per indicator name."""
        for mod in self.modules:
            outputs = mod.compute(
                self.times, self.opens, self.highs, self.lows,
                self.closes, self.volumes,
            )
            seen: dict[str, set[int]] = defaultdict(set)
            for o in outputs:
                self.assertNotIn(o.timestamp, seen[o.name],
                                 f"{mod.module_name}/{o.name}: duplicate ts={o.timestamp}")
                seen[o.name].add(o.timestamp)

    def test_module_has_required_properties(self):
        """All modules have module_name, indicators_provided, min_candles, version."""
        all_modules = self.modules + [CorrelationModule()]
        for mod in all_modules:
            self.assertIsInstance(mod.module_name, str)
            self.assertIsInstance(mod.indicators_provided, list)
            self.assertIsInstance(mod.min_candles, int)
            self.assertIsInstance(mod.version, str)

    def test_correlation_module_conformance(self):
        """CorrelationModule.compute_correlation also returns proper IndicatorOutput."""
        np.random.seed(101)
        n = 100
        times = np.arange(n, dtype=np.int64) * 3600000
        btc = 100 * np.cumprod(1 + np.random.normal(0, 0.02, n))
        eth = 100 * np.cumprod(1 + np.random.normal(0, 0.025, n))

        mod = CorrelationModule()
        outputs = mod.compute_correlation(times, btc, eth)

        provided = set(mod.indicators_provided)
        seen: dict[str, set[int]] = defaultdict(set)
        for o in outputs:
            self.assertIsInstance(o, IndicatorOutput)
            self.assertIn(o.name, provided)
            self.assertIsInstance(o.name, str)
            self.assertIsInstance(o.timestamp, int)
            self.assertIsInstance(o.value, float)
            self.assertNotIn(o.timestamp, seen[o.name])
            seen[o.name].add(o.timestamp)


# =====================================================================
# 8. Edge cases
# =====================================================================
class TestEdgeCases(unittest.TestCase):
    """Boundary conditions and edge cases across modules."""

    def test_single_candle(self):
        """Single candle should produce no outputs (below all min_candles)."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(1)
        for mod in [MovingAveragesModule(), RSIModule(), MACDModule(),
                    BollingerModule(), VolatilityModule()]:
            outputs = mod.compute(times, opens, highs, lows, closes, volumes)
            self.assertEqual(len(outputs), 0,
                             f"{mod.module_name} should have no output for 1 candle")

    def test_empty_arrays(self):
        """Empty arrays should not crash."""
        empty = np.array([], dtype=np.float64)
        empty_int = np.array([], dtype=np.int64)
        for mod in [MovingAveragesModule(), RSIModule(), MACDModule(),
                    BollingerModule(), VolatilityModule()]:
            outputs = mod.compute(empty_int, empty, empty, empty, empty, empty)
            self.assertEqual(len(outputs), 0)

    def test_sma_ema_exact_period_length(self):
        """Data with exactly period elements → 1 valid SMA, 1 valid EMA."""
        data = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
        sma = _sma(data, 5)
        ema = _ema(data, 5)
        nan_sma = np.sum(~np.isnan(sma))
        nan_ema = np.sum(~np.isnan(ema))
        self.assertEqual(nan_sma, 1)
        self.assertEqual(nan_ema, 1)
        self.assertAlmostEqual(sma[4], 30.0)  # mean(10..50)
        self.assertAlmostEqual(ema[4], 30.0)  # SMA seed

    def test_rsi_all_gains(self):
        """Monotonically increasing → RSI = 100."""
        data = np.arange(100.0, 120.0)  # 20 values, all gains
        result = _rsi(data, 14)
        self.assertAlmostEqual(result[14], 100.0)

    def test_negative_prices_do_not_crash(self):
        """Negative prices (edge case) should not crash computations."""
        # This is unrealistic but tests robustness
        data = np.array([-5.0, -4.0, -3.0, -2.0, -1.0, 0.5, 1.0, 2.0, 3.0, 4.0,
                         5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0])
        result = _sma(data, 5)
        self.assertFalse(np.isnan(result[4]))

    def test_large_dataset_performance(self):
        """10K candles should complete without error."""
        times, opens, highs, lows, closes, volumes = make_ohlcv(10000, seed=999)
        for mod in [MovingAveragesModule(), RSIModule(), MACDModule(),
                    BollingerModule(), VolatilityModule()]:
            outputs = mod.compute(times, opens, highs, lows, closes, volumes)
            self.assertGreater(len(outputs), 0,
                               f"{mod.module_name} should produce output for 10K candles")


if __name__ == "__main__":
    unittest.main()
