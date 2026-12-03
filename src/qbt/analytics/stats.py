"""Statistical scepticism for Sharpe ratios.

* :func:`probabilistic_sharpe_ratio` - P(true SR > benchmark) given sample length,
  skew and kurtosis (Bailey & López de Prado, 2012).
* :func:`expected_max_sharpe` / :func:`deflated_sharpe_ratio` - the PSR against the
  Sharpe you would expect from the *best of N* skill-less trials (Bailey & López de
  Prado, 2014, "The Deflated Sharpe Ratio").
* :func:`bootstrap_sharpe_ci` - stationary block bootstrap confidence interval.

All Sharpe inputs/outputs here are **per-period** (not annualised) unless noted.
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np

_N = NormalDist()
EULER_GAMMA = 0.5772156649015329


def _sr(r: np.ndarray) -> float:
    sd = r.std(ddof=1)
    return float(r.mean() / sd) if sd > 0 else float("nan")


def sharpe_std_error(sr: float, n: int, skew: float, kurt: float) -> float:
    """Std. error of the per-period Sharpe estimate (Mertens 2002); ``kurt`` is raw (normal=3)."""
    v = (1 - skew * sr + (kurt - 1) / 4 * sr**2) / (n - 1)
    return math.sqrt(max(v, 1e-18))


def probabilistic_sharpe_ratio(returns: np.ndarray, sr_benchmark: float = 0.0) -> float:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    if n < 3:
        return float("nan")
    sr = _sr(r)
    if not math.isfinite(sr):
        return float("nan")
    m = r.mean()
    s = r.std(ddof=0)
    skew = float(np.mean((r - m) ** 3) / s**3) if s > 0 else 0.0
    kurt = float(np.mean((r - m) ** 4) / s**4) if s > 0 else 3.0
    se = sharpe_std_error(sr, n, skew, kurt)
    return float(_N.cdf((sr - sr_benchmark) / se))


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """E[max SR] over ``n_trials`` independent skill-less strategies (per period)."""
    if n_trials <= 1:
        return 0.0
    sd = math.sqrt(max(sr_variance, 0.0))
    a = (1 - EULER_GAMMA) * _N.inv_cdf(1 - 1.0 / n_trials)
    b = EULER_GAMMA * _N.inv_cdf(1 - 1.0 / (n_trials * math.e))
    return sd * (a + b)


def deflated_sharpe_ratio(returns: np.ndarray, n_trials: int, trial_sharpes: np.ndarray) -> float:
    """PSR of ``returns`` against the expected maximum Sharpe of ``n_trials`` trials.

    ``trial_sharpes`` are the per-period Sharpe ratios of every configuration tried
    (their variance estimates the dispersion of skill-less outcomes).
    """
    ts = np.asarray(trial_sharpes, dtype=float)
    ts = ts[np.isfinite(ts)]
    var = float(ts.var(ddof=1)) if len(ts) > 1 else 0.0
    return probabilistic_sharpe_ratio(returns, expected_max_sharpe(n_trials, var))


def bootstrap_sharpe_ci(
    returns: np.ndarray,
    *,
    n_boot: int = 2000,
    block: int = 20,
    alpha: float = 0.05,
    seed: int = 0,
    periods: int = 252,
) -> tuple[float, float]:
    """Stationary block bootstrap CI for the *annualised* Sharpe ratio."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    if n < 10:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    # Stationary bootstrap (Politis & Romano 1994): a new block starts at each step
    # with probability 1/block at a uniformly random position; otherwise continue.
    new_block = rng.random((n_boot, n)) < 1.0 / block
    new_block[:, 0] = True
    starts = rng.integers(0, n, size=(n_boot, n))
    pos = np.where(new_block, np.arange(n), 0)
    last_start = np.maximum.accumulate(pos, axis=1)
    start_val = np.take_along_axis(starts, last_start, axis=1)
    idx = (start_val + np.arange(n) - last_start) % n
    s = r[idx]
    sd = s.std(axis=1, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        stats = np.where(sd > 0, s.mean(axis=1) / sd * math.sqrt(periods), np.nan)
    lo, hi = np.nanquantile(stats, [alpha / 2, 1 - alpha / 2])
    return (float(lo), float(hi))
