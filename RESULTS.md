# Results

> **Generated** by `scripts/make_report.py` from `reports/results.json`, which was written by `scripts/run_reference_backtests.py` at 2026-12-04T11:32:01+00:00 (git `7aaaff6`) on Apple M1, 8 logical CPUs, 8.00 GB RAM, Python 3.12.16. Do not edit by hand.

## Read this first

* **Survivorship bias.** The equity universe is the *current* NIFTY 50 list applied to history. Names that were dropped from the index (often after underperforming) are missing and recent winners are included from 2015. Absolute returns of the equity strategies are therefore biased upward. Compare them with the **same-universe equal-weight benchmark** (`equal_weight_nifty50`), which carries the same bias, not with the index.
* **Daily bars only** (EOD). Fills at the next session's open (or limit/stop); no intraday fidelity.
* **Costs are on** in every headline number: brokerage, STT, exchange charges, SEBI fee, stamp duty, GST (dated schedule) plus 5 bps slippage per fill. Frictionless numbers are shown only for comparison.
* **Benchmarks.** `equal_weight_nifty50` (same biased universe, dividend-adjusted) is the primary benchmark for equity strategies; `nifty50_etf_total_return` (NIFTYBEES index ETF, distributions reinvested, ETF fees included) is the investable total-return benchmark; `^NSEI` is a **price** index kept only as a labelled reference.
* **Risk-free rate.** Sharpe, Sortino, PSR, DSR and the bootstrap use returns in excess of a daily Indian 3-month rate (details below). Cash, including futures collateral, earns the same rate. `Sharpe (rf=0)` is shown next to it so the effect is visible.
* Starting capital ₹1.00 cr.
* **Common scoring windows.** Data starts earlier (equities 2015, futures 2019) to warm up indicators; every strategy *and* benchmark is scored only from the same live date (shown in the period column), so no row compares a flat warm-up with an invested benchmark.
* Futures are executed and marked at the traded prices of the front contract; signals use a forward-adjusted series; each monthly roll is two real trades. Futures PnL settles into cash daily (variation margin); initial margin is blocked; a margin call liquidates at the next open.

## Headline: did anything beat its benchmark?

Paired stationary-bootstrap test of daily returns over the full scoring window (5% level). Beats its benchmark: `xs_momentum_nifty50` vs `nifty50_etf_total_return`.

| strategy | benchmark | verdict (full window) |
|---|---|---|
| `ma_crossover_nifty50` | `equal_weight_nifty50` | **trails** the benchmark |
| `ma_crossover_nifty50` | `nifty50_etf_total_return` | not distinguishable |
| `xs_momentum_nifty50` | `equal_weight_nifty50` | not distinguishable |
| `xs_momentum_nifty50` | `nifty50_etf_total_return` | **beats** the benchmark |
| `zscore_reversion_nifty50` | `equal_weight_nifty50` | **trails** the benchmark |
| `zscore_reversion_nifty50` | `nifty50_etf_total_return` | **trails** the benchmark |
| `index_futures_trend` | `buy_and_hold_nifty_futures` | not distinguishable |

## Risk-free rate

Series `INDIR3TIB01STM` (OECD Financial Market data via FRED (fredgraph.csv)): India 3-month interbank rate, monthly, percent per year. Each month's value is applied from the first day of the following month (publication lag 1), converted to a daily return as (1 + y)^(1/252) - 1. Months replaced by interpolation because the source value is implausible: 2016-01-01 -> 7.22%, 2016-02-01 -> 7.24%. See docs/STATISTICS.md.

## Data actually used

| dataset | instruments | first bar | last bar | bars | validation flags (soft) | data hash |
|---|---|---|---|---|---|---|
| equities | 50 | 2015-01-01 | 2026-11-30 | 139,748 | stale_no_trade: 117, outlier_return: 3, extra_session: 413 | `896b8e00884f` |
| indices | 2 | 2015-01-01 | 2026-11-30 | 5,867 | stale_no_trade: 1, missing_session: 1, extra_session: 6 | `24bbbb39bb64` |
| futures | 2 | 2019-01-02 | 2026-11-30 | 3,898 | missing_session: 2 | `57943d3d3bd4` |

Listed (on Yahoo) after the start date, so they enter the universe late: BSE.NS (2017-02-03), ETERNAL.NS (2021-07-23), HDFCLIFE.NS (2017-11-17), INDIGO.NS (2015-11-10), JIOFIN.NS (2023-08-21), MAXHEALTH.NS (2020-08-21), SBILIFE.NS (2017-10-03).

Futures: 1950 daily NSE F&O bhavcopies requested, 1 failed; rolls: NIFTY_FUT 95, BANKNIFTY_FUT 95.

## All runs (full scoring period, costs on)

| strategy | universe | period | CAGR | Sharpe (rf=0) | Sharpe (excess) | excess Sharpe 95% CI | PSR(SR>0) | max DD | avg gross exposure | turnover/yr | costs paid |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | NIFTY50 (current constituents) | 2016-04-01 → 2026-11-30 | 17.8% | 1.14 | 0.79 | [0.10, 1.57] | 0.99 | -37.3% | 0.90 | 2.08 | ₹14.61 lakh |
| `xs_momentum_nifty50` | NIFTY50 (current constituents) | 2016-04-01 → 2026-11-30 | 24.4% | 1.15 | 0.89 | [0.24, 1.59] | 1.00 | -44.0% | 0.98 | 2.79 | ₹30.50 lakh |
| `zscore_reversion_nifty50` | NIFTY50 (current constituents) | 2016-04-01 → 2026-11-30 | 1.7% | 0.20 | -0.21 | [-0.83, 0.47] | 0.25 | -40.6% | 0.52 | 20.25 | ₹52.37 lakh |
| `index_futures_trend` | NIFTY_FUT + BANKNIFTY_FUT (continuous, NSE bhavcopy) | 2020-04-01 → 2026-11-30 | -0.1% | 0.07 | -0.27 | [-1.01, 0.47] | 0.25 | -31.0% | 0.89 | 15.01 | ₹2.49 lakh |
| `equal_weight_nifty50` *(benchmark)* | NIFTY50 (current constituents), monthly rebalanced | 2016-04-01 → 2026-11-30 | 21.8% | 1.33 | 0.98 | [0.29, 1.78] | 1.00 | -37.1% | 0.96 | 0.11 | ₹80,619 |
| `nifty50_etf_total_return` *(benchmark)* | NIFTYBEES.NS (NIFTY 50 ETF, distributions reinvested), topped up monthly | 2016-04-01 → 2026-11-30 | 13.4% | 0.95 | 0.57 | [-0.15, 1.28] | 0.96 | -35.8% | 0.98 | 0.02 | ₹689 |
| `buy_and_hold_nifty_index` *(benchmark)* | ^NSEI (price index, no dividends: reference only) | 2016-04-01 → 2026-11-30 | 12.3% | 0.81 | 0.47 | [-0.16, 1.12] | 0.93 | -37.9% | 0.99 | 0.00 | ₹0 |
| `buy_and_hold_nifty_futures` *(benchmark)* | NIFTY_FUT (1x notional, rolled) | 2020-04-01 → 2026-11-30 | 17.0% | 1.08 | 0.76 | [-0.02, 1.46] | 0.97 | -20.7% | 1.00 | 12.30 | ₹4.62 lakh |

Sharpe (excess) uses returns minus the risk-free rate; CI: stationary block bootstrap (1,000 resamples, mean block 20 days). PSR: probability the true excess Sharpe > 0 given sample length, skew and kurtosis.

## Strategy vs benchmark (paired bootstrap)

Active return = strategy return - benchmark return on the same day. Resampling keeps each day's pair together (stationary bootstrap, mean block 20 days, 5,000 resamples). p (one-sided): probability of an edge this large if the true mean active return were zero. The Sharpe difference CI comes from the same resamples.

| strategy | benchmark | window | active return / yr | 95% CI | IR | Sharpe diff | Sharpe diff 95% CI | p (one-sided) | verdict |
|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | `equal_weight_nifty50` | full 2016–2026 | -3.4% | [-6.40, -0.53]% | -0.59 | -0.20 | [-0.38, -0.02] | 0.985 | **trails** the benchmark |
| `ma_crossover_nifty50` | `equal_weight_nifty50` | OOS 2022–2026 | -5.0% | [-9.68, -0.93]% | -0.88 | -0.34 | [-0.70, -0.04] | 0.981 | **trails** the benchmark |
| `ma_crossover_nifty50` | `nifty50_etf_total_return` | full 2016–2026 | 3.9% | [-0.35, 8.07]% | 0.50 | 0.21 | [-0.06, 0.49] | 0.032 | not distinguishable |
| `ma_crossover_nifty50` | `nifty50_etf_total_return` | OOS 2022–2026 | 2.0% | [-4.63, 8.53]% | 0.26 | 0.13 | [-0.37, 0.64] | 0.288 | not distinguishable |
| `xs_momentum_nifty50` | `equal_weight_nifty50` | full 2016–2026 | 3.0% | [-3.07, 9.02]% | 0.29 | -0.09 | [-0.43, 0.20] | 0.169 | not distinguishable |
| `xs_momentum_nifty50` | `equal_weight_nifty50` | OOS 2022–2026 | 3.9% | [-4.88, 13.15]% | 0.41 | -0.04 | [-0.49, 0.39] | 0.199 | not distinguishable |
| `xs_momentum_nifty50` | `nifty50_etf_total_return` | full 2016–2026 | 10.3% | [2.88, 17.57]% | 0.78 | 0.31 | [-0.08, 0.69] | 0.003 | **beats** the benchmark |
| `xs_momentum_nifty50` | `nifty50_etf_total_return` | OOS 2022–2026 | 10.8% | [-0.59, 23.46]% | 0.85 | 0.44 | [-0.20, 1.07] | 0.043 | not distinguishable |
| `zscore_reversion_nifty50` | `equal_weight_nifty50` | full 2016–2026 | -18.4% | [-24.67, -12.27]% | -1.79 | -1.19 | [-1.60, -0.79] | 1.000 | **trails** the benchmark |
| `zscore_reversion_nifty50` | `equal_weight_nifty50` | OOS 2022–2026 | -16.3% | [-24.62, -8.30]% | -1.75 | -1.24 | [-1.91, -0.59] | 1.000 | **trails** the benchmark |
| `zscore_reversion_nifty50` | `nifty50_etf_total_return` | full 2016–2026 | -11.0% | [-16.98, -4.96]% | -1.05 | -0.78 | [-1.20, -0.35] | 1.000 | **trails** the benchmark |
| `zscore_reversion_nifty50` | `nifty50_etf_total_return` | OOS 2022–2026 | -9.5% | [-17.33, -1.67]% | -0.99 | -0.78 | [-1.43, -0.13] | 0.991 | **trails** the benchmark |
| `index_futures_trend` | `buy_and_hold_nifty_futures` | full 2020–2026 | -15.9% | [-32.71, -0.27]% | -0.72 | -1.02 | [-2.05, -0.02] | 0.969 | not distinguishable |
| `index_futures_trend` | `buy_and_hold_nifty_futures` | OOS 2023–2026 | -8.4% | [-25.39, 8.77]% | -0.51 | -0.75 | [-2.26, 0.72] | 0.841 | not distinguishable |

## In-sample vs out-of-sample

Splits are fixed in advance: equities IS 2016-04-01 → 2021-12-31, OOS 2022-01-01 → 2026-11-30; futures IS 2020-04-01 → 2022-12-31, OOS 2023-01-01 → 2026-11-30. Default parameters (not tuned on either window). Each window is simulated with warm-up history before it and scored only inside it.

| strategy | IS Sharpe | OOS Sharpe | IS CAGR | OOS CAGR | IS max DD | OOS max DD |
|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 0.99 | 0.50 | 23.1% | 12.1% | -37.3% | -21.4% |
| `xs_momentum_nifty50` | 0.94 | 0.81 | 26.7% | 21.3% | -44.0% | -20.8% |
| `zscore_reversion_nifty50` | -0.09 | -0.39 | 2.8% | 0.3% | -40.6% | -21.6% |
| `index_futures_trend` | -0.06 | -0.58 | 0.8% | -0.7% | -31.0% | -16.5% |
| `equal_weight_nifty50` | 1.09 | 0.84 | 25.3% | 17.8% | -37.1% | -15.6% |
| `nifty50_etf_total_return` | 0.72 | 0.36 | 16.4% | 9.9% | -35.8% | -15.4% |
| `buy_and_hold_nifty_index` | 0.61 | 0.27 | 15.3% | 8.9% | -37.9% | -16.2% |
| `buy_and_hold_nifty_futures` | 1.35 | 0.18 | 31.4% | 7.7% | -16.8% | -19.5% |

## What costs do

| strategy | Sharpe frictionless | Sharpe net | CAGR frictionless | CAGR net | STT | stamp | brokerage | exch+SEBI+GST | roll fills |
|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 0.83 | 0.79 | 18.7% | 17.8% | ₹13.12 lakh | ₹98,495 | ₹0 | ₹51,028 | 0 |
| `xs_momentum_nifty50` | 0.93 | 0.89 | 25.5% | 24.4% | ₹27.39 lakh | ₹2.05 lakh | ₹0 | ₹1.06 lakh | 0 |
| `zscore_reversion_nifty50` | 0.27 | -0.21 | 8.6% | 1.7% | ₹47.00 lakh | ₹3.52 lakh | ₹0 | ₹1.85 lakh | 0 |
| `index_futures_trend` | -0.19 | -0.27 | 1.2% | -0.1% | ₹1.70 lakh | ₹20,654 | ₹9,520 | ₹49,554 | 320 |
| `equal_weight_nifty50` | 0.99 | 0.98 | 21.9% | 21.8% | ₹72,495 | ₹5,271 | ₹0 | ₹2,853 | 0 |
| `nifty50_etf_total_return` | 0.57 | 0.57 | 13.4% | 13.4% | ₹3 | ₹535 | ₹0 | ₹152 | 0 |
| `buy_and_hold_nifty_index` | 0.47 | 0.47 | 12.3% | 12.3% | ₹0 | ₹0 | ₹0 | ₹0 | 0 |
| `buy_and_hold_nifty_futures` | 0.87 | 0.76 | 18.7% | 17.0% | ₹3.36 lakh | ₹36,928 | ₹3,200 | ₹86,278 | 160 |

("net" includes 5 bps slippage per fill on top of statutory charges; slippage is not part of the charge columns.)

## Parameter sweeps: how much of the best result is selection?

Each grid is evaluated **only on the in-sample window**; every attempted combination counts as a trial (invalid ones included). DSR = deflated Sharpe ratio (Bailey & López de Prado 2014): the probability that the winner's excess Sharpe beats the best Sharpe expected from N skill-less trials. 'Effective N' is the number of independent trials implied by the correlation of the trial returns (eigenvalue participation ratio); grid neighbours are highly correlated. 'Active DSR' applies the same deflation to the winner's return *over the benchmark*, which is what matters on a survivorship-biased universe: everything on it, the benchmark included, has a high absolute Sharpe.

| strategy | trials | valid | IS-best params | IS-best Sharpe | E[max SR] of noise | PSR | DSR (raw N) | effective N | DSR (eff. N) | IS-best IR vs bench | active eff. N | active DSR (eff. N) | OOS Sharpe (IS-best) | OOS Sharpe (defaults) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 9 | 8 | `{"fast": 100, "slow": 300}` | 1.15 | 0.13 | 0.99 | 0.99 | 1.07 | 0.99 | 0.22 | 1.76 | 0.62 | 0.79 | 0.50 |
| `xs_momentum_nifty50` | 12 | 12 | `{"lookback": 126, "rebalance_every": 63, "skip": 0}` | 1.10 | 0.17 | 0.99 | 0.98 | 1.23 | 0.99 | 0.53 | 2.61 | 0.81 | 0.50 | 0.81 |
| `zscore_reversion_nifty50` | 9 | 9 | `{"entry_z": 2.0, "lookback": 10}` | 0.17 | 0.17 | 0.66 | 0.50 | 1.44 | 0.64 | -1.47 | 1.83 | 0.00 | 0.04 | -0.39 |
| `index_futures_trend` | 9 | 9 | `{"fast": 10, "slow": 50}` | 0.22 | 0.19 | 0.64 | 0.52 | 1.25 | 0.64 | -0.73 | 1.11 | 0.11 | -0.23 | -0.58 |

Warnings emitted by the sweep runner:

* `ma_crossover_nifty50`: Absolute DSR is 0.99, but against the benchmark the winner's active-return DSR is 0.62 (< 0.95): its edge over the benchmark is not distinguishable from selection noise.
* `xs_momentum_nifty50`: Absolute DSR is 0.98, but against the benchmark the winner's active-return DSR is 0.81 (< 0.95): its edge over the benchmark is not distinguishable from selection noise.
* `zscore_reversion_nifty50`: Best of 9 trials has deflated Sharpe probability 0.50 (< 0.95): the in-sample winner is not distinguishable from the best of 9 skill-less trials.
* `index_futures_trend`: Best of 9 trials has deflated Sharpe probability 0.52 (< 0.95): the in-sample winner is not distinguishable from the best of 9 skill-less trials.

## Walk-forward (rolling re-selection)

**`index_futures_trend`** — 45 trials across 5 folds; mean IS Sharpe of the selected params 0.16, stitched OOS Sharpe -0.19, OOS CAGR 3.1%, OOS max DD -13.6% (2022-04-01 → 2026-11-30).

| train | test | selected | IS Sharpe | OOS Sharpe | DSR |
|---|---|---|---|---|---|
| 2020-04-01 → 2022-03-31 | 2022-04-01 → 2023-03-31 | `{"fast": 10, "slow": 50}` | 0.23 | 0.41 | 0.35 |
| 2020-04-01 → 2023-03-31 | 2023-04-01 → 2024-03-31 | `{"fast": 10, "slow": 50}` | 0.27 | -1.02 | 0.31 |
| 2020-04-01 → 2024-03-31 | 2024-04-01 → 2025-03-31 | `{"fast": 10, "slow": 50}` | 0.10 | -0.16 | 0.26 |
| 2020-04-01 → 2025-03-31 | 2025-04-01 → 2026-03-31 | `{"fast": 10, "slow": 50}` | 0.05 | 0.65 | 0.26 |
| 2020-04-01 → 2026-03-31 | 2026-04-01 → 2026-11-30 | `{"fast": 10, "slow": 50}` | 0.13 | -1.55 | 0.30 |

> OOS Sharpe -0.19 is less than half the mean in-sample Sharpe 0.16: in-sample selection does not carry over.

**`xs_momentum_nifty50`** — 32 trials across 8 folds; mean IS Sharpe of the selected params 0.88, stitched OOS Sharpe 0.64, OOS CAGR 18.0%, OOS max DD -43.9% (2019-04-01 → 2026-11-30).

| train | test | selected | IS Sharpe | OOS Sharpe | DSR |
|---|---|---|---|---|---|
| 2016-04-01 → 2019-03-31 | 2019-04-01 → 2020-03-31 | `{"lookback": 252, "skip": 21}` | 1.12 | -0.96 | 0.94 |
| 2016-04-01 → 2020-03-31 | 2020-04-01 → 2021-03-31 | `{"lookback": 252, "skip": 21}` | 0.35 | 2.56 | 0.65 |
| 2016-04-01 → 2021-03-31 | 2021-04-01 → 2022-03-31 | `{"lookback": 126, "skip": 0}` | 0.83 | 1.11 | 0.95 |
| 2016-04-01 → 2022-03-31 | 2022-04-01 → 2023-03-31 | `{"lookback": 252, "skip": 21}` | 0.95 | -0.43 | 0.98 |
| 2016-04-01 → 2023-03-31 | 2023-04-01 → 2024-03-31 | `{"lookback": 126, "skip": 0}` | 0.79 | 3.86 | 0.97 |
| 2016-04-01 → 2024-03-31 | 2024-04-01 → 2025-03-31 | `{"lookback": 126, "skip": 0}` | 1.08 | 0.57 | 1.00 |
| 2016-04-01 → 2025-03-31 | 2025-04-01 → 2026-03-31 | `{"lookback": 126, "skip": 0}` | 1.02 | -0.59 | 1.00 |
| 2016-04-01 → 2026-03-31 | 2026-04-01 → 2026-11-30 | `{"lookback": 126, "skip": 0}` | 0.93 | 0.16 | 1.00 |

## Cost and slippage sensitivity (full scoring period)

**`ma_crossover_nifty50`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | 0.83 | 18.7% | -37.5% | ₹0 |
| costs on, no slippage | 0.80 | 18.2% | -37.3% | ₹14.92 lakh |
| costs on, slippage 5 bps | 0.79 | 17.8% | -37.3% | ₹14.61 lakh |
| costs on, slippage 10 bps | 0.77 | 17.6% | -37.4% | ₹14.43 lakh |
| costs on, slippage 20 bps | 0.75 | 17.1% | -37.3% | ₹14.01 lakh |
| costs on, slippage 50 bps | 0.67 | 15.7% | -37.5% | ₹12.86 lakh |
| costs x2, slippage 5 bps | 0.75 | 17.2% | -37.5% | ₹28.08 lakh |
| costs on, sqrt-impact slippage | 0.79 | 17.9% | -37.4% | ₹14.69 lakh |

**`xs_momentum_nifty50`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | 0.93 | 25.5% | -44.0% | ₹0 |
| costs on, no slippage | 0.90 | 24.7% | -44.0% | ₹31.08 lakh |
| costs on, slippage 5 bps | 0.89 | 24.4% | -44.0% | ₹30.50 lakh |
| costs on, slippage 10 bps | 0.88 | 24.1% | -44.0% | ₹29.87 lakh |
| costs on, slippage 20 bps | 0.85 | 23.3% | -44.0% | ₹28.64 lakh |
| costs on, slippage 50 bps | 0.77 | 21.3% | -44.3% | ₹25.35 lakh |
| costs x2, slippage 5 bps | 0.86 | 23.6% | -44.0% | ₹58.22 lakh |
| costs on, sqrt-impact slippage | 0.89 | 24.5% | -44.0% | ₹30.59 lakh |

**`zscore_reversion_nifty50`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | 0.27 | 8.6% | -37.8% | ₹0 |
| costs on, no slippage | -0.06 | 3.8% | -38.5% | ₹58.40 lakh |
| costs on, slippage 5 bps | -0.21 | 1.7% | -40.6% | ₹52.37 lakh |
| costs on, slippage 10 bps | -0.35 | -0.3% | -43.5% | ₹47.15 lakh |
| costs on, slippage 20 bps | -0.65 | -4.3% | -49.5% | ₹38.65 lakh |
| costs on, slippage 50 bps | -1.54 | -15.2% | -84.0% | ₹23.22 lakh |
| costs x2, slippage 5 bps | -0.54 | -2.8% | -46.8% | ₹83.25 lakh |
| costs on, sqrt-impact slippage | -0.15 | 2.5% | -39.6% | ₹54.35 lakh |

**`index_futures_trend`**

| scenario | Sharpe | CAGR | max DD | charges paid |
|---|---|---|---|---|
| frictionless (costs off, no slippage) | -0.19 | 1.2% | -30.5% | ₹0 |
| costs on, no slippage | -0.20 | 0.9% | -30.6% | ₹2.64 lakh |
| costs on, slippage 5 bps | -0.27 | -0.1% | -31.0% | ₹2.49 lakh |
| costs on, slippage 10 bps | -0.38 | -1.8% | -31.3% | ₹2.41 lakh |
| costs on, slippage 20 bps | -0.57 | -4.3% | -35.5% | ₹2.11 lakh |
| costs on, slippage 50 bps | -1.13 | -11.7% | -59.9% | ₹1.41 lakh |
| costs x2, slippage 5 bps | -0.32 | -0.8% | -31.1% | ₹4.86 lakh |
| costs on, sqrt-impact slippage | -0.23 | 0.5% | -30.7% | ₹2.52 lakh |

## Alpha pool: correlation and marginal contribution

Daily returns over the common window 2020-04-01 → 2026-11-30 (1645 days). Marginal Sharpe = Sharpe of the equal-weight pool including the strategy minus the pool without it.

| corr | `ma_crossover_nifty50` | `xs_momentum_nifty50` | `zscore_reversion_nifty50` | `index_futures_trend` |
|---|---|---|---|---|
| `ma_crossover_nifty50` | 1.00 | 0.85 | 0.67 | 0.09 |
| `xs_momentum_nifty50` | 0.85 | 1.00 | 0.64 | 0.04 |
| `zscore_reversion_nifty50` | 0.67 | 0.64 | 1.00 | 0.01 |
| `index_futures_trend` | 0.09 | 0.04 | 0.01 | 1.00 |

| strategy | max abs corr to others | pool SR without | pool SR with | marginal SR | corr to NIFTY 50 ETF |
|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 0.85 | 0.67 | 0.84 | 0.17 | 0.82 |
| `xs_momentum_nifty50` | 0.85 | 0.46 | 0.84 | 0.38 | 0.74 |
| `zscore_reversion_nifty50` | 0.67 | 0.98 | 0.84 | -0.14 | 0.65 |
| `index_futures_trend` | 0.09 | 1.00 | 0.84 | -0.16 | -0.03 |

## Survivorship: current constituents vs point-in-time NIFTY 50

Point-in-time runs trade every stock that was ever a NIFTY 50 member since 2015, holding it only while it was in the index (membership rebuilt from NSE Indices change notices: `src/qbt/data/universes/nifty50_changes.csv`). 79 of 84 tickers have Yahoo data; missing: CAIRN.NS, HDFC.NS, IDFC.NS, LTIM.NS, TATAMTRDVR.NS (delisted or merged). Member-days covered: 92.8%. The survivorship fix is therefore **partial**: the missing names include HDFC Ltd (merged into HDFC Bank, a large index weight until 2023).

| strategy | Sharpe (current list) | Sharpe (point-in-time) | CAGR (current list) | CAGR (point-in-time) | OOS Sharpe (PIT) | active vs PIT equal-weight, full |
|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 0.79 | 0.37 | 17.8% | 10.4% | 0.10 | -3.4%, p=0.962 |
| `xs_momentum_nifty50` | 0.89 | 0.47 | 24.4% | 13.3% | 0.23 | -0.1%, p=0.526 |
| `zscore_reversion_nifty50` | -0.21 | -0.42 | 1.7% | -1.4% | -0.62 | -14.8%, p=1.000 |
| `equal_weight_nifty50` | 0.98 | 0.57 | 21.8% | 14.1% | 0.57 | (benchmark) |

## Capacity screen (participation in daily volume)

| strategy | fills | median participation | p95 participation | capital at 1% median participation |
|---|---|---|---|---|
| `ma_crossover_nifty50` | 3800 | 0.0076% | 0.0879% | ₹131.87 cr |
| `xs_momentum_nifty50` | 1007 | 0.0449% | 0.5774% | ₹22.28 cr |
| `zscore_reversion_nifty50` | 10060 | 0.0111% | 0.1554% | ₹89.76 cr |
| `index_futures_trend` | 476 | 0.0053% | 0.0149% | ₹187.39 cr |
| `equal_weight_nifty50` | 350 | 0.0063% | 0.0417% | ₹159.55 cr |
| `nifty50_etf_total_return` | 3 | 0.0427% | 6.8815% | ₹23.43 cr |
| `buy_and_hold_nifty_index` | 0 | n/a | n/a | n/a |
| `buy_and_hold_nifty_futures` | 160 | 0.0251% | 0.0392% | ₹39.89 cr |

Crude linear extrapolation from daily volume; ignores intraday liquidity and impact feedback. An order-of-magnitude screen only.

## Runtime

xs_momentum on 50 NIFTY stocks, daily bars 2015-01-01..2026-11-30, data already in memory: 2939 bars × 50 instruments, 5 repeats. Median wall time 2.90 s (engine loop 2.40 s) on Apple M1. Events processed per run: MARKET 2,939, SIGNAL 128, ORDER 1,037, FILL 1,037.

## Futures vs spot: cost of carry

The futures price embeds the cost of carry (financing minus dividends), so the futures series rises more slowly than the price index. The engine credits the risk-free rate on the cash held as collateral, which pays for most of that carry (see `interest_income` in reports/results.json). Measured over the futures scoring window:

| future | spot index | spot CAGR (price) | futures CAGR (adj.) | implied carry / yr |
|---|---|---|---|---|
| NIFTY_FUT | ^NSEI | 19.3% | 13.6% | 5.1% |
| BANKNIFTY_FUT | ^NSEBANK | 21.5% | 15.4% | 5.3% |

Compare `index_futures_trend` with `buy_and_hold_nifty_futures` (same accounting), not with equity strategies.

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

