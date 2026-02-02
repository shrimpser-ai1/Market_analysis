# Market_analysis — PRD

> **Version:** 1.0
> **Date:** 2026-02-01
> **Status:** Финальный
> **Author:** Warp Capital

---

## 1. Цель

Самостоятельный аналитический сервис для сбора OHLCV-свечей с криптобирж, хранения в PostgreSQL (SQLite для тестов) и расчёта технических индикаторов через модульную систему.

**Ключевые свойства:**
- Независимый от других микросервисов платформы
- Самостоятельно подключается к REST API бирж
- Модульная система индикаторов (plug & play)
- Единый Docker-контейнер (API + scheduler + collectors)

---

## 2. Архитектура

```
Exchange REST APIs (Binance, OKX, Gate.io, Bybit)
        ↓ (OHLCV 1m/5m/15m/1h)
    Collectors (per-exchange, BaseOHLCVCollector)
        ↓
    PostgreSQL DB (ohlcv_candles, ON CONFLICT upsert)
        ↓
    Analytics Modules (pluggable: MA, RSI, MACD, BB, volatility, correlation)
        ↓
    PostgreSQL DB (indicators, composite_indicators)
        ↓
    FastAPI REST API (port 12020)
```

**Deployment:** Single Docker container. APScheduler для оркестрации сбора и вычислений внутри одного процесса.

---

## 3. Поддерживаемые биржи

| Биржа | Rate Limit | Batch Size | Символы |
|-------|-----------|------------|---------|
| Binance | 1.5 req/s | 1000 candles | 20 |
| OKX | 5 req/s | 300 candles | 20 |
| Gate.io | 10 req/s | 1000 candles | 20 |
| Bybit | 8 req/s | 200 candles | 20 |

**Интервалы:** 1m, 5m, 15m, 1h
**Символы:** 20 per exchange (configurable via env/config)
**Масштаб:** 4 биржи × 20 символов × 4 интервала = 320 серий

---

## 4. Database Schema (PostgreSQL 16, SQLite for tests)

### 4.1 ohlcv_candles

```sql
CREATE TABLE ohlcv_candles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,           -- normalized: BTC/USDT
    interval TEXT NOT NULL,         -- 1m, 5m, 15m, 1h
    open_time INTEGER NOT NULL,     -- unix ms
    close_time INTEGER NOT NULL,    -- unix ms
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    quote_volume REAL,
    trades_count INTEGER,
    is_closed BOOLEAN DEFAULT TRUE,
    collected_at TEXT NOT NULL,      -- ISO 8601

    UNIQUE(exchange, symbol, interval, open_time)
);

CREATE INDEX idx_candles_lookup ON ohlcv_candles(symbol, interval, open_time);
CREATE INDEX idx_candles_exchange ON ohlcv_candles(exchange, symbol, interval, open_time);
```

### 4.2 indicators

```sql
CREATE TABLE indicators (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    indicator_name TEXT NOT NULL,    -- sma_20, rsi_14, macd_signal
    module_name TEXT NOT NULL,       -- moving_averages, rsi, macd
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    timestamp INTEGER NOT NULL,      -- unix ms
    value REAL NOT NULL,
    value_secondary REAL,            -- e.g. MACD signal line
    value_tertiary REAL,             -- e.g. MACD histogram
    metadata TEXT,                   -- JSON for extra params

    UNIQUE(indicator_name, symbol, interval, timestamp)
);

CREATE INDEX idx_indicators_lookup ON indicators(symbol, interval, indicator_name, timestamp);
```

### 4.3 composite_indicators

```sql
CREATE TABLE composite_indicators (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    indicator_name TEXT NOT NULL,
    module_name TEXT NOT NULL,
    symbol_a TEXT NOT NULL,
    symbol_b TEXT NOT NULL,
    interval TEXT NOT NULL,
    timestamp INTEGER NOT NULL,
    value REAL NOT NULL,
    metadata TEXT,

    UNIQUE(indicator_name, symbol_a, symbol_b, interval, timestamp)
);
```

### 4.4 collection_state

```sql
CREATE TABLE collection_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    oldest_candle_time INTEGER,
    newest_candle_time INTEGER,
    total_candles INTEGER DEFAULT 0,
    status TEXT DEFAULT 'idle',      -- idle, collecting, error, complete
    last_error TEXT,
    updated_at TEXT NOT NULL,

    UNIQUE(exchange, symbol, interval)
);
```

### 4.5 module_registry

```sql
CREATE TABLE module_registry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module_name TEXT NOT NULL UNIQUE,
    version TEXT NOT NULL,
    indicators_provided TEXT NOT NULL, -- JSON array
    schedule TEXT NOT NULL,            -- on_new_candle, hourly, daily
    is_enabled BOOLEAN DEFAULT TRUE,
    last_run_at TEXT,
    config TEXT                        -- JSON module-specific config
);
```

---

## 5. Структура проекта

```
Market_analysis/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── PRD.md
├── README.md
├── market_analysis/
│   ├── __init__.py
│   ├── config.py              # EXCHANGE_SYMBOLS, RATE_LIMITS, intervals
│   ├── main.py                # Entry point (API + scheduler)
│   ├── api.py                 # FastAPI (port 12020)
│   ├── scheduler.py           # APScheduler orchestration
│   ├── core/
│   │   ├── __init__.py
│   │   ├── base_collector.py  # BaseOHLCVCollector (ABC)
│   │   ├── base_module.py     # BaseAnalyticsModule (ABC)
│   │   ├── models.py          # SQLAlchemy 2.0 ORM
│   │   ├── database.py        # Repository (UPSERT, queries)
│   │   ├── rate_limiter.py    # AsyncRateLimiter
│   │   └── types.py           # OHLCVCandle, IndicatorResult dataclasses
│   ├── collectors/
│   │   ├── __init__.py        # Registry
│   │   ├── binance.py
│   │   ├── okx.py
│   │   ├── gateio.py
│   │   └── bybit.py
│   ├── modules/
│   │   ├── __init__.py        # Registry
│   │   ├── moving_averages.py # SMA, EMA (7, 20, 50, 200)
│   │   ├── rsi.py             # RSI (14)
│   │   ├── macd.py            # MACD (12, 26, 9)
│   │   ├── bollinger.py       # BB (20, 2σ)
│   │   ├── volatility.py      # ATR, historical volatility
│   │   └── correlation.py     # Cross-symbol correlation
│   └── utils/
│       ├── __init__.py
│       ├── symbol_normalizer.py
│       ├── time_utils.py
│       └── logging_config.py
├── data/                      # Local dev data (PostgreSQL uses Docker volume)
├── scripts/
│   ├── backfill.py
│   └── gap_detector.py
└── tests/
    ├── __init__.py
    ├── test_collectors.py
    ├── test_modules.py
    └── test_api.py
```

---

## 6. API Endpoints

**Base URL:** `http://localhost:12020`
**Auth:** X-API-Key header (configurable)

### 6.1 System

| Method | Path | Описание |
|--------|------|----------|
| GET | `/health` | Health check, DB stats, uptime |
| GET | `/status` | Collection status по всем сериям |

### 6.2 OHLCV Data

| Method | Path | Params | Описание |
|--------|------|--------|----------|
| GET | `/ohlcv/{symbol}` | interval, start, end, exchange, limit, offset | OHLCV candles с фильтрами |
| GET | `/ohlcv/{symbol}/latest` | interval, limit (default 100), exchange | Последние N свечей |

### 6.3 Indicators

| Method | Path | Params | Описание |
|--------|------|--------|----------|
| GET | `/indicators/{symbol}` | interval, start, end | Все индикаторы для символа |
| GET | `/indicators/{symbol}?indicator_name=X` | interval, indicator_name, limit, start, end | Все или конкретный индикатор |
| GET | `/indicators/available` | — | Список доступных индикаторов |

### 6.4 Modules

| Method | Path | Описание |
|--------|------|----------|
| GET | `/modules` | Список модулей с статусом |
| POST | `/modules/{name}/run` | Ручной запуск модуля |

### 6.5 Collection Management

| Method | Path | Body | Описание |
|--------|------|------|----------|
| POST | `/collection/backfill` | exchange, symbol, interval, days | Запуск backfill |

### 6.6 Response Format

```json
{
  "status": "ok",
  "data": [...],
  "meta": {
    "total": 1000,
    "limit": 100,
    "offset": 0,
    "symbol": "BTC/USDT",
    "interval": "1h"
  }
}
```

---

## 7. Module System

### 7.1 BaseAnalyticsModule (ABC)

```python
class BaseAnalyticsModule(ABC):
    name: str                    # unique module name
    version: str                 # semver
    indicators: list[str]        # indicators this module provides
    schedule: str                # on_new_candle | hourly | daily

    @abstractmethod
    def compute(
        self,
        symbol: str,
        interval: str,
        candles: list[OHLCVCandle]
    ) -> list[IndicatorResult]:
        """Pure computation. No DB access."""
        ...

    def required_candles(self) -> int:
        """Min candles needed for valid computation."""
        return 200
```

### 7.2 MVP Modules

| Module | Indicators | Schedule | Required Candles |
|--------|-----------|----------|-----------------|
| moving_averages | SMA(7,20,50,200), EMA(7,20,50,200) | on_new_candle | 200 |
| rsi | RSI(14) | on_new_candle | 15 |
| macd | MACD(12,26,9), Signal, Histogram | on_new_candle | 35 |
| bollinger | BB_upper, BB_middle, BB_lower (20,2) | on_new_candle | 20 |
| volatility | ATR(14), Historical Vol (30d) | hourly | 30 |
| correlation | Pearson correlation (30d rolling) | daily | 30 × 24 (1h) |

### 7.3 Lifecycle

1. Scheduler triggers collection cycle
2. Collectors fetch new candles → DB
3. Scheduler triggers `on_new_candle` modules
4. Module.compute() returns IndicatorResult[]
5. Scheduler writes results to `indicators` / `composite_indicators` table
6. Hourly/daily modules run on their own schedule

---

## 8. Collectors

### 8.1 BaseOHLCVCollector (ABC)

```python
class BaseOHLCVCollector(ABC):
    exchange: str
    rate_limiter: AsyncRateLimiter

    @abstractmethod
    async def fetch_candles(
        self,
        symbol: str,
        interval: str,
        start_time: int,    # unix ms
        end_time: int | None = None,
        limit: int = 1000
    ) -> list[OHLCVCandle]:
        ...

    @abstractmethod
    def normalize_symbol(self, symbol: str) -> str:
        """Convert unified symbol to exchange-native format."""
        ...
```

### 8.2 Symbol Normalization

| Unified | Binance | OKX | Gate.io | Bybit |
|---------|---------|-----|---------|-------|
| BTC/USDT | BTCUSDT | BTC-USDT | BTC_USDT | BTCUSDT |
| ETH/USDT | ETHUSDT | ETH-USDT | ETH_USDT | ETHUSDT |

### 8.3 Collection Strategy

- **Incremental:** Fetch from `newest_candle_time` to now
- **Backfill:** Fetch from `start` backward to `oldest_candle_time`
- **Gap detection:** Compare expected vs actual candle count
- **Retry:** Exponential backoff (max 3 attempts)
- **Checkpoint:** Update `collection_state` after each batch

---

## 9. Scheduler (APScheduler)

```yaml
jobs:
  # OHLCV collection - staggered per exchange
  collect_binance:   cron every 1 min, second=5
  collect_okx:       cron every 1 min, second=15
  collect_gateio:    cron every 1 min, second=25
  collect_bybit:     cron every 1 min, second=35

  # Indicator computation
  compute_on_candle: triggered after collection completes
  compute_hourly:    cron every hour at :50
  compute_daily:     cron every day at 00:05 UTC

  # Maintenance
  gap_detection:     cron every 6 hours
  db_optimize:       cron every day at 03:00 UTC (VACUUM, ANALYZE)
```

---

## 10. Configuration

### 10.1 Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `MA_PORT` | 12020 | API port |
| `MA_DATABASE_URL` | postgresql://ma:ma@localhost:5432/market_analysis | Database URL (PostgreSQL prod, sqlite:/// tests) |
| `MA_API_KEY` | — | API key (optional) |
| `MA_EXCHANGES` | binance,okx,gateio,bybit | Enabled exchanges |
| `MA_SYMBOLS` | BTC/USDT,ETH/USDT,... | Symbols list |
| `MA_INTERVALS` | 1m,5m,15m,1h,1d | Candle collection intervals |
| `MA_INDICATOR_INTERVALS` | 1h,1d | Indicator computation intervals |
| `MA_BACKFILL_DAYS` | 30 | Initial backfill depth |
| `MA_LOG_LEVEL` | INFO | Logging level |
| `MA_MODULES` | all | Comma-separated enabled modules |

### 10.2 Default Symbols (20)

```
BTC/USDT, ETH/USDT, SOL/USDT, BNB/USDT, XRP/USDT,
DOGE/USDT, ADA/USDT, AVAX/USDT, DOT/USDT, LINK/USDT,
MATIC/USDT, UNI/USDT, ATOM/USDT, LTC/USDT, FIL/USDT,
NEAR/USDT, APT/USDT, ARB/USDT, OP/USDT, SUI/USDT
```

---

## 11. Data Volume Estimates

| Interval | Candles/day/symbol | 320 series/day | 30 days |
|----------|--------------------|----------------|---------|
| 1m | 1,440 | 460,800 | 13.8M |
| 5m | 288 | 92,160 | 2.8M |
| 15m | 96 | 30,720 | 921K |
| 1h | 24 | 7,680 | 230K |
| **Total** | **1,848** | **591,360** | **17.7M** |

**DB Size estimate:** ~3-5 GB after 30 days (с индексами)
**PostgreSQL** для concurrent read/write без блокировок

---

## 12. Docker

### docker-compose.yml

```yaml
version: '3.8'
services:
  market-analysis:
    build: .
    ports:
      - "12020:12020"
    volumes:
      - ./data:/app/data
    environment:
      - MA_PORT=12020
      - MA_LOG_LEVEL=INFO
    restart: unless-stopped
```

### Dockerfile

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "-m", "market_analysis.main"]
```

---

## 13. Requirements (MVP)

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

---

## 14. Risks & Mitigations

| Risk | Severity | Mitigation |
|------|----------|------------|
| DB write contention at 460K rows/day | Medium | PostgreSQL ON CONFLICT upsert, batch inserts (500/tx), staggered collection |
| Exchange API changes | Low | Abstract base collector, per-exchange adapters |
| Rate limit violations | Medium | AsyncRateLimiter per exchange, exponential backoff |
| Gap in data after downtime | Medium | Gap detector (6h cron), auto-backfill |
| DB growth (~5 GB/month) | Low | Retention policy (configurable), VACUUM daily |
| Module computation delay | Low | Timeout per module (60s), async execution |

---

## 15. Out of Scope (v1)

- WebSocket streaming (only REST polling)
- On-chain metrics (separate service: Onchain_Indicators)
- Order book / trade data
- Alerting / notifications
- Web UI / dashboard
- ClickHouse for analytics workloads
- Authentication beyond API key
- Horizontal scaling / multi-instance

---

## 16. Implementation Order

1. `core/types.py` + `core/models.py` — Data models
2. `core/database.py` — Repository layer (UPSERT, queries)
3. `core/rate_limiter.py` — Async rate limiter
4. `core/base_collector.py` — ABC for collectors
5. `collectors/binance.py` — First collector (reference impl)
6. `config.py` — Configuration
7. `scheduler.py` — APScheduler setup
8. `main.py` — Entry point
9. `api.py` — FastAPI endpoints
10. `collectors/okx.py`, `gateio.py`, `bybit.py` — Remaining collectors
11. `core/base_module.py` — Module ABC
12. `modules/` — Analytics modules (MA → RSI → MACD → BB → volatility → correlation)
13. `scripts/backfill.py`, `gap_detector.py` — Utilities
14. Docker setup
15. Tests
