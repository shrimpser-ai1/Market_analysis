"""MACD (Moving Average Convergence Divergence) module."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput
from market_analysis.modules.math_utils import ema as _ema


def _macd(
    closes: np.ndarray,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute MACD line, signal line, histogram.
    
    Returns three arrays of same length as input, NaN-padded.
    """
    n = len(closes)
    macd_line = np.full(n, np.nan)
    signal_line = np.full(n, np.nan)
    histogram = np.full(n, np.nan)

    ema_fast = _ema(closes, fast)
    ema_slow = _ema(closes, slow)

    # MACD line = EMA_fast - EMA_slow
    for i in range(n):
        if not np.isnan(ema_fast[i]) and not np.isnan(ema_slow[i]):
            macd_line[i] = ema_fast[i] - ema_slow[i]

    # Signal line = EMA of MACD line
    # Find first valid MACD value
    valid_start = -1
    for i in range(n):
        if not np.isnan(macd_line[i]):
            valid_start = i
            break

    if valid_start >= 0:
        valid_macd = macd_line[valid_start:]
        valid_macd_clean = valid_macd[~np.isnan(valid_macd)]
        if len(valid_macd_clean) >= signal:
            signal_ema = _ema(valid_macd_clean, signal)
            # Map back
            clean_idx = 0
            for i in range(valid_start, n):
                if not np.isnan(macd_line[i]):
                    if clean_idx < len(signal_ema) and not np.isnan(signal_ema[clean_idx]):
                        signal_line[i] = signal_ema[clean_idx]
                        histogram[i] = macd_line[i] - signal_ema[clean_idx]
                    clean_idx += 1

    return macd_line, signal_line, histogram


class MACDModule(BaseModule):
    """MACD(12, 26, 9) indicator.
    
    Stores: value=MACD line, value_secondary=signal, value_tertiary=histogram.
    """

    FAST = 12
    SLOW = 26
    SIGNAL = 9

    @property
    def module_name(self) -> str:
        return "macd"

    @property
    def indicators_provided(self) -> list[str]:
        return [f"macd_{self.FAST}_{self.SLOW}_{self.SIGNAL}"]

    @property
    def min_candles(self) -> int:
        return self.SLOW + self.SIGNAL  # 35

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        macd_line, signal_line, histogram = _macd(
            closes, self.FAST, self.SLOW, self.SIGNAL
        )
        outputs: list[IndicatorOutput] = []
        name = f"macd_{self.FAST}_{self.SLOW}_{self.SIGNAL}"

        for i in range(len(closes)):
            if not np.isnan(macd_line[i]):
                outputs.append(IndicatorOutput(
                    name=name,
                    timestamp=int(open_times[i]),
                    value=round(macd_line[i], 8),
                    value_secondary=round(signal_line[i], 8) if not np.isnan(signal_line[i]) else None,
                    value_tertiary=round(histogram[i], 8) if not np.isnan(histogram[i]) else None,
                ))

        return outputs
