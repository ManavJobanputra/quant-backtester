"""Risk-free rate series: annual yields -> daily simple returns.

The store keeps a *daily risk-free return* series per name (``processed/rates/<name>.parquet``,
one column ``rf_daily``, index = observation date). For a monthly source the observation date
is the first of the month and the value applies to every session of that month (the engine
and metrics carry the last observation forward). Conversion from an annualised yield ``y``
(in percent) uses ``(1 + y/100) ** (1/252) - 1``, i.e. the yield is treated as an effective
annual rate earned over 252 sessions. See ``docs/STATISTICS.md`` → "Risk-free rate".
"""

from __future__ import annotations

import pandas as pd

PERIODS_PER_YEAR = 252


def daily_from_annual_pct(yield_pct: pd.Series, periods: int = PERIODS_PER_YEAR) -> pd.Series:
    """Annual yield in percent -> per-session simple return, same index, NaNs dropped."""
    y = pd.to_numeric(yield_pct, errors="coerce").dropna().astype(float)
    out = (1.0 + y / 100.0) ** (1.0 / periods) - 1.0
    out.index = pd.DatetimeIndex(out.index)
    out.name = "rf_daily"
    return out.sort_index()


def annual_from_daily(rf_daily: pd.Series, periods: int = PERIODS_PER_YEAR) -> pd.Series:
    """Inverse of :func:`daily_from_annual_pct` (as a fraction, not percent)."""
    return (1.0 + rf_daily) ** periods - 1.0
