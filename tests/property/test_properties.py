"""Property-based invariants (hypothesis)."""

from __future__ import annotations

import pandas as pd
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from qbt.data.handler import DataHandler
from qbt.engine import Engine, EventQueue
from qbt.events import EventType, MarketEvent, OrderEvent, Side, SignalEvent
from qbt.execution.broker import SimulatedBroker
from qbt.execution.costs import IndianCostModel, ZeroCostModel
from qbt.execution.slippage import FixedBpsSlippage, NoSlippage
from qbt.orders import OrderManager
from qbt.portfolio.construction import LongOnlyEqualWeight, SignedEqualWeight
from qbt.portfolio.portfolio import Portfolio
from qbt.strategy.reference import ZScoreMeanReversion

from helpers import fill, instruments, make_bar, synthetic_frames

SET = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])

trade = st.tuples(
    st.sampled_from(["X", "Y", "FUT"]),
    st.sampled_from([Side.BUY, Side.SELL]),
    st.integers(1, 40).map(lambda k: float(k * 50)),
    st.floats(1.0, 1000.0, allow_nan=False, allow_infinity=False),
    st.floats(0.0, 50.0, allow_nan=False),
)


@SET
@given(
    trades=st.lists(trade, min_size=1, max_size=40),
    marks=st.lists(
        st.dictionaries(st.sampled_from(["X", "Y", "FUT"]), st.floats(1.0, 2000.0), max_size=3),
        min_size=1,
        max_size=40,
    ),
    rates=st.lists(st.floats(-0.001, 0.001), min_size=1, max_size=40),
)
def test_value_conservation_identity(trades, marks, rates) -> None:  # type: ignore[no-untyped-def]
    """Accounting identity under fills, marks, daily futures settlement and interest.

    equity == cash + cash-funded market value + unsettled futures PnL
           == initial + realised + unrealised - costs + interest
    (Changed deliberately when futures moved to variation-margin settlement: futures
    notional no longer passes through cash, so ``cash + market_value`` is not equity.)
    """
    p = Portfolio(1_000_000, instruments())
    for i, (sym, side, qty, px, cost) in enumerate(trades):
        p.on_fill(fill(sym, side, qty, px, fill_id=i, cost=cost))
        p.mark(marks[i % len(marks)])
        if i % 2:
            p.settle()
            p.accrue_interest(rates[i % len(rates)])
    eq = p.equity()
    cash_funded = sum(
        q * p.last_price.get(s, p.positions[s].avg_price)
        for s, q in p.holdings().items()
        if not p.instrument(s).uses_margin
    )
    unsettled = sum(
        q
        * (p.last_price.get(s, p.positions[s].avg_price) - p.positions[s].settle_price)
        * p.instrument(s).multiplier
        for s, q in p.holdings().items()
        if p.instrument(s).uses_margin
    )
    assert abs(eq - (p.cash + cash_funded + unsettled)) < 1e-6 * max(1.0, abs(eq))
    rhs = p.initial_cash + p.realised_pnl() + p.unrealised_pnl() - p.total_costs + p.interest
    assert abs(eq - rhs) < 1e-6 * max(1.0, abs(eq), abs(rhs))
    p.settle()
    assert abs(p.equity() - (p.cash + cash_funded)) < 1e-6 * max(1.0, abs(eq))


@SET
@given(
    st.lists(
        st.tuples(st.integers(0, 5), st.sampled_from(list(EventType))), min_size=1, max_size=60
    )
)
def test_queue_yields_sorted(items) -> None:  # type: ignore[no-untyped-def]
    q = EventQueue()
    base = pd.Timestamp("2021-01-01")
    for day, et in items:
        ts = base + pd.Timedelta(days=day)
        ev = {
            EventType.MARKET: lambda t=ts: MarketEvent(timestamp=t, bars={}, bar_index=0),
            EventType.FILL: lambda t=ts: fill("X", Side.BUY, 1, 1, ts=str(t.date())),
            EventType.SIGNAL: lambda t=ts: SignalEvent(timestamp=t, strategy="s", scores={}),
            EventType.ORDER: lambda t=ts: OrderEvent(timestamp=t, order_id=1),
        }[et]()
        q.push(ev)
    keys = []
    while q:
        e = q.pop()
        keys.append((e.timestamp, int(e.type), e.seq))
    assert keys == sorted(keys)


@SET
@given(
    qty=st.integers(1, 5000).map(float),
    volumes=st.lists(st.floats(0, 20_000), min_size=1, max_size=8),
    participation=st.floats(0.01, 1.0),
)
def test_order_quantity_conserved_across_partial_fills(qty, volumes, participation) -> None:  # type: ignore[no-untyped-def]
    from qbt.events import TimeInForce

    om = OrderManager()
    pf = Portfolio(1e12, instruments())
    br = SimulatedBroker(
        om, instruments(), ZeroCostModel(), NoSlippage(), pf, max_participation=participation
    )
    o = om.create(
        symbol="X", side=Side.BUY, quantity=qty, ts=pd.Timestamp("2021-01-01"), tif=TimeInForce.GTC
    )
    om.submit(o.order_id, o.created_at)
    br.submit(o, 0)
    total = 0.0
    for i, v in enumerate(volumes, start=1):
        for f in br.on_bar(
            pd.Timestamp("2021-01-01") + pd.Timedelta(days=i), {"X": make_bar(v=v)}, i
        ):
            om.on_fill(f)
            pf.on_fill(f)
            total += f.quantity
        br.end_of_bar(i)
    assert o.filled_qty == total <= qty
    assert pf.position_qty("X") == total


@SET
@given(seed=st.integers(0, 10_000), vol=st.floats(0.005, 0.06))
def test_no_negative_cash_without_margin(seed, vol) -> None:  # type: ignore[no-untyped-def]
    frames = synthetic_frames(n=80, seed=seed, vol=vol)
    eng = Engine(
        DataHandler(frames),
        ZScoreMeanReversion(lookback=10, entry_z=0.5),
        LongOnlyEqualWeight(gross=1.0),
        initial_cash=1_000_000,
        cost_model=IndianCostModel(),
        slippage=FixedBpsSlippage(20),
        max_participation=None,
    )
    res = eng.run()
    assert (res.equity_curve["cash"] >= -1e-6).all()
    for o in res.orders:
        assert 0 <= o.filled_qty <= o.quantity


@SET
@given(seed=st.integers(0, 10_000))
def test_engine_queue_never_out_of_order(seed) -> None:  # type: ignore[no-untyped-def]
    class Flip(ZScoreMeanReversion):
        name = "prop_flip"

        def generate(self, view):  # type: ignore[no-untyped-def]
            s = 1.0 if (view.bar_index + seed) % 3 else -1.0
            return dict.fromkeys(view.symbols, s)

    eng = Engine(
        DataHandler(synthetic_frames(n=30, seed=seed)),
        Flip(),
        SignedEqualWeight(),
        initial_cash=1e6,
        cost_model=ZeroCostModel(),
        slippage=NoSlippage(),
        record_events=True,
    )
    log = eng.run().event_log
    order = {"MARKET": 0, "FILL": 1, "SIGNAL": 2, "ORDER": 3}
    keys = [(ts, order[t], seq) for t, ts, seq in log]
    assert keys == sorted(keys)
