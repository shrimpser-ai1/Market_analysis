"""VWAP module: Volume Weighted Average Price."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput


def _vwap(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
) -> np.ndarray:
    """Cumulative intraday VWAP.

    VWAP = cumsum(typical_price * volume) / cumsum(volume)
    typical_price = (high + low + close) / 3

    Resets each session. Since we don't know session boundaries for
    arbitrary intervals, we compute a rolling anchored VWAP from the
    start of the available data window (engine feeds 500 candles).
    """
    n = len(closes)
    out = np.full(n, np.nan)
    if n == 0:
        return out

    typical = (highs + lows + closes) / 3.0
    cum_tp_vol = np.cumsum(typical * volumes)
    cum_vol = np.cumsum(volumes)

    # Avoid division by zero
    mask = cum_vol > 0
    out[mask] = cum_tp_vol[mask] / cum_vol[mask]
    return out


def _vwap_bands(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    num_std: float = 2.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """VWAP with upper and lower bands (± num_std standard deviations).

    Band = VWAP ± num_std * sqrt(cumsum(volume * (typical - vwap)^2) / cumsum(volume))
    """
    n = len(closes)
    vwap = _vwap(highs, lows, closes, volumes)
    upper = np.full(n, np.nan)
    lower = np.full(n, np.nan)

    if n == 0:
        return vwap, upper, lower

    typical = (highs + lows + closes) / 3.0
    cum_vol = np.cumsum(volumes)

    # Rolling variance of typical price around VWAP, weighted by volume
    cum_var = np.cumsum(volumes * (typical - vwap) ** 2)

    mask = cum_vol > 0
    std = np.full(n, np.nan)
    std[mask] = np.sqrt(cum_var[mask] / cum_vol[mask])

    upper[mask] = vwap[mask] + num_std * std[mask]
    lower[mask] = vwap[mask] - num_std * std[mask]

    return vwap, upper, lower


class VWAPModule(BaseModule):
    """Volume Weighted Average Price with ±2σ bands.

    Indicators:
    - vwap: VWAP value
    - vwap_upper: VWAP + 2σ band (value_secondary)
    - vwap_lower: VWAP - 2σ band (value_tertiary)
    """

    NUM_STD = 2.0

    @property
    def module_name(self) -> str:
        return "vwap"

    @property
    def indicators_provided(self) -> list[str]:
        return ["vwap"]

    @property
    def min_candles(self) -> int:
        return 2

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        vwap, upper, lower = _vwap_bands(
            highs, lows, closes, volumes, self.NUM_STD,
        )
        outputs: list[IndicatorOutput] = []

        for i in range(len(closes)):
            if not np.isnan(vwap[i]):
                outputs.append(IndicatorOutput(
                    name="vwap",
                    timestamp=int(open_times[i]),
                    value=round(float(vwap[i]), 8),
                    value_secondary=round(float(upper[i]), 8) if not np.isnan(upper[i]) else None,
                    value_tertiary=round(float(lower[i]), 8) if not np.isnan(lower[i]) else None,
                ))

        return outputs
