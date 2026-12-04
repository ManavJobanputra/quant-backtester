from collections.abc import Mapping

import pandas as pd
import pytest

from qbt.data.handler import DataHandler, DataView
from qbt.engine import Engine
from qbt.events import Side
from qbt.execution.costs import IndianCostModel, ZeroCostModel
from qbt.execution.slippage import NoSlippage
from qbt.orders import OrderStatus
from qbt.portfolio.construction import LongOnlyEqualWeight, SignedEqualWeight
from qbt.portfolio.risk import RiskLimits
from qbt.strategy.base import Strategy

from helpers import frame_from_closes, synthetic_frames


class AlwaysLong(Strategy):
    name = "test_always_long"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        return dict.fromkeys(view.symbols, 1.0)


class FlipEveryBar(Strategy):
    name = "test_flip"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        s = 1.0 if view.bar_index % 2 == 0 else -1.0
        return dict.fromkeys(view.symbols, s)


class ShortEquity(Strategy):
    name = "test_short_equity"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        return dict.fromkeys(view.symbols, -1.0)


def run(frames, strategy, sizer=None, **kw):  # type: ignore[no-untyped-def]
    eng = Engine(
        DataHandler(frames),
        strategy,
        sizer or LongOnlyEqualWeight(gross=1.0),
        initial_cash=kw.pop("cash", 1_000_000),
        cost_model=kw.pop("costs", ZeroCostModel()),
        slippage=NoSlippage(),
        max_participation=None,
        **kw,
    )
    return eng, eng.run()


def test_fill_never_on_signal_bar() -> None:
    frames = synthetic_frames(n=60)
    eng, res = run(frames, AlwaysLong(), record_events=True)
    orders = {o.order_id: o for o in res.orders}
    assert res.fills
    for f in res.fills:
        assert f.timestamp > orders[f.order_id].created_at  # type: ignore[index]
        # executed at that bar's open
        assert f.price == pytest.approx(frames[f.symbol].loc[f.timestamp, "open"])


def test_event_log_is_sorted_and_counts_match() -> None:
    eng, res = run(synthetic_frames(n=40), FlipEveryBar(), SignedEqualWeight(), record_events=True)
    keys = [
        (ts, ["MARKET", "FILL", "SIGNAL", "ORDER"].index(t), seq) for t, ts, seq in res.event_log
    ]
    assert keys == sorted(keys)
    assert res.event_counts["MARKET"] == 40
    assert res.event_counts["FILL"] == len(res.fills)


def test_buy_and_hold_tracks_close_to_close_after_entry() -> None:
    closes = [100, 100, 110, 121, 121]
    frames = {"SYNTHETIC_X": frame_from_closes(closes)}
    eng, res = run(frames, AlwaysLong(), min_trade_frac=0.5)
    eq = res.equity_curve["equity"]
    # signal bar 0 -> fill at bar 1 open (100); the broker keeps 0.2% cash headroom for
    # costs, so the order for 10_000 is clipped to floor(1e6 / (100 * 1.002)) = 9_980
    assert res.fills[0].quantity == 9_980 and res.fills[0].timestamp == eq.index[1]
    assert eq.iloc[2] == pytest.approx(1_000_000 + 9_980 * 10)
    assert eq.iloc[3] == pytest.approx(1_000_000 + 9_980 * 21)


def test_cash_never_negative_for_cash_equities_with_costs() -> None:
    eng, res = run(synthetic_frames(n=120, vol=0.04), FlipEveryBar(), costs=IndianCostModel())
    assert (res.equity_curve["cash"] >= -1e-6).all()
    assert res.total_costs > 0


def test_short_on_cash_equity_produces_no_short_positions() -> None:
    eng, res = run(
        synthetic_frames(n=30),
        ShortEquity(),
        SignedEqualWeight(),
        risk=RiskLimits(allow_short=True),
    )
    assert res.final_holdings == {}
    assert all(o.status is not OrderStatus.FILLED for o in res.orders)


def test_signal_cancels_open_orders() -> None:
    eng, res = run(synthetic_frames(n=30), FlipEveryBar(), latency_bars=3)
    statuses = {o.status for o in res.orders}
    assert OrderStatus.CANCELLED in statuses
    for o in res.orders:
        assert o.filled_qty <= o.quantity


def test_warmup_respected() -> None:
    class Warm(AlwaysLong):
        name = "test_warm"

        def warmup(self) -> int:
            return 10

    eng, res = run(synthetic_frames(n=30), Warm())
    first_order = min(o.created_at for o in res.orders)
    assert first_order == res.equity_curve.index[9]


def test_progress_callback_reaches_one() -> None:
    seen: list[float] = []
    run(synthetic_frames(n=50), AlwaysLong(), progress=seen.append)
    assert seen[-1] == 1.0 and seen == sorted(seen)


def test_futures_roll_costs_charged() -> None:
    idx = pd.bdate_range("2025-01-01", periods=6)
    df = pd.DataFrame(
        {
            "open": 20_000.0,
            "high": 20_000.0,
            "low": 20_000.0,
            "close": 20_000.0,
            "volume": 1e6,
            "roll": [0, 0, 0, 1, 0, 0],
        },
        index=idx,
    )
    eng, res = run(
        {"NIFTY_FUT": df},
        AlwaysLong(),
        SignedEqualWeight(gross=1.0),
        costs=IndianCostModel(),
        cash=10_000_000,
    )
    rolls = [f for f in res.fills if f.is_roll]
    # two real legs (close old, open new), both on the roll day and both costed
    assert len(rolls) == 2 and {f.timestamp for f in rolls} == {idx[3]}
    assert [f.side for f in rolls] == [Side.SELL, Side.BUY]
    assert all(f.costs.total > 0 for f in rolls)
