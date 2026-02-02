"""Shared mathematical utilities for indicator modules."""

import numpy as np


def sma(data: np.ndarray, period: int) -> np.ndarray:
    """Simple Moving Average. Returns array of same length, NaN-padded."""
    out = np.full(len(data), np.nan)
    if len(data) < period:
        return out
    cumsum = np.cumsum(data)
    cumsum[period:] = cumsum[period:] - cumsum[:-period]
    out[period - 1:] = cumsum[period - 1:] / period
    return out


def ema(data: np.ndarray, period: int) -> np.ndarray:
    """Exponential Moving Average with SMA seed. Returns array of same length, NaN-padded."""
    out = np.full(len(data), np.nan)
    if len(data) < period:
        return out
    alpha = 2.0 / (period + 1)
    out[period - 1] = np.mean(data[:period])
    for i in range(period, len(data)):
        out[i] = alpha * data[i] + (1 - alpha) * out[i - 1]
    return out
