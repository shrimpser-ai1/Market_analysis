import os

MA_PORT = int(os.getenv("MA_PORT", "12020"))
MA_DATABASE_URL = os.getenv("MA_DATABASE_URL", "postgresql://ma:ma@localhost:5432/market_analysis")
MA_API_KEY = os.getenv("MA_API_KEY", "")
MA_LOG_LEVEL = os.getenv("MA_LOG_LEVEL", "INFO")
MA_BACKFILL_DAYS = int(os.getenv("MA_BACKFILL_DAYS", "30"))

EXCHANGES_ENABLED = os.getenv("MA_EXCHANGES", "binance,okx,gateio,bybit").split(",")

INTERVALS = os.getenv("MA_INTERVALS", "1m,5m,15m,1h,1d").split(",")

INDICATOR_INTERVALS = os.getenv("MA_INDICATOR_INTERVALS", "1h,1d").split(",")

DEFAULT_SYMBOLS = [
    "BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT",
    "DOGE/USDT", "ADA/USDT", "AVAX/USDT", "DOT/USDT", "LINK/USDT",
    "MATIC/USDT", "UNI/USDT", "ATOM/USDT", "LTC/USDT", "FIL/USDT",
    "NEAR/USDT", "APT/USDT", "ARB/USDT", "OP/USDT", "SUI/USDT",
]

SYMBOLS = os.getenv("MA_SYMBOLS", ",".join(DEFAULT_SYMBOLS)).split(",")

# Rate limits per exchange (requests per second)
RATE_LIMITS: dict[str, float] = {
    "binance": 1.5,
    "okx": 5.0,
    "gateio": 10.0,
    "bybit": 8.0,
}

# Max candles per request
BATCH_SIZES: dict[str, int] = {
    "binance": 1000,
    "okx": 300,
    "gateio": 1000,
    "bybit": 200,
}

# Interval mapping: unified → exchange-native
INTERVAL_MAP: dict[str, dict[str, str]] = {
    "binance": {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "1d": "1d"},
    "okx": {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1H", "1d": "1D"},
    "gateio": {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "1d": "1d"},
    "bybit": {"1m": "1", "5m": "5", "15m": "15", "1h": "60", "1d": "D"},
}

# Symbol format per exchange
# Unified: BTC/USDT → exchange-native
SYMBOL_FORMATS: dict[str, str] = {
    "binance": "{base}{quote}",       # BTCUSDT
    "okx": "{base}-{quote}",          # BTC-USDT
    "gateio": "{base}_{quote}",       # BTC_USDT
    "bybit": "{base}{quote}",         # BTCUSDT
}

# Exchange base URLs
BASE_URLS: dict[str, str] = {
    "binance": "https://api.binance.com",
    "okx": "https://www.okx.com",
    "gateio": "https://api.gateio.ws",
    "bybit": "https://api.bybit.com",
}
