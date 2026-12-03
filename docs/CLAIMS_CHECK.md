# Resume claims → code → proof

Each claim from the resume line for this project, where it lives in the code, and the test(s)
that would fail if it stopped being true. Run `make test` to check all of them.

| # | Claim | Code | Proof (tests / commands) |
|---|---|---|---|
| 1 | Event-driven backtesting engine for **NSE equities** and **NIFTY/BankNifty derivatives** | `src/qbt/engine.py` (`EventQueue`, `Engine`), `src/qbt/events.py`; equities via `data/sources.py::YFinanceSource` (`*.NS`); index futures via `data/sources.py::NSEFOBhavcopySource` + `data/futures.py::build_continuous` → `NIFTY_FUT`, `BANKNIFTY_FUT`; `instruments.py::FUTURE_SPECS` (lots, margin, shortable) | `tests/unit/test_event_queue.py`, `tests/unit/test_engine.py::test_futures_roll_costs_charged`, `tests/unit/test_futures_and_sources.py` (both bhavcopy formats, roll + ratio adjustment), real-data runs in `RESULTS.md` (NIFTY 50 stocks; NIFTY/BANKNIFTY futures) |
| 2 | Independent components - data ingestion/validation, event engine, order management, execution, portfolio/risk, analytics - behind a shared strategy interface so new signals plug in without touching the core | `data/` (sources, validation, store, handler), `engine.py`, `orders.py`, `execution/`, `portfolio/` (portfolio, risk, construction), `analytics/`; `strategy/base.py::Strategy` + `register` | `tests/unit/test_architecture.py` (AST check: core imports no API/DB/network; strategies import only the interface), `tests/unit/test_strategies.py::test_registry_contains_reference_strategies`; `docs/ARCHITECTURE.md` "Adding a strategy" example |
| 3 | SQLite persistence of backtest configurations, orders, fills, trades and results | `src/qbt/persistence/sqlite.py`: tables `configs`, `runs`, `orders`, `fills`, `trades`, `metrics`, `equity_curve` | `tests/integration/test_pipeline.py::test_persisted_rows_match_in_memory` (row counts, equity values, fill prices, metrics, config JSON, result hash), `tests/unit/test_misc.py::test_repository_errors` |
| 4 | FastAPI layer, decoupled from the simulation core, to submit, configure and monitor backtests | `src/qbt/api/app.py` (routes), `src/qbt/api/service.py` (service layer, thread-pool workers) | `tests/integration/test_api.py` (validation → 422, 404/409, configured runs, failures, listing, delete), `tests/integration/test_pipeline.py::test_api_end_to_end_submit_poll_fetch` (API result hash == in-process hash), `tests/unit/test_architecture.py::test_persistence_and_api_are_leaves` |
| 5 | Docker for reproducible Linux runs; structured logging | `Dockerfile`, `docker-compose.yml`, `scripts/docker_smoke.sh`; `src/qbt/logging_config.py` (JSON lines with `run_id`/`strategy` context) | `make docker-build && make docker-smoke` (external curl smoke test on real data; output recorded in `MORNING_REPORT.md`), CI `docker` job; `tests/unit/test_misc.py::test_json_logging_with_context` |
| 6 | pytest suite covering event ordering, order lifecycle, execution, portfolio logic, plus full-pipeline integration tests | `tests/unit/`, `tests/property/`, `tests/regression/`, `tests/integration/` | event ordering: `test_event_queue.py`, `test_properties.py::test_queue_yields_sorted`, `::test_engine_queue_never_out_of_order`; order lifecycle: `test_orders.py` (all 36 state pairs); execution: `test_broker.py`, `test_costs_slippage.py`; portfolio: `test_portfolio.py`, `test_properties.py::test_value_conservation_identity`; integration: `tests/integration/*`. Counts and coverage measured in `RESUME_FACTS.md` |

## Additional claims the repo supports (alpha-research layer)

| Claim | Code | Proof |
|---|---|---|
| Look-ahead protection | `data/handler.py::DataView` | `tests/regression/test_lookahead.py` (cheater raises; internals-peeking cheater sees only NaN; future perturbation leaves past decisions identical) |
| Deterministic, reproducible runs | `runner.py::result_hash` | `tests/regression/test_determinism.py` |
| Out-of-sample discipline, trial counting, deflated Sharpe | `research/` | `tests/unit/test_research.py`; numbers in RESULTS.md |
| Indian transaction-cost model | `execution/costs.py`, `config/nse_costs.toml` | `tests/unit/test_costs_slippage.py` (hand-computed rupee values per date) |
| Alpha-pool correlation / marginal contribution | `analytics/pool.py` | `tests/unit/test_analytics.py::test_alpha_pool_correlation_and_marginal_contribution`; table in RESULTS.md |
