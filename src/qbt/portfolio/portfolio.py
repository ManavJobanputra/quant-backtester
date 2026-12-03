"""Positions, cash and PnL accounting.

Cash accounting: buying ``q`` units at ``p`` debits ``q*p*multiplier`` plus costs;
selling credits it. Futures use the same convention (cash may go negative while
a futures position is held - that is the financing implicit in a margined
position; interest on it is not modelled). The identity

    equity == initial_cash + realised_pnl + unrealised_pnl - total_costs

holds at all times and is checked by property-based tests.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from qbt.events import FillEvent
from qbt.instruments import Instrument


@dataclass(slots=True)
class Position:
    symbol: str
    quantity: float = 0.0
    avg_price: float = 0.0
    realised_pnl: float = 0.0


class Portfolio:
    def __init__(self, initial_cash: float, instrument: Callable[[str], Instrument]) -> None:
        if initial_cash <= 0:
            raise ValueError("initial_cash must be > 0")
        self.initial_cash = float(initial_cash)
        self._cash = float(initial_cash)
        self.instrument = instrument
        self.positions: dict[str, Position] = {}
        self.last_price: dict[str, float] = {}
        self.total_costs = 0.0
        self.traded_notional = 0.0

    # ---------------------------------------------------------------- AccountView
    @property
    def cash(self) -> float:
        return self._cash

    def position_qty(self, symbol: str) -> float:
        p = self.positions.get(symbol)
        return p.quantity if p else 0.0

    def equity(self) -> float:
        return self._cash + self.market_value()

    def margin_used(self, exclude: str | Collection[str] | None = None) -> float:
        skip = {exclude} if isinstance(exclude, str) else set(exclude or ())
        used = 0.0
        for sym, pos in self.positions.items():
            if sym in skip or pos.quantity == 0:
                continue
            inst = self.instrument(sym)
            if inst.uses_margin:
                used += (
                    abs(pos.quantity) * self._mark(sym, pos) * inst.multiplier * inst.margin_rate
                )
        return used

    # ---------------------------------------------------------------- updates
    def on_fill(self, fill: FillEvent) -> None:
        cost = fill.costs.total
        self._cash -= cost
        self.total_costs += cost
        if fill.quantity == 0:  # cost-only (roll) fill
            return
        mult = fill.multiplier
        signed = fill.side.sign * fill.quantity
        self._cash -= signed * fill.price * mult
        self.traded_notional += fill.quantity * fill.price * mult
        pos = self.positions.setdefault(fill.symbol, Position(fill.symbol))
        q = pos.quantity
        if q == 0 or (q > 0) == (signed > 0):
            new_q = q + signed
            pos.avg_price = (abs(q) * pos.avg_price + fill.quantity * fill.price) / abs(new_q)
            pos.quantity = new_q
        else:
            closed = min(abs(signed), abs(q))
            direction = 1.0 if q > 0 else -1.0
            pos.realised_pnl += closed * (fill.price - pos.avg_price) * direction * mult
            new_q = q + signed
            if abs(new_q) < 1e-12:
                pos.quantity, pos.avg_price = 0.0, 0.0
            elif (new_q > 0) != (q > 0):  # crossed through zero
                pos.quantity, pos.avg_price = new_q, fill.price
            else:
                pos.quantity = new_q
        if fill.symbol not in self.last_price:
            self.last_price[fill.symbol] = fill.price

    def mark(self, prices: Mapping[str, float]) -> None:
        for sym, px in prices.items():
            if math.isfinite(px) and px > 0:  # skip NaN / non-positive
                self.last_price[sym] = float(px)

    # ---------------------------------------------------------------- analytics
    def _mark(self, sym: str, pos: Position) -> float:
        return self.last_price.get(sym, pos.avg_price)

    def market_value(self) -> float:
        mv = 0.0
        for sym, pos in self.positions.items():
            if pos.quantity:
                mv += pos.quantity * self._mark(sym, pos) * self.instrument(sym).multiplier
        return mv

    def gross_exposure(self) -> float:
        return sum(
            abs(p.quantity * self._mark(s, p) * self.instrument(s).multiplier)
            for s, p in self.positions.items()
        )

    def net_exposure(self) -> float:
        return self.market_value()

    def realised_pnl(self) -> float:
        return sum(p.realised_pnl for p in self.positions.values())

    def unrealised_pnl(self) -> float:
        return sum(
            p.quantity * (self._mark(s, p) - p.avg_price) * self.instrument(s).multiplier
            for s, p in self.positions.items()
            if p.quantity
        )

    def holdings(self) -> dict[str, float]:
        return {s: p.quantity for s, p in self.positions.items() if p.quantity}

    def weights(self) -> dict[str, float]:
        eq = self.equity()
        if eq <= 0:
            return {}
        return {
            s: p.quantity * self._mark(s, p) * self.instrument(s).multiplier / eq
            for s, p in self.positions.items()
            if p.quantity
        }
