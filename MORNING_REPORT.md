# Morning report — quant-backtester

**The repo is public at https://github.com/ManavJobanputra/quant-backtester, the URL your resume
already links to. The work is on branch `overnight-build`, not `main`.** The repo already existed
when I got there (created 2026-12-03 22:39 UTC) but was empty. Your rule was "do not overwrite;
push to `overnight-build`", so I did that. Because the repo was empty, GitHub made
`overnight-build` the default branch, so the repo page and README render now. A pull request was
not possible: there is no base branch. If you want `main`:

```bash
git push origin overnight-build:main
gh repo edit ManavJobanputra/quant-backtester --default-branch main
```

**All six resume claims are true of the code** (see `docs/CLAIMS_CHECK.md`). One wording risk:
"NIFTY/BankNifty **derivatives**" is true for **index futures** only. Options are not modelled.
If an interviewer reads "derivatives" as options, say "index futures".

## What exists now

* **Event-driven engine for NSE equities and NIFTY/BANKNIFTY index futures.**
  - Each bar runs `MARKET → FILL → SIGNAL → ORDER`.
  - The queue refuses events scheduled into the past, so an order can never fill on its own
    signal bar.
  - Strategies see a `DataView` that is filled one bar at a time. A deliberately cheating strategy
    is blocked by a test.
* **Components:**
  - data ingestion and validation (yfinance, plus the NSE F&O bhavcopy in both formats)
  - engine
  - order state machine
  - simulated broker: gaps, limit/stop orders, participation caps, cash/margin/short guards,
    real two-leg futures rolls
  - Indian cost model with dated STT/exchange/SEBI/stamp/GST schedules
  - portfolio and risk
  - analytics: Sharpe, drawdown, PSR, DSR, bootstrap, alpha pool
* **Research layer:** fixed in-sample/out-of-sample (IS/OOS) splits, parameter sweeps that count
  every trial and report the deflated Sharpe, walk-forward, cost and slippage sensitivity,
  alpha-pool correlation, and a capacity screen.
* **Infrastructure:**
  - SQLite (7 tables)
  - FastAPI service layer (10 endpoints)
  - Docker and compose
  - JSON structured logs
  - GitHub Actions CI
  - three project skills in `.claude/skills/`
  - `CLAUDE.md`
* **Real data:**
  - 50 current NIFTY 50 stocks, plus `^NSEI` and `^NSEBANK`, 2015-01-01 → 2026-11-30
  - NIFTY and BANKNIFTY continuous futures built from 1,950 daily NSE F&O bhavcopies,
    2019-01-02 → 2026-11-30. One day failed at NSE's archive (2021-03-30).

## Commit log (phase by phase)

```
f4c2c24 chore: scaffold project, CI, structured logging and project skills
353b59b feat(core): event engine, order lifecycle, simulated broker, Indian costs, portfolio
c451a0a feat(data): NSE data ingestion, validation, caching and continuous futures
352b2ea feat(strategy,analytics): strategy interface, reference strategies, metrics, anti-bias tests
b461a89 feat(api,persistence): SQLite repository, FastAPI service layer, integration tests
db5fec8 feat(research): walk-forward, trial-counting sweeps with deflated Sharpe, cost sensitivity, capacity
21498a9 build(docker): slim Python 3.12 image, compose stack and external smoke test
07c9a75 feat(reports): reference backtest runner, report generator, resume-facts extractor; docs
23198d8 ci: run on every branch push; lint fixes in report scripts
c1c1c26 fix: address independent review findings (futures look-ahead, margin, volume, stitching)
3fec035 docs: review fixes, self-review, futures carry caveat; walk-forward folds start after warm-up
4b903d7 docs(results): generated RESULTS.md, README results block and RESUME_FACTS.md from real-data runs
```

(This report is committed on top of these.)

## How to run it

```bash
make setup && make test                      # offline; uses a small committed real-data fixture
make data                                    # fetch real NSE data (cached; the futures step takes ~1h)
make backtests && make report && make facts  # regenerate reports/results.json, RESULTS.md, RESUME_FACTS.md
docker compose up -d --build                 # API at http://localhost:8000/docs
bash scripts/docker_smoke.sh                 # external curl smoke test
```

## Definition-of-done checklist (each verified by a command)

| # | Item | Result | Evidence |
|---|---|---|---|
| 1 | Fresh clone: `make setup && make test`, lint, typecheck, coverage ≥ 85% | **PASS** | Clone into a temp dir: `All checks passed!`, `72 files already formatted`, `Success: no issues found in 44 source files`, `Total coverage: 98.04%`, `255 passed in 21.64s`. A separate run in a clean `python:3.11-slim` container also passed lint, mypy and all tests. |
| 2 | `docker build` + `docker compose up` + external curl smoke test on real NSE data | **PASS** | `scripts/docker_smoke.sh`: health `{"status":"ok",...,"strategies":6,"local_symbols":54,...}`. Submitted xs_momentum on NIFTY50 2016-01-01 → 2026-11-30, polled `running 0.0 → 0.3575 → 0.8786 → completed 1.0`, read results (`orders 943, fills 943, trades 674`). Output: `SMOKE TEST: PASS`. OrbStack's Docker daemon was stopped; I started it with `orb start`. |
| 3 | All six resume claims true; `docs/CLAIMS_CHECK.md` | **PASS** | Each claim mapped to code paths and tests (caveat above: futures, not options). |
| 4 | Look-ahead cheater, future perturbation, determinism tests | **PASS** | `pytest tests/regression` → `12 passed`: cheater blocked via the API (×2), internals-peeking cheater sees only NaN, perturbation invariance (equities ×4, futures ×1), roll accounting, determinism (×3). |
| 5 | RESULTS.md / README numbers generated by committed scripts from real data; no placeholders | **PASS** | `scripts/run_reference_backtests.py` → `reports/results.json` ("wrote … in 254s"), then `scripts/make_report.py`. `git grep -E "TODO\|FIXME\|lorem\|XXX"` finds one hit: the grep command itself inside the verify-and-report skill. |
| 6 | Secret scan clean; `.env` and data gitignored; no large files | **PASS** | `SECRET SCAN: clean (101 files checked)`. gitleaks is not installed, so the pattern scan ran. `git check-ignore` covers `/data/`, `.env`, `.venv/`, `*.db`. Largest tracked file: the 196 KB real-data test fixture. |
| 7 | `RESUME_FACTS.md` generated by `scripts/extract_resume_facts.py` | **PASS** | See below. |
| 8 | Adversarial review: `docs/SELF_REVIEW.md` | **PASS** | An independent agent reviewed the code read-only and reported 9 findings. 8 are fixed; 1 (a small, conservative double cost on roll-day exits) is documented. Details in `docs/DECISIONS.md` → "Review fixes". |
| — | GitHub CI | **PASS** | Run 47231801356: `test (3.11): success`, `test (3.12): success`, `docker: success`. |
| — | Repo URL loads, README renders, topics set | **PASS** | HTTP 200. README detected by the API. Topics: algorithmic-trading, backtesting, event-driven, fastapi, nse, quantitative-finance. |

## Measured facts (from RESUME_FACTS.md)

* 255 pytest tests collected, 255 passed, 0 failed. Line+branch coverage of `src/qbt` is 98.0%.
* 6 strategies in the registry: 4 alpha strategies and 2 benchmarks. 7 SQLite tables. 10 API
  endpoints.
* 53 instruments backtested: 50 NSE equities, `^NSEI`, `NIFTY_FUT`, `BANKNIFTY_FUT`.
  - Scoring windows: 2016-04-01 → 2026-11-30 for equities, 2020-04-01 → 2026-11-30 for futures.
  - Equity data starts 2015 and futures data starts 2019; the extra history is used for
    warm-up.
  - 139,748 equity daily bars.
  - 1,950 F&O bhavcopy days requested.
* Median runtime of the reference backtest (xs_momentum on 50 stocks, 2,940 bars) is 2.27 s over
  5 repeats on an Apple M1 (8 logical CPUs, 8 GB RAM).
* ~4.9k lines of Python in `src/`, ~3.0k in `tests/`.
* Two counts in RESUME_FACTS.md are snapshots from when it was generated: "git commits = 11" and
  the line counts. Run `make facts` to refresh them.

## What the results say (honestly; full tables in RESULTS.md)

All numbers below are net of costs unless marked frictionless.

* **Equity results on current NIFTY 50 constituents are survivorship-biased.** The fair
  comparison is the same-universe equal-weight benchmark (Sharpe 1.31 net).
  - ma_crossover: Sharpe 1.20.
  - xs_momentum: Sharpe 1.15.
  - **Neither beats the same-universe benchmark** on Sharpe.
* **Costs kill short-horizon reversion in Indian cash equities.** zscore_reversion's Sharpe is
  0.52 frictionless and 0.04 net. Delivery STT is the biggest charge.
* **Selection bias is visible.** xs_momentum's in-sample-best parameters scored 0.87 OOS versus
  1.11 for the untuned defaults. For zscore_reversion and the futures trend strategy, the
  deflated Sharpe flags the in-sample winner as indistinguishable from noise.
* **The NIFTY/BANKNIFTY futures trend strategy lost money.**
  - Sharpe −0.39 net, −0.22 frictionless.
  - Walk-forward OOS Sharpe −0.18.
  - The engine credits no interest on futures collateral. The measured carry gap is about
    5%/yr. Compare futures strategies with the futures buy-and-hold benchmark.

## Weaknesses, shortcuts, blockers

* Survivorship-biased universe. No free history of index membership exists; disclosed
  everywhere.
* Daily bars only. Fills at the next open; limit fills assume no adverse selection.
* Cost rates were compiled from public sources on 2026-12-04, with one figure flagged unverified.
  Slippage is not calibrated to Indian market microstructure.
* Static futures margin (12%) and current lot sizes for order rounding. No interest on
  collateral.
* API jobs run in-process: no cancel, no auth.
* No options and no intraday data.
* Tooling not available here: `gitleaks` (a pattern scan ran instead), `hadolint` (the Dockerfile
  was built and run rather than linted), `uv` (venv + pip were used instead).
* No blockers needed a `BLOCKERS.md`.
* The Phase-0 search did not inspect your other GitHub repos or private `backup-*` repos. Nothing
  existed locally, so I built from scratch.

## Suggested resume bullets (measured facts only)

* Built an **event-driven backtesting engine in Python** for NSE equities and NIFTY/BankNifty
  **index futures**. Independent components cover data validation, event engine, order
  management, execution, portfolio/risk and analytics, behind a pluggable strategy interface.
  Futures series are built from 1,950 daily NSE F&O bhavcopies, with real roll trades.
* Modelled **Indian execution realism**:
  - dated STT/exchange/SEBI/stamp-duty/GST schedules
  - next-open fills with gap-aware limit/stop logic
  - volume participation caps
  - no overnight shorting of cash equities
* Exposed configurable, monitorable backtests through a **FastAPI** service (10 endpoints) with
  **SQLite** persistence (7 tables). Dockerised, with structured JSON logging and CI on Python
  3.11/3.12.
* Wrote **255 pytest tests (98% line+branch coverage)**: unit, property-based (Hypothesis),
  integration and anti-bias regression tests (look-ahead cheater, future-perturbation invariance,
  byte-identical determinism hash).
* Built a **research layer** with walk-forward, trial-counted sweeps with **deflated Sharpe**,
  bootstrap CIs, cost sensitivity and alpha-pool correlation. Results across 53 instruments
  (2016–2026) showed, for example, a reversal strategy's Sharpe falling from 0.52 to 0.04 after
  Indian costs.
* Performance: 50 stocks × ~12 years of daily bars in **2.3 s** on an Apple M1.
