# Market Analysis API Reference

> Audience: AI agents (LLMs) that need to understand, call, modify, or extend this API.

Base URL: `http://<host>:<MA_PORT>` (default port `12020`, configured via `MA_PORT` env var).

---

## Table of Contents

- [Authentication](#authentication)
- [Response Envelope](#response-envelope)
- [Symbol Format](#symbol-format)
- [Interval Values](#interval-values)
- [Exchange Values](#exchange-values)
- [CORS](#cors)
- [Rate Limiting](#rate-limiting)
- [Endpoints](#endpoints)
  - [GET /health](#get-health)
  - [GET /status](#get-status)
  - [GET /ohlcv/{symbol}/latest](#get-ohlcvsymbollatest)
  - [GET /ohlcv/{symbol}](#get-ohlcvsymbol)
  - [GET /correlations/{symbol}/{indicator_name}](#get-correlationssymbolindicator_name)
  - [GET /correlations/{symbol}](#get-correlationssymbol)
  - [GET /indicators/available](#get-indicatorsavailable)
  - [GET /indicators/{symbol}/{indicator_name}](#get-indicatorssymbolindicator_name)
  - [GET /indicators/{symbol}](#get-indicatorssymbol)
- [Error Responses](#error-responses)
- [How to Add a New Endpoint](#how-to-add-a-new-endpoint)

---

## Authentication

All endpoints require an API key when the `MA_API_KEY` environment variable is set (non-empty string).

| Header | Value |
|--------|-------|
| `X-API-Key` | The value of `MA_API_KEY` env var |

**Behavior:**
- If `MA_API_KEY` is empty or unset, authentication is **disabled** -- all requests pass through.
- If `MA_API_KEY` is set, every request must include the `X-API-Key` header with the exact matching value.
- On mismatch or missing header: HTTP `403` with body `{"detail": "Invalid or missing API key"}`.

**Implementation:** `verify_api_key()` dependency in `market_analysis/api.py` line 32. Uses `fastapi.security.APIKeyHeader` with `auto_error=False`, then manually raises `HTTPException(403)`.

---

## Response Envelope

Every endpoint returns the `ApiResponse` envelope:

```json
{
  "status": "ok",
  "data": <any>,
  "meta": <object | null>
}
```

| Field | Type | Description |
|-------|------|-------------|
| `status` | `string` | Always `"ok"` for successful responses. |
| `data` | `any` | Endpoint-specific payload. Can be an object, array, or null. |
| `meta` | `object \| null` | Optional metadata. Typically contains `count`, `symbol`, `interval`, `total`. |

Defined as `ApiResponse(BaseModel)` in `market_analysis/api.py` line 45.

---

## Symbol Format

Symbols use the **unified slash format**: `BTC/USDT`, `ETH/USDT`, etc.

**URL encoding is required** when the symbol appears in a path parameter. The slash `/` must be passed literally because the path parameter uses FastAPI's `{symbol:path}` converter, which captures everything including slashes.

| Context | Format | Example |
|---------|--------|---------|
| Database storage | `BTC/USDT` | Stored as-is with the slash |
| Path parameter in URL | `BTC/USDT` (literal slash in path) | `/ohlcv/BTC/USDT/latest` |
| curl | Literal slash works because of `:path` converter | `curl .../ohlcv/BTC/USDT/latest` |

The `:path` converter in FastAPI means the symbol captures the rest of the path up to the next fixed segment. So `/ohlcv/BTC/USDT/latest` parses as `symbol="BTC/USDT"` because `/latest` is a fixed suffix route.

For the `/ohlcv/{symbol}` endpoint (no `/latest` suffix), the full remaining path is captured: `/ohlcv/BTC/USDT?interval=1h` gives `symbol="BTC/USDT"`.

**Default symbols** configured in `market_analysis/config.py`:
```
BTC/USDT, ETH/USDT, SOL/USDT, BNB/USDT, XRP/USDT,
DOGE/USDT, ADA/USDT, AVAX/USDT, DOT/USDT, LINK/USDT,
MATIC/USDT, UNI/USDT, ATOM/USDT, LTC/USDT, FIL/USDT,
NEAR/USDT, APT/USDT, ARB/USDT, OP/USDT, SUI/USDT
```

Overridable via `MA_SYMBOLS` env var (comma-separated).

---

## Interval Values

Valid intervals (configured via `MA_INTERVALS` env var, default: `1m,5m,15m,1h,1d`):

| Interval | Meaning |
|----------|---------|
| `1m` | 1 minute |
| `5m` | 5 minutes |
| `15m` | 15 minutes |
| `1h` | 1 hour |
| `1d` | 1 day |

The API does **not** validate intervals at the endpoint level. If you pass an interval that has no data in the database, you get an empty `data` array.

---

## Exchange Values

Enabled exchanges (configured via `MA_EXCHANGES` env var, default: `binance,okx,gateio,bybit`):

| Exchange | Value |
|----------|-------|
| Binance | `binance` |
| OKX | `okx` |
| Gate.io | `gateio` |
| Bybit | `bybit` |

All lowercase. Used as filter values in query parameters.

---

## CORS

**No CORS middleware is configured.** The application does not add `CORSMiddleware`. Browser-based clients calling this API from a different origin will be blocked by the browser. If you need CORS, add `CORSMiddleware` in `market_analysis/main.py`.

---

## Rate Limiting

**No API-level rate limiting exists.** The `RATE_LIMITS` dict in `config.py` applies only to outbound requests to upstream exchanges during data collection, not to inbound API requests.

---

## Endpoints

### GET /health

Health check with database row counts and process uptime.

**Authentication:** Required (if `MA_API_KEY` is set).

**Parameters:** None.

**Database query:** Executes `SELECT COUNT(*) FROM <table>` for each of the 5 tables: `ohlcv_candles`, `collection_state`, `indicators`, `composite_indicators`, `module_registry`. See `count_rows()` in `database.py` line 338.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" http://localhost:12020/health
```

**Example response:**
```json
{
  "status": "ok",
  "data": {
    "uptime_seconds": 3621.45,
    "db_rows": {
      "ohlcv_candles": 1542300,
      "collection_state": 400,
      "indicators": 85200,
      "composite_indicators": 0,
      "module_registry": 3
    }
  },
  "meta": null
}
```

**Response schema (`data`):**

| Field | Type | Description |
|-------|------|-------------|
| `uptime_seconds` | `float` | Seconds since the process started. |
| `db_rows` | `object` | Map of table name to integer row count. Keys: `ohlcv_candles`, `collection_state`, `indicators`, `composite_indicators`, `module_registry`. |

---

### GET /status

Collection status for all exchange/symbol/interval series.

**Authentication:** Required.

**Parameters:** None.

**Database query:** `SELECT * FROM collection_state` (all rows). See `get_all_collection_states()` in `database.py` line 250.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" http://localhost:12020/status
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
      "oldest_candle_time": 1704067200000,
      "newest_candle_time": 1706745600000,
      "total_candles": 744,
      "status": "idle",
      "last_error": null,
      "updated_at": "2025-02-01T12:00:00+00:00"
    }
  ],
  "meta": {
    "total": 1
  }
}
```

**Response schema (`data` array items):**

| Field | Type | Nullable | Description |
|-------|------|----------|-------------|
| `exchange` | `string` | no | Exchange name (e.g. `"binance"`). |
| `symbol` | `string` | no | Unified symbol (e.g. `"BTC/USDT"`). |
| `interval` | `string` | no | Candle interval (e.g. `"1h"`). |
| `oldest_candle_time` | `int \| null` | yes | Unix ms timestamp of oldest candle collected. |
| `newest_candle_time` | `int \| null` | yes | Unix ms timestamp of newest candle collected. |
| `total_candles` | `int` | no | Total candles collected for this series. Default `0`. |
| `status` | `string` | no | One of: `"idle"`, `"collecting"`, `"error"`, `"complete"`. Default `"idle"`. |
| `last_error` | `string \| null` | yes | Last error message if status is `"error"`. |
| `updated_at` | `string` | no | ISO 8601 UTC timestamp of last state update. |

**`meta`:** `{"total": <int>}` -- number of collection state records returned.

---

### GET /ohlcv/{symbol}/latest

Get the most recent N candles for a symbol, returned in chronological order (oldest first).

**Authentication:** Required.

**Path parameters:**

| Parameter | Type | Format | Description |
|-----------|------|--------|-------------|
| `symbol` | `string` (path converter `:path`) | `BTC/USDT` | Unified symbol with slash. Literal slash in URL path. |

**Query parameters:**

| Parameter | Type | Default | Constraints | Description |
|-----------|------|---------|-------------|-------------|
| `interval` | `string` | `"1h"` | None | Candle interval. |
| `limit` | `int` | `100` | `ge=1, le=5000` | Max number of candles to return. |
| `exchange` | `string \| null` | `null` | None | Filter by exchange. If null, returns candles from all exchanges. |

**Database query:** Queries `ohlcv_candles` table filtered by `symbol` and `interval` (and optionally `exchange`), ordered by `open_time DESC`, limited to `limit` rows, then reversed to chronological order. See `get_latest_candles()` in `database.py` line 166.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" \
  "http://localhost:12020/ohlcv/BTC/USDT/latest?interval=1h&limit=2&exchange=binance"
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
      "open_time": 1706742000000,
      "close_time": 1706745599999,
      "open": 43150.0,
      "high": 43280.5,
      "low": 43100.0,
      "close": 43250.0,
      "volume": 1234.56,
      "quote_volume": 53345678.9,
      "trades_count": 45678,
      "is_closed": true,
      "collected_at": "2025-02-01T12:00:00+00:00"
    },
    {
      "exchange": "binance",
      "symbol": "BTC/USDT",
      "interval": "1h",
      "open_time": 1706745600000,
      "close_time": 1706749199999,
      "open": 43250.0,
      "high": 43400.0,
      "low": 43200.0,
      "close": 43380.0,
      "volume": 987.65,
      "quote_volume": 42789012.3,
      "trades_count": 34567,
      "is_closed": true,
      "collected_at": "2025-02-01T13:00:00+00:00"
    }
  ],
  "meta": {
    "symbol": "BTC/USDT",
    "interval": "1h",
    "count": 2
  }
}
```

**Response schema (`data` array items) -- `CandleOut`:**

| Field | Type | Nullable | Description |
|-------|------|----------|-------------|
| `exchange` | `string` | no | Exchange name. |
| `symbol` | `string` | no | Unified symbol. |
| `interval` | `string` | no | Candle interval. |
| `open_time` | `int` | no | Candle open time, unix milliseconds. |
| `close_time` | `int` | no | Candle close time, unix milliseconds. |
| `open` | `float` | no | Open price. |
| `high` | `float` | no | High price. |
| `low` | `float` | no | Low price. |
| `close` | `float` | no | Close price. |
| `volume` | `float` | no | Base asset volume. |
| `quote_volume` | `float \| null` | yes | Quote asset volume. |
| `trades_count` | `int \| null` | yes | Number of trades in the candle. |
| `is_closed` | `bool` | no | Whether the candle is finalized. Default `true`. |
| `collected_at` | `string` | no | ISO 8601 UTC timestamp when the candle was stored. |

**`meta`:** `{"symbol": <str>, "interval": <str>, "count": <int>}`

---

### GET /ohlcv/{symbol}

Get OHLCV candles for a symbol within a time range. Both `start` and `end` are **required**.

**Authentication:** Required.

**Path parameters:**

| Parameter | Type | Format | Description |
|-----------|------|--------|-------------|
| `symbol` | `string` (`:path`) | `BTC/USDT` | Unified symbol with slash. |

**Query parameters:**

| Parameter | Type | Default | Constraints | Description |
|-----------|------|---------|-------------|-------------|
| `interval` | `string` | `"1h"` | None | Candle interval. |
| `start` | `int` | **required** | None | Start `open_time` in unix milliseconds (inclusive). |
| `end` | `int` | **required** | None | End `open_time` in unix milliseconds (inclusive). |
| `exchange` | `string \| null` | `null` | None | Filter by exchange. |
| `limit` | `int` | `1000` | `ge=1, le=10000` | Max rows returned. |
| `offset` | `int` | `0` | `ge=0` | Pagination offset. |

**Database query:** Queries `ohlcv_candles` table: `WHERE symbol = :symbol AND interval = :interval AND open_time >= :start AND open_time <= :end` (plus optional `exchange` filter), ordered by `open_time ASC`, with `OFFSET` and `LIMIT`. See `get_candles()` in `database.py` line 136.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" \
  "http://localhost:12020/ohlcv/BTC/USDT?interval=1h&start=1706742000000&end=1706749200000&limit=500"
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
      "open_time": 1706742000000,
      "close_time": 1706745599999,
      "open": 43150.0,
      "high": 43280.5,
      "low": 43100.0,
      "close": 43250.0,
      "volume": 1234.56,
      "quote_volume": 53345678.9,
      "trades_count": 45678,
      "is_closed": true,
      "collected_at": "2025-02-01T12:00:00+00:00"
    }
  ],
  "meta": {
    "symbol": "BTC/USDT",
    "interval": "1h",
    "count": 1
  }
}
```

**Response schema:** Same `CandleOut` schema as `/ohlcv/{symbol}/latest`.

**Error case -- missing start/end:**
```json
HTTP 400
{"detail": "Both start and end query params are required."}
```

---

### GET /correlations/{symbol}/{indicator_name}

Get values for a specific composite (cross-symbol) indicator for a symbol versus a benchmark.

**Authentication:** Required.

**Path parameters:**

| Parameter | Type | Format | Description |
|-----------|------|--------|-------------|
| `symbol` | `string` (`:path`) | `ETH/USDT` | Tracked symbol (matched against `symbol_a` in the database). Uses `:path` converter so the literal slash works in the URL. |
| `indicator_name` | `string` | e.g. `correlation_30d` | The composite indicator name to filter by. Everything before the last path segment is captured as `symbol`, the last segment is `indicator_name`. |

**Query parameters:**

| Parameter | Type | Default | Constraints | Description |
|-----------|------|---------|-------------|-------------|
| `interval` | `string` | `"1h"` | None | Candle interval. |
| `benchmark` | `string` | `"BTC/USDT"` | None | Benchmark symbol (matched against `symbol_b`). |
| `start` | `int \| null` | `null` | None | Start timestamp unix ms (inclusive). Optional. |
| `end` | `int \| null` | `null` | None | End timestamp unix ms (inclusive). Optional. |
| `limit` | `int` | `1000` | `ge=1, le=10000` | Max rows returned. |

**Database query:** Queries `composite_indicators` table: `WHERE symbol_a = :symbol AND interval = :interval AND indicator_name = :indicator_name AND symbol_b = :benchmark` (plus optional `timestamp >= :start` and `timestamp <= :end`), ordered by `timestamp ASC`, limited to `limit`. See `get_composite_indicators()` in `database.py`.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" \
  "http://localhost:12020/correlations/ETH/USDT/correlation_30d?interval=1h&benchmark=BTC/USDT&start=1706742000000&end=1706749200000&limit=100"
```

**Example response:**
```json
{
  "status": "ok",
  "data": [
    {
      "indicator_name": "correlation_30d",
      "module_name": "correlations",
      "symbol_a": "ETH/USDT",
      "symbol_b": "BTC/USDT",
      "interval": "1h",
      "timestamp": 1706742000000,
      "value": 0.87,
      "metadata": null
    }
  ],
  "meta": {
    "symbol": "ETH/USDT",
    "benchmark": "BTC/USDT",
    "interval": "1h",
    "indicator": "correlation_30d",
    "count": 1
  }
}
```

**Response schema (`data` array items) -- `CompositeIndicatorOut`:**

| Field | Type | Nullable | Description |
|-------|------|----------|-------------|
| `indicator_name` | `string` | no | Composite indicator identifier (e.g. `"correlation_30d"`). |
| `module_name` | `string` | no | Module that computed this indicator. |
| `symbol_a` | `string` | no | Tracked symbol (e.g. `"ETH/USDT"`). |
| `symbol_b` | `string` | no | Benchmark symbol (e.g. `"BTC/USDT"`). |
| `interval` | `string` | no | Candle interval. |
| `timestamp` | `int` | no | Unix milliseconds. |
| `value` | `float` | no | Indicator value. |
| `metadata` | `object \| null` | yes | Arbitrary JSON metadata. Stored as JSON text in DB column `metadata`, deserialized via `get_metadata()`. |

**`meta`:** `{"symbol": <str>, "benchmark": <str>, "interval": <str>, "indicator": <str>, "count": <int>}`

---

### GET /correlations/{symbol}

Get all composite indicators for a symbol versus a benchmark (no filter on `indicator_name`).

**Authentication:** Required.

**Path parameters:**

| Parameter | Type | Format | Description |
|-----------|------|--------|-------------|
| `symbol` | `string` (`:path`) | `ETH/USDT` | Tracked symbol (matched against `symbol_a`). |

**Query parameters:**

| Parameter | Type | Default | Constraints | Description |
|-----------|------|---------|-------------|-------------|
| `interval` | `string` | `"1h"` | None | Candle interval. |
| `benchmark` | `string` | `"BTC/USDT"` | None | Benchmark symbol (matched against `symbol_b`). |
| `start` | `int \| null` | `null` | None | Start timestamp unix ms (inclusive). Optional. |
| `end` | `int \| null` | `null` | None | End timestamp unix ms (inclusive). Optional. |
| `limit` | `int` | `1000` | `ge=1, le=10000` | Max rows returned. |

**Database query:** Same as the named-indicator correlations endpoint but without `indicator_name` filter. Returns all composite indicator types for the symbol/benchmark/interval. See `get_composite_indicators()` in `database.py`.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" \
  "http://localhost:12020/correlations/ETH/USDT?interval=1h&benchmark=BTC/USDT&limit=500"
```

**Example response:**
```json
{
  "status": "ok",
  "data": [
    {
      "indicator_name": "correlation_30d",
      "module_name": "correlations",
      "symbol_a": "ETH/USDT",
      "symbol_b": "BTC/USDT",
      "interval": "1h",
      "timestamp": 1706742000000,
      "value": 0.87,
      "metadata": null
    },
    {
      "indicator_name": "beta_30d",
      "module_name": "correlations",
      "symbol_a": "ETH/USDT",
      "symbol_b": "BTC/USDT",
      "interval": "1h",
      "timestamp": 1706742000000,
      "value": 1.12,
      "metadata": null
    }
  ],
  "meta": {
    "symbol": "ETH/USDT",
    "benchmark": "BTC/USDT",
    "interval": "1h",
    "count": 2
  }
}
```

**Response schema:** Same `CompositeIndicatorOut` schema as above.

**`meta`:** `{"symbol": <str>, "benchmark": <str>, "interval": <str>, "count": <int>}` (no `indicator` field).

---

### GET /indicators/available

List all registered indicator modules from the `module_registry` table.

**Authentication:** Required.

**Parameters:** None.

**Database query:** `SELECT * FROM module_registry`. See `api.py` line 244.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" http://localhost:12020/indicators/available
```

**Example response:**
```json
{
  "status": "ok",
  "data": [
    {
      "module_name": "moving_averages",
      "version": "1.0.0",
      "indicators_provided": ["sma_20", "sma_50", "ema_12", "ema_26"],
      "schedule": "0 * * * *",
      "is_enabled": true
    },
    {
      "module_name": "rsi",
      "version": "1.0.0",
      "indicators_provided": ["rsi_14"],
      "schedule": "0 * * * *",
      "is_enabled": true
    }
  ],
  "meta": {
    "total": 2
  }
}
```

**Response schema (`data` array items) -- `AvailableIndicator`:**

| Field | Type | Description |
|-------|------|-------------|
| `module_name` | `string` | Unique module identifier (e.g. `"moving_averages"`). |
| `version` | `string` | Module version string. |
| `indicators_provided` | `list[string]` | Indicator names this module computes. Stored as JSON in DB, deserialized via `get_indicators_provided()`. |
| `schedule` | `string` | Cron expression for scheduled execution. |
| `is_enabled` | `bool` | Whether the module is active. |

**`meta`:** `{"total": <int>}`

---

### GET /indicators/{symbol}/{indicator_name}

Get values for a specific indicator on a symbol.

**Authentication:** Required.

**Path parameters:**

| Parameter | Type | Format | Description |
|-----------|------|--------|-------------|
| `symbol` | `string` (`:path`) | `BTC/USDT` | Unified symbol. Note: because both `symbol` and `indicator_name` use `:path`, the URL is parsed such that everything before the last path segment is `symbol` and the last segment is `indicator_name`. Example: `/indicators/BTC/USDT/rsi_14` gives `symbol="BTC/USDT"`, `indicator_name="rsi_14"`. |
| `indicator_name` | `string` | e.g. `rsi_14` | The indicator name to filter by. |

**Query parameters:**

| Parameter | Type | Default | Constraints | Description |
|-----------|------|---------|-------------|-------------|
| `interval` | `string` | `"1h"` | None | Candle interval. |
| `start` | `int \| null` | `null` | None | Start timestamp unix ms (inclusive). Optional. |
| `end` | `int \| null` | `null` | None | End timestamp unix ms (inclusive). Optional. |
| `limit` | `int` | `1000` | `ge=1, le=10000` | Max rows returned. |

**Database query:** Queries `indicators` table: `WHERE symbol = :symbol AND interval = :interval AND indicator_name = :indicator_name` (plus optional `timestamp >= :start` and `timestamp <= :end`), ordered by `timestamp ASC`, limited to `limit`. See `get_indicators()` in `database.py` line 304.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" \
  "http://localhost:12020/indicators/BTC/USDT/rsi_14?interval=1h&start=1706742000000&end=1706749200000&limit=100"
```

**Example response:**
```json
{
  "status": "ok",
  "data": [
    {
      "indicator_name": "rsi_14",
      "module_name": "rsi",
      "symbol": "BTC/USDT",
      "interval": "1h",
      "timestamp": 1706742000000,
      "value": 62.5,
      "value_secondary": null,
      "value_tertiary": null,
      "metadata": null
    }
  ],
  "meta": {
    "symbol": "BTC/USDT",
    "interval": "1h",
    "indicator": "rsi_14",
    "count": 1
  }
}
```

**Response schema (`data` array items) -- `IndicatorOut`:**

| Field | Type | Nullable | Description |
|-------|------|----------|-------------|
| `indicator_name` | `string` | no | Indicator identifier (e.g. `"rsi_14"`, `"sma_20"`). |
| `module_name` | `string` | no | Module that computed this indicator. |
| `symbol` | `string` | no | Unified symbol. |
| `interval` | `string` | no | Candle interval. |
| `timestamp` | `int` | no | Unix milliseconds. |
| `value` | `float` | no | Primary indicator value. |
| `value_secondary` | `float \| null` | yes | Secondary value (e.g. signal line for MACD). |
| `value_tertiary` | `float \| null` | yes | Tertiary value (e.g. histogram for MACD). |
| `metadata` | `object \| null` | yes | Arbitrary JSON metadata. Stored as JSON text in DB column `metadata`, deserialized via `get_metadata()`. |

**`meta`:** `{"symbol": <str>, "interval": <str>, "indicator": <str>, "count": <int>}`

---

### GET /indicators/{symbol}

Get all indicators for a symbol (no filter on `indicator_name`).

**Authentication:** Required.

**Path parameters:**

| Parameter | Type | Format | Description |
|-----------|------|--------|-------------|
| `symbol` | `string` (`:path`) | `BTC/USDT` | Unified symbol. |

**Query parameters:**

| Parameter | Type | Default | Constraints | Description |
|-----------|------|---------|-------------|-------------|
| `interval` | `string` | `"1h"` | None | Candle interval. |
| `start` | `int \| null` | `null` | None | Start timestamp unix ms (inclusive). |
| `end` | `int \| null` | `null` | None | End timestamp unix ms (inclusive). |
| `limit` | `int` | `1000` | `ge=1, le=10000` | Max rows returned. |

**Database query:** Same as the named-indicator endpoint but without `indicator_name` filter. Returns all indicator types for the symbol/interval. See `get_indicators()` in `database.py` line 304.

**Example request:**
```bash
curl -H "X-API-Key: YOUR_KEY" \
  "http://localhost:12020/indicators/BTC/USDT?interval=1h&limit=500"
```

**Example response:**
```json
{
  "status": "ok",
  "data": [
    {
      "indicator_name": "sma_20",
      "module_name": "moving_averages",
      "symbol": "BTC/USDT",
      "interval": "1h",
      "timestamp": 1706742000000,
      "value": 43200.0,
      "value_secondary": null,
      "value_tertiary": null,
      "metadata": null
    },
    {
      "indicator_name": "rsi_14",
      "module_name": "rsi",
      "symbol": "BTC/USDT",
      "interval": "1h",
      "timestamp": 1706742000000,
      "value": 62.5,
      "value_secondary": null,
      "value_tertiary": null,
      "metadata": null
    }
  ],
  "meta": {
    "symbol": "BTC/USDT",
    "interval": "1h",
    "count": 2
  }
}
```

**Response schema:** Same `IndicatorOut` schema as above.

**`meta`:** `{"symbol": <str>, "interval": <str>, "count": <int>}` (no `indicator` field).

---

## Error Responses

### Standard Error Format

FastAPI returns errors as:

```json
{
  "detail": "<error message string>"
}
```

### Status Codes

| Code | Condition | Detail |
|------|-----------|--------|
| `400` | Missing required `start`/`end` on `GET /ohlcv/{symbol}` | `"Both start and end query params are required."` |
| `403` | Invalid or missing API key (when `MA_API_KEY` is set) | `"Invalid or missing API key"` |
| `422` | Validation error (e.g. `limit` out of range, wrong type) | FastAPI auto-generated validation error body (array of error objects with `loc`, `msg`, `type` fields). |

**422 validation error example:**
```json
{
  "detail": [
    {
      "type": "greater_than_equal",
      "loc": ["query", "limit"],
      "msg": "Input should be greater than or equal to 1",
      "input": "0",
      "ctx": {"ge": 1}
    }
  ]
}
```

---

## How to Add a New Endpoint

Step-by-step instructions for an AI agent to add a new API endpoint:

### 1. Define the database query (if needed)

File: `market_analysis/core/database.py`

Add a new function that creates a session, runs a query, and returns ORM row objects. Follow the existing pattern:

```python
def get_something(symbol: str, ...) -> list[SomeRow]:
    session = get_session()
    try:
        q = session.query(SomeRow).filter(...)
        q = q.order_by(SomeRow.timestamp.asc()).limit(limit)
        return q.all()
    finally:
        session.close()
```

### 2. Define the response model (if the existing ones are insufficient)

File: `market_analysis/api.py`

Add a Pydantic `BaseModel` subclass near the top of the file (after line ~100):

```python
class NewThingOut(BaseModel):
    field_a: str
    field_b: float | None = None
```

### 3. Add a helper to convert ORM row to dict

File: `market_analysis/api.py`

Add a `_thing_to_dict(row) -> dict[str, Any]` function in the helpers section (~line 109):

```python
def _thing_to_dict(row) -> dict[str, Any]:
    return NewThingOut(
        field_a=row.field_a,
        field_b=row.field_b,
    ).model_dump()
```

### 4. Add the route handler

File: `market_analysis/api.py`

Add a new `@router.get(...)` function in the endpoints section (~line 160+):

```python
@router.get("/new-endpoint/{symbol:path}", response_model=ApiResponse)
async def new_endpoint(
    symbol: str,
    some_param: str = Query("default"),
    _: None = Depends(verify_api_key),
) -> ApiResponse:
    """Docstring for OpenAPI docs."""
    rows = get_something(symbol=symbol, ...)
    return ApiResponse(
        data=[_thing_to_dict(r) for r in rows],
        meta={"symbol": symbol, "count": len(rows)},
    )
```

Key points:
- Use `{symbol:path}` for symbol path params to handle the `/` in `BTC/USDT`.
- Always include `_: None = Depends(verify_api_key)` for authentication.
- Return `ApiResponse` with `data` and optional `meta`.
- Import any new database functions at the top of the file from `market_analysis.core.database`.

### 5. (If new table needed) Add the ORM model

File: `market_analysis/core/models.py`

Add a new class inheriting from `Base` with `__tablename__`, columns, and constraints. Tables are auto-created on startup via `Base.metadata.create_all(engine)` in `database.py`.

### 6. No router registration needed

The single `router` in `api.py` is already included in the app via `app.include_router(router)` in `main.py` line 51. New `@router.get()`/`@router.post()` decorators are automatically picked up.

### 7. Route ordering matters

FastAPI matches routes in declaration order. If you add a route like `/indicators/{symbol:path}` it must be declared **after** any fixed-prefix routes like `/indicators/available`, otherwise `available` would be captured as a symbol. The current code already handles this correctly.

---

## Environment Variables Summary

| Variable | Default | Description |
|----------|---------|-------------|
| `MA_PORT` | `12020` | API server port. |
| `MA_DB_PATH` | `data/market_analysis.db` | SQLite database file path. |
| `MA_API_KEY` | `""` (empty = auth disabled) | API key for `X-API-Key` header. |
| `MA_LOG_LEVEL` | `INFO` | Logging level. |
| `MA_BACKFILL_DAYS` | `30` | Days of historical data to backfill. |
| `MA_EXCHANGES` | `binance,okx,gateio,bybit` | Comma-separated enabled exchanges. |
| `MA_INTERVALS` | `1m,5m,15m,1h,1d` | Comma-separated candle intervals. |
| `MA_SYMBOLS` | 20 default pairs | Comma-separated symbols (e.g. `BTC/USDT,ETH/USDT`). |

---

## Database Tables Referenced by API

| Table | Endpoints | Primary Key | Unique Constraint |
|-------|-----------|-------------|-------------------|
| `ohlcv_candles` | `/ohlcv/*` | `id` (auto) | `(exchange, symbol, interval, open_time)` |
| `collection_state` | `/status` | `id` (auto) | `(exchange, symbol, interval)` |
| `indicators` | `/indicators/*` | `id` (auto) | `(indicator_name, symbol, interval, timestamp)` |
| `module_registry` | `/indicators/available` | `id` (auto) | `(module_name)` |
| `composite_indicators` | `/correlations/*` | `id` (auto) | `(indicator_name, symbol_a, symbol_b, interval, timestamp)` |

All timestamps in the database and API are **unix milliseconds** (not seconds).
