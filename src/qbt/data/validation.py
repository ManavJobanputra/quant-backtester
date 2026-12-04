"""OHLCV data validation.

Each rule returns a list of :class:`Issue`. :func:`validate_ohlcv` runs all of them;
:func:`clean_ohlcv` drops rows that fail *hard* rules and keeps soft findings as flags.

Rules
-----
``duplicate_timestamp``   (hard)  same timestamp twice
``non_monotonic``         (hard)  timestamps not strictly increasing
``non_positive_price``    (hard)  any of OHLC <= 0
``nan_price``             (hard)  any of OHLC is NaN
``ohlc_inconsistent``     (hard)  high < max(open, close) or low > min(open, close) or low > high
``negative_volume``       (hard)  volume < 0
``scale_glitch``          (hard)  a run of <= 5 bars at a different price scale (jump of > 5x
                                  that reverses), e.g. NIFTYBEES.NS on 2019-12-19/20 printed
                                  at 1/10 of the surrounding prices around a unit split
``stale_no_trade``        (hard)  volume == 0 and open == high == low == close: no trade printed.
                                  Yahoo fills exchange holidays and missing days with such
                                  flat bars (e.g. 2026-01-15, a holiday; 2025-03-18, a normal
                                  session missing from the source). They are not prices.
``missing_session``       (soft)  calendar session with no bar
``extra_session``         (soft)  bar on a non-session day (weekend/holiday)
``outlier_return``        (soft)  |log return| above ``max_abs_log_return``
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

HARD_RULES = frozenset(
    {
        "duplicate_timestamp",
        "non_monotonic",
        "non_positive_price",
        "nan_price",
        "ohlc_inconsistent",
        "negative_volume",
        "stale_no_trade",
        "scale_glitch",
    }
)


def _scale_glitch(df: pd.DataFrame, factor: float = 5.0, max_run: int = 5) -> np.ndarray:
    """Rows inside a short run whose close sits ``> factor``x away from the closes just
    before and just after the run (which agree with each other within 50%)."""
    c = df["close"].astype(float).to_numpy() if "close" in df.columns else np.array([])
    out = np.zeros(len(c), dtype=bool)
    lim = np.log(factor)
    with np.errstate(divide="ignore", invalid="ignore"):
        lc = np.log(c)
    i = 1
    while i < len(c):
        if np.isfinite(lc[i]) and np.isfinite(lc[i - 1]) and abs(lc[i] - lc[i - 1]) > lim:
            for k in range(i + 1, min(i + 1 + max_run, len(c))):
                back = abs(lc[k] - lc[k - 1]) > lim
                if back and abs(lc[k] - lc[i - 1]) < np.log(1.5):
                    out[i:k] = True
                    i = k
                    break
        i += 1
    return out


def _stale_no_trade(df: pd.DataFrame) -> np.ndarray:
    if "volume" not in df.columns or df.empty:
        return np.zeros(len(df), dtype=bool)
    o, h, lo, c = (df[k].astype(float).to_numpy() for k in ("open", "high", "low", "close"))
    v = df["volume"].astype(float).to_numpy()
    with np.errstate(invalid="ignore"):
        out: np.ndarray = (v == 0) & (o == h) & (h == lo) & (lo == c)
    return out


@dataclass(frozen=True, slots=True)
class Issue:
    rule: str
    symbol: str
    timestamp: pd.Timestamp | None
    detail: str

    @property
    def hard(self) -> bool:
        return self.rule in HARD_RULES


@dataclass
class ValidationReport:
    symbol: str
    rows: int
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.hard for i in self.issues)

    def count(self, rule: str) -> int:
        return sum(1 for i in self.issues if i.rule == rule)

    def summary(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for i in self.issues:
            out[i.rule] = out.get(i.rule, 0) + 1
        return out


class DataValidationError(ValueError):
    def __init__(self, report: ValidationReport) -> None:
        super().__init__(f"{report.symbol}: {report.summary()}")
        self.report = report


def _ts(x: object) -> pd.Timestamp:
    return pd.Timestamp(str(x))


def validate_ohlcv(
    df: pd.DataFrame,
    symbol: str = "?",
    *,
    calendar: pd.DatetimeIndex | None = None,
    max_abs_log_return: float = 0.4,
) -> ValidationReport:
    rep = ValidationReport(symbol=symbol, rows=len(df))
    idx = pd.DatetimeIndex(df.index)
    issues = rep.issues

    for ts in idx[idx.duplicated()]:
        issues.append(Issue("duplicate_timestamp", symbol, _ts(ts), "duplicate row"))
    diffs = np.diff(idx.asi8) if len(idx) > 1 else np.array([], dtype=np.int64)
    for k in np.nonzero(diffs < 0)[0]:
        issues.append(
            Issue("non_monotonic", symbol, _ts(idx[int(k) + 1]), f"after {idx[int(k)].date()}")
        )

    ohlc = df[["open", "high", "low", "close"]].astype(float)
    nan_rows = ohlc.isna().any(axis=1)
    for ts in idx[nan_rows.to_numpy()]:
        issues.append(Issue("nan_price", symbol, _ts(ts), "NaN in OHLC"))
    nonpos = (ohlc <= 0).any(axis=1) & ~nan_rows
    for ts in idx[nonpos.to_numpy()]:
        issues.append(Issue("non_positive_price", symbol, _ts(ts), "price <= 0"))

    o, h, lo, c = (ohlc[k].to_numpy() for k in ("open", "high", "low", "close"))
    with np.errstate(invalid="ignore"):
        bad = (h < np.maximum(o, c) - 1e-9) | (lo > np.minimum(o, c) + 1e-9) | (lo > h + 1e-9)
    bad &= ~nan_rows.to_numpy()
    for ts in idx[bad]:
        issues.append(Issue("ohlc_inconsistent", symbol, _ts(ts), "high/low do not bracket o/c"))

    if "volume" in df.columns:
        for ts in idx[(df["volume"].astype(float) < 0).to_numpy()]:
            issues.append(Issue("negative_volume", symbol, _ts(ts), "volume < 0"))
        for ts in idx[_scale_glitch(df)]:
            issues.append(Issue("scale_glitch", symbol, _ts(ts), "price at a different scale"))
        for ts in idx[_stale_no_trade(df)]:
            issues.append(Issue("stale_no_trade", symbol, _ts(ts), "flat bar with zero volume"))

    if len(df) > 1:
        with np.errstate(divide="ignore", invalid="ignore"):
            lr = np.abs(np.diff(np.log(c)))
        for k in np.nonzero(lr > max_abs_log_return)[0]:
            issues.append(
                Issue("outlier_return", symbol, _ts(idx[int(k) + 1]), f"|log ret|={lr[k]:.3f}")
            )

    if calendar is not None and len(idx):
        cal = pd.DatetimeIndex(calendar)
        cal = cal[(cal >= idx.min()) & (cal <= idx.max())]
        have = set(idx)
        for ts in cal:
            if ts not in have:
                issues.append(Issue("missing_session", symbol, _ts(ts), "no bar on session"))
        cal_set = set(cal)
        for ts in idx.unique():
            if ts not in cal_set:
                issues.append(Issue("extra_session", symbol, _ts(ts), "bar on non-session day"))
    return rep


def clean_ohlcv(
    df: pd.DataFrame,
    symbol: str = "?",
    *,
    calendar: pd.DatetimeIndex | None = None,
    max_abs_log_return: float = 0.4,
    strict: bool = False,
) -> tuple[pd.DataFrame, ValidationReport]:
    """Sort, de-duplicate (keep first) and drop rows failing hard rules.

    With ``strict=True`` any hard issue raises :class:`DataValidationError` instead.
    Soft issues (missing sessions, outliers) are reported, never silently "fixed".
    """
    rep = validate_ohlcv(df, symbol, calendar=calendar, max_abs_log_return=max_abs_log_return)
    if strict and not rep.ok:
        raise DataValidationError(rep)
    out = df[~pd.DatetimeIndex(df.index).duplicated(keep="first")].sort_index()
    ohlc = out[["open", "high", "low", "close"]].astype(float)
    o, h, lo, c = (ohlc[k] for k in ("open", "high", "low", "close"))
    good = ohlc.notna().all(axis=1) & (ohlc > 0).all(axis=1)
    good &= (h >= np.maximum(o, c) - 1e-9) & (lo <= np.minimum(o, c) + 1e-9)
    if "volume" in out.columns:
        good &= ~(out["volume"].astype(float) < 0)
        good &= ~_stale_no_trade(out)
    good &= ~_scale_glitch(out)
    return out[good], rep


def nse_calendar_from_reference(reference: pd.DataFrame) -> pd.DatetimeIndex:
    """NSE sessions approximated by the bars of a reference index (e.g. ``^NSEI``).

    NSE does not publish a machine-readable historical holiday file that is stable
    to fetch; the NIFTY 50 index trades on every NSE equity session, so its
    timestamps are a practical session calendar. Known caveat: special sessions
    (e.g. Muhurat trading) appear as sessions.
    """
    return pd.DatetimeIndex(reference.index).normalize().unique().sort_values()
