# Results

> **Generated** by `scripts/make_report.py` from `reports/results.json`, which was written by `scripts/run_reference_backtests.py` at 2026-12-03T23:48:17+00:00 (git `c1c1c26`) on Apple M1, 8 logical CPUs, 8.00 GB RAM, Python 3.14.6. Do not edit by hand.

## Read this first

* **Survivorship bias.** The equity universe is the *current* NIFTY 50 list applied to history. Names that were dropped from the index (often after underperforming) are missing and recent winners are included from 2015. Absolute returns of the equity strategies are therefore biased upward. Compare them with the **same-universe equal-weight benchmark** (`equal_weight_nifty50`), which carries the same bias, not with the index.
* **Daily bars only** (EOD). Fills at the next session's open (or limit/stop); no intraday fidelity.
* **Costs are on** in every headline number: brokerage, STT, exchange charges, SEBI fee, stamp duty, GST (dated schedule) plus 5 bps slippage per fill. Frictionless numbers are shown only for comparison.
* `^NSEI` is a **price** index (no dividends); equities are dividend-adjusted. The index benchmark understates total return by roughly the dividend yield.
* Starting capital ₹1.00 cr; risk-free rate 0 in Sharpe.
* **Common scoring windows.** Data starts earlier (equities 2015, futures 2019) to warm up indicators; every strategy *and* benchmark is scored only from the same live date (shown in the period column), so no row compares a flat warm-up with an invested benchmark.
* Futures are executed and marked at the traded prices of the front contract; signals use a forward-adjusted series; each monthly roll is two real trades. **No interest is credited on futures collateral**, so absolute futures returns are understated by about the cost of carry (measured below); compare futures strategies with the futures benchmark.

## Data actually used

| dataset | instruments | first bar | last bar | bars | validation flags (soft) | data hash |
|---|---|---|---|---|---|---|
| equities | 50 | 2015-01-01 | 2026-11-30 | 139,748 | outlier_return: 3, extra_session: 413 | `896b8e00884f` |
| indices | 2 | 2015-01-01 | 2026-11-30 | 5,867 | missing_session: 1, extra_session: 6 | `24bbbb39bb64` |
| futures | 2 | 2019-01-02 | 2026-11-30 | 3,898 | missing_session: 2 | `57943d3d3bd4` |

Listed (on Yahoo) after the start date, so they enter the universe late: BSE.NS (2017-02-03), ETERNAL.NS (2021-07-23), HDFCLIFE.NS (2017-11-17), INDIGO.NS (2015-11-10), JIOFIN.NS (2023-08-21), MAXHEALTH.NS (2020-08-21), SBILIFE.NS (2017-10-03).

Futures: 1950 daily NSE F&O bhavcopies requested, 1 failed; rolls: NIFTY_FUT 95, BANKNIFTY_FUT 95.

## Headline (full scoring period, costs on)

| strategy | universe | period | CAGR | Sharpe | Sharpe 95% CI | PSR(SR>0) | max DD | turnover/yr | costs paid |
|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | NIFTY50 (current constituents) | 2016-04-01 → 2026-11-30 | 19.4% | 1.20 | [0.48, 1.97] | 1.00 | -37.5% | 2.16 | ₹15.48 lakh |
| `xs_momentum_nifty50` | NIFTY50 (current constituents) | 2016-04-01 → 2026-11-30 | 24.3% | 1.15 | [0.46, 1.85] | 1.00 | -44.0% | 2.78 | ₹27.69 lakh |
| `zscore_reversion_nifty50` | NIFTY50 (current constituents) | 2016-04-01 → 2026-11-30 | -0.4% | 0.04 | [-0.59, 0.78] | 0.55 | -44.0% | 20.42 | ₹45.60 lakh |
| `index_futures_trend` | NIFTY_FUT + BANKNIFTY_FUT (continuous, NSE bhavcopy) | 2020-04-01 → 2026-11-30 | -6.6% | -0.39 | [-1.12, 0.35] | 0.16 | -42.2% | 14.37 | ₹1.77 lakh |
| `equal_weight_nifty50` *(benchmark)* | NIFTY50 (current constituents), monthly rebalanced | 2016-04-01 → 2026-11-30 | 21.5% | 1.31 | [0.58, 2.11] | 1.00 | -37.3% | 0.11 | ₹76,333 |
| `buy_and_hold_nifty_index` *(benchmark)* | ^NSEI (price index, no dividends) | 2016-04-01 → 2026-11-30 | 12.3% | 0.81 | [0.15, 1.51] | 0.99 | -38.0% | 0.00 | ₹0 |
| `buy_and_hold_nifty_futures` *(benchmark)* | NIFTY_FUT (1x notional, rolled) | 2020-04-01 → 2026-11-30 | 11.4% | 0.70 | [-0.06, 1.44] | 0.96 | -36.2% | 14.27 | ₹4.60 lakh |

Sharpe CI: stationary block bootstrap (1,000 resamples, mean block 20 days). PSR: probability the true Sharpe > 0 given sample length, skew and kurtosis.

## In-sample vs out-of-sample

Splits are fixed in advance: equities IS 2016-04-01 → 2021-12-31, OOS 2022-01-01 → 2026-11-30; futures IS 2020-04-01 → 2022-12-31, OOS 2023-01-01 → 2026-11-30. Default parameters (not tuned on either window). Each window is simulated with warm-up history before it and scored only inside it.

| strategy | IS Sharpe | OOS Sharpe | IS CAGR | OOS CAGR | IS max DD | OOS max DD |
|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 1.29 | 1.08 | 23.0% | 15.3% | -37.5% | -19.5% |
| `xs_momentum_nifty50` | 1.16 | 1.11 | 26.3% | 21.5% | -44.0% | -20.8% |
| `zscore_reversion_nifty50` | 0.08 | -0.05 | 0.1% | -1.3% | -44.0% | -20.6% |
| `index_futures_trend` | -0.18 | -0.59 | -5.2% | -6.6% | -33.8% | -26.9% |
| `equal_weight_nifty50` | 1.38 | 1.24 | 25.1% | 17.4% | -37.3% | -15.7% |
| `buy_and_hold_nifty_index` | 0.90 | 0.68 | 15.3% | 8.8% | -38.0% | -16.2% |
| `buy_and_hold_nifty_futures` | 1.34 | 0.16 | 27.0% | 1.3% | -19.8% | -32.6% |

## What costs do

| strategy | Sharpe frictionless | Sharpe net | CAGR frictionless | CAGR net | STT | stamp | brokerage | exch+SEBI+GST | roll fills |
|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 1.24 | 1.20 | 20.2% | 19.4% | ₹13.92 lakh | ₹1.04 lakh | ₹0 | ₹52,569 | 0 |
| `xs_momentum_nifty50` | 1.19 | 1.15 | 25.4% | 24.3% | ₹24.89 lakh | ₹1.86 lakh | ₹0 | ₹93,951 | 0 |
| `zscore_reversion_nifty50` | 0.52 | 0.04 | 6.3% | -0.4% | ₹40.95 lakh | ₹3.07 lakh | ₹0 | ₹1.58 lakh | 0 |
| `index_futures_trend` | -0.22 | -0.39 | -4.1% | -6.6% | ₹1.17 lakh | ₹14,925 | ₹9,580 | ₹35,410 | 320 |
| `equal_weight_nifty50` | 1.32 | 1.31 | 21.6% | 21.5% | ₹68,751 | ₹4,937 | ₹0 | ₹2,644 | 0 |
| `buy_and_hold_nifty_index` | 0.81 | 0.81 | 12.3% | 12.3% | ₹0 | ₹0 | ₹0 | ₹0 | 0 |
| `buy_and_hold_nifty_futures` | 0.82 | 0.70 | 13.2% | 11.4% | ₹3.36 lakh | ₹36,928 | ₹3,200 | ₹83,774 | 160 |

("net" includes 5 bps slippage per fill on top of statutory charges; slippage is not part of the charge columns.)

## Parameter sweeps: how much of the best result is selection?

Each grid is evaluated **only on the in-sample window**; every attempted combination counts as a trial (invalid ones included). DSR = deflated Sharpe ratio (Bailey & López de Prado 2014): the probability that the winner's Sharpe beats the best Sharpe expected from the same number of skill-less trials.

| strategy | trials | valid | IS-best params | IS-best Sharpe | E[max SR] of noise | PSR | DSR | OOS Sharpe (IS-best) | OOS Sharpe (defaults) |
|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 9 | 8 | `{"fast": 100, "slow": 300}` | 1.43 | 0.13 | 1.00 | 1.00 | 1.24 | 1.08 |
| `xs_momentum_nifty50` | 12 | 12 | `{"lookback": 126, "rebalance_every": 63, "skip": 0}` | 1.32 | 0.16 | 1.00 | 1.00 | 0.87 | 1.11 |
| `zscore_reversion_nifty50` | 9 | 9 | `{"entry_z": 2.0, "lookback": 10}` | 0.34 | 0.20 | 0.78 | 0.63 | 0.23 | -0.05 |
| `index_futures_trend` | 9 | 9 | `{"fast": 10, "slow": 50}` | 0.21 | 0.19 | 0.63 | 0.51 | -0.34 | -0.59 |

Warnings emitted by the sweep runner:

* `zscore_reversion_nifty50`: Best of 9 trials has deflated Sharpe probability 0.63 (< 0.95): the in-sample winner is not distinguishable from the best of 9 skill-less trials.
* `index_futures_trend`: Best of 9 trials has deflated Sharpe probability 0.51 (< 0.95): the in-sample winner is not distinguishable from the best of 9 skill-less trials.

## Walk-forward (rolling re-selection)

**`index_futures_trend`** — 45 trials across 5 folds; mean IS Sharpe of the selected params 0.13, stitched OOS Sharpe -0.18, OOS CAGR -2.6%, OOS max DD -22.1% (2022-04-01 → 2026-11-30).

| train | test | selected | IS Sharpe | OOS Sharpe | DSR |
|---|---|---|---|---|---|
| 2020-04-01 → 2022-03-31 | 2022-04-01 → 2023-03-31 | `{"fast": 10, "slow": 50}` | 0.20 | 0.44 | 0.32 |
| 2020-04-01 → 2023-03-31 | 2023-04-01 → 2024-03-31 | `{"fast": 10, "slow": 50}` | 0.24 | -0.95 | 0.30 |
| 2020-04-01 → 2024-03-31 | 2024-04-01 → 2025-03-31 | `{"fast": 10, "slow": 50}` | 0.08 | -0.16 | 0.24 |
| 2020-04-01 → 2025-03-31 | 2025-04-01 → 2026-03-31 | `{"fast": 10, "slow": 50}` | 0.02 | 0.60 | 0.23 |
| 2020-04-01 → 2026-03-31 | 2026-04-01 → 2026-11-30 | `{"fast": 10, "slow": 50}` | 0.09 | -1.46 | 0.26 |

> OOS Sharpe -0.18 is less than half the mean in-sample Sharpe 0.13: in-sample selection does not carry over.

**`xs_momentum_nifty50`** — 32 trials across 8 folds; mean IS Sharpe of the selected params 1.14, stitched OOS Sharpe 0.89, OOS CAGR 18.2%, OOS max DD -43.9% (2019-04-01 → 2026-11-30).

| train | test | selected | IS Sharpe | OOS Sharpe | DSR |
|---|---|---|---|---|---|
| 2016-04-01 → 2019-03-31 | 2019-04-01 → 2020-03-31 | `{"lookback": 252, "skip": 21}` | 1.44 | -0.80 | 0.98 |
| 2016-04-01 → 2020-03-31 | 2020-04-01 → 2021-03-31 | `{"lookback": 252, "skip": 21}` | 0.60 | 2.72 | 0.81 |
| 2016-04-01 → 2021-03-31 | 2021-04-01 → 2022-03-31 | `{"lookback": 126, "skip": 0}` | 1.07 | 1.25 | 0.98 |
| 2016-04-01 → 2022-03-31 | 2022-04-01 → 2023-03-31 | `{"lookback": 126, "skip": 0}` | 1.17 | -0.21 | 1.00 |
| 2016-04-01 → 2023-03-31 | 2023-04-01 → 2024-03-31 | `{"lookback": 126, "skip": 0}` | 1.02 | 4.30 | 0.99 |
| 2016-04-01 → 2024-03-31 | 2024-04-01 → 2025-03-31 | `{"lookback": 126, "skip": 0}` | 1.33 | 0.86 | 1.00 |
| 2016-04-01 → 2025-03-31 | 2025-04-01 → 2026-03-31 | `{"lookback": 126, "skip": 0}` | 1.27 | -0.11 | 1.00 |
| 2016-04-01 → 2026-03-31 | 2026-04-01 → 2026-11-30 | `{"lookback": 126, "skip": 0}` | 1.19 | 0.44 | 1.00 |

## Cost and slippage sensitivity (full scoring period)

**`ma_crossover_nifty50`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | 1.24 | 20.2% | -37.4% | ₹0 |
| costs on, no slippage | 1.21 | 19.7% | -37.5% | ₹15.77 lakh |
| costs on, slippage 5 bps | 1.20 | 19.4% | -37.5% | ₹15.48 lakh |
| costs on, slippage 10 bps | 1.18 | 19.1% | -37.4% | ₹15.21 lakh |
| costs on, slippage 20 bps | 1.15 | 18.6% | -37.4% | ₹14.77 lakh |
| costs on, slippage 50 bps | 1.08 | 17.2% | -37.6% | ₹13.62 lakh |
| costs x2, slippage 5 bps | 1.17 | 19.0% | -37.4% | ₹30.30 lakh |
| costs on, sqrt-impact slippage | 1.19 | 19.4% | -37.6% | ₹15.45 lakh |

**`xs_momentum_nifty50`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | 1.19 | 25.4% | -44.0% | ₹0 |
| costs on, no slippage | 1.16 | 24.7% | -44.0% | ₹28.28 lakh |
| costs on, slippage 5 bps | 1.15 | 24.3% | -44.0% | ₹27.69 lakh |
| costs on, slippage 10 bps | 1.14 | 24.0% | -44.0% | ₹27.13 lakh |
| costs on, slippage 20 bps | 1.11 | 23.3% | -44.1% | ₹26.03 lakh |
| costs on, slippage 50 bps | 1.03 | 21.2% | -44.3% | ₹23.06 lakh |
| costs x2, slippage 5 bps | 1.12 | 23.5% | -44.0% | ₹52.89 lakh |
| costs on, sqrt-impact slippage | 1.15 | 24.4% | -44.0% | ₹27.81 lakh |

**`zscore_reversion_nifty50`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | 0.52 | 6.3% | -37.9% | ₹0 |
| costs on, no slippage | 0.19 | 1.6% | -41.1% | ₹50.67 lakh |
| costs on, slippage 5 bps | 0.04 | -0.4% | -44.0% | ₹45.60 lakh |
| costs on, slippage 10 bps | -0.11 | -2.5% | -46.7% | ₹41.14 lakh |
| costs on, slippage 20 bps | -0.41 | -6.3% | -56.9% | ₹34.01 lakh |
| costs on, slippage 50 bps | -1.30 | -17.2% | -87.2% | ₹20.83 lakh |
| costs x2, slippage 5 bps | -0.30 | -4.9% | -51.1% | ₹73.04 lakh |
| costs on, sqrt-impact slippage | 0.10 | 0.4% | -43.0% | ₹47.34 lakh |

**`index_futures_trend`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | -0.22 | -4.1% | -33.4% | ₹0 |
| costs on, no slippage | -0.24 | -4.4% | -34.2% | ₹1.86 lakh |
| costs on, slippage 5 bps | -0.39 | -6.6% | -42.2% | ₹1.77 lakh |
| costs on, slippage 10 bps | -0.45 | -7.3% | -44.9% | ₹1.61 lakh |
| costs on, slippage 20 bps | -0.58 | -9.0% | -51.2% | ₹1.44 lakh |
| costs on, slippage 50 bps | -1.07 | -15.3% | -68.8% | ₹1.16 lakh |
| costs x2, slippage 5 bps | -0.41 | -6.8% | -43.1% | ₹3.46 lakh |
| costs on, sqrt-impact slippage | -0.27 | -4.9% | -36.5% | ₹1.85 lakh |

## Alpha pool: correlation and marginal contribution

Daily returns over the common window 2020-04-01 → 2026-11-30 (1645 days). Marginal Sharpe = Sharpe of the equal-weight pool including the strategy minus the pool without it.

| corr | `ma_crossover_nifty50` | `xs_momentum_nifty50` | `zscore_reversion_nifty50` | `index_futures_trend` |
|---|---|---|---|---|
| `ma_crossover_nifty50` | 1.00 | 0.88 | 0.69 | 0.08 |
| `xs_momentum_nifty50` | 0.88 | 1.00 | 0.65 | 0.03 |
| `zscore_reversion_nifty50` | 0.69 | 0.65 | 1.00 | -0.01 |
| `index_futures_trend` | 0.08 | 0.03 | -0.01 | 1.00 |

| strategy | max abs corr to others | pool SR without | pool SR with | marginal SR | corr to NIFTY index |
|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 0.88 | 0.89 | 1.14 | 0.26 | 0.87 |
| `xs_momentum_nifty50` | 0.88 | 0.78 | 1.14 | 0.37 | 0.76 |
| `zscore_reversion_nifty50` | 0.69 | 1.26 | 1.14 | -0.12 | 0.66 |
| `index_futures_trend` | 0.08 | 1.36 | 1.14 | -0.21 | -0.05 |

## Capacity screen (participation in daily volume)

| strategy | fills | median participation | p95 participation | capital at 1% median participation |
|---|---|---|---|---|
| `ma_crossover_nifty50` | 4068 | 0.0074% | 0.0812% | ₹134.86 cr |
| `xs_momentum_nifty50` | 992 | 0.0416% | 0.5149% | ₹24.03 cr |
| `zscore_reversion_nifty50` | 10118 | 0.0096% | 0.1426% | ₹103.98 cr |
| `index_futures_trend` | 479 | 0.0037% | 0.0109% | ₹267.50 cr |
| `equal_weight_nifty50` | 348 | 0.0060% | 0.0388% | ₹165.88 cr |
| `buy_and_hold_nifty_index` | 0 | n/a | n/a | n/a |
| `buy_and_hold_nifty_futures` | 160 | 0.0251% | 0.0392% | ₹39.89 cr |

Crude linear extrapolation from daily volume; ignores intraday liquidity and impact feedback. An order-of-magnitude screen only.

## Runtime

xs_momentum on 50 NIFTY stocks, daily bars 2015-01-01..2026-11-30, data already in memory: 2940 bars × 50 instruments, 5 repeats. Median wall time 2.27 s (engine loop 2.15 s) on Apple M1. Events processed per run: MARKET 2,940, SIGNAL 128, ORDER 1,033, FILL 1,025.

## Futures vs spot: the carry the engine does not credit

The engine holds futures collateral as cash earning 0%. A real account earns roughly the money-market rate on it, which is what the futures price embeds as cost of carry. Measured over the futures scoring window:

| future | spot index | spot CAGR (price) | futures CAGR (adj.) | implied carry / yr |
|---|---|---|---|---|
| NIFTY_FUT | ^NSEI | 19.3% | 13.6% | 5.1% |
| BANKNIFTY_FUT | ^NSEBANK | 21.5% | 15.4% | 5.3% |

So absolute futures returns are understated relative to cash equities by about the implied carry. Compare `index_futures_trend` with `buy_and_hold_nifty_futures` (same accounting), not with equity strategies.

## Futures lot sizes observed in the fetched UDiFF bhavcopies

| symbol | lot size | first seen | last seen |
|---|---|---|---|
| BANKNIFTY | 15 | 2024-07-08 | 2025-01-30 |
| BANKNIFTY | 30 | 2024-11-28 | 2026-11-30 |
| BANKNIFTY | 35 | 2025-04-25 | 2025-12-30 |
| NIFTY | 25 | 2024-07-08 | 2025-01-30 |
| NIFTY | 75 | 2024-11-29 | 2025-12-30 |
| NIFTY | 65 | 2025-10-29 | 2026-11-30 |

The engine uses one static lot size per contract (see docs/LIMITATIONS.md).

