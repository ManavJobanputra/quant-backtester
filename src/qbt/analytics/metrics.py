"""Performance metrics computed from an equity curve.

Conventions: daily bars, 252 sessions per year, simple returns.

Risk-free rate: ``compute_metrics`` takes ``rf`` as either a constant *annual* rate or a
*daily* return series indexed by session (``qbt.data.rates``). ``sharpe``, ``sortino``
and everything derived from them are then computed on excess returns ``r_t - rf_t``;
``sharpe_rf0`` keeps the zero-rate figure so the effect of the risk-free rate is visible.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

PERIODS_PER_YEAR = 252

#: A risk-free input: constant annual rate (e.g. ``0.065``) or a daily return series.
RiskFree = float | pd.Series


def returns_from_equity(equity: pd.Series) -> pd.Series:
    r = equity.pct_change().dropna()
    return r.replace([np.inf, -np.inf], np.nan).dropna()


def rf_daily_for(index: pd.Index, rf: RiskFree, periods: int = PERIODS_PER_YEAR) -> pd.Series:
    """Daily risk-free return on each date of ``index``.

    A constant annual rate becomes ``(1 + rf) ** (1 / periods) - 1`` per session. A series
    is aligned to ``index`` by carrying the last known value forward (dates before the
    first observation take the first value).
    """
    idx = pd.DatetimeIndex(index)
    if isinstance(rf, pd.Series):
        s = rf.sort_index()
        s.index = pd.DatetimeIndex(s.index)
        out = s.reindex(s.index.union(idx)).ffill().bfill().reindex(idx)
        return out.astype(float)
    daily = (1.0 + float(rf)) ** (1.0 / periods) - 1.0
    return pd.Series(daily, index=idx, dtype=float)


def excess_returns(returns: pd.Series, rf: RiskFree) -> pd.Series:
    """``returns - rf`` on the same dates (``rf`` as in :func:`rf_daily_for`)."""
    if isinstance(rf, int | float) and rf == 0:
        return returns
    return returns - rf_daily_for(returns.index, rf)


def sharpe_ratio(
    returns: pd.Series | np.ndarray, rf: float = 0.0, periods: int = PERIODS_PER_YEAR
) -> float:
    r = np.asarray(returns, dtype=float) - rf / periods
    if len(r) < 2:
        return float("nan")
    sd = r.std(ddof=1)
    if sd == 0 or not np.isfinite(sd):
        return float("nan")
    return float(r.mean() / sd * math.sqrt(periods))


def sortino_ratio(
    returns: pd.Series | np.ndarray, rf: float = 0.0, periods: int = PERIODS_PER_YEAR
) -> float:
    r = np.asarray(returns, dtype=float) - rf / periods
    if len(r) < 2:
        return float("nan")
    downside = np.minimum(r, 0.0)
    dd = math.sqrt(float(np.mean(downside**2)))
    if dd == 0:
        return float("nan")
    return float(r.mean() / dd * math.sqrt(periods))


def drawdown_series(equity: pd.Series) -> pd.Series:
    peak = equity.cummax()
    return equity / peak - 1.0


def max_drawdown(equity: pd.Series) -> float:
    if len(equity) == 0:
        return float("nan")
    return float(drawdown_series(equity).min())


def max_drawdown_duration(equity: pd.Series) -> int:
    """Longest stretch (in bars) spent below a previous peak."""
    under = (drawdown_series(equity) < 0).to_numpy()
    best = cur = 0
    for u in under:
        cur = cur + 1 if u else 0
        best = max(best, cur)
    return best


def cagr(equity: pd.Series, periods: int = PERIODS_PER_YEAR) -> float:
    if len(equity) < 2 or equity.iloc[0] <= 0:
        return float("nan")
    years = (len(equity) - 1) / periods
    if years <= 0 or equity.iloc[-1] <= 0:
        return float("nan")
    return float((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1)


def annual_turnover(curve: pd.DataFrame, periods: int = PERIODS_PER_YEAR) -> float:
    """Average one-way traded notional per year as a multiple of average equity."""
    if len(curve) == 0:
        return float("nan")
    daily = (curve["traded_notional"] / curve["equity"].shift(1).fillna(curve["equity"])).fillna(0)
    return float(daily.mean() * periods / 2.0)


def compute_metrics(
    curve: pd.DataFrame, trades: pd.DataFrame | None = None, rf: RiskFree = 0.0
) -> dict[str, Any]:
    eq = curve["equity"]
    r_raw = returns_from_equity(eq)
    r = excess_returns(r_raw, rf)
    rf_d = rf_daily_for(r_raw.index, rf) if len(r_raw) else pd.Series(dtype=float)
    out: dict[str, Any] = {
        "start": str(eq.index[0].date()) if len(eq) else None,
        "end": str(eq.index[-1].date()) if len(eq) else None,
        "bars": len(eq),
        "initial_equity": float(eq.iloc[0]) if len(eq) else float("nan"),
        "final_equity": float(eq.iloc[-1]) if len(eq) else float("nan"),
        "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1) if len(eq) else float("nan"),
        "cagr": cagr(eq),
        "ann_vol": float(r_raw.std(ddof=1) * math.sqrt(PERIODS_PER_YEAR))
        if len(r_raw) > 1
        else float("nan"),
        "sharpe": sharpe_ratio(r),
        "sharpe_rf0": sharpe_ratio(r_raw),
        "sortino": sortino_ratio(r),
        "rf_annual_mean": float((1 + rf_d.mean()) ** PERIODS_PER_YEAR - 1)
        if len(rf_d)
        else float("nan"),
        "max_drawdown": max_drawdown(eq),
        "max_drawdown_bars": max_drawdown_duration(eq),
        "annual_turnover": annual_turnover(curve),
        "total_costs": float(curve["costs"].sum()),
        "exposure_time": float((curve["gross_exposure"] > 0).mean()),
        "avg_gross_leverage": float((curve["gross_exposure"] / eq).mean()),
        "skew": float(np.asarray(r.skew())) if len(r) > 2 else float("nan"),
        "kurtosis": float(np.asarray(r.kurt())) + 3.0 if len(r) > 3 else float("nan"),
    }
    out["calmar"] = (
        out["cagr"] / abs(out["max_drawdown"])
        if out["max_drawdown"] and np.isfinite(out["max_drawdown"]) and out["max_drawdown"] < 0
        else float("nan")
    )
    if trades is not None:
        n = len(trades)
        out["n_trades"] = n
        out["win_rate"] = float((trades["pnl"] > 0).mean()) if n else float("nan")
        out["avg_trade_pnl"] = float(trades["pnl"].mean()) if n else float("nan")
        out["avg_holding_bars"] = float(trades["holding_bars"].mean()) if n else float("nan")
    return out
