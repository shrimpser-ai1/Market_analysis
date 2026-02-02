"""ADX module: Average Directional Index."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput


def _adx(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    period: int = 14,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Average Directional Index with +DI and -DI.

    Steps:
    1. True Range, +DM, -DM per bar
    2. Wilder-smooth TR, +DM, -DM over `period`
    3. +DI = smoothed(+DM) / smoothed(TR) * 100
    4. -DI = smoothed(-DM) / smoothed(TR) * 100
    5. DX = |+DI - -DI| / (+DI + -DI) * 100
    6. ADX = Wilder-smooth(DX) over `period`

    Returns (adx, plus_di, minus_di) arrays, NaN-padded.
    """
    n = len(closes)
    adx_out = np.full(n, np.nan)
    pdi_out = np.full(n, np.nan)
    mdi_out = np.full(n, np.nan)

    if n < 2 * period + 1:
        return adx_out, pdi_out, mdi_out

    # Step 1: TR, +DM, -DM
    tr = np.empty(n)
    plus_dm = np.empty(n)
    minus_dm = np.empty(n)

    tr[0] = highs[0] - lows[0]
    plus_dm[0] = 0.0
    minus_dm[0] = 0.0

    for i in range(1, n):
        hl = highs[i] - lows[i]
        hc = abs(highs[i] - closes[i - 1])
        lc = abs(lows[i] - closes[i - 1])
        tr[i] = max(hl, hc, lc)

        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]

        plus_dm[i] = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dm[i] = down_move if (down_move > up_move and down_move > 0) else 0.0

    # Step 2: Wilder smoothing of TR, +DM, -DM (first value = sum of first `period`)
    smooth_tr = np.empty(n)
    smooth_pdm = np.empty(n)
    smooth_mdm = np.empty(n)
    smooth_tr[:] = np.nan
    smooth_pdm[:] = np.nan
    smooth_mdm[:] = np.nan

    smooth_tr[period] = np.sum(tr[1:period + 1])
    smooth_pdm[period] = np.sum(plus_dm[1:period + 1])
    smooth_mdm[period] = np.sum(minus_dm[1:period + 1])

    for i in range(period + 1, n):
        smooth_tr[i] = smooth_tr[i - 1] - smooth_tr[i - 1] / period + tr[i]
        smooth_pdm[i] = smooth_pdm[i - 1] - smooth_pdm[i - 1] / period + plus_dm[i]
        smooth_mdm[i] = smooth_mdm[i - 1] - smooth_mdm[i - 1] / period + minus_dm[i]

    # Step 3-4: +DI, -DI
    dx = np.full(n, np.nan)
    for i in range(period, n):
        if np.isnan(smooth_tr[i]) or smooth_tr[i] == 0:
            continue
        pdi = smooth_pdm[i] / smooth_tr[i] * 100.0
        mdi = smooth_mdm[i] / smooth_tr[i] * 100.0
        pdi_out[i] = round(pdi, 4)
        mdi_out[i] = round(mdi, 4)

        # Step 5: DX
        di_sum = pdi + mdi
        if di_sum == 0:
            dx[i] = 0.0
        else:
            dx[i] = abs(pdi - mdi) / di_sum * 100.0

    # Step 6: ADX = Wilder-smooth of DX, starting at index 2*period
    first_adx_idx = 2 * period
    if first_adx_idx < n:
        # First ADX = mean of first `period` DX values
        dx_slice = dx[period:first_adx_idx + 1]
        valid_dx = dx_slice[~np.isnan(dx_slice)]
        if len(valid_dx) > 0:
            adx_out[first_adx_idx] = np.mean(valid_dx)

        for i in range(first_adx_idx + 1, n):
            if np.isnan(adx_out[i - 1]) or np.isnan(dx[i]):
                continue
            adx_out[i] = (adx_out[i - 1] * (period - 1) + dx[i]) / period

    return adx_out, pdi_out, mdi_out


class ADXModule(BaseModule):
    """Average Directional Index (14).

    Indicators:
    - adx_14: ADX value, +DI in value_secondary, -DI in value_tertiary
    """

    PERIOD = 14

    @property
    def module_name(self) -> str:
        return "adx"

    @property
    def indicators_provided(self) -> list[str]:
        return [f"adx_{self.PERIOD}"]

    @property
    def min_candles(self) -> int:
        return 2 * self.PERIOD + 1

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        adx, plus_di, minus_di = _adx(highs, lows, closes, self.PERIOD)
        outputs: list[IndicatorOutput] = []
        name = f"adx_{self.PERIOD}"

        for i in range(len(closes)):
            if not np.isnan(adx[i]):
                outputs.append(IndicatorOutput(
                    name=name,
                    timestamp=int(open_times[i]),
                    value=round(float(adx[i]), 4),
                    value_secondary=round(float(plus_di[i]), 4) if not np.isnan(plus_di[i]) else None,
                    value_tertiary=round(float(minus_di[i]), 4) if not np.isnan(minus_di[i]) else None,
                ))

        return outputs
