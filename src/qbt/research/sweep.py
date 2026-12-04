"""Parameter sweeps that *count their trials*.

Picking the best of N configurations inflates its Sharpe ratio. Every sweep
records ``n_trials`` and reports, for the winner:

* the Probabilistic Sharpe Ratio against 0,
* the Deflated Sharpe Ratio (PSR against the expected max Sharpe of N skill-less
  trials, using the dispersion of the trial Sharpes) under the *raw* trial count and
  under the *effective* number of independent trials (eigenvalues of the trial-return
  correlation matrix - grid neighbours are highly correlated),
* the same deflation applied to the winner's *active* return against a benchmark, when
  one is given (the question that matters on a survivorship-biased universe),
* a stationary-bootstrap 95% CI of its annualised Sharpe,
* a plain-language warning when the evidence is weak.

All Sharpe ratios are of returns in excess of the run's risk-free rate.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from qbt.analytics.metrics import RiskFree
from qbt.analytics.stats import (
    bootstrap_sharpe_ci,
    deflated_sharpe_ratio,
    effective_trials,
    expected_max_sharpe,
    probabilistic_sharpe_ratio,
)
from qbt.research.windows import evaluate_window
from qbt.run_config import BacktestConfig

PERIODS = 252


def expand_grid(grid: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    keys = sorted(grid)
    return [
        dict(zip(keys, vals, strict=True)) for vals in itertools.product(*(grid[k] for k in keys))
    ]


@dataclass
class SweepResult:
    trials: pd.DataFrame  # one row per *attempted* configuration (incl. invalid/failed)
    n_trials: int
    best_params: dict[str, Any]
    best_sharpe: float
    psr: float
    dsr: float
    expected_max_sharpe_annual: float
    sharpe_ci: tuple[float, float]
    warning: str | None
    n_effective: float = float("nan")
    dsr_effective: float = float("nan")
    expected_max_sharpe_effective_annual: float = float("nan")
    active: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "n_trials": self.n_trials,
            "n_valid_trials": int(self.trials["sharpe"].notna().sum()),
            "n_effective_trials": self.n_effective,
            "best_params": self.best_params,
            "best_sharpe": self.best_sharpe,
            "psr": self.psr,
            "dsr": self.dsr,
            "dsr_effective": self.dsr_effective,
            "expected_max_sharpe_of_noise": self.expected_max_sharpe_annual,
            "expected_max_sharpe_of_noise_effective": self.expected_max_sharpe_effective_annual,
            "sharpe_ci_95": list(self.sharpe_ci),
            "active_vs_benchmark": self.active,
            "warning": self.warning,
        }


def run_sweep(
    base: BacktestConfig,
    grid: Mapping[str, Sequence[Any]],
    frames: Mapping[str, pd.DataFrame],
    start: str | pd.Timestamp,
    end: str | pd.Timestamp,
    *,
    param_target: str = "params",
    seed: int = 0,
    rf: RiskFree | None = None,
    benchmark: pd.Series | None = None,
) -> SweepResult:
    """Evaluate every grid point on ``[start, end]``; select by (excess) Sharpe.

    ``param_target="params"`` sweeps strategy params; ``"sizer_params"`` sweeps sizing.
    Invalid combinations (e.g. fast >= slow) still count as trials - they were tried.
    ``benchmark`` (daily returns) adds an active-return deflation of the winner.
    """
    rows: list[dict[str, Any]] = []
    returns: dict[int, pd.Series] = {}
    for k, p in enumerate(expand_grid(grid)):
        merged = {**getattr(base, param_target), **p}
        row: dict[str, Any] = {"trial": k, **{f"p_{n}": v for n, v in p.items()}}
        try:
            cfg = base.model_copy(update={param_target: merged})
            w = evaluate_window(cfg, frames, start, end, rf=rf)
            row.update(
                sharpe=w.metrics["sharpe"],
                cagr=w.metrics["cagr"],
                max_drawdown=w.metrics["max_drawdown"],
                turnover=w.metrics["annual_turnover"],
                error=None,
            )
            returns[k] = w.excess_returns
        except Exception as exc:  # invalid params are still a trial
            row.update(
                sharpe=math.nan,
                cagr=math.nan,
                max_drawdown=math.nan,
                turnover=math.nan,
                error=f"{type(exc).__name__}: {exc}"[:200],
            )
        rows.append(row)
    trials = pd.DataFrame(rows)
    n = len(trials)
    valid = trials.dropna(subset=["sharpe"])
    if valid.empty:
        raise ValueError("no valid trial in sweep")
    best = valid.sort_values(["sharpe", "trial"], ascending=[False, True]).iloc[0]
    best_k = int(best["trial"])
    best_params = {c[2:]: _py(best[c]) for c in trials.columns if c.startswith("p_")}
    r = returns[best_k].to_numpy()
    daily_srs = valid["sharpe"].to_numpy() / math.sqrt(PERIODS)
    psr = probabilistic_sharpe_ratio(r)
    dsr = deflated_sharpe_ratio(r, n, daily_srs)
    var = float(np.var(daily_srs, ddof=1)) if len(daily_srs) > 1 else 0.0
    emax = expected_max_sharpe(n, var) * math.sqrt(PERIODS)
    mat = pd.DataFrame(returns).dropna()
    n_eff = effective_trials(mat.to_numpy()) if mat.shape[1] > 1 else float(mat.shape[1])
    n_eff = max(n_eff, 1.0)
    dsr_eff = deflated_sharpe_ratio(r, n_eff, daily_srs)
    emax_eff = expected_max_sharpe(n_eff, var) * math.sqrt(PERIODS)
    ci = bootstrap_sharpe_ci(r, n_boot=1000, seed=seed)
    active = None
    if benchmark is not None:
        active = _active_deflation(returns, best_k, benchmark, n)
    warning = None
    if not (dsr >= 0.95):
        warning = (
            f"Best of {n} trials has deflated Sharpe probability {dsr:.2f} (< 0.95): "
            "the in-sample winner is not distinguishable from the best of "
            f"{n} skill-less trials."
        )
    elif active is not None and not (active["dsr_effective"] >= 0.95):
        warning = (
            f"Absolute DSR is {dsr:.2f}, but against the benchmark the winner's active-return "
            f"DSR is {active['dsr_effective']:.2f} (< 0.95): its edge over the benchmark is "
            "not distinguishable from selection noise."
        )
    return SweepResult(
        trials,
        n,
        best_params,
        float(best["sharpe"]),
        psr,
        dsr,
        emax,
        ci,
        warning,
        n_eff,
        dsr_eff,
        emax_eff,
        active,
    )


def _active_deflation(
    returns: Mapping[int, pd.Series],
    best_k: int,
    benchmark: pd.Series,
    n: int,
) -> dict[str, Any]:
    """Information ratio of every trial vs the benchmark, and DSR of the winner's active
    return (the benchmark's risk-free component cancels in the difference).

    The effective trial count is measured on the *active* returns: subtracting the
    benchmark removes the shared market factor, so active returns are less correlated
    than absolute returns and their effective N is higher (more deflation)."""
    bench = benchmark.copy()
    bench.index = pd.DatetimeIndex(bench.index)
    actives = {k: (r - bench.reindex(r.index)).dropna() for k, r in returns.items()}
    irs = np.array(
        [
            a.mean() / a.std(ddof=1) if len(a) > 2 and a.std(ddof=1) > 0 else np.nan
            for a in actives.values()
        ]
    )
    a = actives[best_k].to_numpy()
    finite = irs[np.isfinite(irs)]
    mat = pd.DataFrame(actives).dropna()
    n_eff = max(effective_trials(mat.to_numpy()), 1.0) if mat.shape[1] > 1 else 1.0
    return {
        "n_effective_trials_active": n_eff,
        "best_information_ratio": float(irs[list(actives).index(best_k)] * math.sqrt(PERIODS)),
        "psr_active": probabilistic_sharpe_ratio(a),
        "dsr_active": deflated_sharpe_ratio(a, n, finite),
        "dsr_effective": deflated_sharpe_ratio(a, n_eff, finite),
        "n_trials_beating_benchmark": int((finite > 0).sum()),
    }


def _py(x: Any) -> Any:
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.floating):
        return float(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x
