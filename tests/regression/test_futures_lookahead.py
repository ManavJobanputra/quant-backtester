"""Futures path: SYNTHETIC contract chain -> continuous series -> engine.

* future contract data (including later roll ratios) cannot change past decisions,
* positions are carried across rolls by real roll trades and accounting stays exact.
"""

import numpy as np
import pandas as pd

from qbt.data.futures import build_continuous
from qbt.data.handler import DataHandler
from qbt.engine import Engine
from qbt.execution.costs import IndianCostModel
from qbt.execution.slippage import FixedBpsSlippage
from qbt.portfolio.construction import SignedEqualWeight
from qbt.strategy.reference import IndexFuturesTrend


def synthetic_chain(seed: int = 3, months: int = 24) -> pd.DataFrame:
    """SYNTHETIC monthly futures chain on a GBM spot with ~6%/yr carry."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2021-01-01", periods=months * 21 + 40)
    spot = 15_000 * np.exp(np.cumsum(0.0003 + 0.012 * rng.standard_normal(len(days))))
    expiries = [d for d in pd.date_range("2021-01-01", periods=months + 3, freq="BME")]
    rows = []
    for d, s in zip(days, spot, strict=True):
        live = [e for e in expiries if e >= d][:2]
        for e in live:
            px = s * (1 + 0.06 * (e - d).days / 365)
            o = px * (1 + 0.002 * rng.standard_normal())
            rows.append(
                {
                    "trade_date": d,
                    "symbol": "NIFTY",
                    "expiry": e,
                    "open": o,
                    "high": max(o, px) * 1.003,
                    "low": min(o, px) * 0.997,
                    "close": px,
                    "settle": px,
                    "contracts": 50_000.0,
                    "open_interest": 1.0,
                    "lot_size": 75.0,
                }
            )
    return pd.DataFrame(rows)


def run(cont: pd.DataFrame):  # type: ignore[no-untyped-def]
    eng = Engine(
        DataHandler({"NIFTY_FUT": cont}),
        IndexFuturesTrend(fast=5, slow=20),
        SignedEqualWeight(gross=1.0),
        initial_cash=10_000_000,
        cost_model=IndianCostModel(),
        slippage=FixedBpsSlippage(2),
    )
    return eng.run(), eng


def test_futures_future_perturbation_invariance() -> None:
    chain = synthetic_chain()
    cutoff = pd.Timestamp("2022-03-15")
    bumped = chain.copy()
    m = bumped["trade_date"] > cutoff
    bumped.loc[m, ["open", "high", "low", "close", "settle"]] *= np.exp(
        np.random.default_rng(1).normal(0, 0.1, m.sum())
    )[:, None]
    a, _ = run(build_continuous(chain, "NIFTY"))
    b, _ = run(build_continuous(bumped, "NIFTY"))
    fa = [(f.timestamp, f.side, f.quantity, f.price) for f in a.fills if f.timestamp <= cutoff]
    fb = [(f.timestamp, f.side, f.quantity, f.price) for f in b.fills if f.timestamp <= cutoff]
    assert fa and fa == fb
    pd.testing.assert_series_equal(
        a.equity_curve["equity"].loc[:cutoff], b.equity_curve["equity"].loc[:cutoff]
    )


def test_positions_roll_with_real_trades_and_accounting_is_exact() -> None:
    cont = build_continuous(synthetic_chain(), "NIFTY")
    res, eng = run(cont)
    rolls = [f for f in res.fills if f.is_roll]
    assert rolls and all(f.quantity > 0 for f in rolls)
    by_day: dict[pd.Timestamp, list] = {}  # type: ignore[type-arg]
    for f in rolls:
        by_day.setdefault(f.timestamp, []).append(f)
    for legs in by_day.values():  # each roll = close old + open new, same size
        assert len(legs) == 2 and legs[0].quantity == legs[1].quantity
        assert legs[0].side != legs[1].side
    pf = eng.portfolio
    lhs = pf.equity()
    rhs = pf.initial_cash + pf.realised_pnl() + pf.unrealised_pnl() - pf.total_costs
    assert abs(lhs - rhs) < 1e-6 * abs(lhs)
    # sizing uses tradable prices: notional of the first entry ~ equity (gross 1.0)
    first = next(f for f in res.fills if not f.is_roll)
    assert 0.8 < first.quantity * first.price / 10_000_000 <= 1.01
