"""Event queue and event loop - the single source of ordering truth.

The queue orders events by ``(timestamp, EventType priority, seq)`` and refuses
to accept an event that sorts *before* the last event it handed out. That one
rule structurally forbids same-bar execution of new orders: an ``ORDER(t)``
is processed after every ``FILL(t)``, so a fill generated in response to it
would have to be ``FILL(t)`` - which the queue rejects as a causality
violation. Fills for orders created on bar ``t`` can therefore only appear at
``t+1`` or later.
"""

from __future__ import annotations

import heapq
import logging
import math
import time
from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Literal

import pandas as pd

from qbt.analytics.metrics import rf_daily_for
from qbt.data.handler import UNIVERSE_FIELD, DataHandler
from qbt.events import (
    Event,
    EventType,
    FillEvent,
    MarketEvent,
    OrderEvent,
    Side,
    SignalEvent,
    TimeInForce,
)
from qbt.execution.broker import NSE_TICK, SimulatedBroker
from qbt.execution.costs import CostModel
from qbt.execution.slippage import SlippageModel
from qbt.instruments import Instrument, instrument_for
from qbt.orders import Order, OrderManager
from qbt.portfolio.construction import Sizer, target_orders
from qbt.portfolio.portfolio import Portfolio
from qbt.portfolio.risk import RiskLimits
from qbt.strategy.base import Strategy

log = logging.getLogger(__name__)


class CausalityError(RuntimeError):
    """An event was scheduled before an event that has already been processed."""


class EventQueue:
    def __init__(self) -> None:
        self._heap: list[tuple[int, int, int, Event]] = []
        self._seq = 0
        self._last: tuple[int, int, int] | None = None

    def push(self, event: Event) -> None:
        key = (event.timestamp.value, int(event.type))
        if self._last is not None and key < self._last[:2]:
            raise CausalityError(
                f"{event.type.name}@{event.timestamp} scheduled after "
                f"{EventType(self._last[1]).name}@{pd.Timestamp(self._last[0])} was processed"
            )
        event.seq = self._seq
        self._seq += 1
        heapq.heappush(self._heap, (key[0], key[1], event.seq, event))

    def pop(self) -> Event:
        ts, prio, seq, ev = heapq.heappop(self._heap)
        if self._last is not None and (ts, prio, seq) < self._last:  # pragma: no cover
            raise CausalityError("queue yielded an out-of-order event")
        self._last = (ts, prio, seq)
        return ev

    def __len__(self) -> int:
        return len(self._heap)

    def __bool__(self) -> bool:
        return bool(self._heap)


@dataclass
class EngineResult:
    equity_curve: pd.DataFrame
    orders: list[Order]
    fills: list[FillEvent]
    event_counts: dict[str, int]
    final_holdings: dict[str, float]
    total_costs: float
    initial_capital: float
    runtime_s: float
    event_log: list[tuple[str, pd.Timestamp, int]] = field(default_factory=list)
    margin_calls: list[tuple[pd.Timestamp, float]] = field(default_factory=list)
    total_interest: float = 0.0


class Engine:
    def __init__(
        self,
        data: DataHandler,
        strategy: Strategy,
        sizer: Sizer,
        *,
        initial_cash: float,
        cost_model: CostModel,
        slippage: SlippageModel,
        risk: RiskLimits | None = None,
        latency_bars: int = 1,
        max_participation: float | None = 0.1,
        min_trade_frac: float = 0.005,
        instrument_overrides: dict[str, Instrument] | None = None,
        progress: Callable[[float], None] | None = None,
        record_events: bool = False,
        limit_fill: Literal["through", "touch"] = "through",
        tick_size: float = NSE_TICK,
        limit_participation: float | None = None,
        no_trade_sessions: Collection[pd.Timestamp] = (),
        cash_rate: pd.Series | None = None,
        maintenance_ratio: float = 1.0,
    ) -> None:
        """Wire the components.

        ``cash_rate`` is a *daily* interest rate per session (index = session dates) credited
        on the cash balance at the end of each session, including cash posted as futures
        margin. ``maintenance_ratio`` sets the futures maintenance margin as a multiple of
        initial margin: when account equity at a session's close is below it, a margin call
        liquidates futures at the next open (see :meth:`_margin_call`).
        """
        if not 0 < maintenance_ratio <= 1:
            raise ValueError("maintenance_ratio must be in (0, 1]")
        self.data = data
        self.strategy = strategy
        self.sizer = sizer
        self.risk = risk or RiskLimits()
        self.min_trade_frac = min_trade_frac
        self._overrides = instrument_overrides or {}
        self.queue = EventQueue()
        self.orders = OrderManager()
        self.portfolio = Portfolio(initial_cash, self.instrument)
        self.broker = SimulatedBroker(
            orders=self.orders,
            instrument=self.instrument,
            cost_model=cost_model,
            slippage=slippage,
            account=self.portfolio,
            latency_bars=latency_bars,
            max_participation=max_participation,
            limit_fill=limit_fill,
            tick_size=tick_size,
            limit_participation=limit_participation,
            no_trade_sessions=frozenset(pd.Timestamp(t) for t in no_trade_sessions),
        )
        self.maintenance_ratio = maintenance_ratio
        self._cash_rate: dict[pd.Timestamp, float] = {}
        if cash_rate is not None and len(cash_rate):
            aligned = rf_daily_for(data.index, cash_rate).to_numpy(dtype="float64")
            self._cash_rate = {
                pd.Timestamp(k): float(v) for k, v in zip(data.index, aligned, strict=True)
            }
        self.margin_calls: list[tuple[pd.Timestamp, float]] = []
        self._progress = progress
        self._record_events = record_events
        self._event_log: list[tuple[str, pd.Timestamp, int]] = []
        self._fills: list[FillEvent] = []
        self._counts: Counter[str] = Counter()
        self._bar_index = -1
        self._today_closes: dict[str, float] = {}
        self._day_traded = 0.0
        self._day_costs = 0.0
        self._handlers: dict[EventType, Callable[[Event], None]] = {
            EventType.MARKET: self._on_market,  # type: ignore[dict-item]
            EventType.FILL: self._on_fill,  # type: ignore[dict-item]
            EventType.SIGNAL: self._on_signal,  # type: ignore[dict-item]
            EventType.ORDER: self._on_order,  # type: ignore[dict-item]
        }

    def instrument(self, symbol: str) -> Instrument:
        return instrument_for(symbol, self._overrides)

    # ------------------------------------------------------------------ handlers
    def _on_market(self, ev: MarketEvent) -> None:
        i = ev.bar_index
        for f in self.broker.roll_fills(ev.timestamp, ev.bars, self.portfolio.holdings()):
            self.queue.push(f)
        for f in self.broker.on_bar(ev.timestamp, ev.bars, i):
            self.queue.push(f)
        view = self.data.view
        if i + 1 >= self.strategy.warmup() and self.strategy.should_rebalance(view):
            scores = self.strategy.generate(view)
            if scores is not None:
                self.queue.push(
                    SignalEvent(
                        timestamp=ev.timestamp, strategy=self.strategy.name, scores=dict(scores)
                    )
                )

    def _on_fill(self, f: FillEvent) -> None:
        if not f.is_roll:
            self.orders.on_fill(f)
        self.portfolio.on_fill(f)
        self._fills.append(f)
        self._day_traded += f.notional
        self._day_costs += f.costs.total

    def _on_signal(self, ev: SignalEvent) -> None:
        # cancel-replace: the new target supersedes anything still working - except
        # broker-initiated margin-call liquidations, which a strategy cannot override
        for o in self.orders.open_orders():
            if o.forced:
                continue
            self.broker.cancel(o.order_id)
            self.orders.cancel(o.order_id, ev.timestamp, "replaced by new signal")
        self.portfolio.mark(self._today_closes)
        scores = dict(ev.scores)
        view = self.data.view
        if UNIVERSE_FIELD in view.fields:  # point-in-time universe: non-members get no weight
            member = view.latest(UNIVERSE_FIELD)
            for j, s in enumerate(view.symbols):
                if s in scores and member[j] != 1:
                    scores[s] = float("nan")
        weights = self.risk.apply(self.sizer.weights(scores), self.instrument)
        intents = target_orders(
            weights,
            equity=self.portfolio.equity(),
            prices=self._today_closes,
            holdings=self.portfolio.holdings(),
            instrument=self.instrument,
            min_trade_frac=self.min_trade_frac,
        )
        for it in intents:
            o = self.orders.create(
                symbol=it.symbol, side=it.side, quantity=it.quantity, ts=ev.timestamp
            )
            self.queue.push(OrderEvent(timestamp=ev.timestamp, order_id=o.order_id))

    def _on_order(self, ev: OrderEvent) -> None:
        o = self.orders.get(ev.order_id)
        resulting = self.portfolio.position_qty(o.symbol) + o.side.sign * o.quantity
        reason = self.risk.check_order_short(o.symbol, resulting, self.instrument)
        if reason is None and o.quantity % self.instrument(o.symbol).lot_size != 0:
            reason = "quantity not a multiple of lot size"
        if reason is not None:
            self.orders.reject(o.order_id, ev.timestamp, reason)
            return
        self.orders.submit(o.order_id, ev.timestamp)
        self.broker.submit(o, self._bar_index)

    def _margin_call(self, ts: pd.Timestamp) -> None:
        """Maintenance check at the close; liquidate futures at the next open if short.

        Policy: if equity < ``maintenance_ratio`` x initial margin, every futures position
        is cut by the same fraction, rounded so the remaining position is a whole number of
        lots, until the initial margin of what remains is covered by equity (all of it is
        closed when equity <= 0). The liquidation orders are MARKET, GTC, ``forced`` (not
        limited by the participation cap) and fill at the next session's open like any
        other order: a broker cannot trade at a close that has already printed. Open
        strategy orders in those symbols are cancelled.
        """
        shortfall = self.portfolio.maintenance_shortfall(self.maintenance_ratio)
        if shortfall <= 0:
            return
        equity = self.portfolio.equity()
        used = self.portfolio.margin_used()
        keep = max(equity, 0.0) / used if used > 0 else 0.0
        self.margin_calls.append((ts, shortfall))
        log.warning(
            "margin call",
            extra={"ts": str(ts.date()), "shortfall": round(shortfall, 2), "keep": round(keep, 4)},
        )
        for sym, held in sorted(self.portfolio.holdings().items()):
            inst = self.instrument(sym)
            if not inst.uses_margin:
                continue
            pending_forced = 0.0
            for o in self.orders.open_orders():
                if o.symbol != sym:
                    continue
                if o.forced:  # an earlier call not filled yet: count it, do not repeat it
                    pending_forced += o.side.sign * o.remaining
                else:
                    self.broker.cancel(o.order_id)
                    self.orders.cancel(o.order_id, ts, "cancelled by margin call")
            qty = held + pending_forced  # position once pending liquidations fill
            if qty == 0 or (qty > 0) != (held > 0):
                continue
            lot = inst.lot_size
            # target margin = equity: keep the fraction `keep` (< 1 since ratio <= 1)
            remain = math.floor(abs(held) * keep / lot + 1e-9) * lot
            cut = abs(qty) - remain
            if cut <= 0:  # pending liquidations already cover the call
                continue
            o = self.orders.create(
                symbol=sym,
                side=Side.SELL if qty > 0 else Side.BUY,
                quantity=cut,
                ts=ts,
                tif=TimeInForce.GTC,
                forced=True,
            )
            self.queue.push(OrderEvent(timestamp=ts, order_id=o.order_id))
        self._drain()

    # ------------------------------------------------------------------ loop
    def _drain(self) -> None:
        while self.queue:
            ev = self.queue.pop()
            self._counts[ev.type.name] += 1
            if self._record_events:
                self._event_log.append((ev.type.name, ev.timestamp, ev.seq))
            self._handlers[ev.type](ev)

    def run(self) -> EngineResult:
        t0 = time.perf_counter()
        rows: list[dict[str, float | pd.Timestamp | int]] = []
        n = len(self.data)
        step = max(1, n // 100)
        for i, ts, bars in self.data.stream():
            self._bar_index = i
            self._today_closes = {s: b.close for s, b in bars.items()}
            self._day_traded = self._day_costs = 0.0
            self.queue.push(MarketEvent(timestamp=ts, bars=bars, bar_index=i))
            self._drain()
            for oid in self.broker.end_of_bar(i):
                self.orders.cancel(oid, ts, "DAY order expired")
            self.portfolio.mark(self._today_closes)
            self.portfolio.settle()  # daily variation margin on futures
            interest = self.portfolio.accrue_interest(self._cash_rate.get(ts, 0.0))
            self._margin_call(ts)
            rows.append(
                {
                    "timestamp": ts,
                    "equity": self.portfolio.equity(),
                    "cash": self.portfolio.cash,
                    "gross_exposure": self.portfolio.gross_exposure(),
                    "net_exposure": self.portfolio.net_exposure(),
                    "n_positions": len(self.portfolio.holdings()),
                    "traded_notional": self._day_traded,
                    "costs": self._day_costs,
                    "margin_used": self.portfolio.margin_used(),
                    "interest": interest,
                }
            )
            if self._progress is not None and (i % step == 0 or i == n - 1):
                self._progress((i + 1) / n)
        curve = pd.DataFrame(rows).set_index("timestamp")
        runtime = time.perf_counter() - t0
        log.info(
            "engine finished",
            extra={
                "bars": n,
                "fills": len(self._fills),
                "runtime_s": round(runtime, 4),
                "final_equity": round(self.portfolio.equity(), 2),
            },
        )
        return EngineResult(
            equity_curve=curve,
            orders=self.orders.all(),
            fills=self._fills,
            event_counts=dict(self._counts),
            final_holdings=self.portfolio.holdings(),
            total_costs=self.portfolio.total_costs,
            initial_capital=self.portfolio.initial_cash,
            runtime_s=runtime,
            event_log=self._event_log,
            margin_calls=self.margin_calls,
            total_interest=self.portfolio.interest,
        )


__all__ = ["CausalityError", "Engine", "EngineResult", "EventQueue", "Side"]
