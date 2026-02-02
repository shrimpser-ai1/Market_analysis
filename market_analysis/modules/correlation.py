"""Correlation module: rolling Pearson correlation vs BTC."""

import logging

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput

logger = logging.getLogger(__name__)


def _rolling_correlation(
    x: np.ndarray,
    y: np.ndarray,
    period: int = 30,
) -> np.ndarray:
    """Rolling Pearson correlation between x and y returns.
    
    Returns (timestamps_mask, correlations) — correlations array of same length,
    NaN-padded.
    """
    n = len(x)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out

    # Log returns
    x_ret = np.log(x[1:] / x[:-1])
    y_ret = np.log(y[1:] / y[:-1])

    for i in range(period, len(x_ret)):
        wx = x_ret[i - period + 1:i + 1]
        wy = y_ret[i - period + 1:i + 1]

        # Pearson correlation
        mx = np.mean(wx)
        my = np.mean(wy)
        sx = np.std(wx)
        sy = np.std(wy)

        if sx == 0 or sy == 0:
            out[i + 1] = 0.0
        else:
            cov = np.mean((wx - mx) * (wy - my))
            out[i + 1] = cov / (sx * sy)

    return out


class CorrelationModule(BaseModule):
    """Rolling 30-day Pearson correlation vs BTC.
    
    This module has a special compute_correlation method used by the engine
    for cross-symbol analysis. The standard compute() is not used.
    """

    PERIOD = 30

    @property
    def module_name(self) -> str:
        return "correlation"

    @property
    def indicators_provided(self) -> list[str]:
        return [f"corr_btc_{self.PERIOD}"]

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
        # Correlation requires two series — use compute_correlation() via run_correlation_module()
        logger.debug("CorrelationModule.compute() called — use compute_correlation() instead")
        return []

    def compute_correlation(
        self,
        open_times: np.ndarray,
        benchmark_closes: np.ndarray,
        symbol_closes: np.ndarray,
    ) -> list[IndicatorOutput]:
        """Compute rolling correlation between benchmark and symbol."""
        corr = _rolling_correlation(benchmark_closes, symbol_closes, self.PERIOD)
        outputs: list[IndicatorOutput] = []
        name = f"corr_btc_{self.PERIOD}"

        for i in range(len(open_times)):
            if not np.isnan(corr[i]):
                outputs.append(IndicatorOutput(
                    name=name,
                    timestamp=int(open_times[i]),
                    value=round(float(corr[i]), 6),
                ))

        return outputs
