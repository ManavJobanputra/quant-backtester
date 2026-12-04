"""Positions, cash and PnL accounting.

Two kinds of instrument are accounted differently, as they are at a broker:

* **Cash-funded** (equities, index units). Buying ``q`` at ``p`` debits ``q*p*multiplier``
  plus costs from cash; selling credits it. The position's market value is part of
  equity.
* **Margined** (index futures, ``Instrument.uses_margin``). No notional changes hands.
  Profit and loss is *settled into cash* (variation margin): at every fill the open
  position is settled to the fill price, and at the end of every session to the close
  (:meth:`Portfolio.settle`). Initial margin (``margin_rate`` x notional) is *blocked*:
  it stays in cash, but is not available for cash-funded buys (:meth:`free_cash`).

Cash (including cash posted as margin) can earn interest at a daily rate
(:meth:`accrue_interest`). The identity

    equity == initial_cash + realised_pnl + unrealised_pnl - total_costs + interest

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
    #: Margined instruments: price up to which PnL has been settled into cash.
    settle_price: float = 0.0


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
        self.interest = 0.0
        self.variation_margin = 0.0  # cumulative futures PnL settled into cash

    # ---------------------------------------------------------------- AccountView
    @property
    def cash(self) -> float:
        return self._cash

    def position_qty(self, symbol: str) -> float:
        p = self.positions.get(symbol)
        return p.quantity if p else 0.0

    def equity(self) -> float:
        """Cash + market value of cash-funded positions + unsettled futures PnL."""
        total = self._cash
        for sym, pos in self.positions.items():
            if not pos.quantity:
                continue
            inst = self.instrument(sym)
            px = self._mark(sym, pos)
            if inst.uses_margin:
                total += pos.quantity * (px - pos.settle_price) * inst.multiplier
            else:
                total += pos.quantity * px * inst.multiplier
        return total

    def margin_used(self, exclude: str | Collection[str] | None = None) -> float:
        """Initial margin blocked by open futures positions (at the latest marks)."""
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

    def free_cash(self) -> float:
        """Cash available for cash-funded purchases (cash minus blocked initial margin)."""
        return self._cash - self.margin_used()

    # ---------------------------------------------------------------- updates
    def _settle_position(self, pos: Position, inst: Instrument, price: float) -> None:
        if pos.quantity:
            flow = pos.quantity * (price - pos.settle_price) * inst.multiplier
            self._cash += flow
            self.variation_margin += flow
        pos.settle_price = price

    def on_fill(self, fill: FillEvent) -> None:
        cost = fill.costs.total
        self._cash -= cost
        self.total_costs += cost
        inst = self.instrument(fill.symbol)
        mult = fill.multiplier
        signed = fill.side.sign * fill.quantity
        self.traded_notional += fill.quantity * fill.price * mult
        pos = self.positions.setdefault(fill.symbol, Position(fill.symbol))
        if inst.uses_margin:
            # settle the existing position up to the fill price; the whole position is
            # then referenced to that price
            self._settle_position(pos, inst, fill.price)
        else:
            self._cash -= signed * fill.price * mult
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

    def settle(self) -> float:
        """Daily variation margin: settle every futures position to its latest mark.

        Returns the net cash flow (positive = credited to the account).
        """
        before = self.variation_margin
        for sym, pos in self.positions.items():
            inst = self.instrument(sym)
            if inst.uses_margin and pos.quantity:
                self._settle_position(pos, inst, self._mark(sym, pos))
        return self.variation_margin - before

    def accrue_interest(self, daily_rate: float) -> float:
        """Credit (or, on a negative balance, charge) one period of interest on cash."""
        if not math.isfinite(daily_rate) or daily_rate == 0:
            return 0.0
        amount = self._cash * daily_rate
        self._cash += amount
        self.interest += amount
        return amount

    def maintenance_shortfall(self, maintenance_ratio: float) -> float:
        """How far account equity is below the maintenance margin of open futures.

        Maintenance margin = ``maintenance_ratio`` x initial margin. Returns 0 when the
        requirement is met. Equity (not free cash) is compared, as a broker compares the
        account's value with its margin requirement.
        """
        need = self.margin_used() * maintenance_ratio
        return max(need - self.equity(), 0.0) if need > 0 else 0.0

    # ---------------------------------------------------------------- analytics
    def _mark(self, sym: str, pos: Position) -> float:
        return self.last_price.get(sym, pos.avg_price)

    def market_value(self) -> float:
        """Signed notional of all positions (futures included) at the latest marks."""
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
