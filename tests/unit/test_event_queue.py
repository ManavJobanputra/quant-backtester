import pandas as pd
import pytest

from qbt.engine import CausalityError, EventQueue
from qbt.events import EventType, MarketEvent, OrderEvent, Side, SignalEvent

from helpers import fill

T0 = pd.Timestamp("2021-01-04")
T1 = pd.Timestamp("2021-01-05")


def mk_market(ts: pd.Timestamp) -> MarketEvent:
    return MarketEvent(timestamp=ts, bars={}, bar_index=0)


def fill_at(ts: pd.Timestamp):  # type: ignore[no-untyped-def]
    return fill("X", Side.BUY, 1, 100.0, ts=str(ts.date()))


def test_orders_by_timestamp_then_priority_then_seq() -> None:
    q = EventQueue()
    q.push(OrderEvent(timestamp=T1, order_id=1))
    q.push(mk_market(T1))
    q.push(SignalEvent(timestamp=T0, strategy="s", scores={}))
    q.push(fill_at(T0))
    q.push(mk_market(T0))
    got = []
    while q:
        e = q.pop()
        got.append((e.timestamp, e.type))
    assert got == [
        (T0, EventType.MARKET),
        (T0, EventType.FILL),
        (T0, EventType.SIGNAL),
        (T1, EventType.MARKET),
        (T1, EventType.ORDER),
    ]


def test_same_timestamp_same_type_tie_broken_by_insertion_seq() -> None:
    q = EventQueue()
    for oid in (5, 3, 9):
        q.push(OrderEvent(timestamp=T0, order_id=oid))
    popped = [q.pop() for _ in range(3)]
    assert [e.order_id for e in popped if isinstance(e, OrderEvent)] == [5, 3, 9]


def test_seq_ids_are_monotonic() -> None:
    q = EventQueue()
    evs = [OrderEvent(timestamp=T0, order_id=i) for i in range(4)]
    for e in evs:
        q.push(e)
    assert [e.seq for e in evs] == [0, 1, 2, 3]


def test_cannot_schedule_into_the_past() -> None:
    q = EventQueue()
    q.push(OrderEvent(timestamp=T1, order_id=1))
    q.pop()
    with pytest.raises(CausalityError):
        q.push(mk_market(T0))


def test_fill_after_order_at_same_timestamp_is_a_causality_error() -> None:
    """A FILL(t) produced in reaction to ORDER(t) would be same-bar execution."""
    q = EventQueue()
    q.push(OrderEvent(timestamp=T0, order_id=1))
    q.pop()
    with pytest.raises(CausalityError):
        q.push(fill_at(T0))
    q.push(fill_at(T1))  # next bar is fine
    assert len(q) == 1 and bool(q)
