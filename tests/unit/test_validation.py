import numpy as np
import pandas as pd
import pytest

from qbt.data.validation import (
    DataValidationError,
    clean_ohlcv,
    nse_calendar_from_reference,
    validate_ohlcv,
)


def good(n: int = 5) -> pd.DataFrame:
    idx = pd.bdate_range("2021-01-04", periods=n)
    c = np.linspace(100, 104, n)
    return pd.DataFrame(
        {"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1000.0}, index=idx
    )


def test_clean_data_has_no_issues() -> None:
    rep = validate_ohlcv(good(), "X", calendar=good().index)
    assert rep.ok and rep.issues == [] and rep.rows == 5


def test_duplicates() -> None:
    df = pd.concat([good(), good().iloc[[2]]])
    rep = validate_ohlcv(df.sort_index(), "X")
    assert rep.count("duplicate_timestamp") == 1 and not rep.ok


def test_non_monotonic() -> None:
    df = good().iloc[[0, 2, 1, 3, 4]]
    rep = validate_ohlcv(df, "X")
    assert rep.count("non_monotonic") == 1


@pytest.mark.parametrize("val", [0.0, -5.0])
def test_non_positive_price(val: float) -> None:
    df = good()
    df.iloc[2, df.columns.get_loc("low")] = val
    rep = validate_ohlcv(df, "X")
    assert rep.count("non_positive_price") == 1


def test_nan_price() -> None:
    df = good()
    df.iloc[1, 0] = np.nan
    assert validate_ohlcv(df).count("nan_price") == 1


def test_ohlc_inconsistent() -> None:
    df = good()
    df.iloc[3, df.columns.get_loc("high")] = df.iloc[3]["close"] - 2
    assert validate_ohlcv(df).count("ohlc_inconsistent") == 1


def test_negative_volume() -> None:
    df = good()
    df.iloc[0, df.columns.get_loc("volume")] = -1
    assert validate_ohlcv(df).count("negative_volume") == 1


def test_outlier_is_soft() -> None:
    df = good()
    df.iloc[3, :4] = [300, 301, 299, 300]
    rep = validate_ohlcv(df, max_abs_log_return=0.4)
    assert rep.count("outlier_return") == 2 and rep.ok  # jump up and back down


def test_missing_and_extra_sessions_vs_calendar() -> None:
    df = good(5).drop(good(5).index[2])
    sat = pd.Timestamp("2021-01-09")
    df.loc[sat] = df.iloc[-1]
    df = df.sort_index()
    cal = good(6).index  # Mon 4th .. Mon 11th
    rep = validate_ohlcv(df, "X", calendar=cal)
    assert rep.count("missing_session") == 1
    assert rep.count("extra_session") == 1
    assert rep.ok
    assert rep.summary() == {"missing_session": 1, "extra_session": 1}


def test_clean_drops_hard_failures_and_strict_raises() -> None:
    df = good()
    df.iloc[1, df.columns.get_loc("close")] = -1
    df = pd.concat([df, df.iloc[[3]]]).sort_index()
    out, rep = clean_ohlcv(df, "X")
    assert len(out) == 4 and out.index.is_monotonic_increasing and not out.index.duplicated().any()
    with pytest.raises(DataValidationError) as e:
        clean_ohlcv(df, "X", strict=True)
    assert e.value.report.symbol == "X"


def test_issue_hard_flag_and_calendar_helper() -> None:
    rep = validate_ohlcv(pd.concat([good(), good().iloc[[0]]]).sort_index())
    assert all(i.hard for i in rep.issues)
    cal = nse_calendar_from_reference(good())
    assert len(cal) == 5 and cal.is_monotonic_increasing
