"""Stochastic Oscillator module: %K and %D."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput


def _stochastic(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    k_period: int = 14,
    d_period: int = 3,
) -> tuple[np.ndarray, np.ndarray]:
    """Stochastic Oscillator (%K and %D).

    %K = (close - lowest_low(k_period)) / (highest_high(k_period) - lowest_low(k_period)) * 100
    %D = SMA(%K, d_period)

    Returns (pct_k, pct_d) arrays of same length as input, NaN-padded.
    """
    n = len(closes)
    pct_k = np.full(n, np.nan)
    pct_d = np.full(n, np.nan)

    if n < k_period:
        return pct_k, pct_d

    for i in range(k_period - 1, n):
        window_high = np.max(highs[i - k_period + 1:i + 1])
        window_low = np.min(lows[i - k_period + 1:i + 1])
        range_hl = window_high - window_low
        if range_hl == 0:
            pct_k[i] = 50.0  # midpoint when no range
        else:
            pct_k[i] = (closes[i] - window_low) / range_hl * 100.0

    # %D = SMA of valid %K values. Manual rolling mean to handle NaN prefix.
    start = k_period - 1  # first valid %K index
    for i in range(start + d_period - 1, n):
        pct_d[i] = np.mean(pct_k[i - d_period + 1:i + 1])

    return pct_k, pct_d


class StochasticModule(BaseModule):
    """Stochastic Oscillator (14, 3).

    Indicators:
    - stoch_14_3: %K in value, %D in value_secondary
    """

    K_PERIOD = 14
    D_PERIOD = 3

    @property
    def module_name(self) -> str:
        return "stochastic"

    @property
    def indicators_provided(self) -> list[str]:
        return [f"stoch_{self.K_PERIOD}_{self.D_PERIOD}"]

    @property
    def min_candles(self) -> int:
        return self.K_PERIOD + self.D_PERIOD - 1

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        pct_k, pct_d = _stochastic(
            highs, lows, closes, self.K_PERIOD, self.D_PERIOD,
        )
        outputs: list[IndicatorOutput] = []
        name = f"stoch_{self.K_PERIOD}_{self.D_PERIOD}"

        for i in range(len(closes)):
            if not np.isnan(pct_k[i]):
                outputs.append(IndicatorOutput(
                    name=name,
                    timestamp=int(open_times[i]),
                    value=round(float(pct_k[i]), 4),
                    value_secondary=round(float(pct_d[i]), 4) if not np.isnan(pct_d[i]) else None,
                ))

        return outputs
