"""Event types flowing through the engine.

Ordering contract (enforced by :class:`qbt.engine.EventQueue`): events are
processed by ``(timestamp, priority, seq)`` where ``priority`` is the
:class:`EventType` value and ``seq`` is a monotonically increasing integer assigned
when the event is enqueued. Within one bar this gives::

    MARKET(t)  ->  FILL(t)  ->  SIGNAL(t)  ->  ORDER(t)

* MARKET(t): bar ``t`` has closed. The broker first matches *resting* orders
  (submitted at ``t-1`` or earlier) against bar ``t``; then the strategy sees data
  up to and including ``t``.
* FILL(t): fills from the resting orders update order state and the portfolio.
* SIGNAL(t): scores computed from data <= t are turned into target positions.
* ORDER(t): new orders are risk-checked and handed to the broker. They can only
  match against bar ``t+1`` or later, so a signal on bar ``t`` never fills at
  bar ``t``'s close.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum

import pandas as pd


class EventType(IntEnum):
    MARKET = 0
    FILL = 1
    SIGNAL = 2
    ORDER = 3


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def sign(self) -> int:
        return 1 if self is Side.BUY else -1


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class TimeInForce(StrEnum):
    DAY = "DAY"  # unfilled remainder cancelled after the first bar it could trade
    GTC = "GTC"


@dataclass(frozen=True, slots=True)
class Bar:
    symbol: str
    timestamp: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    volume: float
    roll: bool = False  # continuous-futures roll day
    roll_from: float = float("nan")  # old contract's open on a roll day (to close it)
    lot_size: float = float("nan")  # exchange lot in force that day, if known


@dataclass(slots=True, kw_only=True)
class Event:
    timestamp: pd.Timestamp
    seq: int = -1  # assigned by EventQueue.push

    @property
    def type(self) -> EventType:  # pragma: no cover - overridden
        raise NotImplementedError


@dataclass(slots=True, kw_only=True)
class MarketEvent(Event):
    bars: Mapping[str, Bar]
    bar_index: int

    @property
    def type(self) -> EventType:
        return EventType.MARKET


@dataclass(slots=True, kw_only=True)
class SignalEvent(Event):
    strategy: str
    scores: Mapping[str, float]

    @property
    def type(self) -> EventType:
        return EventType.SIGNAL


@dataclass(slots=True, kw_only=True)
class OrderEvent(Event):
    order_id: int

    @property
    def type(self) -> EventType:
        return EventType.ORDER


@dataclass(slots=True, kw_only=True)
class CostBreakdown:
    brokerage: float = 0.0
    stt: float = 0.0
    exchange: float = 0.0
    sebi: float = 0.0
    stamp: float = 0.0
    gst: float = 0.0

    @property
    def total(self) -> float:
        return self.brokerage + self.stt + self.exchange + self.sebi + self.stamp + self.gst

    def __add__(self, other: CostBreakdown) -> CostBreakdown:
        return CostBreakdown(
            brokerage=self.brokerage + other.brokerage,
            stt=self.stt + other.stt,
            exchange=self.exchange + other.exchange,
            sebi=self.sebi + other.sebi,
            stamp=self.stamp + other.stamp,
            gst=self.gst + other.gst,
        )


@dataclass(slots=True, kw_only=True)
class FillEvent(Event):
    fill_id: int
    order_id: int | None  # None for the two legs of a futures roll (no order behind them)
    symbol: str
    side: Side
    quantity: float  # always > 0: a fill moves a position
    price: float  # executed price, slippage included
    reference_price: float  # price before slippage (open / limit / stop)
    costs: CostBreakdown = field(default_factory=CostBreakdown)
    multiplier: float = 1.0
    is_roll: bool = False

    def __post_init__(self) -> None:
        if not (self.quantity > 0) or not (self.price > 0):
            raise ValueError(
                f"fill {self.fill_id} for {self.symbol}: quantity and price must be > 0 "
                f"(got {self.quantity}, {self.price})"
            )

    @property
    def type(self) -> EventType:
        return EventType.FILL

    @property
    def notional(self) -> float:
        return self.quantity * self.price * self.multiplier

    @property
    def slippage_cost(self) -> float:
        return abs(self.price - self.reference_price) * self.quantity * self.multiplier
