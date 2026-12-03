# Decisions log

Decisions taken autonomously during the build, with the reason. Newest at the bottom.

## Phase 0 - recon

* **No existing backtester found.** Searched `~/quant`, `~/Desktop`, `~/Documents`,
  `~/Downloads`, `~/Developer`, `~/MyProject` (depth 3) for backtester code, FastAPI/SQLite
  projects and Dockerfiles. Only PDFs/slides (resumes, an "IRIS Agentic Backtesting" deck) and
  unrelated Dockerfiles (open-webui, devsecops-audit, swiggy) were found. `gh repo list` was not
  needed once nothing local existed; the GitHub account was not searched for private
  `backup-*` repos. Built from scratch.
* **Tooling**: Python 3.14.6 (Homebrew) in a project venv; `uv`, `hadolint`, `gitleaks` not
  installed (not installed system-wide on purpose: no system changes). Docker available via
  OrbStack. `pyproject` targets Python >= 3.11; CI tests 3.11 and 3.12; Docker uses 3.12.
* **Anthropic public skills** (`github.com/anthropics/skills`) reviewed: `webapp-testing`
  drives a browser with Playwright, which does not fit a JSON-only API (tested with FastAPI's
  `TestClient` + curl instead); `skill-creator` is a large eval-loop toolkit, and its
  authoring guidance (frontmatter `name` + `description`, concise imperative body) was applied
  when writing our three skills by hand. Neither was vendored into the repo, so no third-party
  scripts are installed or run.
* **Data reachability checked before design**: yfinance returns NSE equities/indices; NSE F&O
  bhavcopy is reachable via `jugaad-data` (legacy format, <= 2024-07-05) and `nselib`
  (UDiFF format, >= 2024-07-08; `nselib` returns empty frames for older dates).

## Phase 1+ - design

* **Daily bars only.** Free sources give EOD data; the config has `frequency: "1d"` as the only
  allowed value rather than pretending to support intraday.
* **Event priorities `MARKET < FILL < SIGNAL < ORDER` within a timestamp** plus a queue that
  refuses to schedule into the past. This makes "signal at t fills at t" structurally
  impossible instead of relying on discipline.
* **Look-ahead guard by physical absence**: the strategy's `DataView` buffers are filled one
  row per bar, so future rows are NaN even if a strategy bypasses the API.
* **Scores, not orders, from strategies.** Sizing (`portfolio/construction.py`) and risk
  limits are separate so one alpha can be evaluated under several construction rules.
* **Cancel-replace on every new signal**: open orders are cancelled before new targets are
  converted to orders, so GTC/latency>1 orders are never double counted.
* **Cash-funded buys are clipped at fill time** to available cash (sells processed first), so
  a gap-up open can never push an equity-only account into negative cash.
* **Futures accounting**: same cash convention as equities (cash may go negative while a futures
  position is held); margin is a constraint (`margin_rate`, default 12% of notional), not a cash
  movement. Interest on idle cash / financing is not modelled.
* ~~Continuous futures are ratio back-adjusted and every roll charges a round trip of costs as a
  cost-only fill.~~ Superseded after the independent review (see "Review fixes" below).
* **Dated cost schedule**: STT and exchange charges changed in 2023, 2024 and 2026; the cost
  model applies the schedule in force on each fill date (`config/nse_costs.toml`).
* **NSE session calendar = `^NSEI` timestamps.** NSE does not publish a stable machine-readable
  holiday history; the NIFTY 50 index prints on every session.
* **Universe = current NIFTY 50 constituents** (only list freely available). Survivorship
  bias is flagged next to every result that uses it.
* **Long-only equities**: overnight shorting of Indian cash equities is not generally possible;
  `Instrument.shortable=False` and the risk layer rejects such shorts.

## Phases 2-7 - implementation

* **`.gitignore` anchored `/data/`**: an unanchored `data/` also ignored `src/qbt/data/`
  (caught when the first commit of the data layer failed).
* **Broker keeps 0.2% cash headroom** when sizing cash-funded buys at the open, so the costs of
  the fill itself cannot push cash negative.
* **Test fixture with real data**: `tests/fixtures/REAL_nse_daily_sample_2023_2024.csv` (6 symbols,
  2 years, ~200 KB, clearly labelled real) lets integration tests run offline on real prices.
  All other generated test data is labelled `SYNTHETIC`.
* **`equal_weight` benchmark added** after the first equity runs showed trend/momentum on current
  constituents beating the index by a wide margin: with survivorship bias in the universe, the
  only fair comparison is a passive benchmark on the same universe.
* **Research windows use warm-up history before the window** (strategy `warmup()` + 5 bars) and
  score only returns inside it. Parameters are never chosen with out-of-sample data.
* **Invalid grid points count as trials** in sweeps (they were tried), which makes the deflated
  Sharpe conservative rather than flattering.
* **Docker**: OrbStack's daemon was stopped; it was started with `orb start` (user-level app, no
  system configuration change) to build and smoke-test the image.
* **Python 3.14 locally, 3.11/3.12 in CI and Docker.** PEP 695 generics were replaced by
  `TypeVar` to keep 3.11 compatibility; verified by running the suite in `python:3.11-slim`.

## Review fixes (after an independent read-only review of the core)

An independent reviewer (a fresh agent given only the code, not my conclusions) reported nine
findings; each was reproduced or reasoned through and fixed unless noted:

1. **Back-adjusted futures leaked future roll ratios** into position size, costs and margin
   (confirmed: changing a later contract's premium changed a 2021 fill). Fixed: forward
   adjustment for signals; execution/sizing/costs/margin on traded prices; rolls are two real
   trades. New test: `tests/regression/test_futures_lookahead.py`.
2. **Margin check ignored same-bar fills in other futures.** Fixed (running margin total).
3. **Participation cap used the same day's volume at the open.** Fixed (previous bar's volume;
   orders wait when there is none).
4. **Roll timing contradicted the docs.** Fixed the semantics and docs; default now rolls when
   fewer than 3 weekdays remain. While checking this, found that NSE **expiry-date revisions**
   were being treated as rolls (BANKNIFTY 2024) - fixed.
5. **Exit on a roll day pays the roll round trip as well.** Not fixed - small and conservative;
   documented in LIMITATIONS.
6. **Walk-forward dropped each fold's first OOS return and crashed on tiny final folds.** Fixed.
7. **Headline metrics included the flat warm-up period** (diluting Sharpe/CAGR versus
   always-invested benchmarks). Fixed: everything is scored from a common live date.
   The LIMITATIONS claim that correlated trials make DSR conservative was wrong; corrected.
8. **Index benchmark overcharged** (equity-delivery STT instead of ETF STT). Fixed.
9. **`:memory:` repository broken; runs stuck in `running` after a restart.** Fixed (rejected /
   marked failed on service start). The delete-while-running race now discards the result.

Also from the review: PSR/DSR tests were mostly inequalities; added a hand-computed PSR value and
Monte Carlo checks (expected maximum Sharpe within 3% of simulation; PSR calibrated under the
null).

## Publishing

* `gh` is authenticated (keyring entry `mandy69696969`) and `gh api user` returns the login
  **`ManavJobanputra`**, so the target URL matches the resume link.
* A public repository `ManavJobanputra/quant-backtester` **already existed** but was empty (created
  2026-12-03 22:39 UTC, no commits, no default branch). Following the rule "do not overwrite;
  push to `overnight-build`", the work is pushed to branch `overnight-build` only. Because the
  repository has no base branch, a pull request cannot be opened; making `main` is a one-line
  command left to the owner (see MORNING_REPORT.md). CI was changed to run on every branch push
  so it runs on `overnight-build`.
