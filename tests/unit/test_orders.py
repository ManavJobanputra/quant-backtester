import itertools

import pandas as pd
import pytest

from qbt.events import OrderType, Side, TimeInForce
from qbt.orders import (
    LEGAL_TRANSITIONS,
    InvalidTransition,
    Order,
    OrderError,
    OrderManager,
    OrderStatus,
)

from helpers import fill

TS = pd.Timestamp("2021-01-04")


def new_order(om: OrderManager, qty: float = 10) -> Order:
    return om.create(symbol="X", side=Side.BUY, quantity=qty, ts=TS)


ALL = list(OrderStatus)
PAIRS = list(itertools.product(ALL, ALL))


@pytest.mark.parametrize(("src", "dst"), PAIRS, ids=[f"{a.value}->{b.value}" for a, b in PAIRS])
def test_every_transition_pair(src: OrderStatus, dst: OrderStatus) -> None:
    o = Order(1, "X", Side.BUY, 10, OrderType.MARKET, TS, status=src)
    if dst in LEGAL_TRANSITIONS[src]:
        o._transition(dst, TS)
        assert o.status is dst
    else:
        with pytest.raises(InvalidTransition):
            o._transition(dst, TS)


def test_terminal_states_have_no_exits() -> None:
    for s in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED):
        assert s.is_terminal and not s.is_open and LEGAL_TRANSITIONS[s] == frozenset()


def test_happy_path_full_fill() -> None:
    om = OrderManager()
    o = new_order(om)
    assert o.status is OrderStatus.NEW and o.order_id == 1
    om.submit(o.order_id, TS)
    om.on_fill(fill("X", Side.BUY, 10, 101.0, order_id=o.order_id))
    assert o.status is OrderStatus.FILLED
    assert o.filled_qty == 10 and o.avg_fill_price == 101.0 and o.remaining == 0
    assert [s for _, s in o.history] == [OrderStatus.NEW, OrderStatus.SUBMITTED, OrderStatus.FILLED]


def test_partial_fills_average_price_and_conservation() -> None:
    om = OrderManager()
    o = new_order(om, 10)
    om.submit(1, TS)
    om.on_fill(fill("X", Side.BUY, 4, 100.0, order_id=1, fill_id=1))
    assert o.status is OrderStatus.PARTIALLY_FILLED and o.remaining == 6
    om.on_fill(fill("X", Side.BUY, 6, 110.0, order_id=1, fill_id=2))
    assert o.status is OrderStatus.FILLED
    assert o.avg_fill_price == pytest.approx((4 * 100 + 6 * 110) / 10)


def test_overfill_rejected() -> None:
    om = OrderManager()
    new_order(om, 5)
    om.submit(1, TS)
    with pytest.raises(OrderError, match="overfill"):
        om.on_fill(fill("X", Side.BUY, 6, 100.0, order_id=1))


def test_fill_on_unsubmitted_order_is_illegal() -> None:
    om = OrderManager()
    new_order(om)
    with pytest.raises(InvalidTransition):
        om.on_fill(fill("X", Side.BUY, 1, 100.0, order_id=1))


def test_fill_mismatch_and_roll_fill_rejected() -> None:
    om = OrderManager()
    new_order(om)
    om.submit(1, TS)
    with pytest.raises(OrderError):
        om.on_fill(fill("Y", Side.BUY, 1, 100.0, order_id=1))
    with pytest.raises(OrderError):
        om.on_fill(fill("X", Side.SELL, 1, 100.0, order_id=1))
    with pytest.raises(ValueError):  # a zero-quantity "fill" cannot even be constructed
        fill("X", Side.BUY, 0, 100.0, order_id=1)
    with pytest.raises(OrderError):
        om.on_fill(fill("X", Side.BUY, 1, 100.0, order_id=None, is_roll=True))


def test_cancel_after_partial_and_reject_records_reason() -> None:
    om = OrderManager()
    new_order(om, 10)
    om.submit(1, TS)
    om.on_fill(fill("X", Side.BUY, 3, 100.0, order_id=1))
    o = om.cancel(1, TS, "day expired")
    assert o.status is OrderStatus.CANCELLED and o.reason == "day expired" and o.filled_qty == 3
    o2 = new_order(om)
    om.reject(o2.order_id, TS, "not shortable")
    assert o2.status is OrderStatus.REJECTED and o2.reason == "not shortable"
    with pytest.raises(InvalidTransition):
        om.submit(o2.order_id, TS)


def test_open_orders_and_lookup() -> None:
    om = OrderManager()
    a, b = new_order(om), om.create(symbol="Y", side=Side.SELL, quantity=1, ts=TS)
    om.submit(a.order_id, TS)
    om.submit(b.order_id, TS)
    assert {o.order_id for o in om.open_orders()} == {1, 2}
    assert [o.order_id for o in om.open_orders("Y")] == [2]
    assert len(om.all()) == 2
    with pytest.raises(OrderError):
        om.get(99)


@pytest.mark.parametrize(
    ("kwargs", "msg"),
    [
        ({"quantity": 0}, "quantity"),
        ({"quantity": -1}, "quantity"),
        ({"order_type": OrderType.LIMIT}, "limit"),
        ({"order_type": OrderType.LIMIT, "limit_price": -1.0}, "limit"),
        ({"order_type": OrderType.STOP}, "stop"),
    ],
)
def test_create_validation(kwargs: dict, msg: str) -> None:  # type: ignore[type-arg]
    om = OrderManager()
    base = {"symbol": "X", "side": Side.BUY, "quantity": 1, "ts": TS}
    with pytest.raises(OrderError, match=msg):
        om.create(**(base | kwargs))


def test_limit_and_stop_orders_created() -> None:
    om = OrderManager()
    lim = om.create(
        symbol="X",
        side=Side.BUY,
        quantity=1,
        ts=TS,
        order_type=OrderType.LIMIT,
        limit_price=99.0,
        tif=TimeInForce.GTC,
    )
    stp = om.create(
        symbol="X", side=Side.SELL, quantity=1, ts=TS, order_type=OrderType.STOP, stop_price=95.0
    )
    assert lim.limit_price == 99.0 and lim.tif is TimeInForce.GTC and stp.stop_price == 95.0
