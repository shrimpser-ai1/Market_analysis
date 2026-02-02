"""Analytics modules registry."""

from market_analysis.modules.base_module import BaseModule
from market_analysis.modules.bollinger import BollingerModule
from market_analysis.modules.correlation import CorrelationModule
from market_analysis.modules.macd import MACDModule
from market_analysis.modules.moving_averages import MovingAveragesModule
from market_analysis.modules.rsi import RSIModule
from market_analysis.modules.volatility import VolatilityModule

# All standard (single-symbol) modules
STANDARD_MODULES: list[BaseModule] = [
    MovingAveragesModule(),
    RSIModule(),
    MACDModule(),
    BollingerModule(),
    VolatilityModule(),
]

# Cross-symbol modules (need benchmark)
CORRELATION_MODULES: list[BaseModule] = [
    CorrelationModule(),
]

ALL_MODULES: list[BaseModule] = STANDARD_MODULES + CORRELATION_MODULES
