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
* **Continuous futures are ratio back-adjusted** (returns exact; early levels not tradable) and
  every roll charges a round trip of costs on the held position as a cost-only fill.
* **Dated cost schedule**: STT and exchange charges changed in 2023, 2024 and 2026; the cost
  model applies the schedule in force on each fill date (`config/nse_costs.toml`).
* **NSE session calendar = `^NSEI` timestamps.** NSE does not publish a stable machine-readable
  holiday history; the NIFTY 50 index prints on every session.
* **Universe = current NIFTY 50 constituents** (only list freely available). Survivorship
  bias is flagged next to every result that uses it.
* **Long-only equities**: overnight shorting of Indian cash equities is not generally possible;
  `Instrument.shortable=False` and the risk layer rejects such shorts.
