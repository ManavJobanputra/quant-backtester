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
    br.on_bar(T0, {"X": make_bar(v=2_000)}, 0)  # yesterday's volume: 2_000
    fills = br.on_bar(T1, {"X": make_bar(v=999_999)}, 1)  # today's volume is not known at open
    assert fills[0].quantity == 200
    apply(om, pf, fills)
    assert o.status is OrderStatus.PARTIALLY_FILLED
    assert br.end_of_bar(1) == [o.order_id]
    assert br.resting_ids == []


def test_gtc_remainder_keeps_working() -> None:
    om, pf, br = setup(participation=0.1)
    o = place(om, br, qty=300, tif=TimeInForce.GTC)
    br.on_bar(T0, {"X": make_bar(v=2_000)}, 0)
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


def test_roll_is_two_real_legs_with_round_trip_costs() -> None:
    om, pf, br = setup(costs=IndianCostModel())
    ts = pd.Timestamp("2025-01-10")
    bars = {
        "FUT": make_bar("FUT", o=20_100, roll=True, roll_from=20_000),
        "X": make_bar(roll=False),
    }
    out = br.roll_fills(ts, bars, {"FUT": 100.0, "X": 5.0})
    assert [(f.side, f.quantity, f.price, f.is_roll, f.order_id) for f in out] == [
        (Side.SELL, 100.0, 20_000.0, True, None),  # close the old contract at its open
        (Side.BUY, 100.0, 20_100.0, True, None),  # reopen in the new contract at its open
    ]
    m = IndianCostModel()
    expected = (
        m.cost("index_futures", Side.SELL, 100 * 20_000, ts).total
        + m.cost("index_futures", Side.BUY, 100 * 20_100, ts).total
    )
    assert sum(f.costs.total for f in out) == pytest.approx(expected)
    assert br.roll_fills(T1, bars, {"FUT": 0.0}) == []


def test_roll_without_old_price_uses_last_mark_and_keeps_round_trip_cost() -> None:
    """Replaces the old zero-quantity cost-only fill: same economic roll, same costs.

    With no old-contract price in the data, the close leg uses the account's last mark of
    the position (the previous close of the old contract). Total costs equal those of a roll
    whose old-contract price is that mark.
    """
    ts = pd.Timestamp("2025-01-10")
    om, pf, br = setup(costs=IndianCostModel())
    pf.mark({"FUT": 19_950.0})
    short = {"FUT": -50.0}
    no_price = br.roll_fills(ts, {"FUT": make_bar("FUT", o=20_100, roll=True)}, short)
    with_price = br.roll_fills(
        ts, {"FUT": make_bar("FUT", o=20_100, roll=True, roll_from=19_950)}, short
    )
    assert [(f.side, f.price) for f in no_price] == [(Side.BUY, 19_950.0), (Side.SELL, 20_100.0)]
    assert sum(f.costs.total for f in no_price) == pytest.approx(
        sum(f.costs.total for f in with_price)
    )
    om2, pf2, br2 = setup()
    with pytest.raises(ValueError, match="no old-contract price"):
        br2.roll_fills(ts, {"FUT": make_bar("FUT", o=20_100, roll=True)}, short)


def test_cancel_removes_resting() -> None:
    om, pf, br = setup()
    o = place(om, br)
    br.cancel(o.order_id)
    assert br.on_bar(T1, {"X": make_bar()}, 1) == []


def test_no_prior_volume_means_order_waits() -> None:
    om, pf, br = setup(participation=0.1)
    o = place(om, br, qty=10)
    assert br.on_bar(T1, {"X": make_bar(v=1e6)}, 1) == []
    assert br.end_of_bar(1) == [] and br.resting_ids == [o.order_id]  # not "tried"
    assert len(br.on_bar(T2, {"X": make_bar(v=1e6)}, 2)) == 1


def test_participation_uses_actual_lot_size_when_known() -> None:
    om, pf, br = setup(participation=0.1)
    place(om, br, sym="FUT", qty=1000)
    # 100 contracts yesterday x real lot 25 = 2_500 units -> cap 250 (static lot 50 would give 500)
    br.on_bar(T0, {"FUT": make_bar("FUT", v=100, lot_size=25.0)}, 0)
    fills = br.on_bar(T1, {"FUT": make_bar("FUT", v=100, lot_size=25.0)}, 1)
    assert fills[0].quantity == 250


def test_margin_accounts_for_same_bar_fills_in_other_futures() -> None:
    # equity 1e6, margin 10% -> total notional capacity 1e7 across ALL futures
    om, pf, br = setup(cash=1e6)
    place(om, br, sym="FUTA", qty=8_000)
    place(om, br, sym="FUTB", qty=8_000)
    bars = {s: make_bar(s, o=1000, h=1000, lo=1000, c=1000, v=1e6) for s in ("FUTA", "FUTB")}
    fills = br.on_bar(T1, bars, 1)
    total_margin = sum(f.quantity * f.price * 0.1 for f in fills)
    assert total_margin <= 1e6 + 1e-6
    assert [f.quantity for f in fills] == [8_000, 2_000]


def test_roll_trades_close_old_contract_and_reopen_new() -> None:
    om, pf, br = setup(cash=1e7)
    pf.on_fill(fill("FUT", Side.BUY, 100, 20_000))
    bar = make_bar("FUT", o=20_200, h=20_300, lo=20_100, c=20_250, roll=True, roll_from=20_050)
    legs = br.roll_fills(pd.Timestamp("2025-01-10"), {"FUT": bar}, {"FUT": 100.0})
    assert [(f.side, f.quantity, f.reference_price) for f in legs] == [
        (Side.SELL, 100, 20_050),
        (Side.BUY, 100, 20_200),
    ]
    for f in legs:
        pf.on_fill(f)
    pos = pf.positions["FUT"]
    assert pos.quantity == 100 and pos.avg_price == 20_200
    assert pos.realised_pnl == pytest.approx(100 * 50)  # gain on the old contract only
    short = br.roll_fills(T1, {"FUT": bar}, {"FUT": -50.0})
    assert [f.side for f in short] == [Side.BUY, Side.SELL]
