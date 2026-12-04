"""Paired bootstrap, effective trials, risk-free handling. All series are SYNTHETIC."""

import math

import numpy as np
import pandas as pd
import pytest

from qbt.analytics.metrics import compute_metrics, excess_returns, rf_daily_for, sharpe_ratio
from qbt.analytics.stats import (
    deflated_sharpe_ratio,
    effective_trials,
    expected_max_sharpe,
    paired_bootstrap,
    stationary_bootstrap_indices,
)
from qbt.data.rates import annual_from_daily, daily_from_annual_pct

N = 2520  # ten SYNTHETIC years of daily returns


def _market(seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).normal(0.0004, 0.01, N)


def test_paired_bootstrap_zero_excess_ci_contains_zero() -> None:
    """SYNTHETIC: strategy = benchmark + pure noise -> no edge; CI must straddle 0."""
    rng = np.random.default_rng(1)
    bench = _market(1)
    strat = bench + rng.normal(0.0, 0.003, N)
    t = paired_bootstrap(strat, bench, n_boot=2000, seed=3)
    lo, hi = t.ci_mean_active_annual
    assert lo < 0 < hi
    assert t.ci_information_ratio[0] < 0 < t.ci_information_ratio[1]
    assert t.p_value_one_sided > 0.05 and t.p_value_two_sided > 0.05
    assert t.n == N and t.tracking_error_annual == pytest.approx(0.003 * math.sqrt(252), rel=0.1)


def test_paired_bootstrap_detects_planted_alpha() -> None:
    """SYNTHETIC: strategy = benchmark + 8%/yr + noise (IR ~ 1.7) -> detected."""
    rng = np.random.default_rng(2)
    bench = _market(2)
    strat = bench + 0.08 / 252 + rng.normal(0.0, 0.003, N)
    t = paired_bootstrap(strat, bench, n_boot=2000, seed=4)
    # standard error of the annual mean active return ~ 0.003*sqrt(252)/sqrt(10) = 0.015
    assert t.mean_active_annual == pytest.approx(0.08, abs=3 * 0.015)
    assert t.ci_mean_active_annual[0] > 0
    assert t.p_value_one_sided < 0.01
    assert t.sharpe_difference > 0 and t.ci_sharpe_difference[0] > 0
    assert t.p_value_sharpe_diff_one_sided < 0.01


def test_paired_bootstrap_negative_alpha_is_not_significant_one_sided() -> None:
    rng = np.random.default_rng(5)
    bench = _market(5)
    strat = bench - 0.08 / 252 + rng.normal(0.0, 0.003, N)
    t = paired_bootstrap(strat, bench, n_boot=2000, seed=6)
    assert t.p_value_one_sided > 0.95 and t.p_value_two_sided < 0.05
    assert t.as_dict()["ci_mean_active_annual"][1] < 0


def test_paired_bootstrap_validates_inputs_and_drops_nans() -> None:
    with pytest.raises(ValueError, match="aligned"):
        paired_bootstrap(np.zeros(30), np.zeros(31))
    with pytest.raises(ValueError, match="at least 20"):
        paired_bootstrap(np.zeros(10), np.zeros(10))
    a, b = _market(7)[:100].copy(), _market(8)[:100].copy()
    a[5] = np.nan
    assert paired_bootstrap(a, b, n_boot=200).n == 99


def test_stationary_indices_shape_and_mean_block_length() -> None:
    idx = stationary_bootstrap_indices(1000, 50, 20, np.random.default_rng(0))
    assert idx.shape == (50, 1000) and idx.min() >= 0 and idx.max() < 1000
    breaks = (np.diff(idx, axis=1) % 1000 != 1).mean()
    assert breaks == pytest.approx(1 / 20, rel=0.15)


def test_effective_trials_independent_identical_and_clustered() -> None:
    rng = np.random.default_rng(0)
    base = rng.normal(size=(2000, 1))
    assert effective_trials(rng.normal(size=(2000, 9))) == pytest.approx(9, rel=0.05)
    assert effective_trials(np.repeat(base, 9, axis=1)) == pytest.approx(1.0, abs=1e-6)
    # three independent clusters of three near-identical trials -> ~3
    clusters = np.hstack(
        [np.repeat(rng.normal(size=(2000, 1)), 3, axis=1) for _ in range(3)]
    ) + rng.normal(scale=0.05, size=(2000, 9))
    assert effective_trials(clusters) == pytest.approx(3.0, rel=0.1)
    assert effective_trials(np.ones((10, 3))) == 0.0  # zero-variance columns carry nothing
    with pytest.raises(ValueError):
        effective_trials(np.ones(5))


def test_fewer_effective_trials_deflate_less() -> None:
    r = np.random.default_rng(3).normal(0.0006, 0.01, N)
    trial_srs = np.random.default_rng(4).normal(0.03, 0.02, 12)
    assert expected_max_sharpe(3.5, 0.0004) < expected_max_sharpe(12, 0.0004)
    assert deflated_sharpe_ratio(r, 3.5, trial_srs) > deflated_sharpe_ratio(r, 12, trial_srs)


def test_rf_conversion_and_alignment() -> None:
    monthly = pd.Series([6.0, 3.0], index=pd.to_datetime(["2020-01-01", "2020-02-01"]))
    d = daily_from_annual_pct(monthly)
    assert annual_from_daily(d).to_numpy() == pytest.approx([0.06, 0.03])
    days = pd.bdate_range("2019-12-30", "2020-02-05")
    aligned = rf_daily_for(days, d)
    assert aligned.loc["2019-12-31"] == pytest.approx(d.iloc[0])  # before first obs: first
    assert aligned.loc["2020-01-31"] == pytest.approx(d.iloc[0])
    assert aligned.loc["2020-02-03"] == pytest.approx(d.iloc[1])
    const = rf_daily_for(days, 0.06)
    assert (1 + const.iloc[0]) ** 252 == pytest.approx(1.06)


def test_metrics_report_excess_and_rf0_sharpe() -> None:
    rng = np.random.default_rng(9)
    idx = pd.bdate_range("2020-01-01", periods=N)
    eq = pd.Series(1e6 * np.cumprod(1 + rng.normal(0.0004, 0.01, N)), index=idx)
    curve = pd.DataFrame({"equity": eq, "gross_exposure": eq, "traded_notional": 0.0, "costs": 0.0})
    m0 = compute_metrics(curve)
    m6 = compute_metrics(curve, rf=0.065)
    assert m0["sharpe"] == m0["sharpe_rf0"] == m6["sharpe_rf0"]
    assert m6["sharpe"] < m0["sharpe"]
    r = eq.pct_change().dropna()
    assert m6["sharpe"] == pytest.approx(sharpe_ratio(excess_returns(r, 0.065)))
    assert m6["rf_annual_mean"] == pytest.approx(0.065)
    # cash earning exactly the risk-free rate has ~zero excess return
    rf = rf_daily_for(idx, 0.065)
    cash = pd.Series(1e6 * np.cumprod(1 + rf.to_numpy()), index=idx)
    assert excess_returns(cash.pct_change().dropna(), 0.065).abs().max() < 1e-12


def test_expected_max_sharpe_is_never_negative_for_fractional_n() -> None:
    """Review finding: for 1 < N < ~1.37 the approximation went negative, so the
    'effective' DSR exceeded the PSR."""
    vals = [expected_max_sharpe(n, 0.0004) for n in (1.0, 1.0001, 1.07, 1.23, 1.37, 1.5, 2, 5)]
    assert all(v >= 0 for v in vals)
    assert vals == sorted(vals)  # non-decreasing in N
    r = np.random.default_rng(3).normal(0.0006, 0.01, N)
    from qbt.analytics.stats import probabilistic_sharpe_ratio

    assert deflated_sharpe_ratio(r, 1.07, np.array([0.01, 0.03, 0.05])) <= (
        probabilistic_sharpe_ratio(r) + 1e-12
    )
