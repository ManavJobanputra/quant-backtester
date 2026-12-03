import math

import numpy as np
import pandas as pd
import pytest

from qbt.analytics.metrics import (
    annual_turnover,
    cagr,
    compute_metrics,
    drawdown_series,
    max_drawdown,
    max_drawdown_duration,
    sharpe_ratio,
    sortino_ratio,
)
from qbt.analytics.pool import AlphaPool
from qbt.analytics.stats import (
    bootstrap_sharpe_ci,
    deflated_sharpe_ratio,
    expected_max_sharpe,
    probabilistic_sharpe_ratio,
)
from qbt.analytics.trades import round_trips
from qbt.events import Side

from helpers import fill


def test_sharpe_known_series() -> None:
    r = np.array([0.01, -0.01, 0.02, 0.0])
    expected = r.mean() / r.std(ddof=1) * math.sqrt(252)
    assert sharpe_ratio(r) == pytest.approx(expected)
    assert sharpe_ratio(r, rf=0.0252) == pytest.approx(
        (r - 0.0001).mean() / r.std(ddof=1) * math.sqrt(252)
    )
    assert math.isnan(sharpe_ratio(np.array([0.01])))
    assert math.isnan(sharpe_ratio(np.zeros(5)))


def test_sortino_known_series() -> None:
    r = np.array([0.02, -0.01, 0.03, -0.02])
    dd = math.sqrt(np.mean(np.minimum(r, 0) ** 2))
    assert sortino_ratio(r) == pytest.approx(r.mean() / dd * math.sqrt(252))
    assert math.isnan(sortino_ratio(np.array([0.01, 0.02])))
    assert math.isnan(sortino_ratio(np.array([0.01])))


def test_drawdown_known_series() -> None:
    eq = pd.Series([100, 120, 90, 95, 130, 117])
    assert max_drawdown(eq) == pytest.approx(-0.25)
    assert drawdown_series(eq).iloc[-1] == pytest.approx(-0.1)
    assert max_drawdown_duration(eq) == 2
    assert math.isnan(max_drawdown(pd.Series([], dtype=float)))


def test_cagr() -> None:
    eq = pd.Series(np.linspace(100, 121, 505))  # 2 years of bars
    assert cagr(eq) == pytest.approx(0.1)
    assert math.isnan(cagr(pd.Series([100.0])))
    assert math.isnan(cagr(pd.Series([100.0, -5.0])))


def curve(eq: list[float], traded: list[float] | None = None) -> pd.DataFrame:
    n = len(eq)
    return pd.DataFrame(
        {
            "equity": eq,
            "cash": 0.0,
            "gross_exposure": [1.0] * n,
            "net_exposure": 0.0,
            "n_positions": 1,
            "traded_notional": traded or [0.0] * n,
            "costs": 1.0,
        },
        index=pd.bdate_range("2021-01-01", periods=n),
    )


def test_turnover_and_compute_metrics() -> None:
    c = curve([100.0, 100.0, 100.0, 100.0], [0, 200, 0, 0])
    assert annual_turnover(c) == pytest.approx(2.0 / 4 * 252 / 2)
    assert math.isnan(annual_turnover(c.iloc[:0]))
    trades = pd.DataFrame({"pnl": [1.0, -2.0, 3.0], "holding_bars": [1, 2, 3]})
    m = compute_metrics(curve([100, 110, 99, 120]), trades)
    assert m["total_return"] == pytest.approx(0.2)
    assert m["max_drawdown"] == pytest.approx(-0.1)
    assert m["n_trades"] == 3 and m["win_rate"] == pytest.approx(2 / 3)
    assert m["total_costs"] == 4 and m["exposure_time"] == 1.0
    assert m["calmar"] == pytest.approx(m["cagr"] / 0.1)
    flat = compute_metrics(curve([100, 100, 100]), trades.iloc[:0])
    assert math.isnan(flat["calmar"]) and math.isnan(flat["win_rate"])


def test_psr_dsr_and_expected_max() -> None:
    rng = np.random.default_rng(1)
    good = 0.001 + 0.01 * rng.standard_normal(1000)
    psr = probabilistic_sharpe_ratio(good)
    assert 0.5 < psr < 1
    assert probabilistic_sharpe_ratio(-good) < 0.5
    assert math.isnan(probabilistic_sharpe_ratio(np.array([0.1, 0.2])))
    assert math.isnan(probabilistic_sharpe_ratio(np.zeros(10)))
    assert expected_max_sharpe(1, 0.01) == 0
    e10, e100 = expected_max_sharpe(10, 0.0004), expected_max_sharpe(100, 0.0004)
    assert 0 < e10 < e100  # more trials -> higher bar
    trial_srs = 0.02 * rng.standard_normal(100)
    dsr = deflated_sharpe_ratio(good, 100, trial_srs)
    assert dsr < psr
    assert deflated_sharpe_ratio(good, 1, np.array([0.1])) == pytest.approx(psr)


def test_bootstrap_ci_contains_point_estimate_and_is_seeded() -> None:
    rng = np.random.default_rng(3)
    r = 0.0005 + 0.01 * rng.standard_normal(750)
    lo, hi = bootstrap_sharpe_ci(r, n_boot=500, seed=11)
    assert lo < sharpe_ratio(r) < hi
    assert (lo, hi) == bootstrap_sharpe_ci(r, n_boot=500, seed=11)
    assert all(math.isnan(x) for x in bootstrap_sharpe_ci(np.ones(5)))


def test_round_trips_fifo_long_short_and_roll_costs() -> None:
    fills = [
        fill("X", Side.BUY, 10, 100, ts="2021-01-04", fill_id=1, cost=2),
        fill("X", Side.BUY, 10, 110, ts="2021-01-05", fill_id=2, cost=2),
        fill("X", Side.SELL, 15, 120, ts="2021-01-06", fill_id=3, cost=3),
        fill("X", Side.SELL, 10, 100, ts="2021-01-07", fill_id=4, cost=1),  # close 5, short 5
        fill(
            "X", Side.SELL, 0, 100, ts="2021-01-08", fill_id=5, cost=5, is_roll=True, order_id=None
        ),
        fill("X", Side.BUY, 5, 90, ts="2021-01-11", fill_id=6, cost=1),
    ]
    bar_of = {
        pd.Timestamp(d): i
        for i, d in enumerate(
            ["2021-01-04", "2021-01-05", "2021-01-06", "2021-01-07", "2021-01-08", "2021-01-11"]
        )
    }
    t = round_trips(fills, bar_of)
    assert list(t["direction"]) == ["LONG", "LONG", "LONG", "SHORT"]
    assert list(t["quantity"]) == [10, 5, 5, 5]
    first = t.iloc[0]
    assert first.pnl == pytest.approx(10 * 20 - 10 * (0.2 + 0.2))
    assert first.holding_bars == 2
    short = t.iloc[3]
    # short 5 @100 covered @90; entry cost/unit 0.1, +5 roll cost over 5 units, exit 0.2
    assert short.pnl == pytest.approx(5 * 10 - 5 * (0.1 + 1.0 + 0.2))
    assert round_trips([], {}).empty


def test_alpha_pool_correlation_and_marginal_contribution() -> None:
    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2020-01-01", periods=500)
    a = pd.Series(0.0005 + 0.01 * rng.standard_normal(500), index=idx)
    b = pd.Series(0.0005 + 0.01 * rng.standard_normal(500), index=idx)
    pool = AlphaPool()
    pool.add("a", a)
    res_dup = pool.evaluate("a_copy", a * 2)
    assert res_dup["correlations"]["a"] == pytest.approx(1.0)
    assert res_dup["max_abs_corr"] == pytest.approx(1.0)
    res = pool.evaluate("b", b)
    assert abs(res["correlations"]["a"]) < 0.2
    assert res["marginal_sharpe"] == pytest.approx(
        res["pool_sharpe_with"] - res["pool_sharpe_without"]
    )
    pool.add("b", b)
    assert pool.correlation_matrix().shape == (2, 2)
    short = pool.evaluate("tiny", a.iloc[:10])
    assert math.isnan(short["correlations"]["a"])
    empty = AlphaPool()
    assert empty.frame().empty
    assert "marginal_sharpe" not in empty.evaluate("x", a)


def test_expected_max_sharpe_matches_monte_carlo() -> None:
    """E[max of N iid N(0, V)] from the closed form vs simulation (within 3%)."""
    rng = np.random.default_rng(42)
    for n, var in [(10, 0.01), (100, 0.0004), (1000, 0.0025)]:
        sims = rng.normal(0, math.sqrt(var), size=(20_000, n)).max(axis=1).mean()
        assert expected_max_sharpe(n, var) == pytest.approx(sims, rel=0.03)


def test_psr_is_calibrated_under_the_null() -> None:
    """With true Sharpe 0 and iid normal returns, PSR(SR>0) ~ Uniform(0,1):
    P(PSR > 0.95) should be ~5%."""
    rng = np.random.default_rng(7)
    psrs = np.array([probabilistic_sharpe_ratio(rng.normal(0, 0.01, 500)) for _ in range(3000)])
    assert np.mean(psrs > 0.95) == pytest.approx(0.05, abs=0.015)
    assert np.mean(psrs < 0.5) == pytest.approx(0.5, abs=0.04)


def test_psr_reference_value() -> None:
    """Hand-computed PSR for a symmetric two-point series (skew 0, kurtosis 1)."""
    r = np.array([0.02, -0.01] * 50)  # n=100, mean 0.005, std(ddof=1) ~0.015076
    sr = r.mean() / r.std(ddof=1)
    se = math.sqrt((1 - 0 * sr + (1 - 1) / 4 * sr**2) / 99)
    expected = 0.5 * (1 + math.erf(sr / se / math.sqrt(2)))
    assert probabilistic_sharpe_ratio(r) == pytest.approx(expected, rel=1e-9)
