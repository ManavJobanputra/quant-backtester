# References and design inspirations

No code was copied from any project below. GPL/LGPL/AGPL projects were read for ideas only;
licences were checked on GitHub (`gh api repos/<owner>/<repo>`) on 2026-12-04.

## Engines and frameworks

**NautilusTrader** ([nautechsystems/nautilus_trader](https://github.com/nautechsystems/nautilus_trader), LGPL-3.0).
Borrowed conceptually: a single deterministic event loop as the source of ordering truth, a
simulated exchange that matches orders against market data rather than "filling at the signal
price", and the goal of identical code paths for research and live (here: strategies only see a
`DataView` and return scores, so the same object could be fed live bars). Avoided: its scale
(Rust core, nanosecond clocks, order-book simulation) is far beyond what free EOD data supports;
pretending to that fidelity would be dishonest.

**zipline-reloaded** ([stefan-jansen/zipline-reloaded](https://github.com/stefan-jansen/zipline-reloaded), Apache-2.0).
Borrowed: trading calendars as first-class objects (our NSE calendar from `^NSEI` sessions and the
`missing_session`/`extra_session` validation rules), separate pluggable slippage and commission
models (`execution/slippage.py`, `execution/costs.py`), and the idea of a data "bundle" ingested
once and read offline (`data/store.py`). Avoided: the heavyweight bundle/asset-DB machinery and
the Pipeline API, which would dominate a project of this size.

**backtrader** ([mementum/backtrader](https://github.com/mementum/backtrader), GPL-3.0).
Borrowed conceptually: the clean split between strategy, broker and analyzers (our `Strategy`,
`SimulatedBroker`, `analytics/`), and explicit order status notifications (our order state
machine with recorded history). Avoided: strategies that place orders directly and can read the
broker - that coupling makes look-ahead and accounting mistakes easy; ours return scores only.

**QuantConnect LEAN** ([QuantConnect/Lean](https://github.com/QuantConnect/Lean), Apache-2.0).
Borrowed: the Algorithm Framework separation of *alpha* (scores/insights) from *portfolio
construction* and *risk management* and *execution* - mirrored here as `Strategy.generate` ->
`Sizer` -> `RiskLimits` -> `target_orders` -> broker. Avoided: the full universe-selection and
brokerage-model hierarchy.

**vectorbt** ([polakowo/vectorbt](https://github.com/polakowo/vectorbt); GitHub reports the
licence as NOASSERTION - Apache-2.0 with Commons Clause per its README) and
**backtesting.py** ([kernc/backtesting.py](https://github.com/kernc/backtesting.py), AGPL-3.0).
Contrast, not borrowed: vectorised backtesters compute signals and P&L as array operations over
the whole history. They are orders of magnitude faster for parameter sweeps, but path-dependent
logic (partial fills, cash constraints at the open, cancel/replace, margin clipping, roll costs)
is awkward to express, and it is easy to leak future data via a misaligned `shift`. This project
chooses event-driven simulation for fidelity and testability of the order lifecycle, and accepts
slower sweeps (see the runtime figure in RESULTS.md).

**QuantStart, "Event-Driven Backtesting with Python"** (Michael Halls-Moore, quantstart.com, article series).
The canonical `Event / DataHandler / Strategy / Portfolio / ExecutionHandler` layout with a
queue. Borrowed: the queue-driven decomposition and naming of event types. Changed: the series
uses an unordered FIFO queue and fills at the current bar's close by default; here the queue is
ordered by `(timestamp, priority, seq)`, refuses events scheduled into the past, and fills happen
at the next bar's open at the earliest.

## Methods

* Bailey, D. H. & López de Prado, M. (2012). *The Sharpe Ratio Efficient Frontier.* Journal of
  Risk - Probabilistic Sharpe Ratio (`analytics/stats.py::probabilistic_sharpe_ratio`).
* Bailey, D. H. & López de Prado, M. (2014). *The Deflated Sharpe Ratio: Correcting for Selection
  Bias, Backtest Overfitting and Non-Normality.* Journal of Portfolio Management -
  `expected_max_sharpe`, `deflated_sharpe_ratio`.
* Mertens, E. (2002). Variance of the IID estimator of the Sharpe ratio (non-normal returns) - used
  in the PSR standard error.
* Politis, D. N. & Romano, J. P. (1994). *The Stationary Bootstrap.* JASA -
  `bootstrap_sharpe_ci`.
* Jegadeesh, N. & Titman, S. (1993). *Returns to Buying Winners and Selling Losers.* - 12-1
  cross-sectional momentum.
* Moskowitz, T., Ooi, Y. H. & Pedersen, L. H. (2012). *Time Series Momentum.* - trend strategies.
* Lehmann, B. (1990). *Fads, Martingales, and Market Efficiency.*; Nagel, S. (2012).
  *Evaporating Liquidity.* - short-horizon reversal rationale.

## Data and market structure

* NSE F&O bhavcopy archives (legacy `foDDMMMYYYYbhav.csv`, and UDiFF from July 2024), accessed via
  [jugaad-data](https://github.com/jugaad-py/jugaad-data) and [nselib](https://github.com/RuchiTanmay/nselib).
* Yahoo Finance via [yfinance](https://github.com/ranaroussi/yfinance) for NSE equities/indices.
* Transaction-cost sources are listed with dates in `src/qbt/config/nse_costs.toml`.
* Risk-free rate: OECD Financial Market data (India 3-month interbank rate, `IR3TIB`), via FRED
  series [`INDIR3TIB01STM`](https://fred.stlouisfed.org/series/INDIR3TIB01STM). Cite as: OECD,
  "Interest Rates: 3-Month or 90-Day Rates and Yields: Interbank Rates: Total for India",
  retrieved from FRED, Federal Reserve Bank of St. Louis.
* NIFTY 50 constituent changes: NSE Indices inclusion/exclusion file (archived copy on the
  Internet Archive, 2020-11-14) and NSE Indices press releases; Wikipedia "NIFTY 50" as a
  secondary cross-check. Facts only; see `src/qbt/data/universes/nifty50_changes.csv`.
* Cost audit: NSE Finance & Accounts circulars (e.g. NSE/FA/46730, 56129, 61137, 64232, 73061;
  FATAX 56235, 63809, 73524), NSE Clearing NCL/CMPT/43116 (stamp duty), SEBI gazette
  notifications via NSE circulars, CGST Notification 11/2017-CT(Rate).

## Statistics added in the improvement pass

* Paired (stationary) bootstrap of active returns: Politis & Romano (1994) applied to the
  difference series; see also Ledoit, O. & Wolf, M. (2008), *Robust performance hypothesis
  testing with the Sharpe ratio*, J. Empirical Finance, for the idea of bootstrapping Sharpe
  differences of paired series (no code used).
* Effective number of trials: participation ratio of the correlation-matrix eigenvalues; Bailey
  & López de Prado (2014) discuss estimating the number of independent trials from clusters of
  correlated trials.
