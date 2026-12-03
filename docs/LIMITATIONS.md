# Limitations (read before trusting any number)

## Data

* **Daily (EOD) bars only.** Free sources give end-of-day data. Fills are simulated at the next
  session's open (or at a limit/stop level touched during that session). There is no intraday
  path, queue position, spread or order-book modelling. Limit fills assume execution whenever
  the price trades through the level (optimistic: no adverse selection).
* **Survivorship bias.** The NIFTY 50 universe is the list of *current* constituents fetched on
  2026-12-04, applied back to 2015. Historical membership changes are not modelled because no
  free, stable, machine-readable history exists. Equity strategy returns are biased upward;
  `equal_weight_nifty50` (same biased universe) is the fair comparison.
* **Late listings.** Some current constituents have no Yahoo history at the start date and enter
  the universe when their data starts (listed in RESULTS.md).
* **Adjusted prices.** Equity OHLC are split/dividend adjusted by Yahoo (`auto_adjust=True`):
  dividends are reinvested in the price series, and no dividend tax is applied. Adjusted price
  levels are not the prices that traded, so lot/participation calculations on old data are
  approximate. Yahoo volumes are taken as given.
* **Price index benchmark.** `^NSEI` excludes dividends; it understates a NIFTY ETF's total return.
* **Calendar.** The NSE session calendar is approximated by `^NSEI` bars on Yahoo, which are
  missing a handful of genuine sessions (e.g. some 1 January sessions and Muhurat sessions);
  these show up as soft `extra_session` validation flags on stocks.
* **Futures continuous series.** Front month, rolled two weekdays before expiry, ratio
  back-adjusted. Returns of the held contract are exact; early price *levels* are not tradable
  prices. The roll is charged as a round trip of statutory costs at the roll day's open; the
  calendar-spread price at which a real roll would execute is not modelled.
* **One static lot size per futures contract** (current NSE lot sizes). Historical lot sizes
  differed (see the observed lot-size table in RESULTS.md); since positions are sized by notional
  this changes rounding granularity, not exposure.
* **Bhavcopy gaps.** Any day NSE refused to serve after retries is listed in RESULTS.md and
  skipped (the continuous series simply has no bar that day).

## Costs and execution

* Cost rates are a dated schedule compiled on 2026-12-04 from public sources
  (`src/qbt/config/nse_costs.toml`); pre-2023 exchange charges and pre-2020 stamp duty are
  approximated by the earliest schedule; one exchange-charge figure is flagged unverified.
* Brokerage models a discount broker (₹0 equity delivery; min(₹20, 0.03%) per F&O order).
* Slippage default: 5 bps per fill; a square-root impact model is available. Neither is
  calibrated to Indian market microstructure data.
* No borrowing costs, no interest on idle cash, no margin interest, no short-selling of cash
  equities (by design: not generally available overnight in India).
* Futures margin is a constraint (12% of notional, static), not a cash flow; no SPAN/exposure
  margin model, no mark-to-market cash settlement timing.

## Research methodology

* In-sample/out-of-sample splits are fixed dates chosen before results were seen, but the
  author did see full-period results of the reference strategies while building the engine;
  the reference strategies are textbook ideas with textbook default parameters to limit this.
* The deflated Sharpe ratio uses the variance of trial Sharpes within each sweep as the noise
  dispersion and assumes trials are independent; correlated trials make it conservative.
* The capacity figure is a linear extrapolation of participation in daily volume.
* Sharpe ratios use a zero risk-free rate; Indian T-bill yields were ~4-7% over the sample, so
  excess-return Sharpe ratios would be lower.

## Engineering

* The API runs backtests in a thread pool inside the web process; a running backtest cannot be
  cancelled, and in-flight jobs are lost if the process stops (status stays `running`).
* SQLite is appropriate for a single node; there is no authentication on the API.
* Performance: a pure-Python event loop (~2 s for 50 stocks × 12 years of daily bars on an
  Apple M1, see RESULTS.md). Large sweeps are slow compared with vectorised engines.
