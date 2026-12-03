"""Scepticism toolkit on SYNTHETIC data (behaviour, not performance claims)."""

import math

import numpy as np
import pandas as pd
import pytest

from qbt.research import (
    cost_sensitivity,
    evaluate_window,
    expand_grid,
    participation_stats,
    run_sweep,
    walk_forward,
)
from qbt.research.walkforward import make_folds
from qbt.run_config import BacktestConfig

from helpers import load_real_sample, synthetic_frames


@pytest.fixture(scope="module")
def frames() -> dict[str, pd.DataFrame]:
    return synthetic_frames(
        symbols=[f"SYNTHETIC_{c}" for c in "ABCD"], n=900, vol=0.02, start="2018-01-01"
    )


def base(**kw) -> BacktestConfig:  # type: ignore[no-untyped-def]
    return BacktestConfig(
        **(
            {
                "strategy": "ma_crossover",
                "params": {"fast": 5, "slow": 40},
                "symbols": ["SYNTHETIC_A"],
            }
            | kw
        )
    )


def test_expand_grid() -> None:
    g = expand_grid({"b": [1, 2], "a": ["x"]})
    assert g == [{"a": "x", "b": 1}, {"a": "x", "b": 2}]


def test_evaluate_window_uses_warmup_history(frames) -> None:  # type: ignore[no-untyped-def]
    w = evaluate_window(base(), frames, "2019-06-03", "2020-06-01")
    assert w.metrics["start"] == "2019-06-03" and w.metrics["end"] <= "2020-06-01"
    assert w.returns.index[0] == pd.Timestamp("2019-06-03")  # first window day counted
    assert w.result.equity_curve.index[0] < pd.Timestamp("2019-06-03")
    # the strategy is already able to trade on the first window day
    assert w.result.metrics["n_fills"] > 0
    assert len(w.returns) == w.metrics["bars"]  # one return per window bar
    with pytest.raises(ValueError):
        evaluate_window(base(), frames, "2030-01-01", "2030-02-01")


def test_sweep_counts_invalid_trials_and_deflates(frames) -> None:  # type: ignore[no-untyped-def]
    sw = run_sweep(
        base(), {"fast": [5, 10, 60], "slow": [20, 50]}, frames, "2018-06-01", "2020-12-31"
    )
    assert sw.n_trials == 6
    s = sw.summary()
    assert s["n_valid_trials"] == 4  # fast=60 >= slow is invalid but still a trial
    assert sw.trials["error"].notna().sum() == 2
    assert 0 <= sw.dsr <= sw.psr <= 1 or math.isnan(sw.dsr)
    assert sw.best_sharpe == pytest.approx(sw.trials["sharpe"].max())
    assert sw.sharpe_ci[0] <= sw.best_sharpe <= sw.sharpe_ci[1]
    assert sw.expected_max_sharpe_annual > 0
    assert sw.warning is None or "skill-less" in sw.warning


def test_sweep_all_invalid_raises(frames) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        run_sweep(base(), {"fast": [50], "slow": [10]}, frames, "2018-06-01", "2019-12-31")


def test_make_folds_expanding_and_sliding() -> None:
    cal = pd.bdate_range("2015-01-01", "2020-12-31")
    ex = make_folds(cal, train_years=3, test_years=1)
    assert len(ex) == 3 and all(f[0] == cal[0] for f in ex)
    sl = make_folds(cal, train_years=2, test_years=2, expanding=False)
    assert sl[1][0] == pd.Timestamp("2017-01-01")  # sliding: test_start(2019) - 2y
    assert all(f[1] < f[2] for f in ex + sl)  # train ends before test starts


def test_walk_forward_stitches_oos(frames) -> None:  # type: ignore[no-untyped-def]
    wf = walk_forward(base(), {"fast": [5, 10], "slow": [30]}, frames, train_years=1, test_years=1)
    s = wf.summary()
    assert len(wf.folds) == 3 and wf.total_trials == 6  # 2019, 2020, part of 2021
    # no OOS return is dropped: the first one is on the first test day
    assert s["oos_start"] == str(wf.folds[0].test_start.date())
    assert len(wf.oos_returns) == sum(f.oos_metrics["bars"] for f in wf.folds)
    assert wf.oos_returns.index.is_monotonic_increasing
    for f in wf.folds:
        assert f.train_end < f.test_start
    with pytest.raises(ValueError):
        walk_forward(base(), {"fast": [5]}, frames, train_years=10)


def test_cost_sensitivity_monotone_in_slippage(frames) -> None:  # type: ignore[no-untyped-def]
    cfg = base(symbols=["SYNTHETIC_A", "SYNTHETIC_B"], params={"fast": 3, "slow": 10})
    rows = cost_sensitivity(cfg, frames, slippage_bps=(0, 10, 50), cost_scales=(1.0, 3.0))
    names = [r["scenario"] for r in rows]
    assert names[0].startswith("frictionless") and len(rows) == 6
    by = {r["scenario"]: r for r in rows}
    assert by[names[0]]["total_costs"] == 0
    assert by["costs on, slippage 10 bps"]["cagr"] > by["costs on, slippage 50 bps"]["cagr"]
    assert (
        by["costs x3, slippage 5 bps"]["total_costs"] > by["costs on, no slippage"]["total_costs"]
    )


def test_participation_stats_real_sample() -> None:
    frames = load_real_sample()
    fills = pd.DataFrame(
        {
            "symbol": ["INFY.NS", "INFY.NS", "NOPE"],
            "timestamp": [frames["INFY.NS"].index[5]] * 3,
            "quantity": [1000.0, 0.0, 5.0],
        }
    )
    st = participation_stats(fills, frames, 1e6, target=0.01)
    vol = frames["INFY.NS"]["volume"].iloc[5]
    assert st["n_fills"] == 1 and st["median_participation"] == pytest.approx(1000 / vol)
    assert st["capacity_at_target"] == pytest.approx(1e6 * 0.01 / (1000 / vol))
    empty = participation_stats(fills.iloc[:0], frames, 1e6)
    assert empty["n_fills"] == 0 and np.isnan(empty["median_participation"])


def test_walk_forward_handles_tiny_final_fold() -> None:
    # 264 business days from 2020-01-01 end on 2021-01-04: the 2021 test fold has 2 bars
    frames = synthetic_frames(symbols=["SYNTHETIC_A"], n=264, start="2020-01-01")
    wf = walk_forward(
        base(params={"fast": 5, "slow": 20}), {"fast": [5]}, frames, train_years=1, test_years=1
    )
    assert len(wf.folds) == 1 and wf.folds[0].oos_metrics["bars"] == 2
    assert len(wf.oos_returns) == 2


def test_cost_sensitivity_on_window(frames) -> None:  # type: ignore[no-untyped-def]
    rows = cost_sensitivity(
        base(), frames, slippage_bps=(0,), cost_scales=(1.0,), window=("2019-01-02", "2019-12-31")
    )
    assert len(rows) == 3 and all(r["sharpe"] is not None for r in rows)
