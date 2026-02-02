# Market Analysis -- OHLCV Collection Service

A self-contained crypto analytics microservice that collects OHLCV (Open-High-Low-Close-Volume) candlestick data from four major exchanges, stores it in SQLite, and exposes the data through a FastAPI REST API. Designed to run as a single Docker container with built-in scheduling for continuous data collection.

The service currently tracks 20 trading pairs across 4 exchanges at 4 time intervals (320 series), producing approximately 591K candle rows per day at full resolution.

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
  FastAPI REST API (port 12020)
  └── X-API-Key auth (optional)

  APScheduler (BackgroundScheduler)
  └── cron jobs: collection every minute (staggered), DB optimize daily
```

Data flows top-down: exchanges are polled every minute per exchange (staggered by 10 seconds), candles are upserted into SQLite, and the API serves them on demand.

## Supported Exchanges

| Exchange | Rate Limit | Batch Size | API Endpoint | Symbol Format | Notes |
|----------|-----------|------------|--------------|---------------|-------|
| Binance  | 1.5 req/s | 1000       | `/api/v3/klines` | `BTCUSDT` | Returns list-of-lists, oldest-first |
| OKX      | 5.0 req/s | 300        | `/api/v5/market/candles` | `BTC-USDT` | Returns newest-first, `code:"0"` envelope |
| Gate.io  | 10.0 req/s | 1000      | `/api/v4/spot/candlesticks` | `BTC_USDT` | Timestamps in seconds (not ms) |
| Bybit    | 8.0 req/s | 200        | `/v5/market/kline` | `BTCUSDT` | Returns newest-first, intervals are numeric (`60` for 1h) |

All collectors inherit from `BaseOHLCVCollector` which provides rate limiting, retry logic (3 attempts, exponential backoff), and symbol/interval normalization.

## Data Collected

**Symbols (20 default):**
```
BTC/USDT  ETH/USDT  SOL/USDT  BNB/USDT  XRP/USDT
DOGE/USDT ADA/USDT  AVAX/USDT DOT/USDT  LINK/USDT
MATIC/USDT UNI/USDT ATOM/USDT LTC/USDT  FIL/USDT
NEAR/USDT APT/USDT  ARB/USDT  OP/USDT   SUI/USDT
```

**Intervals:** `1m`, `5m`, `15m`, `1h`, `1d`

**Volume estimates:**

| Interval | Candles/day/symbol | 320 series/day | 30 days |
|----------|--------------------|----------------|---------|
| 1m       | 1,440              | 460,800        | 13.8M   |
| 5m       | 288                | 92,160         | 2.8M    |
| 15m      | 96                 | 30,720         | 921K    |
| 1h       | 24                 | 7,680          | 230K    |
| **Total** | **1,848**         | **591,360**    | **17.7M** |

Estimated DB size: 3-5 GB after 30 days (with indexes).

## API Endpoints

**Base URL:** `http://localhost:12020`
**Auth:** `X-API-Key` header (optional, set via `MA_API_KEY` env var)

All endpoints return the `ApiResponse` envelope:
```json
{
  "status": "ok",
  "data": [ ... ],
  "meta": { "symbol": "BTC/USDT", "interval": "1h", "count": 100 }
}
```

| Method | Path | Query Params | Description |
|--------|------|-------------|-------------|
| GET | `/health` | -- | Health check with uptime and DB row counts |
| GET | `/status` | -- | Collection state for all exchange/symbol/interval series |
| GET | `/ohlcv/{symbol}` | `interval` (1h), `start` (required, unix ms), `end` (required, unix ms), `exchange`, `limit` (1000), `offset` (0) | OHLCV candles with time range filter |
| GET | `/ohlcv/{symbol}/latest` | `interval` (1h), `limit` (100, max 5000), `exchange` | Latest N candles in chronological order |
| GET | `/indicators/{symbol}` | `interval` (1h), `start`, `end`, `limit` (1000) | All indicators for a symbol |
| GET | `/indicators/{symbol}/{indicator_name}` | `interval` (1h), `start`, `end`, `limit` (1000) | Specific indicator by name |
| GET | `/indicators/available` | -- | List registered indicator modules |

**Example request:**
```bash
curl "http://localhost:12020/ohlcv/BTC%2FUSDT?interval=1h&start=1700000000000&end=1700100000000"
```

**Example response:**
```json
{
  "status": "ok",
  "data": [
    {
      "exchange": "binance",
      "symbol": "BTC/USDT",
      "interval": "1h",
      "open_time": 1700000000000,
      "close_time": 1700003600000,
      "open": 45000.0,
      "high": 45450.0,
      "low": 44550.0,
      "close": 45225.0,
      "volume": 100.5,
      "quote_volume": 4525000.0,
      "trades_count": 5000,
      "is_closed": true,
      "collected_at": "2024-11-15T00:00:00+00:00"
    }
  ],
  "meta": { "symbol": "BTC/USDT", "interval": "1h", "count": 1 }
}
```

## Configuration

All settings via environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `MA_PORT` | `12020` | API server port |
| `MA_DB_PATH` | `data/market_analysis.db` | SQLite database file path |
| `MA_API_KEY` | *(empty -- auth disabled)* | API key for `X-API-Key` header |
| `MA_EXCHANGES` | `binance,okx,gateio,bybit` | Comma-separated enabled exchanges |
| `MA_SYMBOLS` | `BTC/USDT,ETH/USDT,...` (20) | Comma-separated trading pairs |
| `MA_INTERVALS` | `1m,5m,15m,1h` | Comma-separated candle intervals |
| `MA_BACKFILL_DAYS` | `30` | Initial backfill depth in days |
| `MA_LOG_LEVEL` | `INFO` | Logging level (DEBUG, INFO, WARNING, ERROR) |

## Quick Start

### Docker (recommended)

```bash
docker compose up -d

# Check health
curl http://localhost:12020/health

# View logs
docker compose logs -f market-analysis
```

### Local development

```bash
pip install -r requirements.txt

# Start API + scheduler
python -m market_analysis.main

# Or with custom config
MA_PORT=12020 MA_LOG_LEVEL=DEBUG python -m market_analysis.main
```

## Scripts

### backfill.py -- Historical data backfill

```bash
# Single series
python -m scripts.backfill --exchange binance --symbol BTC/USDT --interval 1h --days 30

# All enabled exchanges/symbols/intervals
python -m scripts.backfill --all --days 30
```

Fetches candles from `now - days` to `now` in batches. Updates `collection_state` on completion.

### full_history.py -- Complete history from exchange launch

```bash
# Single series from exchange origin date
python -m scripts.full_history --exchange binance --symbol BTC/USDT --interval 1d

# All intervals for one pair
python -m scripts.full_history --exchange binance --symbol BTC/USDT --all-intervals

# Everything (all exchanges x symbols x intervals)
python -m scripts.full_history --all
```

Resumes from `collection_state.newest_candle_time` if a previous run exists. Uses hardcoded exchange launch dates (e.g., Binance from 2017-07-01).

### gap_detector.py -- Find missing candles

```bash
# Single series
python -m scripts.gap_detector --symbol BTC/USDT --interval 1h
python -m scripts.gap_detector --symbol BTC/USDT --interval 1h --exchange binance

# All series
python -m scripts.gap_detector --all
```

Compares consecutive candle timestamps against the expected interval. Reports gaps with start/end times and estimated missing candle counts.

## Database Schema

SQLite with WAL mode enabled, `busy_timeout=5000`. Tables created automatically on first run.

| Table | Purpose | Unique Constraint |
|-------|---------|-------------------|
| `ohlcv_candles` | OHLCV candlestick data | `(exchange, symbol, interval, open_time)` |
| `collection_state` | Collection progress per series | `(exchange, symbol, interval)` |
| `indicators` | Computed indicator values (SMA, RSI, etc.) | `(indicator_name, symbol, interval, timestamp)` |
| `composite_indicators` | Cross-symbol indicators (correlation) | `(indicator_name, symbol_a, symbol_b, interval, timestamp)` |
| `module_registry` | Registered analytics module catalog | `(module_name)` |

Indexes on `(symbol, interval, open_time)` and `(exchange, symbol, interval, open_time)` for fast candle lookups. Daily `VACUUM + ANALYZE` at 03:00 UTC.

## Testing

```bash
# Run all tests
python -m pytest tests/ -v

# Run specific test file
python -m pytest tests/test_database.py -v
python -m pytest tests/test_collectors.py -v
python -m pytest tests/test_api.py -v
```

**Test suite overview (3 files, ~27 tests):**

| File | Tests | Scope |
|------|-------|-------|
| `test_database.py` | 12 | CRUD operations: upsert, dedup, time-range queries, latest candles, collection state, row counts |
| `test_collectors.py` | 17 | Symbol/interval normalization (all 4 exchanges), response parsing with mocked HTTP, empty response handling |
| `test_api.py` | 13 | Endpoint validation: /health, /status, /ohlcv, /ohlcv/latest (status codes, response shapes, error cases) |

All tests use temporary SQLite databases and mocked HTTP sessions. No network access required.

## Project Structure

```
Market_analysis/
├── docker-compose.yml          # Single-service Docker Compose
├── Dockerfile                  # Python 3.11-slim image
├── requirements.txt            # 8 dependencies
├── PRD.md                      # Full product spec (Russian)
├── README.md
├── market_analysis/
│   ├── __init__.py
│   ├── config.py               # Env vars, exchange configs, rate limits
│   ├── main.py                 # Entry point: FastAPI + APScheduler lifespan
│   ├── api.py                  # FastAPI router (7 endpoints, ApiResponse model)
│   ├── scheduler.py            # APScheduler: per-exchange cron jobs + DB optimize
│   ├── core/
│   │   ├── base_collector.py   # ABC: rate limiting, retry, symbol normalization
│   │   ├── models.py           # SQLAlchemy 2.0 ORM (5 tables)
│   │   ├── database.py         # Repository: upsert, query, count (WAL mode)
│   │   ├── rate_limiter.py     # Async token-bucket rate limiter
│   │   └── types.py            # Dataclasses: OHLCVCandle, IndicatorResult
│   ├── collectors/
│   │   ├── binance.py          # Binance klines
│   │   ├── okx.py              # OKX candles (newest-first, seconds)
│   │   ├── gateio.py           # Gate.io candlesticks (seconds timestamps)
│   │   └── bybit.py            # Bybit kline (newest-first, numeric intervals)
│   ├── modules/                # Analytics modules (plug-in system, WIP)
│   │   └── __init__.py
│   └── utils/
│       └── __init__.py
├── scripts/
│   ├── backfill.py             # Historical backfill (N days)
│   ├── full_history.py         # Full history from exchange launch dates
│   └── gap_detector.py         # Find missing candles in time series
├── data/
│   └── market_analysis.db      # SQLite database (Docker volume mount)
└── tests/
    ├── test_database.py        # Repository layer tests
    ├── test_collectors.py      # Collector normalization + parsing tests
    └── test_api.py             # API endpoint tests
```
