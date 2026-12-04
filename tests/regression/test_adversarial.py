"""Mutation-style tests: break the code on purpose and check the safety nets notice.

An anti-bias test that would also pass on buggy code proves nothing. Each test below
injects one realistic bug (via monkeypatch, so the real code is untouched), and asserts
that the corresponding check fails on the mutant while passing on the real code.
All data is SYNTHETIC.
"""

from collections.abc import Iterator

import numpy as np
import pandas as pd
import pytest

from qbt.data.handler import DataHandler
from qbt.engine import CausalityError, Engine, EventQueue
from qbt.events import Bar, FillEvent, MarketEvent, Side
from qbt.execution.broker import SimulatedBroker
from qbt.execution.costs import IndianCostModel, ZeroCostModel
from qbt.execution.slippage import FixedBpsSlippage, NoSlippage
from qbt.portfolio.construction import SignedEqualWeight, TopQuantileLongOnly
from qbt.portfolio.portfolio import Portfolio
from qbt.strategy.reference import CrossSectionalMomentum, IndexFuturesTrend
from regression.test_lookahead import perturb_after

from helpers import fill, instruments, make_bar, synthetic_frames


def _momentum_run(frames):  # type: ignore[no-untyped-def]
    # skip=0 and daily rebalancing: the latest close drives every decision, so a leak of
    # tomorrow's close into today's row must show up
    return Engine(
        DataHandler(frames),
        CrossSectionalMomentum(lookback=20, skip=0, rebalance_every=1),
        TopQuantileLongOnly(quantile=0.4),
        initial_cash=1_000_000,
        cost_model=IndianCostModel(),
        slippage=FixedBpsSlippage(5),
    ).run()


def _decisions_upto(res, cutoff):  # type: ignore[no-untyped-def]
    return [
        (o.symbol, o.side, o.quantity, o.created_at) for o in res.orders if o.created_at <= cutoff
    ]


def _leaks_future(frames, cutoffs) -> bool:  # type: ignore[no-untyped-def]
    """A one-bar leak is only visible at the cutoff bar itself, so perturb at several
    cutoffs and report a leak if any of them changes a decision made up to its cutoff."""
    a = _momentum_run(frames)
    for cutoff in cutoffs:
        b = _momentum_run(perturb_after(frames, cutoff, seed=int(cutoff.day_of_year)))
        if _decisions_upto(a, cutoff) != _decisions_upto(b, cutoff):
            return True
    return False


def test_perturbation_check_catches_a_view_that_leaks_tomorrow(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    frames = synthetic_frames(symbols=[f"SYNTHETIC_{c}" for c in "ABCDE"], n=250, vol=0.03)
    cutoffs = frames["SYNTHETIC_A"].index[100:220:10]
    assert not _leaks_future(frames, cutoffs)  # real code: clean

    def leaky_stream(self: DataHandler) -> Iterator[tuple[int, pd.Timestamp, dict[str, Bar]]]:
        # MUTANT: publish tomorrow's close in today's row
        for i in range(len(self.index)):
            j = min(i + 1, len(self.index) - 1)
            row = {f: self._arrays[f][j if f == "close" else i] for f in self.fields}
            self.view._publish(i, row)
            yield i, pd.Timestamp(self.index[i]), self.bars_at(i)

    monkeypatch.setattr(DataHandler, "stream", leaky_stream)
    assert _leaks_future(frames, cutoffs)  # the check notices


def test_queue_catches_same_bar_execution(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        SimulatedBroker(None, instruments(), ZeroCostModel(), NoSlippage(), None, latency_bars=0)  # type: ignore[arg-type]
    # MUTANT: an ORDER(t) handler that fills at t is refused by the queue itself
    q = EventQueue()
    t = pd.Timestamp("2021-01-04")
    q.push(MarketEvent(timestamp=t, bars={}, bar_index=0))
    q.pop()
    from qbt.events import OrderEvent

    q.push(OrderEvent(timestamp=t, order_id=1))
    q.pop()
    with pytest.raises(CausalityError):
        q.push(fill("X", Side.BUY, 1, 100.0, ts="2021-01-04"))


def test_participation_check_catches_same_day_volume(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """With yesterday's volume tiny and today's huge, the cap must follow yesterday."""

    def fills_with(broker_cls: type[SimulatedBroker]) -> float:
        from qbt.orders import OrderManager

        om = OrderManager()
        br = broker_cls(
            om,
            instruments(),
            ZeroCostModel(),
            NoSlippage(),
            Portfolio(1e9, instruments()),
            max_participation=0.1,
        )
        o = om.create(symbol="X", side=Side.BUY, quantity=10_000, ts=pd.Timestamp("2021-01-04"))
        om.submit(o.order_id, o.created_at)
        br.submit(o, 0)
        br.on_bar(pd.Timestamp("2021-01-04"), {"X": make_bar(v=1_000)}, 0)
        out = br.on_bar(pd.Timestamp("2021-01-05"), {"X": make_bar(v=1_000_000)}, 1)
        return sum(f.quantity for f in out)

    assert fills_with(SimulatedBroker) == 100  # 10% of yesterday's 1_000

    class SameDayVolume(SimulatedBroker):  # MUTANT: reads today's volume at the open
        def on_bar(self, ts, bars, bar_index):  # type: ignore[no-untyped-def]
            for s, b in bars.items():
                self._prev_volume[s] = b.volume
            return super().on_bar(ts, bars, bar_index)

    assert fills_with(SameDayVolume) == 10_000  # the check notices the difference


def _futures_frames() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2021-01-01", periods=400)
    c = 15_000 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, len(idx))))
    o = c * np.exp(rng.normal(0, 0.003, len(idx)))
    return {
        "FUTX": pd.DataFrame(
            {
                "open": o,
                "high": np.maximum(o, c) * 1.002,
                "low": np.minimum(o, c) * 0.998,
                "close": c,
                "volume": 1e6,
            },
            index=idx,
        )
    }


def _futures_run():  # type: ignore[no-untyped-def]
    return Engine(
        DataHandler(_futures_frames()),
        IndexFuturesTrend(fast=5, slow=20),
        SignedEqualWeight(gross=1.0),
        initial_cash=10_000_000,
        cost_model=IndianCostModel(),
        slippage=FixedBpsSlippage(5),
        max_participation=None,
        instrument_overrides={"FUTX": instruments()("FUTX")},
    ).run()


def test_settlement_check_catches_missing_variation_margin(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Futures-only account: after the daily settlement, cash == equity at every close."""
    res = _futures_run()
    curve = res.equity_curve
    assert len(res.fills) > 5
    np.testing.assert_allclose(curve["cash"], curve["equity"], rtol=1e-12)
    monkeypatch.setattr(Portfolio, "settle", lambda self: 0.0)  # MUTANT: no daily MTM
    bad = _futures_run().equity_curve
    assert not np.allclose(bad["cash"], bad["equity"], rtol=1e-9)


def test_cost_check_catches_costs_credited_instead_of_charged(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Costs must leave the account: total costs == initial - equity of a flat round trip."""
    p = Portfolio(1_000_000, instruments())
    for f in (
        fill("X", Side.BUY, 100, 1000.0, cost=50.0),
        fill("X", Side.SELL, 100, 1000.0, fill_id=2, cost=60.0),
    ):
        p.on_fill(f)
    assert p.equity() == pytest.approx(1_000_000 - 110)

    real = Portfolio.on_fill

    def credited(self: Portfolio, f: FillEvent) -> None:  # MUTANT: sign error on costs
        real(self, f)
        self._cash += 2 * f.costs.total

    monkeypatch.setattr(Portfolio, "on_fill", credited)
    q = Portfolio(1_000_000, instruments())
    q.on_fill(fill("X", Side.BUY, 100, 1000.0, cost=50.0))
    assert q.equity() != pytest.approx(1_000_000 - 50)
