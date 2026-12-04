# Review triage

An external reviewer read the README, the file tree, `analytics/stats.py`,
`execution/broker.py`, `RESULTS.md`, `SELF_REVIEW.md` and `MORNING_REPORT.md`. They did not run
anything. They scored the repo 6.5/10: strong engineering, weak quant research, with a credibility
problem. Each finding below was checked against the code and data at commit `3e4d5ac`. The
verdict is one of **confirmed**, **partly true** or **false**, with evidence; the last column says
what was done.

Line numbers refer to `3e4d5ac` (before the fixes).

## Reviewer findings

| # | Finding | Verdict | Evidence | Resolution |
|---|---|---|---|---|
| 1 | Repo reads as agent-built and resume-first: `MORNING_REPORT.md` addresses the author, suggests resume bullets; `RESUME_FACTS.md`, `docs/CLAIMS_CHECK.md`, `CLAUDE.md`, `.claude/skills/`; 8+ meta-docs for ~5k lines | **Confirmed** | `MORNING_REPORT.md:3-8` ("your resume", "Your rule was"), `MORNING_REPORT.md:150-171` (resume bullets), `scripts/extract_resume_facts.py`, `reports/resume_facts.json`, 7 files in `docs/` plus 4 root-level reports | Morning report, resume facts, claims check and their generator removed from the tracked tree. `docs/` consolidated to 5 files. AI assistance disclosed in one README sentence. `CLAUDE.md` and the skills kept, rewritten as neutral contributor guidance. See `docs/DECISIONS.md` → "Repository hygiene". |
| 2 | No strategy beats the benchmark; CIs overlap; "strategy minus benchmark" is never tested | **Confirmed** | `RESULTS.md` (old): ma_crossover 1.20, xs_momentum 1.15 vs equal-weight 1.31. `grep -ri "paired\|excess"` finds no excess-return test anywhere in `src/`, `scripts/` or `docs/` | Added a paired stationary bootstrap of daily active returns (strategy − benchmark): mean excess, information ratio, CI and p-value for every strategy (`qbt.analytics.stats.paired_bootstrap`). Tested on SYNTHETIC series with known answers. |
| 3 | Risk-free rate = 0 inflates every Sharpe | **Confirmed** | `analytics/metrics.py:3-4` (rf 0 by default); `runner.py:207` calls `compute_metrics(curve, trades)` without rf; `stats.py` PSR/DSR take raw returns | Daily risk-free return from a cited Indian 3-month rate series subtracted in Sharpe, Sortino, PSR, DSR and bootstrap. Both rf=0 and rf-adjusted Sharpe are reported. See `docs/STATISTICS.md`. |
| 4 | DSR ≈ 1.00 is uninformative: survivorship lifts everything, grids are tiny and correlated | **Confirmed** (for the two equity trend strategies) | Old `reports/results.json`: ma_crossover DSR 0.998 (9 trials), xs_momentum 0.995 (12 trials); the equal-weight benchmark's PSR is 0.99997. For zscore_reversion (0.63) and the futures trend (0.51) DSR already flagged the winner as noise. No effective-trial estimate existed (`research/sweep.py:118-120` uses the raw count `n`). | DSR is now computed against an excess-of-rf Sharpe, under both raw and *effective* (eigenvalue-based) trial counts. DSR of the *active* return vs the same-universe benchmark is reported, which is the question that matters. `docs/STATISTICS.md` explains why DSR near 1 on a survivorship-biased universe is not evidence of alpha. |
| 5 | `^NSEI` is a price index (no dividends) compared with dividend-adjusted equities | **Partly true** | `scripts/run_reference_backtests.py:104` labels it "price index, no dividends"; equities are `auto_adjust=True` (`data/sources.py:111`). But the *primary* comparison in the old RESULTS was already the same-universe equal-weight benchmark, which is dividend-adjusted. | `nifty50_etf_total_return` (NIFTYBEES ETF, distribution-adjusted, costed as an ETF) is the investable total-return benchmark. The official NIFTY 50 TRI is not fetched because its publisher's terms forbid automated collection. `^NSEI` remains only as a labelled price-only reference row. See `docs/DATA_AND_COSTS.md` → Benchmarks. |
| 6 | Cost schedule compiled from secondary sources; one figure UNVERIFIED; historical STT unchecked | **Confirmed** | `config/nse_costs.toml:3-23`: sources are a broker page and news; the 2024-10-01 equity exchange charge is flagged UNVERIFIED; stamp duty before 2020-07-01 uses the post-2020 rate | Every dated rate was re-checked against primary sources where they could be found. The TOML records value, effective date, source URL and access date per row. A test pins every rate-change date. Details in `docs/DATA_AND_COSTS.md`. |
| 7a | Limit orders fill on a touch (optimistic) | **Confirmed** | `execution/broker.py:109-110`: a buy limit fills at `L` if `low <= L` | Default is now trade-through by at least one tick (₹0.05 on NSE); fill-on-touch is an explicit opt-in. Limit fills are also capped at a configurable fraction of the previous bar's volume. Tests cover gaps, partials, and touch vs through. |
| 7b | Roll fallback emits a zero-quantity "fill" to carry costs | **Partly true** | `execution/broker.py:267-285` exists, but the fallback never fired on the real data: all 95 + 95 rolls have a valid old-contract price (`roll_from_open` never NaN). | The fallback was removed. A roll without an old-contract price now closes at the last known close of the old contract (two real legs, like every other roll). Zero-quantity fills are rejected by `FillEvent`. |
| 7c | Margin is a constraint, not a cash flow; no margin calls | **Confirmed** | `portfolio/portfolio.py:3-7`: a futures buy debits the full notional from cash; `execution/broker.py:177-194` only checks room | Futures now settle variation margin daily: no notional cash debit, daily MTM into cash, initial margin blocked from cash available to cash-funded buys, maintenance check, margin call and forced liquidation at the next open. Property tests check the equity identity. |
| 8 | RESULTS.md generated on Python 3.14.6, CI runs 3.11/3.12 | **Confirmed** | Old `reports/results.json` → `machine.python = "3.14.6"`; `.github/workflows/ci.yml:14` | Results regenerated on pinned Python 3.12. CI runs 3.11, 3.12 and 3.13. |
| 9 | Doc sprawl | **Confirmed** | See #1 | `docs/` reduced to ARCHITECTURE, STATISTICS, DATA_AND_COSTS, LIMITATIONS and DECISIONS, plus this triage. |

## Problems the reviewer missed (found while re-reading the code and data)

| # | Problem | Evidence | Resolution |
|---|---|---|---|
| A | **Stale zero-volume bars were tradable.** Yahoo returns flat, zero-volume bars for 49 of 50 stocks on 2025-03-18 (a normal trading day: NIFTY rose 1.45%) and for all 50 on 2026-01-15 (an NSE holiday). The broker filled orders on them at the stale price, and the next day's participation cap became 0. | `RELIANCE.NS` 2025-03-18: O=H=L=C=1228.24, volume 0; ^NSEI that day 22508.75 → 22834.30. 117 zero-volume equity bars in total. | New hard validation rule `stale_no_trade` (volume 0 and O=H=L=C) drops these rows; the broker also never fills on a zero-volume bar. |
| B | **Muhurat (Diwali) sessions were treated as full sessions.** They are ~1-hour sessions with about 10–15% of normal volume, but orders filled at their open with a cap based on the previous full day's volume. | Median volume ratio vs the trailing 20-day median: 0.09–0.15 on 2017-10-19, 2018-11-07, 2019-10-27, 2020-11-14, 2021-11-04, 2022-10-24, 2024-11-01, 2025-10-21 | `qbt.data.calendar` lists NSE special sessions, a deterministic calendar published in advance. The broker does not match orders on them, and their volume is not used as the next day's cap reference. |
| C | **Futures notional moved through cash.** A short futures position credited its full notional to cash, which a mixed portfolio could then spend on stocks. A long futures position blocked cash-funded buys. | `portfolio/portfolio.py:77` (`_cash -= signed * price * mult` for every instrument) | Fixed by the variation-margin model (7c). |
| D | **No interest on cash or collateral**, so futures lag spot by the cost of carry (measured ~5%/yr before). Combined with rf=0 Sharpe, this made futures look worse and cash-heavy equity books look better. | `portfolio/portfolio.py:5-6` | Cash (including margin collateral) earns the risk-free rate (`FinancingConfig.credit_interest`, on by default). Sharpe is computed in excess of the same rate, so the two are consistent. |
| E | Python 3.14 was used for results while `pyproject` targets ≥3.11; nothing pinned the results interpreter. | `pyproject.toml:11` | `[tool.qbt] results-python = "3.12"` and `.python-version`; `make reproduce` refuses to run on another version. |
| F | **A one-shot buy-and-hold benchmark can stay partly uninvested.** When the first order is capped by the participation limit, the unfilled DAY remainder is never re-sent. This was found in the new NIFTYBEES benchmark (~72% invested on average). | first improvement-pass run, `avg_gross_leverage` 0.72 | The ETF benchmark tops up monthly; RESULTS.md now shows average gross exposure for every run, so this is visible. |
| G | **Cancel-replace with `latency_bars > 1` never trades** if the strategy signals every bar: each new signal cancels the previous orders before they become eligible. | found while writing a margin test | Documented in LIMITATIONS; the reference runs use latency 1. Not changed (the fix touches the order model). |
| H | **Yahoo scale glitch in NIFTYBEES** (2019-12-19/20 at 1/10 of the price). | `data/validation.py` scan of all stored symbols | New hard rule `scale_glitch`; it flags only these two rows across all symbols. |

## Things checked and found to be fine (no change)

* **Event ordering and same-bar fills.** `engine.py:56-65` refuses events that sort before the last processed key, and `broker.py:82-83` enforces `latency_bars >= 1`. The test `tests/unit/test_engine.py::test_fill_never_on_signal_bar` exists and passes.
* **Walk-forward and in-sample selection are leak-free by construction.** `research/windows.py:59` slices the data to `[first, end]` before the engine runs, so a training sweep cannot see bars after its window. A test that changes the future and checks the selected parameters is now added (`tests/regression/test_oos_leakage.py`).
* **Dividend/split adjustment and signals.** Yahoo's `auto_adjust` rescales each stock's whole history before an event by a constant. All reference signals are scale-invariant within their window (ratios, z-scores, MA comparisons), so the adjustment changes no signal. It does change share counts (sized on adjusted prices), which is disclosed in LIMITATIONS.
* **PSR / expected-max-Sharpe formulas** match Bailey & López de Prado (2012, 2014); a Monte Carlo test already checks the expected maximum.

## Second review (of the improvement pass)

A second independent, read-only reviewer was given the diff of this pass. All six findings
were reproduced and fixed; each has a regression test that fails on the previous code (details
in `docs/DECISIONS.md` → "Second independent review"):

| # | Finding | Verdict | Effect on reported numbers |
|---|---|---|---|
| R1 | Effective-N DSR exceeded PSR for fractional N < ~1.37 | **Confirmed** | yes: `dsr_effective` regenerated |
| R2 | Active DSR used the effective N of absolute, not active, returns | **Confirmed** | yes: active DSR regenerated |
| R3 | Repeated margin calls ignored pending forced orders; a long could become a short | **Confirmed** | no (no margin calls in reference runs) |
| R4 | Cancel-replace cancelled forced liquidations | **Confirmed** | no |
| R5 | Same-bar futures margin not reserved before a later cash-funded buy | **Confirmed** | no (no mixed portfolios) |
| R6 | `maintenance_ratio > 1` crashed the engine | **Confirmed** (nit) | no |
