"""Futures variation margin, interest on cash, margin calls, limit trade-through,
zero-volume and special sessions. All data is SYNTHETIC."""

from collections.abc import Mapping

import numpy as np
import pandas as pd
import pytest

from qbt.data.calendar import NSE_MUHURAT_SESSIONS, nse_no_trade_sessions
from qbt.data.handler import DataHandler, DataView
from qbt.data.validation import clean_ohlcv, validate_ohlcv
from qbt.engine import Engine
from qbt.events import OrderType, Side, TimeInForce
from qbt.execution.broker import SimulatedBroker
from qbt.execution.costs import ZeroCostModel
from qbt.execution.slippage import NoSlippage
from qbt.orders import OrderManager
from qbt.portfolio.construction import SignedEqualWeight
from qbt.portfolio.portfolio import Portfolio
from qbt.portfolio.risk import RiskLimits
from qbt.strategy.base import Strategy

from helpers import fill, instruments, make_bar

T = [pd.Timestamp(d) for d in ("2021-01-04", "2021-01-05", "2021-01-06", "2021-01-07")]


# ----------------------------------------------------------------- variation margin
def test_futures_settle_daily_into_cash_and_block_margin() -> None:
    p = Portfolio(1_000_000, instruments())
    p.on_fill(fill("FUT", Side.BUY, 100, 1000.0))  # notional 100k, margin 10% = 10k
    assert p.cash == 1_000_000 and p.free_cash() == pytest.approx(990_000)
    p.mark({"FUT": 1010.0})
    assert p.equity() == pytest.approx(1_001_000) and p.cash == 1_000_000  # unsettled
    assert p.settle() == pytest.approx(1_000)
    assert p.cash == pytest.approx(1_001_000) and p.equity() == pytest.approx(1_001_000)
    p.mark({"FUT": 990.0})
    p.settle()
    assert p.cash == pytest.approx(999_000) and p.variation_margin == pytest.approx(-1_000)
    p.on_fill(fill("FUT", Side.SELL, 100, 995.0, fill_id=2))  # close: settle 990 -> 995
    assert p.cash == pytest.approx(999_500) and p.holdings() == {}
    assert p.realised_pnl() == pytest.approx(-500)  # 100 x (995 - 1000)
    assert p.free_cash() == pytest.approx(p.cash)


def test_interest_accrues_on_cash_and_enters_identity() -> None:
    p = Portfolio(1_000_000, instruments())
    assert p.accrue_interest(0.0) == 0 and p.accrue_interest(float("nan")) == 0
    p.accrue_interest(0.0002)
    assert p.cash == pytest.approx(1_000_200) and p.interest == pytest.approx(200)
    assert p.equity() == pytest.approx(p.initial_cash + p.interest)


def test_maintenance_shortfall() -> None:
    p = Portfolio(100_000, instruments())
    p.on_fill(fill("FUT", Side.BUY, 9_000, 100.0))  # notional 900k -> initial margin 90k
    p.mark({"FUT": 100.0})
    assert p.maintenance_shortfall(1.0) == 0
    p.mark({"FUT": 98.0})  # -18k: equity 82k < margin 88.2k
    assert p.maintenance_shortfall(1.0) == pytest.approx(88_200 - 82_000)
    assert p.maintenance_shortfall(0.5) == 0


class _AlwaysLong(Strategy):
    name = "test_always_long_margin"
    rationale = "test"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        return dict.fromkeys(view.symbols, 1.0)


def _fut_frame(closes: list[float], opens: list[float] | None = None) -> pd.DataFrame:
    c = np.asarray(closes, dtype=float)
    o = np.asarray(opens if opens is not None else closes, dtype=float)
    idx = pd.bdate_range("2021-01-04", periods=len(c))
    return pd.DataFrame(
        {
            "open": o,
            "high": np.maximum(o, c),
            "low": np.minimum(o, c),
            "close": c,
            "volume": 1e6,
        },
        index=idx,
    )


def test_gap_down_triggers_margin_call_and_liquidation_at_next_open() -> None:
    """SYNTHETIC: 8x long futures; a 5% fall at the close leaves equity below the initial
    margin -> margin call at that close -> forced sale at the next open. The next open
    gaps down again, so a second call follows; after it the margin is covered.

    Day 3: 8000 units, close 950 -> equity 600k < margin 760k; keep 600/760 -> 6300 units.
    Day 4: sell 1700 @ 930 (gap); close 940 -> equity 503k < margin 592.2k -> second call.
    Day 5: sell 950 @ 945; close 945 -> equity 534.5k >= margin 505.6k."""
    df = _fut_frame([1000, 1000, 1000, 950, 940, 945], opens=[1000, 1000, 1000, 1000, 930, 945])
    eng = Engine(
        DataHandler({"FUTX": df}),
        _AlwaysLong(),
        SignedEqualWeight(gross=8.0),
        initial_cash=1_000_000,
        cost_model=ZeroCostModel(),
        slippage=NoSlippage(),
        risk=RiskLimits(max_gross_leverage=8.0, max_position_weight=8.0),
        max_participation=None,
        instrument_overrides={"FUTX": instruments()("FUTX")},
    )
    res = eng.run()
    curve = res.equity_curve
    assert [ts for ts, _ in res.margin_calls] == [df.index[3], df.index[4]]
    forced = [o for o in res.orders if o.forced]
    assert [(o.side, o.quantity, o.created_at) for o in forced] == [
        (Side.SELL, 1700.0, df.index[3]),
        (Side.SELL, 950.0, df.index[4]),
    ]
    sells = [f for o in forced for f in res.fills if f.order_id == o.order_id]
    assert [(f.timestamp, f.price) for f in sells] == [(df.index[4], 930.0), (df.index[5], 945.0)]
    last = curve.iloc[-1]
    assert last["equity"] == pytest.approx(534_500) and last["margin_used"] == pytest.approx(
        505_575
    )
    assert curve["margin_used"].iloc[-1] <= curve["equity"].iloc[-1]
    assert (curve["cash"] >= 0).all()


def test_no_margin_call_at_one_times_leverage() -> None:
    df = _fut_frame([1000, 1000, 900, 800, 700])
    eng = Engine(
        DataHandler({"FUTX": df}),
        _AlwaysLong(),
        SignedEqualWeight(gross=1.0),
        initial_cash=1_000_000,
        cost_model=ZeroCostModel(),
        slippage=NoSlippage(),
        max_participation=None,
        instrument_overrides={"FUTX": instruments()("FUTX")},
    )
    res = eng.run()
    assert res.margin_calls == [] and not any(o.forced for o in res.orders)


def test_engine_credits_interest_on_idle_cash() -> None:
    df = _fut_frame([1000.0] * 10)

    class Flat(_AlwaysLong):
        name = "test_flat_cash"

        def generate(self, view: DataView) -> Mapping[str, float] | None:
            return dict.fromkeys(view.symbols, 0.0)

    rate = pd.Series(0.0002, index=df.index)
    res = Engine(
        DataHandler({"FUTX": df}),
        Flat(),
        SignedEqualWeight(),
        initial_cash=1_000_000,
        cost_model=ZeroCostModel(),
        slippage=NoSlippage(),
        cash_rate=rate,
        instrument_overrides={"FUTX": instruments()("FUTX")},
    ).run()
    assert res.total_interest == pytest.approx(1e6 * (1.0002**10 - 1))
    assert res.equity_curve["interest"].iloc[0] == pytest.approx(200)


def test_engine_rejects_bad_maintenance_ratio() -> None:
    with pytest.raises(ValueError):
        Engine(
            DataHandler({"FUTX": _fut_frame([1.0, 1.0])}),
            _AlwaysLong(),
            SignedEqualWeight(),
            initial_cash=1,
            cost_model=ZeroCostModel(),
            slippage=NoSlippage(),
            maintenance_ratio=0,
        )


# ----------------------------------------------------------------- broker rules
def _broker(**kw):  # type: ignore[no-untyped-def]
    om = OrderManager()
    pf = Portfolio(1e9, instruments())
    br = SimulatedBroker(om, instruments(), ZeroCostModel(), NoSlippage(), pf, **kw)
    return om, pf, br


def _limit(om, br, side, lim, qty=100.0):  # type: ignore[no-untyped-def]
    o = om.create(
        symbol="X",
        side=side,
        quantity=qty,
        ts=T[0],
        order_type=OrderType.LIMIT,
        limit_price=lim,
        tif=TimeInForce.GTC,
    )
    om.submit(o.order_id, T[0])
    br.submit(o, 0)
    return o


@pytest.mark.parametrize(
    ("side", "low", "high", "through", "touch"),
    [
        (Side.BUY, 99.0, 101.0, None, 99.0),  # low == limit: touch only
        (Side.BUY, 98.95, 101.0, 99.0, 99.0),  # one tick through
        (Side.SELL, 99.0, 101.0, None, 101.0),
        (Side.SELL, 99.0, 101.05, 101.0, 101.0),
    ],
)
def test_limit_trade_through_vs_touch(side, low, high, through, touch) -> None:  # type: ignore[no-untyped-def]
    lim = 99.0 if side is Side.BUY else 101.0
    bar = make_bar(o=100.0, h=high, lo=low, c=100.0)
    for mode, want in (("through", through), ("touch", touch)):
        om, pf, br = _broker(max_participation=None, limit_fill=mode)
        pf.on_fill(fill("X", Side.BUY, 100, 100.0))  # holdings so that sells are allowed
        _limit(om, br, side, lim)
        fills = br.on_bar(T[1], {"X": bar}, 1)
        assert (fills[0].price if fills else None) == want


def test_limit_gap_fills_at_better_open_and_partial_limit_participation() -> None:
    om, _, br = _broker(max_participation=0.5, limit_participation=0.01)
    _limit(om, br, Side.BUY, 99.0, qty=500)
    br.on_bar(T[0], {"X": make_bar(v=10_000)}, 0)  # volume reference
    fills = br.on_bar(T[1], {"X": make_bar(o=97.0, h=98.0, lo=96.0, c=97.5, v=10_000)}, 1)
    assert fills[0].price == 97.0 and fills[0].quantity == 100  # 1% of 10_000
    # market orders keep the general 50% cap
    o = om.create(symbol="X", side=Side.BUY, quantity=9_000, ts=T[1])
    om.submit(o.order_id, T[1])
    br.submit(o, 1)
    f2 = br.on_bar(T[2], {"X": make_bar(v=10_000)}, 2)
    assert {f.order_id: f.quantity for f in f2}[o.order_id] == 5_000


def test_broker_rejects_bad_limit_mode() -> None:
    with pytest.raises(ValueError):
        _broker(limit_fill="maybe")


def test_zero_volume_bar_never_fills_and_is_not_a_volume_reference() -> None:
    om, _, br = _broker(max_participation=0.1)
    o = om.create(symbol="X", side=Side.BUY, quantity=100, ts=T[0])
    om.submit(o.order_id, T[0])
    br.submit(o, 0)
    br.on_bar(T[0], {"X": make_bar(v=10_000)}, 0)
    assert br.on_bar(T[1], {"X": make_bar(v=0)}, 1) == []
    assert br.end_of_bar(1) == []  # not "tried": the DAY order survives a no-trade bar
    fills = br.on_bar(T[2], {"X": make_bar(v=10_000)}, 2)
    assert fills[0].quantity == 100  # cap still from the last real volume (10% of 10_000)


def test_special_session_orders_wait_for_next_regular_session() -> None:
    muhurat = pd.Timestamp("2021-11-04")
    assert muhurat in nse_no_trade_sessions() and "2021-11-04" in NSE_MUHURAT_SESSIONS
    om, _, br = _broker(max_participation=0.1, no_trade_sessions={muhurat})
    o = om.create(symbol="X", side=Side.BUY, quantity=1_000, ts=T[0])
    om.submit(o.order_id, T[0])
    br.submit(o, 0)
    br.on_bar(pd.Timestamp("2021-11-03"), {"X": make_bar(v=100_000)}, 0)
    assert br.on_bar(muhurat, {"X": make_bar(v=5_000)}, 1) == []
    fills = br.on_bar(pd.Timestamp("2021-11-08"), {"X": make_bar(v=100_000)}, 2)
    assert fills[0].quantity == 1_000  # cap uses the pre-Muhurat volume, not 5_000


# ----------------------------------------------------------------- validation
def test_stale_zero_volume_bars_are_dropped() -> None:
    idx = pd.bdate_range("2025-03-14", periods=4)
    df = pd.DataFrame(
        {
            "open": [100.0, 101.0, 101.0, 103.0],
            "high": [102.0, 102.0, 101.0, 104.0],
            "low": [99.0, 100.0, 101.0, 102.0],
            "close": [101.0, 101.0, 101.0, 103.5],
            "volume": [1e6, 0.0, 0.0, 1e6],  # row 1 has a real range: kept; row 2 is flat
        },
        index=idx,
    )
    rep = validate_ohlcv(df, "SYNTHETIC_X")
    assert rep.count("stale_no_trade") == 1 and not rep.ok
    clean, _ = clean_ohlcv(df, "SYNTHETIC_X")
    assert list(clean.index) == [idx[0], idx[1], idx[3]]


def test_margin_call_cancels_pending_orders_and_ignores_cash_equities() -> None:
    """SYNTHETIC mixed account. Signals on bars 0 and 3 with latency 2: bar-0 orders fill at
    bar 2; the futures fall 20% at the bar-3 close, when the bar-3 orders are still open, so
    the margin call must cancel them before liquidating the futures (not the stock)."""

    class TwoSignals(_AlwaysLong):
        name = "test_two_signals"

        def should_rebalance(self, view: DataView) -> bool:
            return view.bar_index in (0, 3)

    fut = _fut_frame([1000, 1000, 1000, 800, 800, 800, 800, 800])
    stock = _fut_frame([100.0] * 8)
    eng = Engine(
        DataHandler({"FUTX": fut, "STOCK": stock}),
        TwoSignals(),
        SignedEqualWeight(gross=8.0),
        initial_cash=1_000_000,
        cost_model=ZeroCostModel(),
        slippage=NoSlippage(),
        risk=RiskLimits(max_gross_leverage=8.0, max_position_weight=8.0),
        max_participation=None,
        latency_bars=2,
        instrument_overrides={"FUTX": instruments()("FUTX")},
    )
    res = eng.run()
    assert res.margin_calls and res.margin_calls[0][0] == fut.index[3]
    cancelled = [o for o in res.orders if o.reason == "cancelled by margin call"]
    assert cancelled and all(o.symbol == "FUTX" and not o.forced for o in cancelled)
    assert all(o.symbol == "FUTX" for o in res.orders if o.forced)


# ----------------------------------------------------------------- review regressions
def _lev_run(closes, *, latency=1, volume=None, strategy=None):  # type: ignore[no-untyped-def]
    df = _fut_frame(closes)
    if volume is not None:
        df["volume"] = volume
    return Engine(
        DataHandler({"FUTX": df}),
        strategy or _AlwaysLong(),
        SignedEqualWeight(gross=8.0),
        initial_cash=1_000_000,
        cost_model=ZeroCostModel(),
        slippage=NoSlippage(),
        risk=RiskLimits(max_gross_leverage=8.0, max_position_weight=8.0),
        max_participation=None,
        latency_bars=latency,
        instrument_overrides={"FUTX": instruments()("FUTX")},
    ).run()


class _OnceLong(_AlwaysLong):
    name = "test_once_long"

    def should_rebalance(self, view: DataView) -> bool:
        return view.bar_index == 0


@pytest.mark.parametrize("latency", [1, 2])
def test_repeated_margin_calls_never_flip_the_position(latency: int) -> None:
    """Review finding: a second call sized from holdings ignored the pending forced order,
    so with latency 2 two full cuts filled and the long became a short."""
    closes = [1000, 1000, 1000, 1000, 900, 900, 900, 900, 900]
    res = _lev_run(closes, latency=latency, strategy=_OnceLong())
    assert res.margin_calls
    assert min(res.final_holdings.values(), default=0.0) >= 0  # never short
    forced_total = sum(o.quantity for o in res.orders if o.forced)
    assert forced_total <= 8000


def test_strategy_signals_do_not_cancel_forced_liquidations() -> None:
    """Review finding: cancel-replace cancelled forced orders, so with latency 2 and daily
    signals no liquidation ever executed and equity went negative."""

    class BuyThenDaily(_AlwaysLong):
        name = "test_buy_then_daily"

        def should_rebalance(self, view: DataView) -> bool:
            return view.bar_index == 0 or view.bar_index >= 3  # daily after the call

    closes = [1000, 1000, 1000, 900, 850, 800, 750, 700, 650]
    res = _lev_run(closes, latency=2, strategy=BuyThenDaily())
    assert res.margin_calls
    forced = [o for o in res.orders if o.forced]
    assert forced and any(o.filled_qty > 0 for o in forced)
    assert not any(o.forced and o.reason == "replaced by new signal" for o in res.orders)


def test_zero_volume_day_after_a_call_does_not_double_liquidate() -> None:
    closes = [1000, 1000, 1000, 1000, 900, 900, 900, 900]
    volume = [1e6, 1e6, 1e6, 1e6, 1e6, 0.0, 1e6, 1e6]
    res = _lev_run(closes, volume=volume, strategy=_OnceLong())
    assert res.margin_calls and min(res.final_holdings.values(), default=0.0) >= 0


def test_futures_margin_is_reserved_before_same_bar_cash_buys() -> None:
    """Review finding: a futures fill processed before a stock buy in the same bar let the
    stock buy spend the cash just posted as initial margin."""
    om = OrderManager()
    pf = Portfolio(1_000_000, instruments())
    br = SimulatedBroker(
        om, instruments(), ZeroCostModel(), NoSlippage(), pf, max_participation=None
    )
    for sym, qty in (("FUT", 100_000.0), ("X", 9_000.0)):  # FUT first by order id
        o = om.create(symbol=sym, side=Side.BUY, quantity=qty, ts=T[0])
        om.submit(o.order_id, T[0])
        br.submit(o, 0)
    bars = {"FUT": make_bar("FUT", o=100.0), "X": make_bar("X", o=100.0)}
    for f in br.on_bar(T[1], bars, 1):
        om.on_fill(f)
        pf.on_fill(f)
    assert pf.free_cash() >= -1e-6  # blocked margin never funds a cash purchase
    assert pf.position_qty("FUT") == 100_000  # margin 1M uses all the cash...
    assert pf.position_qty("X") == 0  # ...so nothing is left for the stock


def test_engine_rejects_maintenance_ratio_above_one() -> None:
    with pytest.raises(ValueError, match=r"\(0, 1\]"):
        Engine(
            DataHandler({"FUTX": _fut_frame([1.0, 1.0])}),
            _AlwaysLong(),
            SignedEqualWeight(),
            initial_cash=1,
            cost_model=ZeroCostModel(),
            slippage=NoSlippage(),
            maintenance_ratio=1.5,
        )
