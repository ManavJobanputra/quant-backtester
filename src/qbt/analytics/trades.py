"""Round-trip trade reconstruction from fills (FIFO lots, long and short)."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from qbt.events import FillEvent

TRADE_COLUMNS = [
    "symbol",
    "direction",
    "entry_time",
    "exit_time",
    "quantity",
    "entry_price",
    "exit_price",
    "pnl",
    "costs",
    "holding_bars",
]


@dataclass
class _Lot:
    qty: float  # signed
    price: float
    time: pd.Timestamp
    cost_per_unit: float
    bar: int


def round_trips(fills: Iterable[FillEvent], bar_of: dict[pd.Timestamp, int]) -> pd.DataFrame:
    """Match fills FIFO into closed trades. ``pnl`` is net of entry+exit costs.

    Futures roll legs are real trades (a roll closes the old-contract lot and opens a new
    one), so trades are split at rolls. Cost-only roll fills (quantity 0) are allocated
    to the open lots of that symbol as extra cost.
    """
    lots: dict[str, deque[_Lot]] = {}
    rows: list[dict[str, object]] = []
    for f in sorted(fills, key=lambda x: (x.timestamp, x.fill_id)):
        book = lots.setdefault(f.symbol, deque())
        if f.is_roll and f.quantity == 0:  # legacy cost-only roll charge
            open_qty = sum(abs(lt.qty) for lt in book)
            for lt in book:
                lt.cost_per_unit += f.costs.total / open_qty if open_qty else 0.0
            continue
        signed = f.side.sign * f.quantity
        cpu = f.costs.total / f.quantity if f.quantity else 0.0
        remaining = signed
        while remaining and book and (book[0].qty > 0) != (remaining > 0):
            lot = book[0]
            q = min(abs(lot.qty), abs(remaining))
            direction = 1.0 if lot.qty > 0 else -1.0
            gross = q * (f.price - lot.price) * direction * f.multiplier
            costs = q * (lot.cost_per_unit + cpu)
            rows.append(
                {
                    "symbol": f.symbol,
                    "direction": "LONG" if direction > 0 else "SHORT",
                    "entry_time": lot.time,
                    "exit_time": f.timestamp,
                    "quantity": q,
                    "entry_price": lot.price,
                    "exit_price": f.price,
                    "pnl": gross - costs,
                    "costs": costs,
                    "holding_bars": bar_of.get(f.timestamp, 0) - lot.bar,
                }
            )
            lot.qty -= direction * q
            remaining += direction * q
            if abs(lot.qty) < 1e-12:
                book.popleft()
        if abs(remaining) > 1e-12:
            book.append(_Lot(remaining, f.price, f.timestamp, cpu, bar_of.get(f.timestamp, 0)))
    return pd.DataFrame(rows, columns=TRADE_COLUMNS)
