---
name: backtest-correctness
description: Checklist to apply to EVERY change that touches the qbt engine, events, orders, execution, portfolio, data handler or strategies - no look-ahead, determinism, costs on, event-ordering invariants - and how to write the regression test that proves each one. Use before editing src/qbt/{engine,events,orders,instruments}.py, src/qbt/execution/, src/qbt/portfolio/, src/qbt/data/handler.py or src/qbt/strategy/.
---

# Backtest correctness checklist

A backtest is only worth something if it could not have known the future, would
produce the same answer twice, and paid for its trades. Before finishing any change
in the simulation core, walk this list and make sure a test covers each item you
touched.

## 1. No look-ahead

* A bar's data becomes visible only after that bar closes. Strategies receive a
  `DataView`; its buffers are filled one row per bar (`DataHandler.stream`). Never pass
  the `DataHandler`, raw frames or arrays to a strategy.
* A signal computed on bar `t` fills no earlier than bar `t+1` open
  (`SimulatedBroker.latency_bars >= 1`, enforced in `__post_init__`). The `EventQueue`
  raises `CausalityError` if anything schedules a `FILL(t)` after `ORDER(t)` was processed.
* Sizing at bar `t` may use bar `t`'s close (it is known at decision time), but the
  execution price is the *next* bar's open (or limit/stop), never `t`'s close.
* Futures roll decisions use only the weekday calendar and expiry dates (known in advance),
  never future prices, and adjusted prices are *forward*-adjusted
  (`qbt.data.futures.build_continuous`; test
  `tests/regression/test_futures_lookahead.py`).
* Anything that limits a fill at the open (participation caps, impact models) may only use
  information from earlier bars - e.g. the previous bar's volume, never the same day's.

**Regression tests to keep green / extend:**
* `tests/regression/test_lookahead.py::test_cheater_blocked_by_api` - `LookAheadCheater`
  raises `LookAheadError`.
* `::test_cheater_reading_internals_sees_nan` - raw buffer peeking gets NaN, no trades.
* `::test_future_perturbation_invariance` - perturb all data after date D; every order and
  equity value up to D must be identical.
* `tests/unit/test_engine.py::test_fill_never_on_signal_bar`.

When adding a new data accessor to `DataView`, add a test that addressing `now + 1`
raises `LookAheadError`.

## 2. Determinism

* Same config + same data snapshot => byte-identical `result_hash` (`qbt.runner.result_hash`
  hashes float bit patterns of every equity value and fill).
* No wall-clock, no unseeded randomness, no iteration over unordered sets in the core.
  Sort symbols (`align_panel` sorts) and break ties by id (orders FIFO, sells before buys).
* Random tools (bootstrap, synthetic data) take an explicit `seed`.

**Test:** `tests/regression/test_determinism.py`.

## 3. Costs are always on

* Default `BacktestConfig.costs.enabled = True`; `ZeroCostModel` exists only for the
  costs-on vs costs-off comparison and must be labelled as such in any report.
* Cost arithmetic is tested against hand-computed numbers
  (`tests/unit/test_costs.py`). If you change a rate in `config/nse_costs.toml`, update
  the hand-computed test and the source/date comment in the TOML.
* Futures rolls charge a round trip of costs (`SimulatedBroker.roll_fills`).

## 4. Data honesty

* Adjusted prices (splits/dividends) for equities are a documented choice
  (`YFinanceSource`, `docs/DATA_AND_COSTS.md`). Never mix adjusted and unadjusted series silently.
* Current-constituent universes carry survivorship bias. Any result on `NIFTY50` must say so.
* Synthetic data is for tests/demos only and must contain `SYNTHETIC` in its name.

## 5. Event-ordering invariants

* Queue order is `(timestamp, EventType, seq)` with `MARKET < FILL < SIGNAL < ORDER`.
* Popped keys are strictly increasing (property test
  `tests/property/test_properties.py::test_queue_yields_sorted`).
* Order lifecycle transitions only along `LEGAL_TRANSITIONS` (`tests/unit/test_orders.py`
  enumerates every legal and illegal pair).
* Quantity conservation: `filled_qty <= quantity`; sum of fills == `filled_qty`.
* Accounting identity: `equity == initial + realised + unrealised - costs` (property test).

## How to write the regression test

1. Reproduce the bug/feature on the smallest dataset possible - prefer the deterministic
   helpers in `tests/helpers.py` (`synthetic_frames`, `make_bars`) or the real sample in
   `tests/fixtures/`.
2. Assert on *behaviour* (orders, fills, equity values), not on implementation details.
3. Run `make test` and `make typecheck` before declaring done.
