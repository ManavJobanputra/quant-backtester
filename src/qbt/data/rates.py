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


#: Months where the OECD/FRED India 3-month series is clearly wrong: 5.80 and 5.51 while
#: the neighbouring months and the 91-day T-bill cut-offs were ~7.2-7.3%. They are replaced
#: by linear interpolation between the neighbouring months (documented, tested).
KNOWN_BAD_MONTHS = ("2016-01-01", "2016-02-01")


def prepare_monthly_rf(
    monthly_pct: pd.Series,
    *,
    bad_months: tuple[str, ...] = KNOWN_BAD_MONTHS,
    lag_months: int = 1,
) -> tuple[pd.Series, dict[str, float]]:
    """Monthly annual yield (percent) -> daily risk-free return series, plus overrides used.

    * ``bad_months`` are replaced by time interpolation of their neighbours.
    * The value for month ``m`` is applied from the first day of month ``m + lag_months``:
      a monthly average is only known after the month ends, so with the default lag every
      rate used on a date was already published on that date.
    """
    s = pd.to_numeric(monthly_pct, errors="coerce").astype(float).sort_index()
    s.index = pd.DatetimeIndex(s.index)
    overrides: dict[str, float] = {}
    bad = pd.DatetimeIndex([pd.Timestamp(m) for m in bad_months]).intersection(s.index)
    if len(bad):
        fixed = s.copy()
        fixed.loc[bad] = float("nan")
        fixed = fixed.interpolate(method="time", limit_area="inside")
        for m in bad:
            overrides[str(m.date())] = float(fixed.loc[m])
        s = fixed.dropna()
    if lag_months:
        s.index = s.index + pd.DateOffset(months=lag_months)
    return daily_from_annual_pct(s), overrides
