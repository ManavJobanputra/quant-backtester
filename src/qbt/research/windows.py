"""Evaluate a strategy on a date window without wasting the window on warm-up.

The simulation starts ``warmup_bars`` sessions *before* ``start`` so indicators
are formed from data that was genuinely available, and metrics are computed only
on returns inside ``[start, end]`` (equity rebased at the first bar of the window).
Positions opened during the warm-up are carried in - exactly what a live
deployment that started tracking at ``start`` would hold.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd

from qbt.analytics.metrics import RiskFree, compute_metrics, excess_returns
from qbt.run_config import BacktestConfig
from qbt.runner import BacktestResult, run_backtest
from qbt.strategy import get_strategy


@dataclass
class WindowResult:
    start: pd.Timestamp
    end: pd.Timestamp
    metrics: dict[str, Any]
    returns: pd.Series
    result: BacktestResult

    @property
    def excess_returns(self) -> pd.Series:
        """In-window returns minus the run's daily risk-free rate."""
        return excess_returns(self.returns, self.result.rf_daily)


def _slice_frames(
    frames: Mapping[str, pd.DataFrame], first: pd.Timestamp, end: pd.Timestamp
) -> dict[str, pd.DataFrame]:
    out = {}
    for s, df in frames.items():
        d = df[(df.index >= first) & (df.index <= end)]
        if len(d):
            out[s] = d
    return out


def evaluate_window(
    config: BacktestConfig,
    frames: Mapping[str, pd.DataFrame],
    start: str | pd.Timestamp,
    end: str | pd.Timestamp,
    *,
    warmup_bars: int | None = None,
    rf: RiskFree | None = None,
) -> WindowResult:
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if warmup_bars is None:
        warmup_bars = get_strategy(config.strategy)(**config.params).warmup() + 5
    calendar = pd.DatetimeIndex(sorted(set().union(*(f.index for f in frames.values()))))
    pos = int(calendar.searchsorted(start))
    first = calendar[max(0, pos - warmup_bars)]
    cfg = config.model_copy(update={"start": None, "end": None})
    res = run_backtest(cfg, frames=_slice_frames(frames, first, end), rf=rf)
    full = res.equity_curve
    first_in = int(full.index.searchsorted(start))
    last_in = int(full.index.searchsorted(end, side="right"))
    if last_in - first_in < 1 or (first_in == 0 and last_in < 2):
        raise ValueError(f"window {start.date()}..{end.date()} has too few bars")
    # include the close *before* the window as the base so the first in-window
    # return (base close -> first window close) is counted
    base = max(first_in - 1, 0)
    curve = full.iloc[base:last_in].copy()
    if base < first_in:  # the base row's trading belongs to the previous window
        first_ts = curve.index[0]
        curve.loc[first_ts, ["traded_notional", "costs"]] = 0.0
    metrics = compute_metrics(curve, rf=res.rf_daily)
    metrics["rf_source"] = res.rf_source
    metrics["start"] = str(full.index[first_in].date())
    metrics["bars"] = last_in - first_in
    in_window = res.trades[res.trades["exit_time"] >= start] if len(res.trades) else res.trades
    metrics["n_trades"] = len(in_window)
    returns = curve["equity"].pct_change().dropna()
    return WindowResult(start, end, metrics, returns, res)
