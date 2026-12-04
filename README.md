# quant-backtester

An event-driven backtesting engine for NSE cash equities and NIFTY/BANKNIFTY index futures
(Python, FastAPI, SQLite, Docker), with a research layer built around one question: *should I
believe this backtest?*

[![CI](https://github.com/ManavJobanputra/quant-backtester/actions/workflows/ci.yml/badge.svg)](https://github.com/ManavJobanputra/quant-backtester/actions/workflows/ci.yml)

* **Event-driven core.** Each bar runs `MARKET → FILL → SIGNAL → ORDER`, ordered by
  `(timestamp, priority, seq)`. The queue refuses events scheduled into the past, so an order
  created on bar *t* cannot fill before bar *t+1*.
* **Look-ahead guard by construction.** Strategies see a `DataView` filled one row per bar.
  Tests cover a cheating strategy, a "perturb the future" invariance check, and mutants that
  prove those tests catch real leaks.
* **Indian market mechanics.**
  * Dated cost schedule checked against NSE/SEBI circulars.
  * Futures PnL settles into cash daily (variation margin), with margin calls.
  * No overnight shorting of cash equities.
  * Two-leg futures rolls built from the NSE F&O bhavcopy.
  * Muhurat sessions and stale holiday bars are handled.
* **Scepticism toolkit.**
  * Sharpe ratios in excess of an Indian 3-month rate.
  * Paired bootstrap of each strategy against its benchmark.
  * Deflated Sharpe under raw and effective trial counts.
  * Walk-forward with leak tests.
  * Point-in-time NIFTY 50 universe for a survivorship check.
  * Cost and slippage sensitivity.

## Quickstart (3 commands)

```bash
make setup                         # venv + editable install (Python >= 3.11)
make test                          # full suite, 85% coverage gate, no network needed
make data && make reproduce        # fetch real data (cached), then rebuild every table on Python 3.12
```

Run the API in Docker against the fetched data:

```bash
docker compose up -d --build       # API on http://localhost:8000/docs
curl -s -X POST localhost:8000/backtests -H 'content-type: application/json' \
  -d '{"strategy":"xs_momentum","symbols":["NIFTY50"],"start":"2016-01-01"}'
```

## Architecture

```mermaid
flowchart LR
    subgraph edge [I/O edge]
      API[FastAPI routes] --> SVC[Service layer<br/>thread-pool workers]
      SVC --> DB[(SQLite<br/>7 tables)]
      NET[yfinance / NSE bhavcopy / FRED] -->|cache| STORE[(parquet store)]
    end
    subgraph core [Simulation core: no web, DB or network imports]
      RUN[runner] --> ENG[Engine + EventQueue]
      ENG --> VIEW[DataView<br/>look-ahead guard]
      ENG --> STRAT[Strategy → scores]
      STRAT --> SIZE[Sizer → Risk limits → target orders]
      SIZE --> OM[OrderManager<br/>state machine]
      OM --> BRK[SimulatedBroker<br/>gaps · participation · cash/margin]
      BRK --> COST[Indian cost model<br/>+ slippage]
      BRK --> PF[Portfolio<br/>PnL · variation margin · interest]
      RUN --> AN[Analytics<br/>excess Sharpe · PSR/DSR · paired bootstrap]
    end
    SVC --> RUN
    RES[Research: sweeps · walk-forward · sensitivity] --> RUN
    STORE --> RUN
```

Details, the per-bar sequence and module invariants: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Results

Every number below is written by `scripts/make_report.py` from `reports/results.json`, which
`scripts/run_reference_backtests.py` produced on real NSE data (`make reproduce`). The reference
strategies are textbook baselines that exercise the engine. **They are not claims of alpha.**

* **Universe and benchmark.** Equity rows use today's NIFTY 50 list, which is
  survivorship-biased. The primary comparison is therefore the same-universe
  `equal_weight_nifty50`; the RESULTS file repeats the comparison on a point-in-time universe.
* **Risk-free rate.** Sharpe ratios are in excess of the Indian 3-month rate; the rf = 0
  figures are shown next to them.

<!-- RESULTS:START -->
**Headline.** Paired bootstrap of daily returns over the full scoring window, excess of the Indian 3-month rate, costs on:

* `ma_crossover_nifty50` vs `equal_weight_nifty50`: **trails** the benchmark (active -3.4%/yr, 95% CI [-6.4%, -0.5%], p = 0.985)
* `ma_crossover_nifty50` vs `nifty50_etf_total_return`: not distinguishable (active 3.9%/yr, 95% CI [-0.3%, 8.1%], p = 0.032)
* `xs_momentum_nifty50` vs `equal_weight_nifty50`: not distinguishable (active 3.0%/yr, 95% CI [-3.1%, 9.0%], p = 0.169)
* `xs_momentum_nifty50` vs `nifty50_etf_total_return`: **beats** the benchmark (active 10.3%/yr, 95% CI [2.9%, 17.6%], p = 0.003)
* `zscore_reversion_nifty50` vs `equal_weight_nifty50`: **trails** the benchmark (active -18.4%/yr, 95% CI [-24.7%, -12.3%], p = 1.000)
* `zscore_reversion_nifty50` vs `nifty50_etf_total_return`: **trails** the benchmark (active -11.0%/yr, 95% CI [-17.0%, -5.0%], p = 1.000)
* `index_futures_trend` vs `buy_and_hold_nifty_futures`: not distinguishable (active -15.9%/yr, 95% CI [-32.7%, -0.3%], p = 0.969)
* Survivorship: excess Sharpe on today's constituents → on the point-in-time NIFTY 50 (92.8% of member-days covered): `ma_crossover_nifty50` 0.79 → 0.37; `xs_momentum_nifty50` 0.89 → 0.47; `zscore_reversion_nifty50` -0.21 → -0.42; `equal_weight_nifty50` 0.98 → 0.57

_Beating `nifty50_etf_total_return` (the real index) with a strategy run on **today's** constituents is what survivorship bias alone produces: the passive equal-weight portfolio of the same stocks beats the ETF too. The same-universe and point-in-time comparisons are the ones that control for it._

_Generated from `reports/results.json` (2026-12-04T11:15:04+00:00, Python 3.12.16). Costs on. Equity rows use current NIFTY 50 constituents (survivorship-biased); the point-in-time comparison, paired tests, sweeps, DSR, walk-forward and caveats are in [RESULTS.md](RESULTS.md)._

| strategy | period | CAGR (net) | Sharpe rf=0 | Sharpe (excess of rf) | OOS Sharpe (excess) | max DD | active return vs benchmark |
|---|---|---|---|---|---|---|---|
| `ma_crossover_nifty50` | 2016–2026 | 17.8% | 1.14 | 0.79 | 0.50 | -37.3% | -3.4% vs `equal_weight_nifty50`, p=0.985 |
| `xs_momentum_nifty50` | 2016–2026 | 24.4% | 1.15 | 0.89 | 0.81 | -44.0% | 3.0% vs `equal_weight_nifty50`, p=0.169 |
| `zscore_reversion_nifty50` | 2016–2026 | 1.7% | 0.20 | -0.21 | -0.39 | -40.6% | -18.4% vs `equal_weight_nifty50`, p=1.000 |
| `index_futures_trend` | 2020–2026 | -0.1% | 0.07 | -0.27 | -0.58 | -31.0% | -15.9% vs `buy_and_hold_nifty_futures`, p=0.969 |
| `equal_weight_nifty50` (benchmark) | 2016–2026 | 21.8% | 1.33 | 0.98 | 0.84 | -37.1% |  |
| `nifty50_etf_total_return` (benchmark) | 2016–2026 | 13.4% | 0.95 | 0.57 | 0.36 | -35.8% |  |
| `buy_and_hold_nifty_index` (benchmark) | 2016–2026 | 12.3% | 0.81 | 0.47 | 0.27 | -37.9% |  |
| `buy_and_hold_nifty_futures` (benchmark) | 2020–2026 | 17.0% | 1.08 | 0.76 | 0.18 | -20.7% |  |
<!-- RESULTS:END -->

## Limitations

* **Daily bars only,** with fills at the next open.
* **Survivorship is only partly removed:** five former index members have no free price history.
* **Futures:** static 12% margin and static lot sizes.
* **Slippage** is not calibrated.
* **No options.**
* **Statistical power:** about ten years of daily data cannot confirm a small edge.
* **API:** jobs run in-process and there is no auth.

Full list: [docs/LIMITATIONS.md](docs/LIMITATIONS.md). Statistics explained:
[docs/STATISTICS.md](docs/STATISTICS.md). Data, benchmarks and the cost audit:
[docs/DATA_AND_COSTS.md](docs/DATA_AND_COSTS.md). Why things are the way they are:
[docs/DECISIONS.md](docs/DECISIONS.md). External review and its triage:
[docs/REVIEW_TRIAGE.md](docs/REVIEW_TRIAGE.md).

## Add a strategy in ~20 lines

```python
from collections.abc import Mapping
from pydantic import BaseModel
from qbt.data.handler import DataView
from qbt.strategy import Strategy, register

@register
class LowVol(Strategy):
    """Low-volatility anomaly: calmer stocks have earned better risk-adjusted returns."""
    name = "low_vol"
    rationale = "Leverage-constrained investors overpay for high-beta names."
    default_sizer = "top_quantile"          # sizing is separate from the signal

    class Params(BaseModel):
        lookback: int = 63

    def warmup(self) -> int:
        return self.params.lookback + 1

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        px = view.window("close", self.params.lookback + 1)   # only data <= now
        vol = (px[1:] / px[:-1] - 1).std(axis=0)
        return {s: -v for s, v in zip(view.symbols, vol)}    # higher score = lower vol
```

No core file changes: it is immediately usable from `run_backtest`, the research tools and
`POST /backtests` (`{"strategy": "low_vol", "symbols": ["NIFTY50"]}`).

## API

| Method | Path | |
|---|---|---|
| GET | `/health` | status, strategies, local symbols, DB tables |
| GET | `/strategies` | registry with JSON schema of each strategy's params |
| POST | `/backtests` | submit a config → `202 {run_id}` (validated: strategy, params, sizer, data present) |
| GET | `/backtests` | list runs (`?status=`) |
| GET | `/backtests/{id}` | status, progress, config, hashes |
| DELETE | `/backtests/{id}` | delete (409 if running) |
| GET | `/backtests/{id}/results` | metrics + equity curve |
| GET | `/backtests/{id}/orders`, `/fills`, `/trades` | paginated (`limit`, `offset`) |

A config is a `BacktestConfig`: strategy + params, symbols (or `NIFTY50`), dates, capital, sizer,
costs (on/off, scale), slippage model, latency, participation cap, risk limits, seed.

## Repository map

```
src/qbt/            engine.py events.py orders.py instruments.py runner.py run_config.py
  data/             sources (network), store, validation, handler (DataView), futures,
                    calendar, rates, universe (+ point-in-time NIFTY 50 changes)
  execution/        broker, costs (+ config/nse_costs.toml), slippage
  portfolio/        portfolio (variation margin, interest), construction (sizers), risk
  strategy/         base (interface + registry), reference strategies
  analytics/        metrics, trades, stats (PSR/DSR/bootstrap/paired/effective trials), pool
  research/         windows, sweep, walkforward, sensitivity, capacity
  persistence/      SQLite repository
  api/              FastAPI app + service layer
tests/              unit/ property/ regression/ (look-ahead, OOS leakage, mutants) integration/
scripts/            fetch_data, run_reference_backtests, make_report, check_python, smoke
docs/               ARCHITECTURE STATISTICS DATA_AND_COSTS LIMITATIONS DECISIONS
                    (+ REVIEW_TRIAGE, REFERENCES)
```

Developed with AI assistance (Claude Code); design decisions and results are documented in
`docs/`. Inspirations (no code copied): [docs/REFERENCES.md](docs/REFERENCES.md). MIT licensed.
