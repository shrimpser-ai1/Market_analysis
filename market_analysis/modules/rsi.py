"""RSI (Relative Strength Index) module."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput


def _rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder's RSI. Returns array of same length, NaN-padded."""
    out = np.full(len(closes), np.nan)
    if len(closes) < period + 1:
        return out

    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    # First average: simple mean over first `period` changes
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    if avg_loss == 0:
        out[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        out[period] = 100.0 - (100.0 / (1.0 + rs))

    # Wilder's smoothing
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

        if avg_loss == 0:
            out[i + 1] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i + 1] = 100.0 - (100.0 / (1.0 + rs))

    return out


class RSIModule(BaseModule):
    """RSI(14) indicator."""

    PERIOD = 14

    @property
    def module_name(self) -> str:
        return "rsi"

    @property
    def indicators_provided(self) -> list[str]:
        return [f"rsi_{self.PERIOD}"]

    @property
    def min_candles(self) -> int:
        return self.PERIOD + 1

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        rsi_values = _rsi(closes, self.PERIOD)
        outputs: list[IndicatorOutput] = []

        for i in range(len(closes)):
            if not np.isnan(rsi_values[i]):
                outputs.append(IndicatorOutput(
                    name=f"rsi_{self.PERIOD}",
                    timestamp=int(open_times[i]),
                    value=round(rsi_values[i], 4),
                ))

        return outputs
