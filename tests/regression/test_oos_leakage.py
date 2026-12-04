"""Out-of-sample discipline: parameter selection must not see data after its window.

If anything in the sweep/walk-forward path read bars after the training window (a sliced
frame that was not really sliced, a cached full-period result, a statistic over all data),
rewriting the future would change the chosen parameters or the in-sample numbers.
All data is SYNTHETIC.
"""

import numpy as np
import pandas as pd

from qbt.research import run_sweep, walk_forward
from qbt.run_config import BacktestConfig

from helpers import synthetic_frames

GRID = {"fast": [5, 10, 20], "slow": [30, 60]}
BASE = BacktestConfig(strategy="ma_crossover", symbols=["SYNTHETIC_A"], initial_capital=1e6)


def shuffle_after(frames: dict[str, pd.DataFrame], cutoff: pd.Timestamp, seed: int = 11):  # type: ignore[no-untyped-def]
    """Shuffle the order of daily returns after ``cutoff`` (and inflate volume), keeping
    every bar up to ``cutoff`` byte-identical."""
    rng = np.random.default_rng(seed)
    out = {}
    for s, df in frames.items():
        d = df.copy()
        future = d.index > cutoff
        last = float(d.loc[~future, "close"].iloc[-1])
        rets = d["close"].pct_change().to_numpy()[future]
        path = last * np.cumprod(1 + rng.permutation(rets) * 3)
        ratio = path / d.loc[future, "close"].to_numpy()
        for col in ("open", "high", "low", "close"):
            d.loc[future, col] = d.loc[future, col].to_numpy() * ratio
        d.loc[future, "volume"] = d.loc[future, "volume"].to_numpy() * 5
        out[s] = d
    return out


def test_sweep_selection_ignores_data_after_the_window() -> None:
    frames = synthetic_frames(symbols=["SYNTHETIC_A", "SYNTHETIC_B"], n=500, vol=0.02)
    idx = frames["SYNTHETIC_A"].index
    start, end = idx[100], idx[300]
    a = run_sweep(BASE, GRID, frames, start, end)
    b = run_sweep(BASE, GRID, shuffle_after(frames, end), start, end)
    assert a.best_params == b.best_params
    pd.testing.assert_frame_equal(a.trials, b.trials)
    assert (a.psr, a.dsr, a.n_effective) == (b.psr, b.dsr, b.n_effective)


def test_walk_forward_fold_choices_ignore_later_data() -> None:
    frames = synthetic_frames(symbols=["SYNTHETIC_A", "SYNTHETIC_B"], n=1100, vol=0.02)
    cutoff = frames["SYNTHETIC_A"].index[800]
    a = walk_forward(BASE, GRID, frames, train_years=2, test_years=1)
    b = walk_forward(BASE, GRID, shuffle_after(frames, cutoff), train_years=2, test_years=1)
    early = [(f.best_params, f.is_sharpe) for f in a.folds if f.train_end <= cutoff]
    assert early, "at least one fold must train entirely before the cutoff"
    assert early == [(f.best_params, f.is_sharpe) for f in b.folds if f.train_end <= cutoff]
    # the OOS returns before the cutoff are identical too
    pd.testing.assert_series_equal(a.oos_returns.loc[:cutoff], b.oos_returns.loc[:cutoff])
    # ...and the shuffle really changed something later
    assert not a.oos_returns.loc[cutoff:].equals(b.oos_returns.loc[cutoff:])
