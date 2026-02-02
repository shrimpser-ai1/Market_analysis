"""Bollinger Bands module."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput
from market_analysis.modules.math_utils import sma as _sma


def _rolling_std(data: np.ndarray, period: int) -> np.ndarray:
    """Rolling standard deviation (population)."""
    out = np.full(len(data), np.nan)
    if len(data) < period:
        return out
    for i in range(period - 1, len(data)):
        window = data[i - period + 1:i + 1]
        out[i] = np.std(window)
    return out


class BollingerModule(BaseModule):
    """Bollinger Bands (20, 2σ).
    
    Stores: value=middle (SMA20), value_secondary=upper, value_tertiary=lower.
    Also produces bb_width and bb_pctb as separate indicators.
    """

    PERIOD = 20
    NUM_STD = 2.0

    @property
    def module_name(self) -> str:
        return "bollinger"

    @property
    def indicators_provided(self) -> list[str]:
        return [
            f"bb_{self.PERIOD}_{self.NUM_STD:.0f}",
            f"bb_width_{self.PERIOD}",
            f"bb_pctb_{self.PERIOD}",
        ]

    @property
    def min_candles(self) -> int:
        return self.PERIOD

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        sma = _sma(closes, self.PERIOD)
        std = _rolling_std(closes, self.PERIOD)
        outputs: list[IndicatorOutput] = []

        band_name = f"bb_{self.PERIOD}_{self.NUM_STD:.0f}"
        width_name = f"bb_width_{self.PERIOD}"
        pctb_name = f"bb_pctb_{self.PERIOD}"

        for i in range(len(closes)):
            if np.isnan(sma[i]) or np.isnan(std[i]):
                continue

            middle = sma[i]
            upper = middle + self.NUM_STD * std[i]
            lower = middle - self.NUM_STD * std[i]

            # BB bands: value=middle, secondary=upper, tertiary=lower
            outputs.append(IndicatorOutput(
                name=band_name,
                timestamp=int(open_times[i]),
                value=round(middle, 8),
                value_secondary=round(upper, 8),
                value_tertiary=round(lower, 8),
            ))

            # BB width: (upper - lower) / middle
            if middle != 0:
                width = (upper - lower) / middle
                outputs.append(IndicatorOutput(
                    name=width_name,
                    timestamp=int(open_times[i]),
                    value=round(width, 8),
                ))

            # %B: (close - lower) / (upper - lower)
            band_range = upper - lower
            if band_range != 0:
                pctb = (closes[i] - lower) / band_range
                outputs.append(IndicatorOutput(
                    name=pctb_name,
                    timestamp=int(open_times[i]),
                    value=round(pctb, 8),
                ))

        return outputs
