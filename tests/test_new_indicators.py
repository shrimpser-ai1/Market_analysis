"""Tests for VWAP, Stochastic Oscillator, and ADX modules."""

import numpy as np
import pytest

from market_analysis.modules.vwap import _vwap, _vwap_bands, VWAPModule
from market_analysis.modules.stochastic import _stochastic, StochasticModule
from market_analysis.modules.adx import _adx, ADXModule


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_arrays(n: int, seed: int = 42):
    """Generate realistic OHLCV test data."""
    rng = np.random.RandomState(seed)
    base = 100.0 + np.cumsum(rng.randn(n) * 0.5)
    highs = base + rng.uniform(0.5, 2.0, n)
    lows = base - rng.uniform(0.5, 2.0, n)
    opens = base + rng.uniform(-0.3, 0.3, n)
    closes = base + rng.uniform(-0.3, 0.3, n)
    volumes = rng.uniform(100, 10000, n)
    open_times = np.arange(n, dtype=np.int64) * 3600000  # 1h intervals
    return open_times, opens, highs, lows, closes, volumes


# ===========================================================================
# VWAP Tests
# ===========================================================================


class TestVWAP:
    def test_vwap_basic(self):
        """VWAP should be between low and high range."""
        _, opens, highs, lows, closes, volumes = _make_arrays(100)
        vwap = _vwap(highs, lows, closes, volumes)
        valid = vwap[~np.isnan(vwap)]
        assert len(valid) == 100  # all values should be valid
        # VWAP should be within overall price range
        assert np.all(valid >= np.min(lows) - 1)
        assert np.all(valid <= np.max(highs) + 1)

    def test_vwap_single_bar(self):
        """Single bar VWAP = typical price."""
        h = np.array([105.0])
        l = np.array([95.0])
        c = np.array([100.0])
        v = np.array([1000.0])
        vwap = _vwap(h, l, c, v)
        expected = (105 + 95 + 100) / 3.0
        assert abs(vwap[0] - expected) < 1e-10

    def test_vwap_zero_volume(self):
        """VWAP handles zero volume without crashing."""
        h = np.array([105.0, 110.0])
        l = np.array([95.0, 90.0])
        c = np.array([100.0, 105.0])
        v = np.array([0.0, 0.0])
        vwap = _vwap(h, l, c, v)
        # With zero cumulative volume, result should be NaN
        assert np.all(np.isnan(vwap))

    def test_vwap_bands_contain_vwap(self):
        """Upper band >= VWAP >= lower band."""
        _, opens, highs, lows, closes, volumes = _make_arrays(100)
        vwap, upper, lower = _vwap_bands(highs, lows, closes, volumes, 2.0)
        valid = ~np.isnan(vwap) & ~np.isnan(upper) & ~np.isnan(lower)
        assert np.all(upper[valid] >= vwap[valid] - 1e-10)
        assert np.all(lower[valid] <= vwap[valid] + 1e-10)

    def test_vwap_module_output(self):
        """VWAPModule produces outputs with value_secondary and value_tertiary."""
        open_times, opens, highs, lows, closes, volumes = _make_arrays(100)
        module = VWAPModule()
        outputs = module.compute(open_times, opens, highs, lows, closes, volumes)
        assert len(outputs) > 0
        assert all(o.name == "vwap" for o in outputs)
        # Should have bands
        with_bands = [o for o in outputs if o.value_secondary is not None]
        assert len(with_bands) > 0

    def test_vwap_empty(self):
        """Empty arrays return empty output."""
        module = VWAPModule()
        outputs = module.compute(
            np.array([], dtype=np.int64),
            np.array([]), np.array([]),
            np.array([]), np.array([]),
            np.array([]),
        )
        assert outputs == []


# ===========================================================================
# Stochastic Tests
# ===========================================================================


class TestStochastic:
    def test_stochastic_range(self):
        """%K should be between 0 and 100."""
        _, opens, highs, lows, closes, volumes = _make_arrays(100)
        pct_k, pct_d = _stochastic(highs, lows, closes, 14, 3)
        valid_k = pct_k[~np.isnan(pct_k)]
        assert len(valid_k) > 0
        assert np.all(valid_k >= 0)
        assert np.all(valid_k <= 100)

    def test_stochastic_d_is_sma_of_k(self):
        """%D should be SMA(3) of %K."""
        _, opens, highs, lows, closes, volumes = _make_arrays(50)
        pct_k, pct_d = _stochastic(highs, lows, closes, 14, 3)
        # Check at a point where both are valid
        for i in range(16, len(pct_k)):
            if not np.isnan(pct_d[i]):
                expected = np.mean(pct_k[i - 2:i + 1])
                assert abs(pct_d[i] - expected) < 1e-10, f"Mismatch at {i}"
                break

    def test_stochastic_at_highest_high(self):
        """%K = 100 when close equals the highest high in the window."""
        highs = np.array([10.0] * 14)
        lows = np.array([5.0] * 14)
        closes = np.array([7.0] * 13 + [10.0])  # last close = highest high
        pct_k, _ = _stochastic(highs, lows, closes, 14, 3)
        assert abs(pct_k[13] - 100.0) < 1e-10

    def test_stochastic_at_lowest_low(self):
        """%K = 0 when close equals the lowest low in the window."""
        highs = np.array([10.0] * 14)
        lows = np.array([5.0] * 14)
        closes = np.array([7.0] * 13 + [5.0])  # last close = lowest low
        pct_k, _ = _stochastic(highs, lows, closes, 14, 3)
        assert abs(pct_k[13] - 0.0) < 1e-10

    def test_stochastic_flat_price(self):
        """%K = 50 when high == low == close (no range)."""
        highs = np.array([100.0] * 20)
        lows = np.array([100.0] * 20)
        closes = np.array([100.0] * 20)
        pct_k, _ = _stochastic(highs, lows, closes, 14, 3)
        valid = pct_k[~np.isnan(pct_k)]
        assert np.all(valid == 50.0)

    def test_stochastic_too_short(self):
        """Not enough data returns all NaN."""
        pct_k, pct_d = _stochastic(
            np.array([10.0] * 5), np.array([5.0] * 5), np.array([7.0] * 5),
            14, 3,
        )
        assert np.all(np.isnan(pct_k))

    def test_stochastic_module_output(self):
        """Module produces outputs with %K and %D."""
        open_times, opens, highs, lows, closes, volumes = _make_arrays(100)
        module = StochasticModule()
        outputs = module.compute(open_times, opens, highs, lows, closes, volumes)
        assert len(outputs) > 0
        assert all(o.name == "stoch_14_3" for o in outputs)
        # %K always present, %D may be None for first few
        with_d = [o for o in outputs if o.value_secondary is not None]
        assert len(with_d) > 0


# ===========================================================================
# ADX Tests
# ===========================================================================


class TestADX:
    def test_adx_range(self):
        """ADX should be between 0 and 100."""
        _, opens, highs, lows, closes, volumes = _make_arrays(100)
        adx, pdi, mdi = _adx(highs, lows, closes, 14)
        valid = adx[~np.isnan(adx)]
        assert len(valid) > 0
        assert np.all(valid >= 0)
        assert np.all(valid <= 100)

    def test_di_range(self):
        """+DI and -DI should be between 0 and 100."""
        _, opens, highs, lows, closes, volumes = _make_arrays(100)
        adx, pdi, mdi = _adx(highs, lows, closes, 14)
        valid_pdi = pdi[~np.isnan(pdi)]
        valid_mdi = mdi[~np.isnan(mdi)]
        assert np.all(valid_pdi >= 0)
        assert np.all(valid_pdi <= 100)
        assert np.all(valid_mdi >= 0)
        assert np.all(valid_mdi <= 100)

    def test_adx_strong_uptrend(self):
        """ADX should be high in a strong directional trend."""
        n = 60
        # Strong monotonic uptrend
        closes = np.linspace(100, 200, n)
        highs = closes + 1.0
        lows = closes - 0.5
        adx, pdi, mdi = _adx(highs, lows, closes, 14)
        valid_adx = adx[~np.isnan(adx)]
        # In a strong trend, ADX should be elevated (>20)
        assert np.max(valid_adx) > 20
        # +DI should dominate -DI in uptrend
        last_valid = -1
        for i in range(n - 1, -1, -1):
            if not np.isnan(pdi[i]) and not np.isnan(mdi[i]):
                last_valid = i
                break
        if last_valid >= 0:
            assert pdi[last_valid] > mdi[last_valid]

    def test_adx_too_short(self):
        """Not enough data returns all NaN."""
        adx, pdi, mdi = _adx(
            np.array([10.0] * 10), np.array([5.0] * 10), np.array([7.0] * 10),
            14,
        )
        assert np.all(np.isnan(adx))

    def test_adx_first_value_index(self):
        """First ADX value should appear at index 2 * period."""
        _, opens, highs, lows, closes, volumes = _make_arrays(100)
        adx, _, _ = _adx(highs, lows, closes, 14)
        # Before 2*14=28, ADX should be NaN
        assert np.all(np.isnan(adx[:28]))
        # At index 28, ADX should have a value
        assert not np.isnan(adx[28])

    def test_adx_module_output(self):
        """Module produces outputs with ADX, +DI, -DI."""
        open_times, opens, highs, lows, closes, volumes = _make_arrays(100)
        module = ADXModule()
        outputs = module.compute(open_times, opens, highs, lows, closes, volumes)
        assert len(outputs) > 0
        assert all(o.name == "adx_14" for o in outputs)
        # Should have +DI and -DI
        with_di = [o for o in outputs if o.value_secondary is not None and o.value_tertiary is not None]
        assert len(with_di) > 0

    def test_adx_module_min_candles(self):
        """min_candles should be 2 * period + 1."""
        module = ADXModule()
        assert module.min_candles == 29
