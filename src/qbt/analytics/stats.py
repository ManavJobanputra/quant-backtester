"""Statistical scepticism for Sharpe ratios.

* :func:`probabilistic_sharpe_ratio` - P(true SR > benchmark) given sample length,
  skew and kurtosis (Bailey & López de Prado, 2012).
* :func:`expected_max_sharpe` / :func:`deflated_sharpe_ratio` - the PSR against the
  Sharpe you would expect from the *best of N* skill-less trials (Bailey & López de
  Prado, 2014, "The Deflated Sharpe Ratio").
* :func:`bootstrap_sharpe_ci` - stationary block bootstrap confidence interval.
* :func:`paired_bootstrap` - strategy vs benchmark on the same days: active return,
  information ratio, Sharpe difference, CIs and p-values.
* :func:`effective_trials` - effective number of independent trials in a sweep, from the
  eigenvalues of the trial-return correlation matrix.

Pass *excess* returns (over the risk-free rate) when the result should be an excess
Sharpe ratio; see ``docs/STATISTICS.md``.

All Sharpe inputs/outputs here are **per-period** (not annualised) unless noted.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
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


def expected_max_sharpe(n_trials: float, sr_variance: float) -> float:
    """E[max SR] over ``n_trials`` independent skill-less strategies (per period).

    ``n_trials`` may be fractional (an *effective* number of independent trials, see
    :func:`effective_trials`). The extreme-value approximation turns negative for N below
    ~1.37 (and diverges as N -> 1), which would make the "deflated" Sharpe *larger* than
    the PSR; the result is therefore floored at 0, the value for a single trial. With the
    floor the function is continuous and non-decreasing in N.
    """
    if n_trials <= 1:
        return 0.0
    sd = math.sqrt(max(sr_variance, 0.0))
    a = (1 - EULER_GAMMA) * _N.inv_cdf(1 - 1.0 / n_trials)
    b = EULER_GAMMA * _N.inv_cdf(1 - 1.0 / (n_trials * math.e))
    return max(sd * (a + b), 0.0)


def deflated_sharpe_ratio(returns: np.ndarray, n_trials: float, trial_sharpes: np.ndarray) -> float:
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
    idx = stationary_bootstrap_indices(n, n_boot, block, np.random.default_rng(seed))
    stats = _annual_sharpe_rows(r[idx], periods)
    lo, hi = np.nanquantile(stats, [alpha / 2, 1 - alpha / 2])
    return (float(lo), float(hi))


def stationary_bootstrap_indices(
    n: int, n_boot: int, block: float, rng: np.random.Generator
) -> np.ndarray:
    """``(n_boot, n)`` index matrix for the stationary bootstrap (Politis & Romano 1994).

    Each resample is a sequence of blocks: at every step a new block starts with
    probability ``1/block`` at a uniformly random position, otherwise the previous block
    continues (wrapping around). Block lengths are geometric with mean ``block``, which
    keeps the resampled series stationary and preserves short-range autocorrelation.
    """
    new_block = rng.random((n_boot, n)) < 1.0 / block
    new_block[:, 0] = True
    starts = rng.integers(0, n, size=(n_boot, n))
    pos = np.where(new_block, np.arange(n), 0)
    last_start = np.maximum.accumulate(pos, axis=1)
    start_val = np.take_along_axis(starts, last_start, axis=1)
    out: np.ndarray = (start_val + np.arange(n) - last_start) % n
    return out


def _annual_sharpe_rows(x: np.ndarray, periods: int) -> np.ndarray:
    sd = x.std(axis=1, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        out: np.ndarray = np.where(sd > 0, x.mean(axis=1) / sd * math.sqrt(periods), np.nan)
    return out


@dataclass(frozen=True)
class PairedTest:
    """Strategy vs benchmark on the same dates (all annualised figures use ``periods``).

    ``active`` = strategy return - benchmark return, day by day. The bootstrap resamples
    *days* (blocks of days), keeping each day's strategy and benchmark returns together,
    so the correlation between the two series is preserved.
    """

    n: int
    mean_active_annual: float
    tracking_error_annual: float
    information_ratio: float
    ci_mean_active_annual: tuple[float, float]
    ci_information_ratio: tuple[float, float]
    sharpe_strategy: float
    sharpe_benchmark: float
    sharpe_difference: float
    ci_sharpe_difference: tuple[float, float]
    p_value_one_sided: float  # H0: mean active return <= 0
    p_value_two_sided: float  # H0: mean active return == 0
    p_value_sharpe_diff_one_sided: float  # H0: Sharpe(strategy) <= Sharpe(benchmark)

    def as_dict(self) -> dict[str, float | int | list[float]]:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in self.__dict__.items()}


def paired_bootstrap(
    strategy: np.ndarray,
    benchmark: np.ndarray,
    *,
    n_boot: int = 5000,
    block: float = 20,
    alpha: float = 0.05,
    seed: int = 0,
    periods: int = 252,
) -> PairedTest:
    """Paired stationary-bootstrap test of a strategy against a benchmark.

    Inputs are aligned per-period returns (already in excess of the risk-free rate if
    Sharpe ratios are to be excess Sharpe ratios; the active return is unaffected by
    the risk-free rate). Days where either value is missing are dropped.

    p-values come from the bootstrap distribution *re-centred on the null*: the
    resampled statistic minus its sample value approximates the sampling error, so
    ``P(error >= observed)`` is the probability of an observed edge this large when the
    true edge is zero.
    """
    a = np.asarray(strategy, dtype=float)
    b = np.asarray(benchmark, dtype=float)
    if a.shape != b.shape:
        raise ValueError("strategy and benchmark must be aligned (same length)")
    keep = np.isfinite(a) & np.isfinite(b)
    a, b = a[keep], b[keep]
    n = len(a)
    if n < 20:
        raise ValueError("need at least 20 paired observations")
    d = a - b
    idx = stationary_bootstrap_indices(n, n_boot, block, np.random.default_rng(seed))
    da, db, dd = a[idx], b[idx], d[idx]

    def _ir(x: np.ndarray) -> np.ndarray:
        return _annual_sharpe_rows(x, periods)

    mean_d = float(d.mean())
    te = float(d.std(ddof=1))
    ir = mean_d / te * math.sqrt(periods) if te > 0 else float("nan")
    boot_mean = dd.mean(axis=1)
    boot_ir = _ir(dd)
    sr_a = _sr(a) * math.sqrt(periods)
    sr_b = _sr(b) * math.sqrt(periods)
    boot_sd = _ir(da) - _ir(db)
    q = [alpha / 2, 1 - alpha / 2]

    def _ci(x: np.ndarray, scale: float = 1.0) -> tuple[float, float]:
        lo, hi = np.nanquantile(x, q)
        return (float(lo) * scale, float(hi) * scale)

    def _p(boot: np.ndarray, obs: float, two_sided: bool = False) -> float:
        err = boot[np.isfinite(boot)] - obs
        hits = np.abs(err) >= abs(obs) if two_sided else err >= obs
        return float((hits.sum() + 1) / (len(err) + 1))

    return PairedTest(
        n=n,
        mean_active_annual=mean_d * periods,
        tracking_error_annual=te * math.sqrt(periods),
        information_ratio=ir,
        ci_mean_active_annual=_ci(boot_mean, periods),
        ci_information_ratio=_ci(boot_ir),
        sharpe_strategy=sr_a,
        sharpe_benchmark=sr_b,
        sharpe_difference=sr_a - sr_b,
        ci_sharpe_difference=_ci(boot_sd),
        p_value_one_sided=_p(boot_mean, mean_d),
        p_value_two_sided=_p(boot_mean, mean_d, two_sided=True),
        p_value_sharpe_diff_one_sided=_p(boot_sd, sr_a - sr_b),
    )


def effective_trials(trial_returns: np.ndarray) -> float:
    """Effective number of independent trials from a ``(T, K)`` matrix of trial returns.

    Uses the *participation ratio* of the eigenvalues ``λ`` of the trials' correlation
    matrix: ``N_eff = (Σλ)² / Σλ²``. With K uncorrelated trials every ``λ = 1`` and
    ``N_eff = K``; with K identical trials one eigenvalue is K and ``N_eff = 1``. Grid
    sweeps over neighbouring parameters are highly correlated, so ``N_eff`` is usually
    far below the raw count. Columns with zero variance are dropped (they carry no trial
    information); rows with any NaN are dropped.
    """
    x = np.asarray(trial_returns, dtype=float)
    if x.ndim != 2:
        raise ValueError("trial_returns must be 2-D (T, K)")
    x = x[np.isfinite(x).all(axis=1)]
    x = x[:, x.std(axis=0, ddof=1) > 0] if len(x) > 1 else x[:, :0]
    k = x.shape[1]
    if k <= 1:
        return float(k)
    lam = np.linalg.eigvalsh(np.corrcoef(x, rowvar=False))
    lam = np.clip(lam, 0.0, None)
    return float(lam.sum() ** 2 / (lam**2).sum())
