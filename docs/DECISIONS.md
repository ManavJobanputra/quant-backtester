# Decisions log

Design decisions and the reason for each, in roughly chronological order. When a later decision
replaces an earlier one, the earlier entry is struck through and points to its replacement.

## Initial design

* **Daily bars only.** Free sources give end-of-day data. The config accepts only
  `frequency: "1d"` rather than pretending to support intraday.
* **Event priorities `MARKET < FILL < SIGNAL < ORDER` within a timestamp**, plus a queue that
  refuses to schedule into the past. This makes "signal at t fills at t" structurally impossible
  instead of relying on discipline.
* **Look-ahead guard by physical absence.** The strategy's `DataView` buffers are filled one row
  per bar, so future rows are NaN even if a strategy bypasses the API.
* **Scores, not orders, from strategies.** Sizing (`portfolio/construction.py`) and risk limits
  are separate, so one alpha can be evaluated under several construction rules.
* **Cancel-replace on every new signal.** Open orders are cancelled before new targets become
  orders, so GTC or `latency > 1` orders are never double counted.
* **Cash-funded buys are clipped at fill time** to available cash, with sells processed first.
  A gap-up open can never push an equity-only account into negative cash. The broker keeps 0.2%
  headroom so a fill's own costs cannot either.
* ~~**Futures accounting**: same cash convention as equities; margin is a constraint, not a cash
  movement; no interest on cash.~~ Replaced by variation-margin settlement and interest on cash
  (see "Improvement pass").
* **Dated cost schedule.** STT and exchange charges changed several times in the sample; the cost
  model applies the schedule in force on each fill date.
* **NSE session calendar = `^NSEI` timestamps** for validation. NSE does not publish a stable
  machine-readable holiday history.
* **Universe = current NIFTY 50 constituents**, the only list freely available as a file.
  Survivorship bias is flagged next to every result that uses it; see `docs/LIMITATIONS.md`.
* **Long-only equities.** Overnight shorting of Indian cash equities is not generally possible;
  `Instrument.shortable=False` and the risk layer rejects such shorts.
* **`.gitignore` anchors `/data/`.** An unanchored `data/` also ignored `src/qbt/data/`.
* **Real-data test fixture.** `tests/fixtures/REAL_nse_daily_sample_2023_2024.csv` (6 symbols,
  2 years, ~200 KB, labelled real) lets integration tests run offline on real prices. All
  generated test data is labelled `SYNTHETIC`.
* **`equal_weight` benchmark.** With survivorship bias in the universe, the fair comparison for
  an equity strategy is a passive benchmark on the same universe, not the index.
* **Research windows use warm-up history before the window** (strategy `warmup()` + 5 bars) and
  score only returns inside it. Parameters are never chosen with out-of-sample data.
* **Invalid grid points count as trials** in sweeps: they were tried.
* **Python 3.11 compatibility.** PEP 695 generics were replaced by `TypeVar`.

## Fixes after the first independent code review

A reviewer given only the code reported nine findings. Each was reproduced or reasoned through:

1. **Back-adjusted futures leaked future roll ratios** into position size, costs and margin.
   Fixed: forward adjustment for signals; execution, sizing, costs and margin on traded prices;
   rolls are two real trades. Test: `tests/regression/test_futures_lookahead.py`.
2. **Margin check ignored same-bar fills in other futures.** Fixed with a running margin total.
3. **Participation cap used the same day's volume at the open.** Fixed: previous bar's volume;
   orders wait when there is none.
4. **Roll timing contradicted the docs.** Fixed; rolls happen when fewer than 3 weekdays remain.
   NSE expiry-date revisions were being treated as rolls (BANKNIFTY 2024); fixed.
5. **Exit on a roll day pays the roll round trip as well.** Not fixed: small and conservative;
   documented in LIMITATIONS.
6. **Walk-forward dropped each fold's first OOS return and crashed on tiny final folds.** Fixed.
7. **Headline metrics included the flat warm-up period.** Fixed: everything is scored from a
   common live date.
8. **Index benchmark overcharged** (equity-delivery STT instead of ETF STT). Fixed.
9. **`:memory:` repository broken; runs stuck in `running` after a restart.** Fixed.

## Improvement pass (December 2026)

Triggered by a second, external review; findings and verdicts are in `docs/REVIEW_TRIAGE.md`.
Entries below are added as each phase lands.

### Repository hygiene

* **Agent and resume material removed from the tracked tree.** The overnight build report,
  the resume-facts generator and its output, and the resume-claims mapping are not engineering
  documentation; they now live only in a local, gitignored `private/` folder. Git history is not
  rewritten.
* **`docs/` consolidated.** Five core documents (ARCHITECTURE, STATISTICS, DATA_AND_COSTS,
  LIMITATIONS, DECISIONS), plus `REVIEW_TRIAGE.md` and `REFERENCES.md`, which the improvement
  brief requires separately (licence citations and the review record). `NSE_DATA.md` became
  `DATA_AND_COSTS.md`. `SELF_REVIEW.md` was folded into LIMITATIONS → "Known weaknesses".
* **`CLAUDE.md` and `.claude/skills/` kept.** They are working contributor guidance: the
  correctness checklist for engine changes, the NSE data rules and the verification sequence.
  They were rewritten in neutral terms, without resume or report language. The README states that
  the project was developed with AI assistance.
* **Author name stays in `LICENSE` and `pyproject.toml`.** That is copyright and package
  metadata, not chatter. The GitHub URL also contains the account name.
* **Results Python pinned to 3.12** (`[tool.qbt] results-python`, `.python-version`, checked by
  `make reproduce`). CI runs 3.11, 3.12, 3.13 and 3.14. The test suite also ran locally on 3.14
  before the switch.

### Costs

* **Rates audited against primary documents.** NSE and NSE Clearing circulars quote the Finance
  Acts and SEBI gazettes; the CGST notification covers GST. Several rates changed: exchange
  charges 2021–2024 and 2026, the SEBI fee before 2019, service tax before July 2017, and
  futures brokerage before 2020-05. Each row now carries source, access date, `verified` and a
  note, and every change date has a test.
* **Top-slab exchange charges before 2024-10-01**, because retail brokers bill the top slab.
* **IPFT contribution (2023-04 → 2026-02) not modelled.** The broker tariff consulted does not
  bill it as a separate line; from 2026-03-01 it is folded into the exchange charge.

### Statistics

* **Risk-free rate** = FRED `INDIR3TIB01STM` (OECD India 3-month interbank).
  * RBI and FBIL have no scriptable history download.
  * FRED's call-money series looks like the policy-corridor ceiling, not a traded rate.
  * One-month publication lag, so every rate used on a date had already been published.
  * 2016-01 and 2016-02 replaced by interpolation: the source shows 5.80%/5.51% between months
    at ~7.2%.
* **The same daily rate is subtracted in metrics and credited on cash.** One rate used
  consistently means a portfolio in cash has zero excess return, and futures (whose price embeds
  financing) are comparable with cash equities.
* **Paired stationary bootstrap** on daily active returns answers the reviewer's question:
  "is the strategy better than the benchmark?", not just "is its Sharpe positive?".
* **Effective trials** = eigenvalue participation ratio of the trial-return correlation matrix.
  It is simple, deterministic and has known limits (1 for identical trials, K for independent
  ones). Clustering was considered but needs a threshold choice. DSR is shown under both raw
  and effective counts, plus an **active DSR** against the benchmark.

### Benchmarks and survivorship

* **Official NIFTY 50 TRI not fetched.** The niftyindices.com endpoint works without a session,
  but the site's terms forbid automated collection. During research a handful of test requests
  were made to it before the terms were read; no script in the repository calls it.
* **`NIFTYBEES.NS` (distribution-adjusted by Yahoo) is the investable total-return proxy.** It
  is topped up monthly: a one-shot buy left it ~28% uninvested, because early ETF volume capped
  the first order and the unfilled DAY remainder was never re-sent. The `avg gross exposure`
  column in RESULTS.md makes such problems visible.
* **Point-in-time NIFTY 50.**
  * Built from dated change notices: NSE Indices' archived inclusion/exclusion file to 2020-07,
    and press releases after that. Only facts are committed (dates, symbols, source URLs), not
    the documents.
  * Reconstructed backwards from today's list; 50 members per day (51 while the index had 51
    securities), checked by a test.
  * Five former members have no Yahoo data; coverage is reported, and the fix is described as
    partial everywhere.
  * Temporary demerger dummies are omitted.

### Engine and broker

* **Futures accounting moved to variation-margin settlement.**
  * Before, a futures trade moved its full notional through cash: a short futures position
    created spendable cash for stock purchases, and a long one blocked them.
  * Now PnL settles into cash daily, initial margin is blocked from cash-funded buys, equity is
    checked against maintenance margin (= initial by default, as under peak-margin rules), and
    a shortfall liquidates proportionally at the next open.
  * Tests that encoded the old convention were changed deliberately:
    * `test_short_position_pnl_and_crossing_zero`: cash no longer rises on a futures sale;
    * the property identity now includes interest and unsettled PnL.
* **Limit orders need a one-tick (₹0.05) trade-through by default**, with an optional separate
  participation cap. `"touch"` is kept as an explicit opt-in.
* **Rolls are always two real legs.** The zero-quantity cost-only fill (a fallback that never
  fired on the real data) was replaced by a close at the account's last mark of the old
  contract. `FillEvent` now rejects non-positive quantities; the round-trip test that relied
  on the cost-only fill was rewritten.
* **No fills on zero-volume bars or Muhurat sessions**, and stale flat bars are dropped.
  Before, the engine traded on Yahoo's placeholder bars for 2025-03-18 (a real session missing
  from the source) and 2026-01-15 (a holiday).
* **Unreachable margin-call branch removed.** A shortfall implies equity < margin used, so at
  least one lot is always cut.
* **Options not added** (stretch goal). The cached bhavcopy holds futures rows only. Re-fetching
  ~1,950 days of full F&O files politely, and modelling per-strike EOD settlement, weekly and
  monthly expiry rules, exercise-vs-premium STT and cash settlement correctly, did not fit
  alongside the higher-priority fixes. A half-built options model would be worse than none.
* **Cancel-replace with latency > 1 is documented, not changed.** With daily signals the orders
  never become eligible. A proper fix (net targets against pending orders) touches the order
  model; the reference runs use latency 1.

### Second independent review (of this pass)

A read-only reviewer given the diff, not the author's conclusions, reported six findings. All
were reproduced; each has a regression test that fails on the pre-fix code:

1. **Effective-N DSR inflated the Sharpe.** For 1 < N < ~1.37 the extreme-value approximation
   of E[max SR] is negative, so "deflation" raised the probability above the PSR. E[max SR] is
   now floored at 0, which makes it continuous and non-decreasing in N.
2. **Active DSR used the effective N of absolute returns.** It now uses the effective N of the
   *active* returns. Removing the market factor makes trials less correlated, so the active N
   is higher and the deflation stronger.
3. **Repeated margin calls ignored pending forced orders** and could turn a long into a short
   (latency 2, or a zero-volume day after a call). Pending forced quantity is now netted.
4. **A new strategy signal cancelled pending forced liquidations.** Forced orders are now
   exempt from cancel-replace.
5. **Futures margin opened in a bar was not reserved before a later cash-funded buy in the same
   bar** (mixed portfolios only). It is now reserved.
6. **`maintenance_ratio > 1` crashed the engine.** It is now rejected at construction.

Findings 3–6 cannot occur in the reference runs (no margin calls, no mixed portfolios). 1–2
change the reported DSR numbers, which were regenerated.
