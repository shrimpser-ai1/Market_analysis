# INDICATORS.md -- Analytics Modules Reference

This document describes every analytics module in the `market_analysis.modules` package. It is written for AI agents that need to understand, modify, or extend the indicator system.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Core Data Types](#core-data-types)
3. [Math Utilities](#math-utilities)
4. [Module Reference](#module-reference)
   - [MovingAveragesModule](#movingaveragesmodule)
   - [RSIModule](#rsimodule)
   - [MACDModule](#macdmodule)
   - [BollingerModule](#bollingermodule)
   - [VolatilityModule](#volatilitymodule)
   - [CorrelationModule](#correlationmodule)
5. [Engine Orchestration](#engine-orchestration)
6. [How to Add a New Module](#how-to-add-a-new-module)

---

## Architecture Overview

### Module Categories

Modules are split into two lists in `market_analysis/modules/__init__.py`:

| List | Contents | Engine Function | DB Table |
|------|----------|-----------------|----------|
| `STANDARD_MODULES` | `MovingAveragesModule`, `RSIModule`, `MACDModule`, `BollingerModule`, `VolatilityModule` | `run_module()` / `run_module_all()` | `indicators` |
| `CORRELATION_MODULES` | `CorrelationModule` | `run_correlation_module()` | `composite_indicators` |
| `ALL_MODULES` | Union of the above two lists | -- | -- |

Standard modules operate on a single symbol's OHLCV data. Correlation modules require two symbols' close arrays (a target symbol and a benchmark) and are executed through a separate engine path.

### Execution Flow (Summary)

```
config.SYMBOLS x config.INTERVALS
    -> get_latest_candles(symbol, interval, limit=500)
    -> _candles_to_arrays() -> 6 numpy arrays (open_times, opens, highs, lows, closes, volumes)
    -> module.compute(open_times, opens, highs, lows, closes, volumes)
    -> list[IndicatorOutput]
    -> _save_outputs() -> INSERT OR REPLACE INTO indicators
```

For correlation modules the flow differs -- see [CorrelationModule](#correlationmodule) and [Engine Orchestration](#engine-orchestration).

---

## Core Data Types

### IndicatorOutput (base_module.py)

Produced by every module's `compute()` method. This is the in-memory transport object between modules and the engine's save logic.

```
File: market_analysis/modules/base_module.py
```

| Field | Type | Description |
|-------|------|-------------|
| `name` | `str` | Indicator name, e.g. `"sma_20"`, `"rsi_14"` |
| `timestamp` | `int` | `open_time` of the candle (unix ms) |
| `value` | `float` | Primary value |
| `value_secondary` | `float \| None` | Second value (e.g. MACD signal, BB upper) |
| `value_tertiary` | `float \| None` | Third value (e.g. MACD histogram, BB lower) |

NaN values from numpy are never stored -- modules skip `np.isnan()` entries before appending `IndicatorOutput`.

### IndicatorResult (core/types.py)

Database-level representation. Adds `module_name`, `symbol`, `interval`, `metadata` on top of `IndicatorOutput` fields.

```
File: market_analysis/core/types.py
```

### CompositeIndicatorResult (core/types.py)

Database-level representation for cross-symbol indicators. Uses `symbol_a` (target) and `symbol_b` (benchmark) instead of a single `symbol`. Only has `value` (no secondary/tertiary).

### OHLCVCandle (core/types.py)

Input candle representation with fields: `exchange`, `symbol`, `interval`, `open_time`, `close_time`, `open`, `high`, `low`, `close`, `volume`, `quote_volume`, `trades_count`, `is_closed`.

### BaseModule (base_module.py)

Abstract base class. Every module must implement:

| Property/Method | Type | Description |
|-----------------|------|-------------|
| `module_name` | `str` (abstract property) | Unique identifier, e.g. `"moving_averages"` |
| `indicators_provided` | `list[str]` (abstract property) | Exact indicator names this module writes to DB |
| `version` | `str` (default `"1.0.0"`) | Module version |
| `min_candles` | `int` (default `1`) | Minimum input array length for any output |
| `compute(open_times, opens, highs, lows, closes, volumes)` | `list[IndicatorOutput]` (abstract) | Main computation. Arrays are sorted ascending by `open_time`, all same length, dtypes `int64`/`float64`. |

Modules are **stateless** -- they recompute from the full array each call.

---

## Math Utilities

```
File: market_analysis/modules/math_utils.py
```

Two shared functions used by multiple modules:

### `sma(data, period) -> np.ndarray`

Simple Moving Average via cumulative-sum trick.

- Output length = input length, positions `[0, period-2]` are `NaN`.
- Formula at index `i` (for `i >= period - 1`):
  ```
  SMA[i] = (data[i - period + 1] + data[i - period + 2] + ... + data[i]) / period
  ```
- If `len(data) < period`, returns all-NaN array.

### `ema(data, period) -> np.ndarray`

Exponential Moving Average with SMA seed.

- Output length = input length, positions `[0, period-2]` are `NaN`.
- Multiplier: `alpha = 2 / (period + 1)`
- Seed: `EMA[period-1] = mean(data[0:period])`
- Recurrence for `i >= period`:
  ```
  EMA[i] = alpha * data[i] + (1 - alpha) * EMA[i-1]
  ```
- If `len(data) < period`, returns all-NaN array.

---

## Module Reference

---

### MovingAveragesModule

| Property | Value |
|----------|-------|
| File | `market_analysis/modules/moving_averages.py` |
| Class | `MovingAveragesModule` |
| `module_name` | `"moving_averages"` |
| `min_candles` | `200` |
| `indicators_provided` | `["sma_7", "ema_7", "sma_20", "ema_20", "sma_50", "ema_50", "sma_200", "ema_200"]` |

**Periods**: `[7, 20, 50, 200]`

**Input arrays used**: `closes`, `open_times`

**Formulas**: See [sma](#smadata-period---npndarray) and [ema](#emadata-period---npndarray) in Math Utilities.

**Output mapping** (per period `P`):

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `sma_{P}` | `SMA(closes, P)` rounded to 8 decimals | `None` | `None` |
| `ema_{P}` | `EMA(closes, P)` rounded to 8 decimals | `None` | `None` |

**NaN behavior**: SMA outputs start at index `P-1`; EMA outputs start at index `P-1`. All NaN positions are skipped (no IndicatorOutput emitted). With `min_candles=200`, the engine guarantees at least 200 candles, so all four periods will produce output.

---

### RSIModule

| Property | Value |
|----------|-------|
| File | `market_analysis/modules/rsi.py` |
| Class | `RSIModule` |
| `module_name` | `"rsi"` |
| `min_candles` | `15` (`PERIOD + 1`) |
| `indicators_provided` | `["rsi_14"]` |

**Input arrays used**: `closes`, `open_times`

**Formula** (Wilder's RSI):

1. Compute price deltas: `delta[i] = closes[i+1] - closes[i]` for `i in [0, n-2]`
2. Separate gains and losses:
   - `gain[i] = delta[i]` if `delta[i] > 0` else `0`
   - `loss[i] = -delta[i]` if `delta[i] < 0` else `0`
3. First averages (simple mean over first 14 deltas):
   - `avg_gain = mean(gains[0:14])`
   - `avg_loss = mean(losses[0:14])`
4. Wilder's smoothing for subsequent values:
   ```
   avg_gain = (avg_gain * 13 + gains[i]) / 14
   avg_loss = (avg_loss * 13 + losses[i]) / 14
   ```
5. RSI formula:
   ```
   RS = avg_gain / avg_loss
   RSI = 100 - (100 / (1 + RS))
   ```

**Output mapping**:

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `rsi_14` | RSI rounded to 4 decimals, range `[0, 100]` | `None` | `None` |

**Edge cases**:
- If `avg_loss == 0` (no downward movement), RSI = `100.0`.
- First valid output is at index `period` (i.e., index 14 with 0-based indexing). Positions `[0, 13]` are NaN.
- Requires at least `period + 1 = 15` candles (14 deltas needed for the first average).

---

### MACDModule

| Property | Value |
|----------|-------|
| File | `market_analysis/modules/macd.py` |
| Class | `MACDModule` |
| `module_name` | `"macd"` |
| `min_candles` | `35` (`SLOW + SIGNAL = 26 + 9`) |
| `indicators_provided` | `["macd_12_26_9"]` |

**Input arrays used**: `closes`, `open_times`

**Parameters**: `FAST=12`, `SLOW=26`, `SIGNAL=9`

**Formula**:

1. MACD Line:
   ```
   MACD[i] = EMA(closes, 12)[i] - EMA(closes, 26)[i]
   ```
   First valid at index 25 (when both EMAs have values).

2. Signal Line:
   ```
   Signal = EMA(MACD_valid_values, 9)
   ```
   Computed by extracting only non-NaN MACD values, applying EMA(9), then mapping back to original indices.

3. Histogram:
   ```
   Histogram[i] = MACD[i] - Signal[i]
   ```

**Output mapping** (single indicator name for all three values):

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `macd_12_26_9` | MACD line, rounded 8 decimals | Signal line, rounded 8 decimals (or `None` if NaN) | Histogram, rounded 8 decimals (or `None` if NaN) |

**NaN behavior**: An IndicatorOutput is emitted whenever the MACD line is valid. The signal and histogram may be `None` for the first few MACD values before enough data accumulates for the 9-period EMA of the MACD line.

---

### BollingerModule

| Property | Value |
|----------|-------|
| File | `market_analysis/modules/bollinger.py` |
| Class | `BollingerModule` |
| `module_name` | `"bollinger"` |
| `min_candles` | `20` |
| `indicators_provided` | `["bb_20_2", "bb_width_20", "bb_pctb_20"]` |

**Input arrays used**: `closes`, `open_times`

**Parameters**: `PERIOD=20`, `NUM_STD=2.0`

**Internal helper**: `_rolling_std(data, period)` -- rolling **population** standard deviation (uses `np.std` without ddof, i.e., `ddof=0`).

**Formulas**:

1. Middle Band:
   ```
   Middle[i] = SMA(closes, 20)[i]
   ```

2. Upper / Lower Bands:
   ```
   Upper[i] = Middle[i] + 2 * std_pop(closes[i-19:i+1])
   Lower[i] = Middle[i] - 2 * std_pop(closes[i-19:i+1])
   ```

3. Bandwidth:
   ```
   BB_Width[i] = (Upper[i] - Lower[i]) / Middle[i]
   ```
   Skipped if `Middle[i] == 0`.

4. Percent B (%B):
   ```
   %B[i] = (closes[i] - Lower[i]) / (Upper[i] - Lower[i])
   ```
   Skipped if `Upper[i] == Lower[i]` (zero band range).

**Output mapping** (three separate indicator names):

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `bb_20_2` | Middle band (SMA), 8 decimals | Upper band, 8 decimals | Lower band, 8 decimals |
| `bb_width_20` | Bandwidth ratio, 8 decimals | `None` | `None` |
| `bb_pctb_20` | %B value, 8 decimals | `None` | `None` |

**Edge cases**:
- All three indicators share the same NaN boundary (index 19 onward).
- `bb_width` is omitted for a candle if the middle band is exactly 0 (theoretical edge case).
- `bb_pctb` is omitted if the band range is exactly 0 (flat price over 20 candles).
- `%B > 1.0` means price is above the upper band; `%B < 0.0` means price is below the lower band.

---

### VolatilityModule

| Property | Value |
|----------|-------|
| File | `market_analysis/modules/volatility.py` |
| Class | `VolatilityModule` |
| `module_name` | `"volatility"` |
| `min_candles` | `31` (`max(14+1, 30+1)`) |
| `indicators_provided` | `["atr_14", "hvol_30"]` |

**Input arrays used**: ATR uses `highs`, `lows`, `closes`, `open_times`. HVOL uses `closes`, `open_times`.

#### ATR (Average True Range)

**Parameters**: `ATR_PERIOD=14`

**Formula**:

1. True Range:
   ```
   TR[0] = high[0] - low[0]
   TR[i] = max(high[i] - low[i], |high[i] - close[i-1]|, |low[i] - close[i-1]|)   for i >= 1
   ```

2. First ATR (simple mean of TR values from index 1 to `period`):
   ```
   ATR[period] = mean(TR[1:period+1])
   ```

3. Wilder's smoothing:
   ```
   ATR[i] = (ATR[i-1] * 13 + TR[i]) / 14    for i > period
   ```

**Output mapping**:

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `atr_14` | ATR value, 8 decimals | `None` | `None` |

First valid output at index 14. Requires `>= 15` candles.

#### Historical Volatility

**Parameters**: `HVOL_PERIOD=30`, `annualize=365`

**Formula**:

1. Log returns:
   ```
   r[i] = ln(closes[i+1] / closes[i])    for i in [0, n-2]
   ```

2. Rolling sample standard deviation over 30 returns (uses `ddof=1`):
   ```
   std_sample = std(r[i-29:i+1], ddof=1)
   ```

3. Annualize and convert to percentage:
   ```
   HVOL[i+1] = std_sample * sqrt(365) * 100
   ```

**Output mapping**:

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `hvol_30` | Annualized volatility %, 4 decimals | `None` | `None` |

First valid output at index 31. Requires `>= 31` candles.

**Important note on standard deviation**: ATR's `_rolling_std` (in bollinger.py) uses population std (`ddof=0`). HVOL uses sample std (`ddof=1`). This is intentional -- HVOL follows the standard financial convention for realized volatility estimation.

---

### CorrelationModule

| Property | Value |
|----------|-------|
| File | `market_analysis/modules/correlation.py` |
| Class | `CorrelationModule` |
| `module_name` | `"correlation"` |
| `min_candles` | `31` (`PERIOD + 1`) |
| `indicators_provided` | `["corr_btc_30"]` |

**This module does NOT use the standard `compute()` path.** Calling `compute()` returns an empty list and logs a debug message. The actual computation happens via `compute_correlation()`, which is invoked by the engine's `run_correlation_module()` function.

#### The Special Correlation Path

The standard `compute()` receives OHLCV arrays for a single symbol. Correlation requires **two** symbols' close prices. The engine handles this via `run_correlation_module()`:

1. For each interval, fetch benchmark (BTC/USDT) candles.
2. Build a `{timestamp: close_price}` lookup map from benchmark candles.
3. For each non-benchmark symbol, fetch its candles.
4. **Align timestamps**: only keep candles where both benchmark and symbol have data at the same `open_time`.
5. Call `module.compute_correlation(aligned_times, benchmark_closes, symbol_closes)`.
6. Save results to `composite_indicators` table (not `indicators`).

#### `compute_correlation(open_times, benchmark_closes, symbol_closes)`

**Input**: Three numpy arrays of equal length (already aligned by engine).

**Formula** (Rolling Pearson Correlation on log returns):

1. Log returns for each series:
   ```
   x_ret[i] = ln(benchmark_closes[i+1] / benchmark_closes[i])
   y_ret[i] = ln(symbol_closes[i+1] / symbol_closes[i])
   ```

2. Rolling window of size 30 over returns. For each window:
   ```
   corr = cov(x_window, y_window) / (std(x_window) * std(y_window))
   ```
   Where `cov` and `std` use population formulas (no ddof).

3. Output range: `[-1.0, 1.0]`

**Output mapping**:

| Indicator Name | `value` | `value_secondary` | `value_tertiary` |
|----------------|---------|-------------------|-------------------|
| `corr_btc_30` | Pearson correlation coefficient, 6 decimals | `None` | `None` |

**Edge cases**:
- If either series has zero standard deviation in the window (flat price), correlation is set to `0.0`.
- First valid output at index `period + 1 = 31` (30 returns needed, which requires 31 prices).
- The benchmark symbol is `"BTC/USDT"` by default. The symbol is never correlated against itself (skipped).

#### Database Storage

Correlation results go to the `composite_indicators` table, not `indicators`:

| Column | Value |
|--------|-------|
| `indicator_name` | `"corr_btc_30"` |
| `module_name` | `"correlation"` |
| `symbol_a` | Target symbol (e.g. `"ETH/USDT"`) |
| `symbol_b` | Benchmark symbol (`"BTC/USDT"`) |
| `interval` | Candle interval |
| `timestamp` | `open_time` (unix ms) |
| `value` | Correlation coefficient |
| `metadata` | `None` |

---

## Engine Orchestration

```
File: market_analysis/modules/engine.py
```

The engine provides three public functions that run modules and persist results.

### Constants

| Name | Value | Description |
|------|-------|-------------|
| `LOOKBACK_CANDLES` | `500` | Default number of recent candles to fetch per symbol/interval |

### `run_module(module, symbol, interval, exchange=None, lookback=500) -> int`

Runs a single standard module for one symbol/interval pair.

**Flow**:
1. `get_latest_candles(symbol, interval, limit=lookback, exchange=exchange)` -- fetches from DB.
2. If `len(candles) < module.min_candles`, skip (return 0).
3. `_candles_to_arrays(candles)` -- converts list of `OHLCVCandleRow` objects to 6 numpy arrays:
   - `open_times` (int64), `opens` (float64), `highs` (float64), `lows` (float64), `closes` (float64), `volumes` (float64)
4. `module.compute(open_times, opens, highs, lows, closes, volumes)` -- returns `list[IndicatorOutput]`.
5. `_save_outputs(outputs, module_name, symbol, interval)` -- batch `INSERT OR REPLACE INTO indicators` with `UPSERT_BATCH_SIZE` rows per transaction.
6. Returns count of saved rows.

On exception in `compute()`, logs the traceback and returns 0.

### `run_module_all(module, symbols=None, intervals=None, exchange=None) -> int`

Iterates over all `symbols x intervals` (defaults from `config.SYMBOLS` and `config.INTERVALS`), calling `run_module()` for each. Returns total saved count.

### `run_correlation_module(module, benchmark_symbol="BTC/USDT", symbols=None, intervals=None, exchange=None, lookback=500) -> int`

Runs a correlation module across all symbols vs. the benchmark.

**Flow**:
1. For each interval:
   a. Fetch benchmark candles, convert to arrays, build `{timestamp: close}` map.
   b. For each symbol (skip if `symbol == benchmark_symbol`):
      - Fetch symbol candles, convert to arrays.
      - **Timestamp alignment**: iterate symbol timestamps; keep only those present in the benchmark map. Produces three aligned arrays: `times_arr`, `bench_arr`, `sym_arr`.
      - If aligned length < `module.min_candles`, skip.
      - Call `module.compute_correlation(times_arr, bench_arr, sym_arr)`.
      - `_save_composite_outputs(outputs, module_name, symbol, benchmark_symbol, interval)` -- batch `INSERT OR REPLACE INTO composite_indicators`.
2. Returns total saved count.

### Database Tables Used

**`indicators`** table columns (for standard modules):
`indicator_name`, `module_name`, `symbol`, `interval`, `timestamp`, `value`, `value_secondary`, `value_tertiary`, `metadata`

**`composite_indicators`** table columns (for correlation):
`indicator_name`, `module_name`, `symbol_a`, `symbol_b`, `interval`, `timestamp`, `value`, `metadata`

Both use `INSERT OR REPLACE` (SQLite upsert semantics).

---

## How to Add a New Module

Step-by-step instructions for an AI agent adding a new indicator module.

### Step 1: Create the module file

Create `market_analysis/modules/your_module.py`:

```python
"""Description of your module."""

import numpy as np

from market_analysis.modules.base_module import BaseModule, IndicatorOutput
# Optionally import shared math:
# from market_analysis.modules.math_utils import sma, ema


class YourModule(BaseModule):

    @property
    def module_name(self) -> str:
        return "your_module"          # unique string identifier

    @property
    def indicators_provided(self) -> list[str]:
        return ["indicator_name_1"]   # exact names that will be stored in DB

    @property
    def min_candles(self) -> int:
        return 50                     # minimum array length for valid output

    def compute(
        self,
        open_times: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ) -> list[IndicatorOutput]:
        outputs: list[IndicatorOutput] = []

        # Your computation here. Use numpy arrays.
        # Skip NaN positions:
        #   if np.isnan(result[i]):
        #       continue

        # Append results:
        #   outputs.append(IndicatorOutput(
        #       name="indicator_name_1",
        #       timestamp=int(open_times[i]),
        #       value=round(result[i], 8),
        #       value_secondary=...,   # or None
        #       value_tertiary=...,    # or None
        #   ))

        return outputs
```

### Step 2: Register the module

Edit `market_analysis/modules/__init__.py`:

```python
from market_analysis.modules.your_module import YourModule

# Add to the appropriate list:
STANDARD_MODULES: list[BaseModule] = [
    MovingAveragesModule(),
    RSIModule(),
    MACDModule(),
    BollingerModule(),
    VolatilityModule(),
    YourModule(),               # <-- add here
]
```

If your module is a cross-symbol module (like correlation), add it to `CORRELATION_MODULES` instead, and implement a `compute_correlation()` method following the pattern in `CorrelationModule`.

### Step 3: Verify

- Ensure `module_name` is unique across all modules.
- Ensure each string in `indicators_provided` is unique across all modules.
- Ensure `min_candles` is correct -- the engine will skip execution if fewer candles are available.
- Ensure `compute()` never emits `IndicatorOutput` with NaN in `value`.
- Rounding conventions: prices use 8 decimals, ratios/percentages use 4-6 decimals.

### Step 4: Run

For standard modules:
```python
from market_analysis.modules.engine import run_module_all
from market_analysis.modules.your_module import YourModule

count = run_module_all(YourModule())
```

No database migration is needed -- the `indicators` table uses `INSERT OR REPLACE` with the indicator name as part of the key.

---

## Complete Indicator Registry

Summary of all indicator names written to the database:

| Indicator Name | Module | DB Table | `value` | `value_secondary` | `value_tertiary` |
|----------------|--------|----------|---------|-------------------|-------------------|
| `sma_7` | `moving_averages` | `indicators` | SMA(7) of closes | -- | -- |
| `ema_7` | `moving_averages` | `indicators` | EMA(7) of closes | -- | -- |
| `sma_20` | `moving_averages` | `indicators` | SMA(20) of closes | -- | -- |
| `ema_20` | `moving_averages` | `indicators` | EMA(20) of closes | -- | -- |
| `sma_50` | `moving_averages` | `indicators` | SMA(50) of closes | -- | -- |
| `ema_50` | `moving_averages` | `indicators` | EMA(50) of closes | -- | -- |
| `sma_200` | `moving_averages` | `indicators` | SMA(200) of closes | -- | -- |
| `ema_200` | `moving_averages` | `indicators` | EMA(200) of closes | -- | -- |
| `rsi_14` | `rsi` | `indicators` | RSI value [0-100] | -- | -- |
| `macd_12_26_9` | `macd` | `indicators` | MACD line | Signal line | Histogram |
| `bb_20_2` | `bollinger` | `indicators` | Middle band (SMA20) | Upper band | Lower band |
| `bb_width_20` | `bollinger` | `indicators` | Bandwidth ratio | -- | -- |
| `bb_pctb_20` | `bollinger` | `indicators` | %B value | -- | -- |
| `atr_14` | `volatility` | `indicators` | ATR value | -- | -- |
| `hvol_30` | `volatility` | `indicators` | Annualized vol % | -- | -- |
| `corr_btc_30` | `correlation` | `composite_indicators` | Pearson corr [-1,1] | -- | -- |
