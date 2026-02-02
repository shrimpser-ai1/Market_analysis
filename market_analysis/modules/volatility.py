"""Volatility module: ATR and Historical Volatility."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput


def _atr(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    period: int = 14,
) -> np.ndarray:
    """Average True Range (Wilder's smoothing)."""
    n = len(highs)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out

    # True Range
    tr = np.empty(n)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        hl = highs[i] - lows[i]
        hc = abs(highs[i] - closes[i - 1])
        lc = abs(lows[i] - closes[i - 1])
        tr[i] = max(hl, hc, lc)

    # First ATR = simple mean of first `period` TRs
    out[period] = np.mean(tr[1:period + 1])

    # Wilder's smoothing
    for i in range(period + 1, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period

    return out


def _historical_volatility(
    closes: np.ndarray,
    period: int = 30,
    annualize: int = 365,
) -> np.ndarray:
    """Annualized historical volatility from log returns."""
    n = len(closes)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out

    # Log returns
    log_returns = np.log(closes[1:] / closes[:-1])

    for i in range(period, len(log_returns)):
        window = log_returns[i - period + 1:i + 1]
        std = np.std(window, ddof=1)
        out[i + 1] = std * np.sqrt(annualize) * 100  # as percentage
    return out


class VolatilityModule(BaseModule):
    """ATR(14) and Historical Volatility (30d annualized)."""

    ATR_PERIOD = 14
    HVOL_PERIOD = 30

    @property
    def module_name(self) -> str:
        return "volatility"

    @property
    def indicators_provided(self) -> list[str]:
        return [
            f"atr_{self.ATR_PERIOD}",
            f"hvol_{self.HVOL_PERIOD}",
        ]

    @property
    def min_candles(self) -> int:
        return max(self.ATR_PERIOD + 1, self.HVOL_PERIOD + 1)

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        atr_values = _atr(highs, lows, closes, self.ATR_PERIOD)
        hvol_values = _historical_volatility(closes, self.HVOL_PERIOD)
        outputs: list[IndicatorOutput] = []

        for i in range(len(closes)):
            if not np.isnan(atr_values[i]):
                outputs.append(IndicatorOutput(
                    name=f"atr_{self.ATR_PERIOD}",
                    timestamp=int(open_times[i]),
                    value=round(atr_values[i], 8),
                ))
            if not np.isnan(hvol_values[i]):
                outputs.append(IndicatorOutput(
                    name=f"hvol_{self.HVOL_PERIOD}",
                    timestamp=int(open_times[i]),
                    value=round(hvol_values[i], 4),
                ))

        return outputs
