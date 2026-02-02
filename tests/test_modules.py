"""Tests for analytics modules — pure computation, no DB needed."""

import unittest

import numpy as np


class TestSMA(unittest.TestCase):
    """Test SMA computation."""

    def test_sma_basic(self) -> None:
        from market_analysis.modules.moving_averages import _sma
        data = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
        result = _sma(data, 3)
        self.assertTrue(np.isnan(result[0]))
        self.assertTrue(np.isnan(result[1]))
        self.assertAlmostEqual(result[2], 2.0)
        self.assertAlmostEqual(result[3], 3.0)
        self.assertAlmostEqual(result[4], 4.0)

    def test_sma_too_short(self) -> None:
        from market_analysis.modules.moving_averages import _sma
        data = np.array([1.0, 2.0])
        result = _sma(data, 5)
        self.assertTrue(all(np.isnan(result)))


class TestEMA(unittest.TestCase):
    """Test EMA computation."""

    def test_ema_first_value_is_sma(self) -> None:
        from market_analysis.modules.moving_averages import _ema
        data = np.array([2.0, 4.0, 6.0, 8.0, 10.0])
        result = _ema(data, 3)
        # First EMA value (index 2) = SMA of first 3 = (2+4+6)/3 = 4.0
        self.assertAlmostEqual(result[2], 4.0)

    def test_ema_subsequent_values(self) -> None:
        from market_analysis.modules.moving_averages import _ema
        data = np.array([2.0, 4.0, 6.0, 8.0, 10.0])
        result = _ema(data, 3)
        alpha = 2.0 / 4.0  # 0.5
        expected_3 = alpha * 8.0 + (1 - alpha) * 4.0  # 6.0
        self.assertAlmostEqual(result[3], expected_3)


class TestRSI(unittest.TestCase):
    """Test RSI computation."""

    def test_rsi_all_up(self) -> None:
        from market_analysis.modules.rsi import _rsi
        # Monotonically increasing → RSI = 100
        data = np.arange(1.0, 20.0)
        result = _rsi(data, 14)
        # After warmup, RSI should be 100 (all gains, no losses)
        valid = result[~np.isnan(result)]
        self.assertTrue(len(valid) > 0)
        for v in valid:
            self.assertAlmostEqual(v, 100.0)

    def test_rsi_all_down(self) -> None:
        from market_analysis.modules.rsi import _rsi
        data = np.arange(20.0, 1.0, -1.0)
        result = _rsi(data, 14)
        valid = result[~np.isnan(result)]
        self.assertTrue(len(valid) > 0)
        for v in valid:
            self.assertAlmostEqual(v, 0.0)

    def test_rsi_range(self) -> None:
        from market_analysis.modules.rsi import _rsi
        np.random.seed(42)
        data = np.cumsum(np.random.randn(100)) + 100
        result = _rsi(data, 14)
        valid = result[~np.isnan(result)]
        self.assertTrue(all(0 <= v <= 100 for v in valid))

    def test_rsi_too_short(self) -> None:
        from market_analysis.modules.rsi import _rsi
        data = np.array([1.0, 2.0, 3.0])
        result = _rsi(data, 14)
        self.assertTrue(all(np.isnan(result)))


class TestMACD(unittest.TestCase):
    """Test MACD computation."""

    def test_macd_output_length(self) -> None:
        from market_analysis.modules.macd import _macd
        np.random.seed(42)
        data = np.cumsum(np.random.randn(100)) + 100
        macd_line, signal_line, histogram = _macd(data, 12, 26, 9)
        self.assertEqual(len(macd_line), 100)
        self.assertEqual(len(signal_line), 100)
        self.assertEqual(len(histogram), 100)

    def test_macd_has_valid_values(self) -> None:
        from market_analysis.modules.macd import _macd
        np.random.seed(42)
        data = np.cumsum(np.random.randn(100)) + 100
        macd_line, signal_line, histogram = _macd(data, 12, 26, 9)
        # After slow period (26), MACD line should have values
        valid_macd = macd_line[~np.isnan(macd_line)]
        self.assertTrue(len(valid_macd) > 50)

    def test_macd_histogram_is_difference(self) -> None:
        from market_analysis.modules.macd import _macd
        np.random.seed(42)
        data = np.cumsum(np.random.randn(100)) + 100
        macd_line, signal_line, histogram = _macd(data, 12, 26, 9)
        for i in range(len(data)):
            if not np.isnan(histogram[i]):
                expected = macd_line[i] - signal_line[i]
                self.assertAlmostEqual(histogram[i], expected, places=6)


class TestBollinger(unittest.TestCase):
    """Test Bollinger Bands computation."""

    def test_bollinger_bands_symmetric(self) -> None:
        from market_analysis.modules.bollinger import BollingerModule
        mod = BollingerModule()
        np.random.seed(42)
        closes = np.cumsum(np.random.randn(50)) + 100
        times = np.arange(50, dtype=np.int64) * 3600000
        opens = highs = lows = volumes = closes.copy()

        outputs = mod.compute(times, opens, highs, lows, closes, volumes)
        # Find bb outputs (have secondary and tertiary)
        bb = [o for o in outputs if o.name.startswith("bb_20_2")]
        self.assertTrue(len(bb) > 0)
        for o in bb:
            # upper - middle == middle - lower
            upper = o.value_secondary
            lower = o.value_tertiary
            middle = o.value
            self.assertAlmostEqual(upper - middle, middle - lower, places=4)


class TestATR(unittest.TestCase):
    """Test ATR computation."""

    def test_atr_positive(self) -> None:
        from market_analysis.modules.volatility import _atr
        np.random.seed(42)
        n = 50
        closes = np.cumsum(np.random.randn(n)) + 100
        highs = closes + np.abs(np.random.randn(n))
        lows = closes - np.abs(np.random.randn(n))
        result = _atr(highs, lows, closes, 14)
        valid = result[~np.isnan(result)]
        self.assertTrue(len(valid) > 0)
        self.assertTrue(all(v > 0 for v in valid))


class TestHistoricalVolatility(unittest.TestCase):
    """Test Historical Volatility computation."""

    def test_hvol_positive(self) -> None:
        from market_analysis.modules.volatility import _historical_volatility
        np.random.seed(42)
        closes = np.cumsum(np.random.randn(60)) + 100
        # Ensure no zero/negative prices
        closes = np.abs(closes) + 1
        result = _historical_volatility(closes, 30)
        valid = result[~np.isnan(result)]
        self.assertTrue(len(valid) > 0)
        self.assertTrue(all(v > 0 for v in valid))

    def test_hvol_constant_price_zero(self) -> None:
        from market_analysis.modules.volatility import _historical_volatility
        closes = np.full(60, 100.0)
        result = _historical_volatility(closes, 30)
        valid = result[~np.isnan(result)]
        # Constant price → zero volatility (log returns are all 0)
        for v in valid:
            self.assertAlmostEqual(v, 0.0)


class TestCorrelation(unittest.TestCase):
    """Test rolling correlation."""

    def test_perfect_correlation(self) -> None:
        from market_analysis.modules.correlation import _rolling_correlation
        x = np.arange(1.0, 51.0)
        y = x * 2  # perfect linear relationship
        result = _rolling_correlation(x, y, 10)
        valid = result[~np.isnan(result)]
        self.assertTrue(len(valid) > 0)
        for v in valid:
            self.assertAlmostEqual(v, 1.0, places=4)

    def test_negative_correlation(self) -> None:
        from market_analysis.modules.correlation import _rolling_correlation
        np.random.seed(123)
        # Generate series where log returns are negatively correlated:
        # when x goes up, y goes down and vice versa
        n = 60
        shocks = np.random.randn(n - 1) * 0.02
        x = np.zeros(n)
        y = np.zeros(n)
        x[0] = 100.0
        y[0] = 100.0
        for i in range(1, n):
            x[i] = x[i - 1] * np.exp(shocks[i - 1])
            y[i] = y[i - 1] * np.exp(-shocks[i - 1])  # opposite returns
        result = _rolling_correlation(x, y, 10)
        valid = result[~np.isnan(result)]
        self.assertTrue(len(valid) > 0)
        for v in valid:
            self.assertLess(v, -0.9)


class TestModuleInterface(unittest.TestCase):
    """Test that all modules implement BaseModule correctly."""

    def test_all_modules_have_required_properties(self) -> None:
        from market_analysis.modules.moving_averages import MovingAveragesModule
        from market_analysis.modules.rsi import RSIModule
        from market_analysis.modules.macd import MACDModule
        from market_analysis.modules.bollinger import BollingerModule
        from market_analysis.modules.volatility import VolatilityModule
        from market_analysis.modules.correlation import CorrelationModule

        modules = [
            MovingAveragesModule(),
            RSIModule(),
            MACDModule(),
            BollingerModule(),
            VolatilityModule(),
            CorrelationModule(),
        ]

        for mod in modules:
            self.assertIsInstance(mod.module_name, str)
            self.assertTrue(len(mod.module_name) > 0)
            self.assertIsInstance(mod.indicators_provided, list)
            self.assertTrue(len(mod.indicators_provided) > 0)
            self.assertIsInstance(mod.min_candles, int)
            self.assertGreater(mod.min_candles, 0)
            self.assertIsInstance(mod.version, str)

    def test_all_modules_compute_with_sufficient_data(self) -> None:
        from market_analysis.modules.moving_averages import MovingAveragesModule
        from market_analysis.modules.rsi import RSIModule
        from market_analysis.modules.macd import MACDModule
        from market_analysis.modules.bollinger import BollingerModule
        from market_analysis.modules.volatility import VolatilityModule

        np.random.seed(42)
        n = 300
        closes = np.cumsum(np.random.randn(n)) + 1000
        closes = np.abs(closes) + 1  # ensure positive
        opens = closes - np.random.rand(n)
        highs = closes + np.abs(np.random.randn(n)) * 2
        lows = closes - np.abs(np.random.randn(n)) * 2
        volumes = np.random.rand(n) * 1000
        times = np.arange(n, dtype=np.int64) * 3600000

        modules = [
            MovingAveragesModule(),
            RSIModule(),
            MACDModule(),
            BollingerModule(),
            VolatilityModule(),
        ]

        for mod in modules:
            outputs = mod.compute(times, opens, highs, lows, closes, volumes)
            self.assertIsInstance(outputs, list, f"{mod.module_name} should return list")
            self.assertGreater(
                len(outputs), 0,
                f"{mod.module_name} should produce outputs with {n} candles"
            )


if __name__ == "__main__":
    unittest.main()
