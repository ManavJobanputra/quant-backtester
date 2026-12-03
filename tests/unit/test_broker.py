import pandas as pd
import pytest

from qbt.events import OrderType, Side, TimeInForce
from qbt.execution.broker import SimulatedBroker
from qbt.execution.costs import IndianCostModel, ZeroCostModel
from qbt.execution.slippage import FixedBpsSlippage, NoSlippage
from qbt.orders import Order, OrderManager, OrderStatus
from qbt.portfolio.portfolio import Portfolio

from helpers import fill, instruments, make_bar

T0, T1, T2 = (pd.Timestamp(d) for d in ("2021-01-04", "2021-01-05", "2021-01-06"))


def setup(
    cash: float = 1e6,
    *,
    participation: float | None = None,
    slip=None,
    costs=None,
    latency: int = 1,
):  # type: ignore[no-untyped-def]
    om = OrderManager()
    inst = instruments()
    pf = Portfolio(cash, inst)
    br = SimulatedBroker(
        om,
        inst,
        costs or ZeroCostModel(),
        slip or NoSlippage(),
        pf,
        latency_bars=latency,
        max_participation=participation,
    )
    return om, pf, br


def place(
    om: OrderManager,
    br: SimulatedBroker,
    *,
    side: Side = Side.BUY,
    qty: float = 10,
    sym: str = "X",
    bar_index: int = 0,
    **kw,
) -> Order:  # type: ignore[no-untyped-def]
    o = om.create(symbol=sym, side=side, quantity=qty, ts=T0, **kw)
    om.submit(o.order_id, T0)
    br.submit(o, bar_index)
    return o


def apply(om: OrderManager, pf: Portfolio, fills) -> None:  # type: ignore[no-untyped-def]
    for f in fills:
        om.on_fill(f)
        pf.on_fill(f)


def test_latency_must_be_at_least_one_bar() -> None:
    with pytest.raises(ValueError):
        setup(latency=0)


def test_market_order_not_filled_on_signal_bar_and_fills_next_open() -> None:
    om, pf, br = setup()
    place(om, br, bar_index=0)
    assert br.on_bar(T0, {"X": make_bar(ts="2021-01-04")}, 0) == []
    fills = br.on_bar(T1, {"X": make_bar(ts="2021-01-05", o=102, h=105, lo=101, c=104)}, 1)
    assert len(fills) == 1 and fills[0].price == 102 and fills[0].reference_price == 102


def test_latency_two_bars() -> None:
    om, pf, br = setup(latency=2)
    place(om, br, bar_index=0)
    assert br.on_bar(T1, {"X": make_bar()}, 1) == []
    assert len(br.on_bar(T2, {"X": make_bar()}, 2)) == 1


@pytest.mark.parametrize(
    ("side", "limit", "bar", "expected"),
    [
        (Side.BUY, 100, dict(o=98, h=101, lo=97, c=99), 98),  # gapped below limit: open
        (Side.BUY, 100, dict(o=102, h=103, lo=99, c=101), 100),  # traded through: limit
        (Side.BUY, 100, dict(o=102, h=103, lo=101, c=102), None),  # never reached
        (Side.SELL, 100, dict(o=103, h=104, lo=99, c=100), 103),  # gapped above: open
        (Side.SELL, 100, dict(o=98, h=101, lo=97, c=99), 100),
        (Side.SELL, 100, dict(o=95, h=99, lo=94, c=96), None),
    ],
)
def test_limit_order_gap_logic(side: Side, limit: float, bar: dict, expected: float | None) -> None:  # type: ignore[type-arg]
    om, pf, br = setup()
    if side is Side.SELL:
        pf.on_fill(fill("X", Side.BUY, 10, 100))
    place(om, br, side=side, order_type=OrderType.LIMIT, limit_price=limit)
    fills = br.on_bar(T1, {"X": make_bar(**bar)}, 1)
    assert (fills[0].price if fills else None) == expected


@pytest.mark.parametrize(
    ("side", "stop", "bar", "expected"),
    [
        (Side.BUY, 105, dict(o=107, h=108, lo=106, c=107), 107),  # gap through stop: open
        (Side.BUY, 105, dict(o=101, h=106, lo=100, c=104), 105),
        (Side.BUY, 105, dict(o=101, h=104, lo=100, c=103), None),
        (Side.SELL, 95, dict(o=90, h=92, lo=89, c=91), 90),
        (Side.SELL, 95, dict(o=99, h=100, lo=94, c=96), 95),
        (Side.SELL, 95, dict(o=99, h=100, lo=96, c=97), None),
    ],
)
def test_stop_order_gap_logic(side: Side, stop: float, bar: dict, expected: float | None) -> None:  # type: ignore[type-arg]
    om, pf, br = setup()
    if side is Side.SELL:
        pf.on_fill(fill("X", Side.BUY, 10, 100))
    place(om, br, side=side, order_type=OrderType.STOP, stop_price=stop)
    fills = br.on_bar(T1, {"X": make_bar(**bar)}, 1)
    assert (fills[0].reference_price if fills else None) == expected


def test_slippage_applies_to_market_not_limit() -> None:
    om, pf, br = setup(slip=FixedBpsSlippage(10))
    place(om, br, qty=1)
    place(om, br, qty=1, order_type=OrderType.LIMIT, limit_price=101)
    fills = br.on_bar(T1, {"X": make_bar(o=100, h=102, lo=99, c=101)}, 1)
    by_type = {om.get(f.order_id).order_type: f for f in fills if f.order_id}
    assert by_type[OrderType.MARKET].price == pytest.approx(100.1)
    assert by_type[OrderType.LIMIT].price == 100  # open below limit -> open, no slippage


def test_participation_cap_partial_fill_then_day_cancel() -> None:
    om, pf, br = setup(participation=0.1)
    o = place(om, br, qty=500)
    fills = br.on_bar(T1, {"X": make_bar(v=2_000)}, 1)
    assert fills[0].quantity == 200
    apply(om, pf, fills)
    assert o.status is OrderStatus.PARTIALLY_FILLED
    assert br.end_of_bar(1) == [o.order_id]
    assert br.resting_ids == []


def test_gtc_remainder_keeps_working() -> None:
    om, pf, br = setup(participation=0.1)
    o = place(om, br, qty=300, tif=TimeInForce.GTC)
    apply(om, pf, br.on_bar(T1, {"X": make_bar(v=2_000)}, 1))
    assert br.end_of_bar(1) == [] and br.resting_ids == [o.order_id]
    apply(om, pf, br.on_bar(T2, {"X": make_bar(v=2_000)}, 2))
    assert o.status is OrderStatus.FILLED
    br.end_of_bar(2)
    assert br.resting_ids == []


def test_missing_bar_means_no_fill_and_day_order_survives() -> None:
    om, pf, br = setup()
    o = place(om, br)
    assert br.on_bar(T1, {"OTHER": make_bar("OTHER")}, 1) == []
    assert br.end_of_bar(1) == []  # never had a tradable bar
    assert br.resting_ids == [o.order_id]


def test_cash_clip_for_buys_and_sells_fund_buys_first() -> None:
    om, pf, br = setup(cash=10_000)
    pf.on_fill(fill("Y", Side.BUY, 50, 100))  # cash now 5_000, holds 50 Y
    buy = place(om, br, sym="X", qty=100)
    sell = place(om, br, sym="Y", side=Side.SELL, qty=50)
    fills = br.on_bar(T1, {"X": make_bar("X", o=100), "Y": make_bar("Y", o=100)}, 1)
    assert [f.order_id for f in fills] == [sell.order_id, buy.order_id]  # sells first
    buy_fill = next(f for f in fills if f.order_id == buy.order_id)
    assert buy_fill.quantity == 99  # 10_000 / (100 * 1.002) -> 99
    apply(om, pf, fills)
    assert pf.cash >= 0


def test_cannot_short_cash_equity_sell_clipped_to_holding() -> None:
    om, pf, br = setup()
    pf.on_fill(fill("X", Side.BUY, 5, 100))
    place(om, br, side=Side.SELL, qty=10)
    fills = br.on_bar(T1, {"X": make_bar()}, 1)
    assert fills[0].quantity == 5


def test_futures_margin_clip_and_lot_rounding() -> None:
    # equity 1e6, margin 10%, price 1000, lot 50 -> max notional 1e7 -> 10_000 units
    om, pf, br = setup(cash=1e6)
    place(om, br, sym="FUT", qty=20_000)
    fills = br.on_bar(T1, {"FUT": make_bar("FUT", o=1000, h=1000, lo=1000, c=1000, v=1e6)}, 1)
    assert fills[0].quantity == 10_000 and fills[0].quantity % 50 == 0


def test_futures_reversal_allowed_within_margin() -> None:
    om, pf, br = setup(cash=1e6)
    pf.on_fill(fill("FUT", Side.BUY, 5_000, 1000))
    place(om, br, sym="FUT", side=Side.SELL, qty=10_000)
    fills = br.on_bar(T1, {"FUT": make_bar("FUT", o=1000, h=1000, lo=1000, c=1000, v=1e6)}, 1)
    assert fills[0].quantity == 10_000  # -> short 5_000, within margin


def test_lot_size_enforced_on_submit() -> None:
    om, pf, br = setup()
    o = om.create(symbol="FUT", side=Side.BUY, quantity=30, ts=T0)
    with pytest.raises(ValueError, match="lot"):
        br.submit(o, 0)


def test_roll_fills_charge_round_trip_costs() -> None:
    om, pf, br = setup(costs=IndianCostModel())
    bars = {"FUT": make_bar("FUT", o=20_000, roll=True), "X": make_bar(roll=False)}
    out = br.roll_fills(pd.Timestamp("2025-01-10"), bars, {"FUT": 100.0, "X": 5.0})
    assert len(out) == 1 and out[0].is_roll and out[0].quantity == 0
    m = IndianCostModel()
    expected = (
        m.cost("index_futures", Side.SELL, 2e6, pd.Timestamp("2025-01-10")).total
        + m.cost("index_futures", Side.BUY, 2e6, pd.Timestamp("2025-01-10")).total
    )
    assert out[0].costs.total == pytest.approx(expected)
    assert br.roll_fills(T1, bars, {"FUT": 0.0}) == []


def test_cancel_removes_resting() -> None:
    om, pf, br = setup()
    o = place(om, br)
    br.cancel(o.order_id)
    assert br.on_bar(T1, {"X": make_bar()}, 1) == []
