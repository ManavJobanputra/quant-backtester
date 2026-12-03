"""Performance metrics computed from an equity curve.

Conventions: daily bars, 252 sessions per year, simple returns, risk-free rate 0
unless given (Sharpe is then an excess-over-cash Sharpe only if ``rf`` is set).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

PERIODS_PER_YEAR = 252


def returns_from_equity(equity: pd.Series) -> pd.Series:
    r = equity.pct_change().dropna()
    return r.replace([np.inf, -np.inf], np.nan).dropna()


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
    curve: pd.DataFrame, trades: pd.DataFrame | None = None, rf: float = 0.0
) -> dict[str, Any]:
    eq = curve["equity"]
    r = returns_from_equity(eq)
    out: dict[str, Any] = {
        "start": str(eq.index[0].date()) if len(eq) else None,
        "end": str(eq.index[-1].date()) if len(eq) else None,
        "bars": len(eq),
        "initial_equity": float(eq.iloc[0]) if len(eq) else float("nan"),
        "final_equity": float(eq.iloc[-1]) if len(eq) else float("nan"),
        "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1) if len(eq) else float("nan"),
        "cagr": cagr(eq),
        "ann_vol": float(r.std(ddof=1) * math.sqrt(PERIODS_PER_YEAR))
        if len(r) > 1
        else float("nan"),
        "sharpe": sharpe_ratio(r, rf),
        "sortino": sortino_ratio(r, rf),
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
