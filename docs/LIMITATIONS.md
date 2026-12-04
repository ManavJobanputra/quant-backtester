# Limitations (read before trusting any number)

## Data

* **Daily (EOD) bars only.** Fills are simulated at the next session's open, or at a limit/stop
  level reached during that session. There is no intraday path, queue position, spread or
  order-book model.
* **Survivorship bias.**
  * **Default universe:** today's NIFTY 50 list, applied back to 2015, which biases equity
    returns upward. The fair comparison is the same-universe `equal_weight_nifty50` benchmark.
  * **Point-in-time alternative:** a universe rebuilt from dated NSE Indices change notices
    (see `docs/DATA_AND_COSTS.md`); RESULTS.md shows both.
  * **The point-in-time fix is partial:**
    * Five former members have no Yahoo history (CAIRN, HDFC, IDFC, LTIM, TATAMTRDVR), so about
      7% of member-days are missing (measured in RESULTS.md). HDFC Ltd, a large weight until
      its 2023 merger, is among them.
    * Temporary inclusions of demerged entities are omitted.
    * Membership uses equal weights, not index (free-float market-cap) weights.
* **Late listings.** Some current constituents have no Yahoo history at the start date and enter
  the universe when their data starts (listed in RESULTS.md).
* **Adjusted prices.**
  * **What Yahoo adjusts.** Equity OHLC are split- and dividend-adjusted (`auto_adjust=True`):
    dividends are reinvested in the price series, and no dividend tax is applied.
  * **Signals are unaffected.** Every reference signal is scale-invariant within its window.
  * **Sizing is approximate.** Share counts, lot rounding and participation use adjusted
    levels, so they are approximate for old data. Yahoo volumes are taken as given.
* **Data repairs.** Flat zero-volume bars and short scale glitches are dropped by validation
  rules, not patched. Other Yahoo errors that look like real prices would pass through
  (outlier returns are flagged, not dropped).
* **Calendar.**
  * Validation approximates the NSE session calendar with `^NSEI` bars from Yahoo.
  * Only Muhurat sessions are treated as special sessions.
* **Total-return benchmark.**
  * NIFTYBEES is an ETF: its returns include fees and tracking error.
  * The official NIFTY 50 TRI is not used, because its publisher's terms forbid automated
    collection.
  * `^NSEI` excludes dividends and is shown only as a reference.
* **Futures continuous series.**
  * Front month, rolled when fewer than 3 weekdays remain to expiry. Exchange holidays are not
    in the weekday count.
  * A roll is two fills at each contract's open, with slippage on both legs. A real roll is
    usually a calendar spread.
  * Exiting on a roll day pays the roll round trip as well as the exit (slightly conservative).
* **One static lot size per futures contract for order rounding** (NIFTY 65, BANKNIFTY 30).
  Positions are sized by notional, so this changes rounding granularity, not exposure.
* **Bhavcopy gaps.** Days NSE refused to serve after retries are listed in RESULTS.md and
  skipped.

## Costs and execution

* Cost rates were audited against NSE/SEBI circulars and the GST notification on 2026-12-04.
  The remaining unverified items are listed in `docs/DATA_AND_COSTS.md`:
  * stamp duty before 2020-07-01;
  * the start date of the pre-2021 exchange slabs;
  * pre-2017 service tax (secondary sources).
* Brokerage models one discount broker's published tariff.
* Clearing charges, DP charges and the 2023–2026 IPFT contribution are not modelled.
* **Slippage** is 5 bps per fill by default; a square-root impact model is also available.
  Neither is calibrated to Indian microstructure data.
* **Participation caps** use the previous session's volume.
* **Limit orders** need a one-tick trade-through by default. A trade-through proves that some
  volume traded at a better price, not that a resting order would have been filled; there is
  no adverse-selection model.
* **Cancel-replace on every signal.**
  * Each new signal cancels all working orders before sending new ones.
  * With `latency_bars > 1` and a strategy that rebalances every bar, orders are cancelled
    before they become eligible, so the strategy never trades.
  * The reference runs use latency 1, where this cannot happen.
* **Futures margin.**
  * Variation margin is settled daily, and initial margin is a static 12% of notional, not
    SPAN plus exposure margin.
  * Maintenance margin equals initial margin by default, and a margin call liquidates at the
    next open.
  * Cash collateral earns the risk-free rate. A real broker may pay less on cash, or accept
    pledged securities with a haircut.
* **No short-selling of cash equities** (by design: not generally available overnight in India),
  and no borrowing.

## Research methodology

* **Fixed splits.** In-sample/out-of-sample split dates were fixed before results were seen.
  But full-period results of the reference strategies were seen while building the engine; the
  strategies are textbook ideas with textbook default parameters, which limits the damage.
* **Common live date.** Every reported strategy and benchmark is scored from the same live date,
  after the longest warm-up.
* **Risk-free rate.** It is a monthly interbank series with a one-month lag; two months are
  interpolated. Sharpe ratios are excess-of-rf; rf=0 figures are shown for comparison.
* **DSR.**
  * The noise dispersion is estimated from the same correlated grid trials.
  * The effective trial count is a heuristic (eigenvalue participation ratio).
  * DSR near 1 on a survivorship-biased universe is not evidence of alpha; see
    `docs/STATISTICS.md`.
* **Multiple testing.** Many paired tests are reported (strategies × benchmarks × windows)
  without a family-wise correction.
* **Bootstrap block length** (mean 20 days) is assumed, not estimated.
* **Capacity** is a linear extrapolation of participation in daily volume.

## Engineering

* **API process.** The API runs backtests in a thread pool inside the web process. A running
  backtest cannot be cancelled. Runs interrupted by a restart are marked failed when the
  service starts.
* **Single node, no auth.** SQLite is appropriate for a single node, and the API has no
  authentication.
* **Speed.** The event loop is pure Python; runtime is in RESULTS.md. Large sweeps are slow
  compared with vectorised engines.
* **No options.** NIFTY/BANKNIFTY options were not added: the cached bhavcopy holds index
  futures only, and a correct options model needs EOD settlement prices for every strike,
  exercise-vs-premium STT and expiry cash settlement (see `docs/DECISIONS.md`).

## Known weaknesses (self-review)

Ranked by how much they could change a conclusion:

1. **Survivorship.** Only partly fixed (see above). Conclusions that hold on both universes are
   the reliable ones.
2. **Statistical power.** About 10 years of daily data cannot confirm a small edge. Most
   strategy-vs-benchmark tests are "not distinguishable".
3. **Execution realism.** Daily bars with next-open fills, uncalibrated slippage and no market
   impact feedback.
4. **Static futures margin and lots**, and no SPAN model.
5. **Benchmark construction.** NIFTYBEES (fees, tracking error) instead of the official TRI;
   equal-weight rather than index weights for the same-universe benchmark.
6. **Cost schedule.** Mostly verified; the residual unverified items are early-period details.
7. **Selection by the author.** Strategy ideas and defaults are textbook, but the author saw
   full-period results.
8. **Adjusted-price levels** used for sizing old trades.
9. **Cancel-replace semantics** with latency > 1 (above).
10. **Operational simplicity of the API** (in-process jobs, no auth).
