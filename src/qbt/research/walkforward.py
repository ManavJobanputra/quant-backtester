"""Walk-forward analysis: choose parameters in-sample, measure them out-of-sample.

Two modes:

* a single train/test split (``folds=None``): sweep on ``[train_start, split)``,
  evaluate the winner on ``[split, test_end]``;
* rolling folds: expanding or sliding train windows of ``train_years`` followed by
  ``test_years`` of out-of-sample data, stitched into one OOS return series.

In-sample and out-of-sample metrics are always reported side by side.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from qbt.analytics.metrics import RiskFree, compute_metrics
from qbt.research.sweep import run_sweep
from qbt.research.windows import evaluate_window
from qbt.run_config import BacktestConfig


@dataclass
class Fold:
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    best_params: dict[str, Any]
    n_trials: int
    is_sharpe: float
    oos_sharpe: float
    dsr: float
    oos_metrics: dict[str, Any]


@dataclass
class WalkForwardResult:
    folds: list[Fold]
    oos_returns: pd.Series
    oos_metrics: dict[str, Any]
    is_sharpe_mean: float
    total_trials: int
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "folds": [
                {
                    "train": [str(f.train_start.date()), str(f.train_end.date())],
                    "test": [str(f.test_start.date()), str(f.test_end.date())],
                    "best_params": f.best_params,
                    "n_trials": f.n_trials,
                    "is_sharpe": f.is_sharpe,
                    "oos_sharpe": f.oos_sharpe,
                    "dsr": f.dsr,
                }
                for f in self.folds
            ],
            "total_trials": self.total_trials,
            "is_sharpe_mean": self.is_sharpe_mean,
            "oos_sharpe_stitched": self.oos_metrics.get("sharpe"),
            "oos_cagr_stitched": self.oos_metrics.get("cagr"),
            "oos_max_drawdown_stitched": self.oos_metrics.get("max_drawdown"),
            "oos_start": self.oos_metrics.get("start"),
            "oos_end": self.oos_metrics.get("end"),
            "notes": self.notes,
        }


def make_folds(
    calendar: pd.DatetimeIndex,
    *,
    train_years: int,
    test_years: int,
    expanding: bool = True,
) -> list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp, pd.Timestamp]]:
    first, last = calendar[0], calendar[-1]
    folds = []
    test_start = first + pd.DateOffset(years=train_years)
    while test_start < last:
        test_end = min(test_start + pd.DateOffset(years=test_years) - pd.Timedelta(days=1), last)
        train_start = first if expanding else test_start - pd.DateOffset(years=train_years)
        train_end = test_start - pd.Timedelta(days=1)
        folds.append(
            (
                pd.Timestamp(train_start),
                pd.Timestamp(train_end),
                pd.Timestamp(test_start),
                pd.Timestamp(test_end),
            )
        )
        test_start = test_start + pd.DateOffset(years=test_years)
    return folds


def walk_forward(
    base: BacktestConfig,
    grid: Mapping[str, Sequence[Any]],
    frames: Mapping[str, pd.DataFrame],
    *,
    train_years: int = 3,
    test_years: int = 1,
    expanding: bool = True,
    data_start: str | pd.Timestamp | None = None,
    rf: RiskFree | None = None,
) -> WalkForwardResult:
    """Re-select parameters on each training window, evaluate them on the next test window.

    Selection in a fold only ever runs the engine on data up to ``train_end`` (the window
    is sliced before the engine sees it); ``tests/regression/test_oos_leakage.py`` checks
    that changing data after ``train_end`` cannot change the chosen parameters.
    Stitched OOS metrics are computed on returns in excess of ``rf``.
    """
    calendar = pd.DatetimeIndex(sorted(set().union(*(f.index for f in frames.values()))))
    if data_start is not None:
        calendar = calendar[calendar >= pd.Timestamp(data_start)]
    folds_spec = make_folds(
        calendar, train_years=train_years, test_years=test_years, expanding=expanding
    )
    if not folds_spec:
        raise ValueError("not enough data for a single fold")
    folds: list[Fold] = []
    pieces: list[pd.Series] = []
    rf_pieces: list[pd.Series] = []
    notes: list[str] = []
    for tr_s, tr_e, te_s, te_e in folds_spec:
        sw = run_sweep(base, grid, frames, tr_s, tr_e, rf=rf)
        cfg = base.model_copy(update={"params": {**base.params, **sw.best_params}})
        try:
            oos = evaluate_window(cfg, frames, te_s, te_e, rf=rf)
        except ValueError:
            notes.append(f"skipped stub fold {te_s.date()}..{te_e.date()} (too few bars)")
            continue
        folds.append(
            Fold(
                tr_s,
                tr_e,
                te_s,
                te_e,
                sw.best_params,
                sw.n_trials,
                sw.best_sharpe,
                oos.metrics["sharpe"],
                sw.dsr,
                oos.metrics,
            )
        )
        pieces.append(oos.returns)
        rf_pieces.append(oos.result.rf_daily.reindex(oos.returns.index))
    if not folds:
        raise ValueError("no usable fold")
    oos_ret = pd.concat(pieces).sort_index()
    oos_ret = oos_ret[~oos_ret.index.duplicated(keep="first")]
    equity = (1 + oos_ret).cumprod()
    # base point one day before the first OOS return so no return is dropped
    equity = pd.concat([pd.Series([1.0], index=[oos_ret.index[0] - pd.Timedelta(days=1)]), equity])
    curve = pd.DataFrame(
        {"equity": equity, "gross_exposure": 1.0, "traded_notional": 0.0, "costs": 0.0}
    )
    rf_oos = pd.concat(rf_pieces).sort_index()
    rf_oos = rf_oos[~rf_oos.index.duplicated(keep="first")].fillna(0.0)
    oos_metrics = compute_metrics(curve, rf=rf_oos)
    oos_metrics["start"] = str(oos_ret.index[0].date())
    oos_metrics.pop("annual_turnover", None)
    oos_metrics.pop("total_costs", None)
    is_mean = float(sum(f.is_sharpe for f in folds) / len(folds))
    if (
        is_mean > 0
        and math.isfinite(oos_metrics["sharpe"])
        and oos_metrics["sharpe"] < 0.5 * is_mean
    ):
        notes.append(
            f"OOS Sharpe {oos_metrics['sharpe']:.2f} is less than half the mean in-sample "
            f"Sharpe {is_mean:.2f}: in-sample selection does not carry over."
        )
    return WalkForwardResult(
        folds, oos_ret, oos_metrics, is_mean, sum(f.n_trials for f in folds), notes
    )
