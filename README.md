# Market Analysis -- OHLCV Collection & Technical Indicators

Crypto analytics microservice: collects OHLCV candlestick data from 4 exchanges, computes technical indicators, serves via FastAPI REST API. Single Docker container with APScheduler-based cron scheduling.

Tracks 20 trading pairs x 4 exchanges x 5 intervals. Computes SMA, EMA, RSI, MACD, Bollinger Bands, ATR, Historical Volatility, VWAP, Stochastic Oscillator, ADX, and rolling BTC correlation. Indicators use Mark Price (AVG of OHLC + SUM of volume across all exchanges per timestamp), not per-exchange data.

## Entry Point & Startup Sequence

**Command**: `python -m market_analysis.main`
**Module path**: `market_analysis/main.py`
**ASGI app object**: `market_analysis.main:app`

Startup sequence (inside `lifespan()` async context manager):
1. `get_engine()` -- creates singleton SQLAlchemy engine (PostgreSQL in prod, SQLite in tests), sets WAL mode + busy_timeout for SQLite, runs `Base.metadata.create_all()` to create all 5 tables if missing
2. `create_scheduler()` -- builds `BackgroundScheduler(timezone="UTC")`, adds collection/indicator/correlation/optimize jobs
3. `scheduler.start()` -- begins background job execution
4. On shutdown: `scheduler.shutdown(wait=False)`

The FastAPI app is created at module level with `router` from `market_analysis/api.py` included via `app.include_router(router)`.

## Architecture & Data Flow

```
Exchange REST APIs (aiohttp, async)
  Binance ──┐
  OKX ──────┤  BaseOHLCVCollector (ABC)
  Gate.io ──┤  - AsyncRateLimiter (token bucket, per-exchange)
  Bybit ────┘  - Retry: 3 attempts, exponential backoff (1s, 2s, 4s)
       │       - 30s request timeout
       ▼
  scheduler.py: _collect_exchange() -> _collect_pair()
  - For each (symbol, interval): fetch_candles() -> upsert_candles()
  - Updates collection_state table with newest/oldest timestamps
       │
       ▼
  PostgreSQL Database (prod) / SQLite (tests)
  ├── ohlcv_candles         (OHLCV data, upsert ON CONFLICT, batch 500)
  ├── collection_state      (progress tracking per series)
  ├── indicators            (computed single-symbol indicators)
  ├── composite_indicators  (cross-symbol indicators like correlation)
  └── module_registry       (pluggable module catalog)
       │
       ▼
  modules/engine.py: run_module_all() / run_correlation_module()
  - Fetches latest 500 candles -> numpy arrays -> module.compute()
  - Saves IndicatorOutput list to DB via upsert (ON CONFLICT DO UPDATE)
       │
       ▼
  FastAPI REST API (port 12020, optional X-API-Key auth)
  - 7 endpoints returning ApiResponse envelope
```

## Project Structure

```
Market_analysis/
├── docker-compose.yml              # PostgreSQL + app service, port 12020
├── Dockerfile                      # python:3.11-slim, libpq-dev, non-root user "app"
├── requirements.txt                # 8 dependencies
├── market_analysis/
│   ├── __init__.py
│   ├── main.py                     # Entry point: FastAPI app + lifespan (scheduler start/stop)
│   ├── config.py                   # All env vars, exchange configs, rate limits, symbol formats
│   ├── api.py                      # FastAPI router: 7 endpoints, Pydantic response models
│   ├── scheduler.py                # APScheduler factory + job wrappers (sync->async bridge)
│   ├── core/
│   │   ├── base_collector.py       # ABC: rate limiting, retry, symbol/interval normalization
│   │   ├── models.py              # SQLAlchemy 2.0 ORM: 5 tables (DeclarativeBase)
│   │   ├── database.py            # Repository: singleton engine, upsert/query functions
│   │   ├── rate_limiter.py        # AsyncRateLimiter: token-bucket, per-exchange
│   │   └── types.py               # Dataclasses: OHLCVCandle, IndicatorResult, CompositeIndicatorResult, CollectionState
│   ├── collectors/
│   │   ├── binance.py             # BinanceCollector(BaseOHLCVCollector)
│   │   ├── okx.py                 # OKXCollector(BaseOHLCVCollector)
│   │   ├── gateio.py              # GateIOCollector(BaseOHLCVCollector)
│   │   └── bybit.py               # BybitCollector(BaseOHLCVCollector)
│   └── modules/
│       ├── __init__.py            # STANDARD_MODULES list + CORRELATION_MODULES list + ALL_MODULES
│       ├── base_module.py         # BaseModule ABC + IndicatorOutput dataclass
│       ├── math_utils.py          # Shared SMA/EMA numpy functions
│       ├── engine.py              # Orchestration: candles -> numpy -> compute -> save
│       ├── moving_averages.py     # MovingAveragesModule: SMA/EMA (7, 20, 50, 200)
│       ├── rsi.py                 # RSIModule: RSI(14) with Wilder's smoothing
│       ├── macd.py                # MACDModule: MACD(12, 26, 9)
│       ├── bollinger.py           # BollingerModule: BB(20, 2sigma)
│       ├── volatility.py          # VolatilityModule: ATR(14) + HVol(30)
│       ├── vwap.py                # VWAPModule: VWAP with ±2σ bands
│       ├── stochastic.py          # StochasticModule: Stochastic Oscillator (14, 3)
│       ├── adx.py                 # ADXModule: Average Directional Index (14)
│       └── correlation.py         # CorrelationModule: Rolling 30d Pearson vs BTC
├── scripts/
│   ├── backfill.py                # Historical backfill: python -m scripts.backfill --all --days 30
│   ├── full_history.py            # Full history: python -m scripts.full_history --exchange binance --symbol BTC/USDT --interval 1d
│   └── gap_detector.py            # Gap detection: python -m scripts.gap_detector --all
├── data/                           # Local dev data (PostgreSQL uses Docker volume)
└── tests/                         # 184 tests total, all use temp SQLite + mocked HTTP
    ├── test_api.py                # 12 tests: endpoints, auth
    ├── test_collectors.py         # 20 tests: normalization, parsing
    ├── test_database.py           # 15 tests: CRUD, upsert, queries
    ├── test_modules.py            # 19 tests: indicator math basics
    ├── test_indicators_comprehensive.py  # 73 tests: formulas, edge cases
    ├── test_engine.py             # 25 tests: engine integration
    └── test_new_indicators.py     # 20 tests: VWAP, Stochastic, ADX
```

## Configuration (Environment Variables)

All defined in `market_analysis/config.py` as module-level constants.

| Variable | Type | Default | Description |
|----------|------|---------|-------------|
| `MA_PORT` | `int` | `12020` | Uvicorn server port |
| `MA_DATABASE_URL` | `str` | `"postgresql://ma:ma@localhost:5432/market_analysis"` | Database connection URL (PostgreSQL for prod, `sqlite:///path` for tests) |
| `MA_INDICATOR_INTERVALS` | `str` | `"1h,1d"` | Comma-separated intervals for indicator/correlation computation |
| `MA_API_KEY` | `str` | `""` (empty = auth disabled) | API key for `X-API-Key` header validation |
| `MA_LOG_LEVEL` | `str` | `"INFO"` | Python logging level (DEBUG, INFO, WARNING, ERROR) |
| `MA_BACKFILL_DAYS` | `int` | `30` | Initial backfill depth in days when no collection state exists |
| `MA_EXCHANGES` | `str` | `"binance,okx,gateio,bybit"` | Comma-separated list of enabled exchanges |
| `MA_INTERVALS` | `str` | `"1m,5m,15m,1h,1d"` | Comma-separated candle intervals |
| `MA_SYMBOLS` | `str` | 20 pairs (see below) | Comma-separated trading pairs in `BASE/QUOTE` format |

**Default symbols** (from `config.DEFAULT_SYMBOLS`):
```
BTC/USDT, ETH/USDT, SOL/USDT, BNB/USDT, XRP/USDT, DOGE/USDT, ADA/USDT,
AVAX/USDT, DOT/USDT, LINK/USDT, MATIC/USDT, UNI/USDT, ATOM/USDT, LTC/USDT,
FIL/USDT, NEAR/USDT, APT/USDT, ARB/USDT, OP/USDT, SUI/USDT
```

## Exchange Configuration

Defined in `market_analysis/config.py` as dicts keyed by exchange name string.

| Exchange | Rate Limit (`RATE_LIMITS`) | Batch Size (`BATCH_SIZES`) | Symbol Format (`SYMBOL_FORMATS`) | Interval Example (`INTERVAL_MAP`) | Base URL (`BASE_URLS`) |
|----------|---------------------------|---------------------------|----------------------------------|-----------------------------------|----------------------|
| `binance` | 1.5 req/s | 1000 | `{base}{quote}` -> `BTCUSDT` | `1h` -> `"1h"` | `https://api.binance.com` |
| `okx` | 5.0 req/s | 300 | `{base}-{quote}` -> `BTC-USDT` | `1h` -> `"1H"`, `1d` -> `"1D"` | `https://www.okx.com` |
| `gateio` | 10.0 req/s | 1000 | `{base}_{quote}` -> `BTC_USDT` | `1h` -> `"1h"` | `https://api.gateio.ws` |
| `bybit` | 8.0 req/s | 200 | `{base}{quote}` -> `BTCUSDT` | `1m` -> `"1"`, `5m` -> `"5"`, `1h` -> `"60"`, `1d` -> `"D"` | `https://api.bybit.com` |

Exchange-specific collector notes:
- **Binance**: Returns candles oldest-first. Timestamps in milliseconds.
- **OKX**: Returns candles newest-first. Response wrapped in `{"code":"0", "data": [...]}` envelope.
- **Gate.io**: Timestamps in seconds (converted to ms by collector).
- **Bybit**: Returns candles newest-first. Uses numeric interval strings.

## Database Schema

PostgreSQL 16 in production (via `MA_DATABASE_URL`). SQLite with WAL mode for tests. Tables auto-created on first `get_engine()` call via SQLAlchemy `Base.metadata.create_all()`. Dual-backend upsert: `ON CONFLICT DO UPDATE` (PostgreSQL) / `INSERT OR REPLACE` (SQLite).

Defined in `market_analysis/core/models.py`. All models inherit from `Base(DeclarativeBase)`.

### `ohlcv_candles` (OHLCVCandleRow)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| `id` | Integer | PK, autoincrement | |
| `exchange` | Text | NOT NULL | e.g. `"binance"` |
| `symbol` | Text | NOT NULL | Normalized: `"BTC/USDT"` |
| `interval` | Text | NOT NULL | `"1m"`, `"5m"`, `"15m"`, `"1h"`, `"1d"` |
| `open_time` | Integer | NOT NULL | Unix milliseconds |
| `close_time` | Integer | NOT NULL | Unix milliseconds |
| `open` | Float | NOT NULL | |
| `high` | Float | NOT NULL | |
| `low` | Float | NOT NULL | |
| `close` | Float | NOT NULL | |
| `volume` | Float | NOT NULL | Base asset volume |
| `quote_volume` | Float | nullable | Quote asset volume |
| `trades_count` | Integer | nullable | Number of trades |
| `is_closed` | Boolean | default True | Whether candle is finalized |
| `collected_at` | Text | NOT NULL | ISO 8601 UTC timestamp |

**Unique constraint**: `(exchange, symbol, interval, open_time)`
**Indexes**: `idx_candles_lookup(symbol, interval, open_time)`, `idx_candles_exchange(exchange, symbol, interval, open_time)`

### `collection_state` (CollectionStateRow)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| `id` | Integer | PK, autoincrement | |
| `exchange` | Text | NOT NULL | |
| `symbol` | Text | NOT NULL | |
| `interval` | Text | NOT NULL | |
| `oldest_candle_time` | Integer | nullable | Unix ms |
| `newest_candle_time` | Integer | nullable | Unix ms |
| `total_candles` | Integer | default 0 | Cumulative count |
| `status` | Text | default `"idle"` | `"idle"`, `"ok"`, `"error"` |
| `last_error` | Text | nullable | Error message if status=error |
| `updated_at` | Text | NOT NULL | ISO 8601 UTC |

**Unique constraint**: `(exchange, symbol, interval)`

### `indicators` (IndicatorRow)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| `id` | Integer | PK, autoincrement | |
| `indicator_name` | Text | NOT NULL | e.g. `"sma_20"`, `"rsi_14"`, `"macd_12_26_9"` |
| `module_name` | Text | NOT NULL | e.g. `"moving_averages"`, `"rsi"` |
| `symbol` | Text | NOT NULL | |
| `interval` | Text | NOT NULL | |
| `timestamp` | Integer | NOT NULL | Unix ms (matches candle open_time) |
| `value` | Float | NOT NULL | Primary value |
| `value_secondary` | Float | nullable | MACD signal line, BB upper band |
| `value_tertiary` | Float | nullable | MACD histogram, BB lower band |
| `metadata` | Text | nullable | JSON string, column aliased from `meta` attribute |

**Unique constraint**: `(indicator_name, symbol, interval, timestamp)`
**Index**: `idx_indicators_lookup(symbol, interval, indicator_name, timestamp)`

### `composite_indicators` (CompositeIndicatorRow)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| `id` | Integer | PK, autoincrement | |
| `indicator_name` | Text | NOT NULL | e.g. `"corr_btc_30"` |
| `module_name` | Text | NOT NULL | e.g. `"correlation"` |
| `symbol_a` | Text | NOT NULL | The compared symbol |
| `symbol_b` | Text | NOT NULL | The benchmark (usually `"BTC/USDT"`) |
| `interval` | Text | NOT NULL | |
| `timestamp` | Integer | NOT NULL | Unix ms |
| `value` | Float | NOT NULL | Correlation coefficient |
| `metadata` | Text | nullable | JSON string |

**Unique constraint**: `(indicator_name, symbol_a, symbol_b, interval, timestamp)`

### `module_registry` (ModuleRegistryRow)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| `id` | Integer | PK, autoincrement | |
| `module_name` | Text | NOT NULL, unique | |
| `version` | Text | NOT NULL | e.g. `"1.0.0"` |
| `indicators_provided` | Text | NOT NULL | JSON array of strings |
| `schedule` | Text | NOT NULL | |
| `is_enabled` | Boolean | default True | |
| `last_run_at` | Text | nullable | |
| `config` | Text | nullable | JSON string |

## Scheduler Jobs

Defined in `market_analysis/scheduler.py`, function `create_scheduler() -> BackgroundScheduler`.

All jobs use `max_instances=1` and `coalesce=True`. Scheduler timezone is UTC.

| Job ID | Function | Trigger | Schedule | misfire_grace_time |
|--------|----------|---------|----------|--------------------|
| `collect_binance` | `collect_binance()` | cron | every minute at second=5 | 30s |
| `collect_okx` | `collect_okx()` | cron | every minute at second=15 | 30s |
| `collect_gateio` | `collect_gateio()` | cron | every minute at second=25 | 30s |
| `collect_bybit` | `collect_bybit()` | cron | every minute at second=35 | 30s |
| `compute_indicators` | `compute_indicators()` | cron | every hour at minute=5 | 120s |
| `compute_correlations` | `compute_correlations()` | cron | every 4 hours at minute=10 | 300s |
| `db_optimize` | `db_optimize()` | cron | daily at 03:00 UTC | 600s |

Collection jobs only run for exchanges listed in `EXCHANGES_ENABLED`. Each collection job calls `asyncio.run(_collect_exchange(exchange))` -- this iterates all symbols x all intervals and calls `fetch_candles()` then `upsert_candles()`.

The `compute_indicators()` job iterates `STANDARD_MODULES` (8 modules) and calls `run_module_all(module, intervals=INDICATOR_INTERVALS)` which runs the module across all symbols x indicator intervals (`1h`, `1d`). The `compute_correlations()` job iterates `CORRELATION_MODULES` (1 module) and calls `run_correlation_module(module, intervals=INDICATOR_INTERVALS)` with `benchmark_symbol="BTC/USDT"`.

## Technical Indicators

All modules are stateless. Each receives 6 numpy arrays (open_times, opens, highs, lows, closes, volumes -- all sorted ascending) from the latest 500 candles (`engine.LOOKBACK_CANDLES = 500`). The engine feeds **Mark Price** data: AVG(OHLC) + SUM(volume) across all exchanges per timestamp -- indicators are NOT computed per-exchange.

Modules defined in `market_analysis/modules/__init__.py`:
- `STANDARD_MODULES`: `[MovingAveragesModule(), RSIModule(), MACDModule(), BollingerModule(), VolatilityModule(), VWAPModule(), StochasticModule(), ADXModule()]`
- `CORRELATION_MODULES`: `[CorrelationModule()]`

| Module Class | `module_name` | `indicators_provided` | Value Storage | min_candles |
|-------------|---------------|----------------------|---------------|-------------|
| `MovingAveragesModule` | `"moving_averages"` | `sma_7`, `sma_20`, `sma_50`, `sma_200`, `ema_7`, `ema_20`, `ema_50`, `ema_200` | `value` only | 200 |
| `RSIModule` | `"rsi"` | `rsi_14` | `value` only (Wilder's smoothing) | 15 |
| `MACDModule` | `"macd"` | `macd_12_26_9` | `value`=MACD line, `value_secondary`=signal, `value_tertiary`=histogram | 35 |
| `BollingerModule` | `"bollinger"` | `bb_20_2`, `bb_width_20`, `bb_pctb_20` | `bb_20_2`: `value`=middle, `value_secondary`=upper, `value_tertiary`=lower | 20 |
| `VolatilityModule` | `"volatility"` | `atr_14`, `hvol_30` | `value` only. HVol is annualized. | 30 |
| `VWAPModule` | `"vwap"` | `vwap` | `value`=VWAP, `value_secondary`=upper band (+2σ), `value_tertiary`=lower band (-2σ) | 2 |
| `StochasticModule` | `"stochastic"` | `stoch_14_3` | `value`=%K, `value_secondary`=%D | 16 |
| `ADXModule` | `"adx"` | `adx_14` | `value`=ADX, `value_secondary`=+DI, `value_tertiary`=-DI | 29 |
| `CorrelationModule` | `"correlation"` | `corr_btc_30` | `value` in `composite_indicators` table (symbol_a=target, symbol_b=BTC/USDT) | 30 |

## Key Abstractions

### BaseOHLCVCollector (`market_analysis/core/base_collector.py`)

Abstract base class for exchange collectors. Provides:
- `AsyncRateLimiter` per exchange (token bucket, `1/rate` second minimum between requests)
- `_request(url, params)` -- HTTP GET with retry (3 attempts, exponential backoff 1s/2s/4s, 30s timeout)
- `normalize_symbol(symbol: str) -> str` -- converts `"BTC/USDT"` to exchange format
- `normalize_interval(interval: str) -> str` -- converts unified interval to exchange format
- `compute_close_time(open_time: int, interval: str) -> int` -- `open_time + interval_ms - 1`
- `_parse_candle(...)` -> `OHLCVCandle` -- builds normalized candle

Abstract method each collector must implement:
```python
async def fetch_candles(
    self, symbol: str, interval: str, start_time: int,
    end_time: int | None = None, limit: int = 1000,
) -> list[OHLCVCandle]
```

### BaseModule (`market_analysis/modules/base_module.py`)

Abstract base class for analytics modules. Properties: `module_name`, `indicators_provided`, `version` (default `"1.0.0"`), `min_candles` (default `1`).

Abstract method:
```python
def compute(
    self,
    open_times: np.ndarray,  # int64
    opens: np.ndarray,       # float64
    highs: np.ndarray,       # float64
    lows: np.ndarray,        # float64
    closes: np.ndarray,      # float64
    volumes: np.ndarray,     # float64
) -> list[IndicatorOutput]
```

For correlation modules, there is also `compute_correlation(times, bench_closes, sym_closes)` called by the engine.

### Database Repository (`market_analysis/core/database.py`)

Singleton engine pattern via `get_engine()`. Key functions:

| Function | Signature | Notes |
|----------|-----------|-------|
| `get_engine()` | `-> Engine` | Creates singleton, sets WAL+busy_timeout, creates tables |
| `get_session()` | `-> Session` | New session from factory |
| `upsert_candles(candles: list[OHLCVCandle])` | `-> int` | Upsert (ON CONFLICT DO UPDATE), batch size 500 |
| `get_candles(symbol, interval, start_time, end_time, exchange?, limit=1000, offset=0)` | `-> list[OHLCVCandleRow]` | Ascending by open_time |
| `get_latest_candles(symbol, interval, limit=100, exchange?)` | `-> list[OHLCVCandleRow]` | Descending query, reversed to chronological |
| `upsert_collection_state(exchange, symbol, interval, oldest, newest, total, status, error?)` | `-> None` | Upsert (ON CONFLICT DO UPDATE) |
| `get_collection_state(exchange, symbol, interval)` | `-> CollectionStateRow \| None` | |
| `get_all_collection_states()` | `-> list[CollectionStateRow]` | |
| `upsert_indicator(result: IndicatorResult)` | `-> None` | Single row upsert (ON CONFLICT DO UPDATE) |
| `get_indicators(symbol, interval, indicator_name?, start?, end?, limit=1000)` | `-> list[IndicatorRow]` | Ascending by timestamp |
| `count_candles()` | `-> int` | |
| `count_rows()` | `-> dict[str, int]` | Row counts for all 5 tables |

## Dataclasses (`market_analysis/core/types.py`)

| Class | Fields | Usage |
|-------|--------|-------|
| `OHLCVCandle` | `exchange: str, symbol: str, interval: str, open_time: int, close_time: int, open: float, high: float, low: float, close: float, volume: float, quote_volume: float \| None, trades_count: int \| None, is_closed: bool` | Collector output, passed to `upsert_candles()` |
| `IndicatorResult` | `indicator_name: str, module_name: str, symbol: str, interval: str, timestamp: int, value: float, value_secondary: float \| None, value_tertiary: float \| None, metadata: dict \| None` | Module output (single-symbol) |
| `CompositeIndicatorResult` | `indicator_name: str, module_name: str, symbol_a: str, symbol_b: str, interval: str, timestamp: int, value: float, metadata: dict \| None` | Module output (cross-symbol) |
| `CollectionState` | `exchange: str, symbol: str, interval: str, oldest_candle_time: int \| None, newest_candle_time: int \| None, total_candles: int, status: str, last_error: str \| None` | Status tracking |

Note: `IndicatorOutput` (in `modules/base_module.py`) is distinct from `IndicatorResult` (in `core/types.py`). Modules produce `IndicatorOutput`; the engine converts these to DB rows directly via raw SQL (not via `IndicatorResult`).

## API Endpoints

Defined in `market_analysis/api.py`. All endpoints use `Depends(verify_api_key)`.

**Auth**: If `MA_API_KEY` is non-empty, all requests must include `X-API-Key: <value>` header. If empty, auth is disabled.

**Response envelope** (`ApiResponse` Pydantic model):
```json
{"status": "ok", "data": <any>, "meta": <dict|null>}
```

| Method | Path | Query Params | Response `data` type | Notes |
|--------|------|-------------|---------------------|-------|
| GET | `/health` | -- | `HealthData` (uptime_seconds, db_rows) | |
| GET | `/status` | -- | `list[CollectionStateOut]` | All collection states |
| GET | `/ohlcv/{symbol}/latest` | `interval` (default `"1h"`), `limit` (1-5000, default 100), `exchange` (optional) | `list[CandleOut]` | Symbol is path param, URL-encode `/` as `%2F` |
| GET | `/ohlcv/{symbol}` | `interval`, `start` (required, unix ms), `end` (required, unix ms), `exchange`, `limit` (1-10000, default 1000), `offset` (default 0) | `list[CandleOut]` | 400 if start/end missing |
| GET | `/correlations/{symbol}` | `interval`, `indicator_name` (optional), `benchmark` (default `"BTC/USDT"`), `start`, `end`, `limit` (1-10000, default 1000) | `list[CompositeIndicatorOut]` | Composite indicators for symbol vs benchmark. Use `?indicator_name=corr_btc_30` to filter. |
| GET | `/indicators/available` | -- | `list[AvailableIndicator]` | From module_registry table |
| GET | `/indicators/{symbol}` | `interval`, `indicator_name` (optional), `start`, `end`, `limit` (1-10000, default 1000) | `list[IndicatorOut]` | All indicators for symbol. Use `?indicator_name=rsi_14` to filter. |

Symbol path parameter uses `:path` converter, so `BTC/USDT` works as `BTC%2FUSDT` in URLs.

**Example requests:**
```bash
curl "http://localhost:12020/ohlcv/BTC%2FUSDT/latest?interval=1h&limit=100"
curl "http://localhost:12020/indicators/ETH%2FUSDT?interval=1h&indicator_name=rsi_14"
curl "http://localhost:12020/indicators/SOL%2FUSDT?interval=1h&limit=500"
curl "http://localhost:12020/correlations/ETH%2FUSDT?interval=1h&indicator_name=corr_btc_30"
curl "http://localhost:12020/correlations/SOL%2FUSDT?interval=1h&benchmark=BTC%2FUSDT"
```

## Dependencies

From `requirements.txt`:
```
fastapi>=0.109.0
uvicorn>=0.27.0
sqlalchemy>=2.0.25
psycopg2-binary>=2.9.9
aiohttp>=3.9.0
apscheduler>=3.10.4
numpy>=1.26.0
pydantic>=2.5.0
```

## Import Graph (Key Dependencies)

```
main.py
  ├── api.router                    (FastAPI router)
  ├── config.MA_LOG_LEVEL, MA_PORT
  ├── core.database.get_engine
  └── scheduler.create_scheduler

scheduler.py
  ├── collectors.{binance,okx,gateio,bybit}.*Collector
  ├── config.{EXCHANGES_ENABLED, INTERVALS, MA_BACKFILL_DAYS, SYMBOLS}
  ├── core.base_collector.BaseOHLCVCollector
  ├── core.database.{get_collection_state, get_engine, upsert_candles, upsert_collection_state}
  ├── modules.{STANDARD_MODULES, CORRELATION_MODULES}
  └── modules.engine.{run_module_all, run_correlation_module}

api.py
  ├── config.MA_API_KEY
  ├── core.database.{count_rows, get_all_collection_states, get_candles, get_composite_indicators, get_indicators, get_latest_candles, get_session}
  └── core.models.ModuleRegistryRow

modules/engine.py
  ├── config.{SYMBOLS, INTERVALS}
  ├── core.database.{get_engine, get_mark_price_candles, UPSERT_BATCH_SIZE}
  └── modules.base_module.{BaseModule, IndicatorOutput}

core/database.py
  ├── config.MA_DATABASE_URL
  ├── core.models.{Base, all 5 Row classes}
  └── core.types.{OHLCVCandle, IndicatorResult, CompositeIndicatorResult}
```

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

### Scripts
```bash
python -m scripts.backfill --all --days 30
python -m scripts.full_history --exchange binance --symbol BTC/USDT --interval 1d
python -m scripts.gap_detector --all
```

### Testing
```bash
python -m pytest tests/ -v                          # All 184 tests
python -m pytest tests/test_database.py -v          # 15 tests: CRUD, upsert, queries
python -m pytest tests/test_collectors.py -v         # 20 tests: normalization, parsing
python -m pytest tests/test_api.py -v                # 12 tests: endpoints, auth
python -m pytest tests/test_modules.py -v            # 19 tests: indicator math basics
python -m pytest tests/test_indicators_comprehensive.py -v  # 72 tests: formulas, edge cases
python -m pytest tests/test_engine.py -v             # 26 tests: engine integration
python -m pytest tests/test_new_indicators.py -v     # 20 tests: VWAP, Stochastic, ADX
```

All tests use temporary SQLite databases and mocked HTTP. No network access required.

## Adding a New Indicator Module

1. Create `market_analysis/modules/your_module.py`
2. Subclass `BaseModule`, implement `module_name`, `indicators_provided`, `min_candles`, and `compute()`
3. `compute()` receives 6 numpy arrays (open_times, opens, highs, lows, closes, volumes), returns `list[IndicatorOutput]`
4. Add instance to `STANDARD_MODULES` list in `market_analysis/modules/__init__.py`
5. The scheduler will automatically pick it up on next `compute_indicators()` run

## Adding a New Exchange Collector

1. Create `market_analysis/collectors/your_exchange.py`
2. Subclass `BaseOHLCVCollector`, set `exchange = "your_exchange"` class attribute
3. Implement `fetch_candles()` -- normalize symbols/intervals, parse response, return `list[OHLCVCandle]` sorted oldest-first
4. Add exchange config to `config.py`: `RATE_LIMITS`, `BATCH_SIZES`, `INTERVAL_MAP`, `SYMBOL_FORMATS`, `BASE_URLS`
5. Register in `scheduler.COLLECTOR_REGISTRY` and `_JOB_SCHEDULE`
6. Add exchange name to `MA_EXCHANGES` env var
