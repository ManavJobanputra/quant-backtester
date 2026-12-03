"""Anti-bias regression tests: look-ahead is blocked; honest strategies ignore the future."""

import numpy as np
import pandas as pd
import pytest

from qbt.data.handler import DataHandler, LookAheadError
from qbt.engine import Engine
from qbt.execution.costs import IndianCostModel
from qbt.execution.slippage import FixedBpsSlippage
from qbt.portfolio.construction import LongOnlyEqualWeight, TopQuantileLongOnly
from qbt.run_config import BacktestConfig
from qbt.runner import run_backtest
from qbt.strategy.reference import (
    CrossSectionalMomentum,
    MovingAverageCrossover,
    ZScoreMeanReversion,
)

from fixtures.cheaters import (
    InternalsPeekingCheater,
    LookAheadByTimestampCheater,
    LookAheadCheater,
)
from helpers import synthetic_frames


def engine(frames, strat, sizer=None):  # type: ignore[no-untyped-def]
    return Engine(
        DataHandler(frames),
        strat,
        sizer or LongOnlyEqualWeight(),
        initial_cash=1_000_000,
        cost_model=IndianCostModel(),
        slippage=FixedBpsSlippage(5),
    )


@pytest.mark.parametrize("cheater", [LookAheadCheater, LookAheadByTimestampCheater])
def test_cheater_blocked_by_api(cheater: type) -> None:
    with pytest.raises(LookAheadError):
        engine(synthetic_frames(n=30), cheater()).run()


def test_cheater_reading_internals_sees_nan_and_never_trades() -> None:
    c = InternalsPeekingCheater()
    res = engine(synthetic_frames(n=60), c).run()
    assert c.peeked and all(np.isnan(x) for x in c.peeked)
    assert res.fills == []


def perturb_after(
    frames: dict[str, pd.DataFrame], cutoff: pd.Timestamp, seed: int = 99
) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    out = {}
    for s, df in frames.items():
        d = df.copy()
        mask = d.index > cutoff
        k = np.exp(rng.normal(0, 0.2, mask.sum()))
        for col in ("open", "high", "low", "close"):
            d.loc[mask, col] = d.loc[mask, col].to_numpy() * k
        d.loc[mask, "volume"] = d.loc[mask, "volume"].to_numpy() * 3
        out[s] = d
    return out


HONEST = [
    (lambda: MovingAverageCrossover(fast=5, slow=20), LongOnlyEqualWeight()),
    (
        lambda: CrossSectionalMomentum(lookback=40, skip=5, rebalance_every=10),
        TopQuantileLongOnly(quantile=0.4),
    ),
    (lambda: ZScoreMeanReversion(lookback=10, entry_z=1.0), LongOnlyEqualWeight()),
]


@pytest.mark.parametrize(("make", "sizer"), HONEST, ids=["ma", "xs_mom", "zscore"])
def test_future_perturbation_invariance(make, sizer) -> None:  # type: ignore[no-untyped-def]
    """Rewriting every bar after D must not change any decision or value up to D."""
    frames = synthetic_frames(symbols=[f"SYNTHETIC_{c}" for c in "ABCDE"], n=250, vol=0.03)
    cutoff = frames["SYNTHETIC_A"].index[150]
    a = engine(frames, make(), sizer).run()
    b = engine(perturb_after(frames, cutoff), make(), sizer).run()
    assert a.fills, "strategy must trade for the test to mean anything"

    def orders_upto(res):  # type: ignore[no-untyped-def]
        return [
            (o.order_id, o.symbol, o.side, o.quantity, o.created_at)
            for o in res.orders
            if o.created_at <= cutoff
        ]

    def fills_upto(res):  # type: ignore[no-untyped-def]
        return [(f.symbol, f.side, f.quantity, f.price) for f in res.fills if f.timestamp <= cutoff]

    assert orders_upto(a) == orders_upto(b)
    assert fills_upto(a) == fills_upto(b)
    pd.testing.assert_series_equal(
        a.equity_curve["equity"].loc[:cutoff], b.equity_curve["equity"].loc[:cutoff]
    )
    # ...and the perturbation really did change the future
    assert a.equity_curve["equity"].iloc[-1] != b.equity_curve["equity"].iloc[-1]


def test_future_perturbation_invariance_through_runner() -> None:
    frames = synthetic_frames(n=200)
    cutoff = frames["SYNTHETIC_A"].index[120]
    cfg = BacktestConfig(
        strategy="ma_crossover", params={"fast": 5, "slow": 30}, symbols=list(frames)
    )
    a = run_backtest(cfg, frames=frames)
    b = run_backtest(cfg, frames=perturb_after(frames, cutoff))
    pd.testing.assert_series_equal(
        a.equity_curve["equity"].loc[:cutoff], b.equity_curve["equity"].loc[:cutoff]
    )
