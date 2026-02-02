"""Moving averages module: SMA and EMA."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput
from market_analysis.modules.math_utils import sma as _sma, ema as _ema


class MovingAveragesModule(BaseModule):
    """SMA and EMA for periods 7, 20, 50, 200."""

    PERIODS = [7, 20, 50, 200]

    @property
    def module_name(self) -> str:
        return "moving_averages"

    @property
    def indicators_provided(self) -> list[str]:
        result = []
        for p in self.PERIODS:
            result.append(f"sma_{p}")
            result.append(f"ema_{p}")
        return result

    @property
    def min_candles(self) -> int:
        return max(self.PERIODS)  # 200

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        outputs: list[IndicatorOutput] = []

        for period in self.PERIODS:
            sma = _sma(closes, period)
            ema = _ema(closes, period)

            for i in range(len(closes)):
                if not np.isnan(sma[i]):
                    outputs.append(IndicatorOutput(
                        name=f"sma_{period}",
                        timestamp=int(open_times[i]),
                        value=round(sma[i], 8),
                    ))
                if not np.isnan(ema[i]):
                    outputs.append(IndicatorOutput(
                        name=f"ema_{period}",
                        timestamp=int(open_times[i]),
                        value=round(ema[i], 8),
                    ))

        return outputs
