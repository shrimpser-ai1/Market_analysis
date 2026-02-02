# Market Analysis -- OHLCV Collection & Technical Indicators

A self-contained crypto analytics microservice that collects OHLCV candlestick data from four major exchanges, computes technical indicators, and exposes everything through a FastAPI REST API. Runs as a single Docker container with built-in scheduling.

Tracks 20 trading pairs across 4 exchanges at 5 time intervals. Computes SMA, EMA, RSI, MACD, Bollinger Bands, ATR, Historical Volatility, and rolling BTC correlation.

## Architecture

```
Exchange REST APIs
  Binance ──┐
  OKX ──────┤  aiohttp + AsyncRateLimiter
  Gate.io ──┤  (per-exchange rate limiting, retry with backoff)
  Bybit ────┘
       │
       ▼
  BaseOHLCVCollector (ABC)
  ├── BinanceCollector      normalize_symbol / normalize_interval
  ├── OKXCollector          parse exchange-specific JSON format
  ├── GateIOCollector       convert timestamps (sec ↔ ms)
  └── BybitCollector        reverse newest-first responses
       │
       ▼
  SQLite Database (WAL mode)
  ├── ohlcv_candles         OHLCV data (INSERT OR REPLACE, batch 500)
  ├── collection_state      progress tracking per series
  ├── indicators            computed technical indicators
  ├── composite_indicators  cross-symbol indicators (correlation)
  └── module_registry       pluggable module catalog
       │
       ▼
  Analytics Engine
  ├── MovingAveragesModule  SMA/EMA (7, 20, 50, 200)
  ├── RSIModule             RSI(14) with Wilder's smoothing
  ├── MACDModule            MACD(12, 26, 9)
  ├── BollingerModule       BB(20, 2σ) + width + %B
  ├── VolatilityModule      ATR(14) + HVol(30)
  └── CorrelationModule     Rolling 30d Pearson vs BTC
       │
       ▼
  FastAPI REST API (port 12020)
  └── X-API-Key auth (optional)

  APScheduler (BackgroundScheduler)
  ├── Collection: every minute per exchange (staggered)
  ├── Indicators: every 5 minutes (MA, RSI, MACD, BB, Vol)
  ├── Correlations: every 15 minutes (vs BTC)
  └── DB optimize: daily 03:00 UTC
```

## Supported Exchanges

| Exchange | Rate Limit | Batch Size | Symbol Format | Notes |
|----------|-----------|------------|---------------|-------|
| Binance  | 1.5 req/s | 1000       | `BTCUSDT`     | Oldest-first |
| OKX      | 5.0 req/s | 300        | `BTC-USDT`    | Newest-first, `code:"0"` envelope |
| Gate.io  | 10.0 req/s | 1000      | `BTC_USDT`    | Timestamps in seconds |
| Bybit    | 8.0 req/s | 200        | `BTCUSDT`     | Newest-first, numeric intervals |

All collectors inherit from `BaseOHLCVCollector` which provides rate limiting, retry logic (3 attempts, exponential backoff), and symbol/interval normalization.

## Technical Indicators

| Module | Indicators | Description |
|--------|-----------|-------------|
| Moving Averages | `sma_7`, `sma_20`, `sma_50`, `sma_200`, `ema_7`, `ema_20`, `ema_50`, `ema_200` | Simple and Exponential Moving Averages |
| RSI | `rsi_14` | Relative Strength Index (Wilder's smoothing) |
| MACD | `macd_12_26_9` | MACD line + signal + histogram |
| Bollinger | `bb_20_2`, `bb_width_20`, `bb_pctb_20` | Bands (middle/upper/lower), width, %B |
| Volatility | `atr_14`, `hvol_30` | Average True Range + annualized Historical Volatility |
| Correlation | `corr_btc_30` | Rolling 30-day Pearson correlation vs BTC (log returns) |

Indicators are computed from the latest 500 candles. MACD stores value/signal/histogram in `value`/`value_secondary`/`value_tertiary`. Bollinger stores middle/upper/lower similarly. Correlation is stored in `composite_indicators` table (symbol_a vs symbol_b).

## Data Collected

**Symbols (20 default):**
```
BTC/USDT  ETH/USDT  SOL/USDT  BNB/USDT  XRP/USDT
DOGE/USDT ADA/USDT  AVAX/USDT DOT/USDT  LINK/USDT
MATIC/USDT UNI/USDT ATOM/USDT LTC/USDT  FIL/USDT
NEAR/USDT APT/USDT  ARB/USDT  OP/USDT   SUI/USDT
```

**Intervals:** `1m`, `5m`, `15m`, `1h`, `1d`

## API Endpoints

**Base URL:** `http://localhost:12020`
**Auth:** `X-API-Key` header (optional, set via `MA_API_KEY` env var)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check with uptime and DB row counts |
| GET | `/status` | Collection state for all series |
| GET | `/ohlcv/{symbol}` | OHLCV candles (requires `start` and `end` unix ms) |
| GET | `/ohlcv/{symbol}/latest` | Latest N candles (default 100, max 5000) |
| GET | `/indicators/{symbol}` | All indicators for a symbol |
| GET | `/indicators/{symbol}/{indicator_name}` | Specific indicator by name |
| GET | `/indicators/available` | List registered indicator modules |

All endpoints return `ApiResponse` envelope: `{ "status": "ok", "data": [...], "meta": {...} }`

**Example:**
```bash
# Latest BTC candles
curl "http://localhost:12020/ohlcv/BTC%2FUSDT/latest?interval=1h&limit=100"

# RSI for ETH
curl "http://localhost:12020/indicators/ETH%2FUSDT/rsi_14?interval=1h"

# All indicators for SOL
curl "http://localhost:12020/indicators/SOL%2FUSDT?interval=1h&limit=500"
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `MA_PORT` | `12020` | API server port |
| `MA_DB_PATH` | `data/market_analysis.db` | SQLite database path |
| `MA_API_KEY` | *(empty)* | API key for auth (disabled if empty) |
| `MA_EXCHANGES` | `binance,okx,gateio,bybit` | Enabled exchanges |
| `MA_SYMBOLS` | 20 pairs | Trading pairs |
| `MA_INTERVALS` | `1m,5m,15m,1h,1d` | Candle intervals |
| `MA_BACKFILL_DAYS` | `30` | Initial backfill depth |
| `MA_LOG_LEVEL` | `INFO` | Logging level |

## Quick Start

### Docker (recommended)

```bash
docker compose up -d
curl http://localhost:12020/health
docker compose logs -f market-analysis
```

### Local development

```bash
pip install -r requirements.txt
python -m market_analysis.main

# With custom config
MA_PORT=12020 MA_LOG_LEVEL=DEBUG python -m market_analysis.main
```

## Scripts

```bash
# Backfill last 30 days
python -m scripts.backfill --all --days 30

# Full history from exchange launch dates
python -m scripts.full_history --exchange binance --symbol BTC/USDT --interval 1d

# Find gaps in collected data
python -m scripts.gap_detector --all
```

## Database Schema

SQLite with WAL mode, `busy_timeout=5000`. Tables created automatically on first run.

| Table | Purpose | Unique Constraint |
|-------|---------|-------------------|
| `ohlcv_candles` | Candlestick data | `(exchange, symbol, interval, open_time)` |
| `collection_state` | Collection progress | `(exchange, symbol, interval)` |
| `indicators` | Single-symbol indicators | `(indicator_name, symbol, interval, timestamp)` |
| `composite_indicators` | Cross-symbol indicators | `(indicator_name, symbol_a, symbol_b, interval, timestamp)` |
| `module_registry` | Module catalog | `(module_name)` |

## Testing

```bash
# Run all 164 tests
python -m pytest tests/ -v

# By category
python -m pytest tests/test_database.py -v          # 15 tests: CRUD, upsert, queries
python -m pytest tests/test_collectors.py -v         # 20 tests: normalization, parsing
python -m pytest tests/test_api.py -v                # 12 tests: endpoints, auth
python -m pytest tests/test_modules.py -v            # 19 tests: indicator math basics
python -m pytest tests/test_indicators_comprehensive.py -v  # 72 tests: formulas, edge cases
python -m pytest tests/test_engine.py -v             # 26 tests: engine integration
```

All tests use temporary SQLite databases and mocked HTTP. No network access required.

## Project Structure

```
Market_analysis/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── README.md
├── PRD.md
├── market_analysis/
│   ├── __init__.py
│   ├── config.py               # Env vars, exchange configs, rate limits
│   ├── main.py                 # Entry point: FastAPI + APScheduler lifespan
│   ├── api.py                  # FastAPI router (7 endpoints)
│   ├── scheduler.py            # APScheduler: collection + indicators + correlations
│   ├── core/
│   │   ├── base_collector.py   # ABC: rate limiting, retry, normalization
│   │   ├── models.py           # SQLAlchemy 2.0 ORM (5 tables)
│   │   ├── database.py         # Repository: upsert, query, count (WAL)
│   │   ├── rate_limiter.py     # Async token-bucket rate limiter
│   │   └── types.py            # Dataclasses: OHLCVCandle, IndicatorResult
│   ├── collectors/
│   │   ├── binance.py
│   │   ├── okx.py
│   │   ├── gateio.py
│   │   └── bybit.py
│   └── modules/
│       ├── __init__.py         # Module registry (STANDARD + CORRELATION)
│       ├── base_module.py      # BaseModule ABC, IndicatorOutput
│       ├── math_utils.py       # Shared SMA/EMA functions
│       ├── engine.py           # Compute orchestration + DB persistence
│       ├── moving_averages.py  # SMA/EMA (7, 20, 50, 200)
│       ├── rsi.py              # RSI(14) Wilder's
│       ├── macd.py             # MACD(12, 26, 9)
│       ├── bollinger.py        # BB(20, 2σ)
│       ├── volatility.py       # ATR(14) + HVol(30)
│       └── correlation.py      # Rolling correlation vs BTC
├── scripts/
│   ├── backfill.py             # Historical backfill (N days)
│   ├── full_history.py         # Full history from exchange launch
│   └── gap_detector.py         # Find missing candles
├── data/
│   └── market_analysis.db      # SQLite (Docker volume mount)
└── tests/
    ├── test_api.py             # API endpoint tests
    ├── test_collectors.py      # Collector tests
    ├── test_database.py        # Repository tests
    ├── test_modules.py         # Basic indicator tests
    ├── test_indicators_comprehensive.py  # Full indicator verification
    └── test_engine.py          # Engine integration tests
```
