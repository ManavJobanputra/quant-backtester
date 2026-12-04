# Architecture

## Layers and dependency direction

```mermaid
flowchart TB
    subgraph IO["I/O edge (depends on the core, never the reverse)"]
        API["api/app.py<br/>FastAPI routes"] --> SVC["api/service.py<br/>BacktestService<br/>(thread pool, validation)"]
        SVC --> DB["persistence/sqlite.py<br/>SQLiteRepository (7 tables)"]
        SRC["data/sources.py<br/>yfinance · NSE bhavcopy · FRED<br/>(only network code)"]
    end
    subgraph RES["research/"]
        WF["walkforward · sweep · windows<br/>sensitivity · capacity"]
    end
    subgraph CORE["Simulation core (no FastAPI / sqlite3 / network imports)"]
        RUN["runner.py<br/>run_backtest()"] --> ENG["engine.py<br/>EventQueue + Engine"]
        RUN --> VAL["data/validation.py"]
        RUN --> AN["analytics/<br/>metrics · trades · PSR/DSR · pool"]
        ENG --> DH["data/handler.py<br/>DataHandler → DataView"]
        ENG --> STRAT["strategy/<br/>interface · registry · reference"]
        ENG --> PC["portfolio/<br/>construction · risk · portfolio"]
        ENG --> OM["orders.py<br/>state machine"]
        ENG --> BR["execution/<br/>broker · slippage · costs"]
    end
    SVC --> RUN
    WF --> RUN
    SRC -. "writes parquet" .-> STORE["data/store.py<br/>LocalStore"]
    RUN --> STORE
```

`tests/unit/test_architecture.py` parses every core module with `ast` and fails if it imports
FastAPI, Starlette, uvicorn, sqlite3, HTTP clients, the data-source libraries, `qbt.api`,
`qbt.persistence`, `qbt.research` or `qbt.data.sources`. It also checks strategies import only
the strategy interface and `DataView`.

## One bar, step by step

```mermaid
sequenceDiagram
    participant DH as DataHandler
    participant Q as EventQueue
    participant B as SimulatedBroker
    participant S as Strategy
    participant P as Portfolio
    participant OM as OrderManager
    DH->>DH: publish row t into DataView (future rows stay NaN)
    DH->>Q: MARKET(t)
    Q->>B: on_bar(t): roll legs (old out, new in), then match resting orders (submitted ≤ t-1)
    B->>Q: FILL(t) ...
    Q->>S: generate(view) if warm-up done and should_rebalance
    S->>Q: SIGNAL(t) scores
    Q->>OM: FILL(t): order state update
    Q->>P: FILL(t): cash, positions, PnL
    Q->>P: SIGNAL(t): cancel open orders, mask non-members (PIT universe), sizer → risk limits → target orders
    P->>Q: ORDER(t) ...
    Q->>OM: ORDER(t): pre-trade checks, submit (eligible from t+1)
    Note over Q: any FILL(t) pushed now would sort before ORDER(t) → CausalityError
    DH->>P: end of bar: expire DAY orders, mark to close(t)
    P->>P: settle futures PnL into cash (variation margin); credit interest on cash
    P->>Q: margin call? forced ORDER(t) for next open
    DH->>P: record equity, cash, margin used, interest
```

Priorities inside a timestamp are `MARKET(0) < FILL(1) < SIGNAL(2) < ORDER(3)`; ties break by a
monotonically increasing sequence number assigned at enqueue time.

## Module responsibilities

| Module | Responsibility | Key invariants (tested) |
|---|---|---|
| `events.py` | Event dataclasses, enums, cost breakdown | fills carry reference price + slipped price |
| `engine.py` | `EventQueue` ordering, event loop, handler wiring, equity recording | popped keys strictly increase; no scheduling into the past |
| `orders.py` | `OrderManager`, lifecycle state machine | every illegal transition raises; `filled_qty ≤ quantity` |
| `execution/broker.py` | matching (market, limit with trade-through, stop, gaps), participation caps, free-cash/margin/short guards, DAY/GTC, two-leg rolls, no fills on zero-volume bars or Muhurat sessions | latency ≥ 1 bar; sells before buys; cash never negative for cash-funded books; mutants caught by `tests/regression/test_adversarial.py` |
| `execution/costs.py` | dated Indian cost schedules from TOML | hand-computed rupee values |
| `execution/slippage.py` | none / fixed bps / square-root impact | always adverse to the trader |
| `portfolio/portfolio.py` | cash, positions, avg price, realised/unrealised PnL, futures variation margin, blocked initial margin, interest, maintenance check | `equity = initial + realised + unrealised − costs + interest` (hypothesis); futures-only book: cash = equity after settlement |
| `portfolio/construction.py` | sizers (scores → weights) and `target_orders` (weights → lot-rounded intents, no-trade band) | lot rounding, no shorts of non-shortables |
| `portfolio/risk.py` | gross leverage, max position weight, short permissions | |
| `data/handler.py` | panel alignment, `DataView` look-ahead guard | future rows NaN; `now+1` access raises `LookAheadError` |
| `data/validation.py` | OHLCV rules incl. stale zero-volume bars and scale glitches, clean/strict modes | one test per rule |
| `data/calendar.py` | NSE special (Muhurat) sessions | orders wait for the next regular session |
| `data/universe.py` | current NIFTY 50 list, point-in-time membership from dated change notices | 50 members on every date (51 in 2016-04..2017-09) |
| `data/rates.py` | risk-free series: yields → daily returns, publication lag, overrides | conversion round-trips |
| `data/futures.py` | bhavcopy parsing (2 formats), continuous futures | roll date and ratio adjustment checked by hand |
| `data/sources.py` | network fetch (yfinance, NSE bhavcopy, FRED CSV) with cache, retry, polite delay | mocked downloaders in tests |
| `strategy/` | interface, registry, reference strategies | each strategy's signals checked on constructed paths |
| `analytics/` | metrics (excess of rf), FIFO round trips, PSR/DSR, bootstrap, paired bootstrap vs benchmark, effective trials, alpha pool | known-series values; SYNTHETIC planted-alpha / no-alpha cases |
| `runner.py` | config → validated data → engine → analytics; result hash | determinism hash test |
| `research/` | windows, sweeps (raw and effective trial counts, active DSR), walk-forward, cost sensitivity, capacity | selection unchanged when the future is shuffled |
| `persistence/` | SQLite schema + repository | persisted rows equal in-memory results |
| `api/` | FastAPI app + service layer, background workers | end-to-end submit/poll/fetch; API run reproduces in-process hash |

## Adding a strategy (no core changes)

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
    default_sizer = "top_quantile"

    class Params(BaseModel):
        lookback: int = 63

    def warmup(self) -> int:
        return self.params.lookback + 1

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        px = view.window("close", self.params.lookback + 1)
        vol = (px[1:] / px[:-1] - 1).std(axis=0)
        return {s: -v for s, v in zip(view.symbols, vol)}   # higher score = lower vol
```

It is immediately available to `run_backtest`, the research toolkit and `POST /backtests`
(`{"strategy": "low_vol", "symbols": ["NIFTY50"]}`), and listed by `GET /strategies`.
