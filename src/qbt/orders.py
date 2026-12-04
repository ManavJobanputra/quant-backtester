"""Order model and lifecycle state machine.

::

    NEW --submit--> SUBMITTED --fill--> PARTIALLY_FILLED --fill--> FILLED
     |                 |  |                    |
     +--reject--> REJECTED                     +--cancel--> CANCELLED
                       |  +--cancel--> CANCELLED
                       +--reject--> REJECTED

Terminal states: FILLED, CANCELLED, REJECTED. Any other transition raises
:class:`InvalidTransition`. Quantity is conserved: ``filled_qty <= quantity`` always.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import pandas as pd

from qbt.events import FillEvent, OrderType, Side, TimeInForce


class OrderStatus(StrEnum):
    NEW = "NEW"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL

    @property
    def is_open(self) -> bool:
        return self in (OrderStatus.SUBMITTED, OrderStatus.PARTIALLY_FILLED)


TERMINAL = frozenset({OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED})

LEGAL_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.NEW: frozenset({OrderStatus.SUBMITTED, OrderStatus.REJECTED}),
    OrderStatus.SUBMITTED: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
        }
    ),
    OrderStatus.PARTIALLY_FILLED: frozenset(
        {OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED, OrderStatus.CANCELLED}
    ),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
}


class InvalidTransition(RuntimeError):  # noqa: N818 - reads better at call sites
    pass


class OrderError(ValueError):
    pass


@dataclass(slots=True)
class Order:
    order_id: int
    symbol: str
    side: Side
    quantity: float
    order_type: OrderType
    created_at: pd.Timestamp
    limit_price: float | None = None
    stop_price: float | None = None
    tif: TimeInForce = TimeInForce.DAY
    status: OrderStatus = OrderStatus.NEW
    filled_qty: float = 0.0
    avg_fill_price: float = 0.0
    reason: str = ""
    updated_at: pd.Timestamp | None = None
    history: list[tuple[pd.Timestamp, OrderStatus]] = field(default_factory=list)
    #: Broker-initiated liquidation after a margin call: not subject to the participation
    #: cap or the margin-room check (it only ever reduces exposure).
    forced: bool = False

    @property
    def remaining(self) -> float:
        return self.quantity - self.filled_qty

    def _transition(self, new: OrderStatus, ts: pd.Timestamp) -> None:
        if new not in LEGAL_TRANSITIONS[self.status]:
            raise InvalidTransition(f"order {self.order_id}: {self.status.value} -> {new.value}")
        self.status = new
        self.updated_at = ts
        self.history.append((ts, new))


class OrderManager:
    """Owns every order and enforces the lifecycle state machine."""

    def __init__(self) -> None:
        self._orders: dict[int, Order] = {}
        self._next_id = 1

    # -- creation ---------------------------------------------------------------
    def create(
        self,
        *,
        symbol: str,
        side: Side,
        quantity: float,
        ts: pd.Timestamp,
        order_type: OrderType = OrderType.MARKET,
        limit_price: float | None = None,
        stop_price: float | None = None,
        tif: TimeInForce = TimeInForce.DAY,
        forced: bool = False,
    ) -> Order:
        if not quantity > 0:
            raise OrderError(f"quantity must be > 0, got {quantity}")
        if order_type is OrderType.LIMIT and (limit_price is None or limit_price <= 0):
            raise OrderError("LIMIT order needs a positive limit_price")
        if order_type is OrderType.STOP and (stop_price is None or stop_price <= 0):
            raise OrderError("STOP order needs a positive stop_price")
        order = Order(
            order_id=self._next_id,
            symbol=symbol,
            side=side,
            quantity=float(quantity),
            order_type=order_type,
            created_at=ts,
            limit_price=limit_price,
            stop_price=stop_price,
            tif=tif,
            forced=forced,
        )
        order.history.append((ts, OrderStatus.NEW))
        self._orders[order.order_id] = order
        self._next_id += 1
        return order

    # -- transitions ------------------------------------------------------------
    def submit(self, order_id: int, ts: pd.Timestamp) -> Order:
        o = self.get(order_id)
        o._transition(OrderStatus.SUBMITTED, ts)
        return o

    def reject(self, order_id: int, ts: pd.Timestamp, reason: str) -> Order:
        o = self.get(order_id)
        o._transition(OrderStatus.REJECTED, ts)
        o.reason = reason
        return o

    def cancel(self, order_id: int, ts: pd.Timestamp, reason: str = "cancelled") -> Order:
        o = self.get(order_id)
        o._transition(OrderStatus.CANCELLED, ts)
        o.reason = reason
        return o

    def on_fill(self, fill: FillEvent) -> Order:
        if fill.order_id is None:
            raise OrderError("roll/cost fills are not attached to orders")
        o = self.get(fill.order_id)
        if fill.symbol != o.symbol or fill.side is not o.side:
            raise OrderError(f"fill {fill.fill_id} does not match order {o.order_id}")
        if fill.quantity <= 0:
            raise OrderError("fill quantity must be > 0")
        if fill.quantity > o.remaining + 1e-9:
            raise OrderError(
                f"overfill on order {o.order_id}: remaining {o.remaining}, fill {fill.quantity}"
            )
        new_filled = o.filled_qty + fill.quantity
        o.avg_fill_price = (
            o.avg_fill_price * o.filled_qty + fill.price * fill.quantity
        ) / new_filled
        o.filled_qty = new_filled
        done = o.remaining <= 1e-9
        o._transition(OrderStatus.FILLED if done else OrderStatus.PARTIALLY_FILLED, fill.timestamp)
        return o

    # -- queries ----------------------------------------------------------------
    def get(self, order_id: int) -> Order:
        try:
            return self._orders[order_id]
        except KeyError:
            raise OrderError(f"unknown order {order_id}") from None

    def open_orders(self, symbol: str | None = None) -> list[Order]:
        return [
            o
            for o in self._orders.values()
            if o.status.is_open and (symbol is None or o.symbol == symbol)
        ]

    def all(self) -> list[Order]:
        return list(self._orders.values())
