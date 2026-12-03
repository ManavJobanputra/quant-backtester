"""Simulated broker / matching engine for bar data.

Matching rules (bar ``b`` = the first bar an order is eligible for, i.e.
``bar_index >= submitted_bar + latency_bars``; latency is at least 1):

==========  ============================================  =========================
order       condition on bar b                            reference price
==========  ============================================  =========================
MARKET      bar exists                                    open
LIMIT buy   open <= L  (gapped through)                   open (better than limit)
            low <= L < open                               L
LIMIT sell  open >= L                                     open
            open < L <= high                              L
STOP buy    open >= S  (gapped through)                   open (worse than stop)
            open < S <= high                              S
STOP sell   open <= S                                     open
            low <= S < open                               S
==========  ============================================  =========================

Market and stop fills pay slippage; limit fills execute at the reference price.
A fill is capped by ``max_participation`` of the *previous* bar's volume, by available cash for
cash-funded buys, by available margin for futures, and by the held quantity for
sells of non-shortable instruments. Capped remainders stay open (GTC) or are
cancelled at the end of the bar (DAY).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

from qbt.events import Bar, CostBreakdown, FillEvent, OrderType, Side, TimeInForce
from qbt.execution.costs import CostModel
from qbt.execution.slippage import SlippageModel
from qbt.instruments import Instrument
from qbt.orders import Order, OrderManager


class AccountView(Protocol):
    @property
    def cash(self) -> float: ...

    def position_qty(self, symbol: str) -> float: ...

    def equity(self) -> float: ...

    def margin_used(self, exclude: str | Collection[str] | None = None) -> float: ...


@dataclass(slots=True)
class _Resting:
    order_id: int
    eligible_from: int  # first bar index at which the order may match
    tried: bool = False  # has seen at least one eligible bar


def _floor_lot(qty: float, lot: int) -> float:
    if qty <= 0:
        return 0.0
    return float(math.floor(qty / lot + 1e-9) * lot)


@dataclass
class SimulatedBroker:
    orders: OrderManager
    instrument: Callable[[str], Instrument]
    cost_model: CostModel
    slippage: SlippageModel
    account: AccountView
    latency_bars: int = 1
    max_participation: float | None = 0.1
    cash_buffer: float = 0.002  # headroom for costs when sizing cash-funded buys
    _resting: dict[int, _Resting] = field(default_factory=dict)
    _prev_volume: dict[str, float] = field(default_factory=dict)
    _next_fill_id: int = 1

    def __post_init__(self) -> None:
        if self.latency_bars < 1:
            raise ValueError("latency_bars must be >= 1: a signal on bar t cannot fill on bar t")

    # ------------------------------------------------------------------ intake
    def submit(self, order: Order, bar_index: int) -> None:
        inst = self.instrument(order.symbol)
        if order.quantity % inst.lot_size != 0:
            raise ValueError(f"quantity {order.quantity} not a multiple of lot {inst.lot_size}")
        self._resting[order.order_id] = _Resting(order.order_id, bar_index + self.latency_bars)

    def cancel(self, order_id: int) -> None:
        self._resting.pop(order_id, None)

    @property
    def resting_ids(self) -> list[int]:
        return sorted(self._resting)

    # ------------------------------------------------------------------ matching
    @staticmethod
    def reference_price(order: Order, bar: Bar) -> float | None:
        o, h, lo = bar.open, bar.high, bar.low
        if order.order_type is OrderType.MARKET:
            return o
        if order.order_type is OrderType.LIMIT:
            lim = order.limit_price
            assert lim is not None
            if order.side is Side.BUY:
                return o if o <= lim else (lim if lo <= lim else None)
            return o if o >= lim else (lim if h >= lim else None)
        stop = order.stop_price
        assert stop is not None
        if order.side is Side.BUY:
            return o if o >= stop else (stop if h >= stop else None)
        return o if o <= stop else (stop if lo <= stop else None)

    def _fill_id(self) -> int:
        fid = self._next_fill_id
        self._next_fill_id += 1
        return fid

    def _volume_units(self, bar: Bar, inst: Instrument) -> float:
        if not inst.volume_in_lots:
            return bar.volume
        lot = bar.lot_size if math.isfinite(bar.lot_size) and bar.lot_size > 0 else inst.lot_size
        return bar.volume * lot

    def _margin_of(self, symbol: str, qty: float, price: float) -> float:
        inst = self.instrument(symbol)
        return abs(qty) * price * inst.multiplier * inst.margin_rate if inst.uses_margin else 0.0

    def on_bar(self, ts: pd.Timestamp, bars: Mapping[str, Bar], bar_index: int) -> list[FillEvent]:
        """Match resting orders against bar ``bar_index``.

        The participation cap and volume-dependent slippage use the **previous** bar's
        volume: the day's own volume is not known at its open. An order in a symbol
        with no previous bar waits (it is not considered "tried").
        """
        eligible = [
            (self.orders.get(r.order_id), r)
            for r in self._resting.values()
            if bar_index >= r.eligible_from
        ]
        # sells before buys so that sale proceeds fund same-bar purchases; then FIFO
        eligible.sort(key=lambda x: (x[0].side is Side.BUY, x[0].order_id))
        cash = self.account.cash
        pos_delta: dict[str, float] = {}
        touched_px: dict[str, float] = {}  # margin symbols filled this bar -> fill price
        fills: list[FillEvent] = []
        for order, rest in eligible:
            bar = bars.get(order.symbol)
            if bar is None:  # no trading in this symbol today (halt / not listed)
                continue
            prev_units = self._prev_volume.get(order.symbol)
            if self.max_participation is not None and prev_units is None:
                continue  # no volume information yet: wait for a bar with history
            rest.tried = True
            ref = self.reference_price(order, bar)
            if ref is None:
                continue
            inst = self.instrument(order.symbol)
            lot = inst.lot_size
            qty = order.remaining
            vol_units = prev_units if prev_units is not None else 0.0
            if self.max_participation is not None:
                qty = min(qty, _floor_lot(self.max_participation * vol_units, lot))
            held = self.account.position_qty(order.symbol) + pos_delta.get(order.symbol, 0.0)
            if order.side is Side.SELL and not inst.shortable:
                qty = min(qty, _floor_lot(max(held, 0.0), lot))
            price = ref
            if order.order_type is not OrderType.LIMIT:
                price = self.slippage.adjust(order.side, ref, qty, vol_units)
            unit_value = price * inst.multiplier
            if order.side is Side.BUY and not inst.uses_margin:
                affordable = max(cash, 0.0) / (unit_value * (1 + self.cash_buffer))
                qty = min(qty, _floor_lot(affordable, lot))
            if inst.uses_margin:
                s = order.side.sign
                new_pos = held + s * qty
                if abs(new_pos) > abs(held):  # exposure-increasing: check margin
                    others = {k for k in touched_px if k != order.symbol}
                    used = self.account.margin_used(exclude={order.symbol, *others})
                    used += sum(
                        self._margin_of(
                            k, self.account.position_qty(k) + pos_delta[k], touched_px[k]
                        )
                        for k in others
                    )
                    room = max(self.account.equity() - used, 0.0)
                    max_abs = _floor_lot(room / (unit_value * inst.margin_rate), lot)
                    limit = max(max_abs, abs(held))  # never force a reduction
                    if abs(new_pos) > limit:
                        new_pos = math.copysign(limit, new_pos)
                    qty = max(s * (new_pos - held), 0.0)
            if qty <= 0:
                continue
            notional = qty * unit_value
            costs = self.cost_model.cost(inst.cost_segment, order.side, notional, ts)
            cash -= order.side.sign * notional + costs.total
            pos_delta[order.symbol] = pos_delta.get(order.symbol, 0.0) + order.side.sign * qty
            if inst.uses_margin:
                touched_px[order.symbol] = price
            fills.append(
                FillEvent(
                    timestamp=ts,
                    fill_id=self._fill_id(),
                    order_id=order.order_id,
                    symbol=order.symbol,
                    side=order.side,
                    quantity=qty,
                    price=price,
                    reference_price=ref,
                    costs=costs,
                    multiplier=inst.multiplier,
                )
            )
        for sym, bar in bars.items():
            self._prev_volume[sym] = self._volume_units(bar, self.instrument(sym))
        return fills

    def _roll_leg(
        self, ts: pd.Timestamp, sym: str, side: Side, qty: float, *, ref: float, vol_units: float
    ) -> FillEvent:
        inst = self.instrument(sym)
        price = self.slippage.adjust(side, ref, qty, vol_units)
        costs = self.cost_model.cost(inst.cost_segment, side, qty * price * inst.multiplier, ts)
        return FillEvent(
            timestamp=ts,
            fill_id=self._fill_id(),
            order_id=None,
            symbol=sym,
            side=side,
            quantity=qty,
            price=price,
            reference_price=ref,
            costs=costs,
            multiplier=inst.multiplier,
            is_roll=True,
        )

    def roll_fills(
        self, ts: pd.Timestamp, bars: Mapping[str, Bar], positions: Mapping[str, float]
    ) -> list[FillEvent]:
        """Roll futures held into the new front contract at the roll day's open.

        Two real trades per held position: close the old contract at its open
        (``bar.roll_from``) and re-open the same quantity in the new contract at the
        bar's open, each with slippage and costs. If the old contract's price is
        unknown, a cost-only fill charging both legs at the new open is used instead.
        """
        out: list[FillEvent] = []
        for sym, bar in sorted(bars.items()):
            qty = positions.get(sym, 0.0)
            if not bar.roll or qty == 0:
                continue
            inst = self.instrument(sym)
            vol = self._prev_volume.get(sym, 0.0)
            close_side, open_side = (Side.SELL, Side.BUY) if qty > 0 else (Side.BUY, Side.SELL)
            if math.isfinite(bar.roll_from) and bar.roll_from > 0:
                out.append(
                    self._roll_leg(ts, sym, close_side, abs(qty), ref=bar.roll_from, vol_units=vol)
                )
                out.append(
                    self._roll_leg(ts, sym, open_side, abs(qty), ref=bar.open, vol_units=vol)
                )
                continue
            notional = abs(qty) * bar.open * inst.multiplier
            costs: CostBreakdown = self.cost_model.cost(
                inst.cost_segment, Side.SELL, notional, ts
            ) + self.cost_model.cost(inst.cost_segment, Side.BUY, notional, ts)
            out.append(
                FillEvent(
                    timestamp=ts,
                    fill_id=self._fill_id(),
                    order_id=None,
                    symbol=sym,
                    side=close_side,
                    quantity=0.0,
                    price=bar.open,
                    reference_price=bar.open,
                    costs=costs,
                    multiplier=inst.multiplier,
                    is_roll=True,
                )
            )
        return out

    def end_of_bar(self, bar_index: int) -> list[int]:
        """Drop terminal orders; return DAY orders to cancel (had their chance)."""
        to_cancel: list[int] = []
        for oid in list(self._resting):
            order = self.orders.get(oid)
            rest = self._resting[oid]
            if order.status.is_terminal:
                del self._resting[oid]
            elif order.tif is TimeInForce.DAY and rest.tried:
                to_cancel.append(oid)
                del self._resting[oid]
        return to_cancel
