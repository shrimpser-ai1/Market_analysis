"""Base class for analytics modules."""

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass
class IndicatorOutput:
    """Single indicator value produced by a module."""
    name: str            # e.g. "sma_20", "rsi_14"
    timestamp: int       # open_time of the candle this value corresponds to
    value: float
    value_secondary: float | None = None   # e.g. MACD signal
    value_tertiary: float | None = None    # e.g. MACD histogram


class BaseModule(ABC):
    """Abstract base for analytics modules.
    
    Each module receives numpy arrays of OHLCV data and returns
    a list of IndicatorOutput. Modules are stateless — they compute
    from the full array each time (incremental optimization is future work).
    """

    @property
    @abstractmethod
    def module_name(self) -> str:
        """Unique module identifier, e.g. 'moving_averages'."""
        ...

    @property
    @abstractmethod
    def indicators_provided(self) -> list[str]:
        """List of indicator names this module produces."""
        ...

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def min_candles(self) -> int:
        """Minimum number of candles needed to produce any output."""
        return 1

    @abstractmethod
    def compute(
        self,
        open_times: np.ndarray,    # int64, unix ms
        opens: np.ndarray,         # float64
        highs: np.ndarray,         # float64
        lows: np.ndarray,          # float64
        closes: np.ndarray,        # float64
        volumes: np.ndarray,       # float64
    ) -> list[IndicatorOutput]:
        """Compute all indicators from OHLCV arrays.
        
        Arrays are sorted by open_time ascending and have equal length.
        Returns IndicatorOutput list (may contain multiple indicator names).
        """
        ...
