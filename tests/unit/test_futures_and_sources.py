"""Bhavcopy parsing, continuous futures and the cached network sources (network mocked)."""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qbt.data.futures import (
    FO_COLUMNS,
    build_continuous,
    parse_fo_bhavcopy_legacy,
    parse_fo_bhavcopy_udiff,
)
from qbt.data.sources import NSEFOBhavcopySource, YFinanceSource, retry

LEGACY = """INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP,
FUTIDX,BANKNIFTY,30-Jan-2020,0,XX,32445.5,32489.05,32060.2,32161.2,32161.2,160946,1037139.75,1249180,-43200,03-JAN-2020,
FUTIDX,NIFTY,30-Jan-2020,0,XX,12250,12290,12180,12230,12230,100,1,2,3,03-JAN-2020,
FUTSTK,RELIANCE,30-Jan-2020,0,XX,1,1,1,1,1,1,1,1,1,03-JAN-2020,
OPTIDX,NIFTY,30-Jan-2020,12000,CE,1,1,1,1,1,1,1,1,1,03-JAN-2020,
"""


def udiff_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "TradDt": ["2025-11-27"] * 3,
            "FinInstrmTp": ["IDF", "IDO", "IDF"],
            "TckrSymb": ["NIFTY", "NIFTY", "FINNIFTY"],
            "XpryDt": ["2025-12-30"] * 3,
            "OpnPric": [26000.0, 1, 1],
            "HghPric": [26100.0, 1, 1],
            "LwPric": [25900.0, 1, 1],
            "ClsPric": [26050.0, 1, 1],
            "SttlmPric": [26050.0, 1, 1],
            "TtlTradgVol": [1234.0, 1, 1],
            "OpnIntrst": [99.0, 1, 1],
            "NewBrdLotQty": [75.0, 75, 65],
        }
    )


def test_parse_legacy(tmp_path: Path) -> None:
    p = tmp_path / "fo.csv"
    p.write_text(LEGACY)
    df = parse_fo_bhavcopy_legacy(pd.read_csv(p), ["NIFTY", "BANKNIFTY"])
    assert list(df.columns) == FO_COLUMNS and len(df) == 2
    bn = df[df.symbol == "BANKNIFTY"].iloc[0]
    assert bn.close == 32161.2 and bn.expiry == pd.Timestamp("2020-01-30")
    assert bn.trade_date == pd.Timestamp("2020-01-03") and np.isnan(bn.lot_size)


def test_parse_udiff() -> None:
    df = parse_fo_bhavcopy_udiff(udiff_frame(), ["NIFTY", "BANKNIFTY"])
    assert len(df) == 1 and df.iloc[0].lot_size == 75 and df.iloc[0].contracts == 1234


def contracts_fixture() -> pd.DataFrame:
    """SYNTHETIC two-contract chain: Jan expiry 2021-01-28 (Thu), Feb 2021-02-25."""
    days = pd.bdate_range("2021-01-20", "2021-02-05")
    rows = []
    for d in days:
        if d <= pd.Timestamp("2021-01-28"):
            rows.append((d, "2021-01-28", 100.0 + (d - days[0]).days))
        rows.append((d, "2021-02-25", 110.0 + (d - days[0]).days))
    return pd.DataFrame(
        [
            {
                "trade_date": d,
                "symbol": "NIFTY",
                "expiry": pd.Timestamp(e),
                "open": c,
                "high": c + 1,
                "low": c - 1,
                "close": c,
                "settle": c,
                "contracts": 10.0,
                "open_interest": 1.0,
                "lot_size": np.nan,
            }
            for d, e, c in rows
        ]
    )


def test_build_continuous_rolls_before_expiry_and_forward_adjusts() -> None:
    cont = build_continuous(contracts_fixture(), "NIFTY")  # default: roll at < 3 weekdays left
    roll_days = cont.index[cont["roll"] == 1]
    # 2021-01-26 (Tue) has 2 weekdays left to the 28th (< 3) -> roll two weekdays before expiry
    assert list(roll_days) == [pd.Timestamp("2021-01-26")]
    assert (cont.loc[:"2021-01-25", "expiry"] == pd.Timestamp("2021-01-28")).all()
    assert (cont.loc["2021-01-26":, "expiry"] == pd.Timestamp("2021-02-25")).all()
    # execution prices are the traded prices of the active contract
    assert cont.loc["2021-01-25", "close_unadj"] == 105.0  # Jan contract, 5 days after the 20th
    assert cont.loc["2021-01-26", "close_unadj"] == 116.0  # Feb contract
    # on the roll day the old contract's open is kept so the position can be closed there
    assert cont.loc["2021-01-26", "roll_from_open"] == 106.0
    assert np.isnan(cont.loc["2021-01-25", "roll_from_open"])
    # forward adjustment: levels before the roll are traded prices (no future information)
    assert cont.loc["2021-01-20", "close"] == 100.0
    k = 105.0 / 115.0  # old/new closes on 2021-01-25, known at that close
    assert cont.loc["2021-01-26", "close"] == pytest.approx(116 * k)
    # returns of the held contract are preserved across the roll
    r_adj = cont.loc["2021-01-26", "close"] / cont.loc["2021-01-25", "close"]
    assert r_adj == pytest.approx(116 / 115)
    assert cont.loc["2021-02-05", "adj_factor"] == pytest.approx(k)
    # a tighter roll rule rolls one day later
    late = build_continuous(contracts_fixture(), "NIFTY", roll_days_before_expiry=2)
    assert list(late.index[late["roll"] == 1]) == [pd.Timestamp("2021-01-27")]
    with pytest.raises(ValueError):
        build_continuous(contracts_fixture(), "BANKNIFTY")


def test_continuous_prefix_is_independent_of_future_contract_data() -> None:
    """Changing prices after a cutoff (incl. the next roll's ratio) must not change the past."""
    base = contracts_fixture()
    cut = pd.Timestamp("2021-01-22")
    bumped = base.copy()
    later = bumped["trade_date"] > cut
    bumped.loc[later, ["open", "high", "low", "close"]] *= 1.37
    a = build_continuous(base, "NIFTY").loc[:cut]
    b = build_continuous(bumped, "NIFTY").loc[:cut]
    pd.testing.assert_frame_equal(a, b)


def test_roll_from_open_falls_back_to_last_close_when_old_contract_missing() -> None:
    c = contracts_fixture()
    drop = (c["trade_date"] == pd.Timestamp("2021-01-26")) & (
        c["expiry"] == pd.Timestamp("2021-01-28")
    )
    cont = build_continuous(c[~drop], "NIFTY")
    assert cont.loc["2021-01-26", "roll_from_open"] == 105.0  # Jan close on the 25th


def test_retry_backoff_then_success_and_failure() -> None:
    calls, waits = [], []

    def flaky() -> int:
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("boom")
        return 42

    assert retry(flaky, attempts=4, base_delay=1, sleep=waits.append) == 42
    assert waits == [1, 2]
    with pytest.raises(ConnectionError):
        retry(lambda: (_ for _ in ()).throw(ConnectionError("x")), attempts=2, sleep=waits.append)


def test_yfinance_source_caches(tmp_path: Path) -> None:
    calls = []

    def fake(symbol: str, start: str, end: str) -> pd.DataFrame:
        calls.append(symbol)
        idx = pd.DatetimeIndex(["2021-01-04", "2021-01-05"], tz="Asia/Kolkata")
        return pd.DataFrame(
            {
                "Open": [1.0, 2],
                "High": [1.0, 2],
                "Low": [1.0, 2],
                "Close": [1.0, 2],
                "Volume": [10, 20],
            },
            index=idx,
        )

    src = YFinanceSource(tmp_path, downloader=fake, polite_delay=0, sleep=lambda s: None)
    a = src.fetch_many(["^NSEI"], "2021-01-01", "2021-02-01")["^NSEI"]
    b = src.fetch("^NSEI", "2021-01-01", "2021-02-01")
    assert calls == ["^NSEI"] and a.equals(b)
    assert list(a.columns) == ["open", "high", "low", "close", "volume"] and a.index.tz is None
    assert src.cache_path("^NSEI", "a", "b").name.startswith("IDX_NSEI")


def test_yfinance_empty_and_bad_frames(tmp_path: Path) -> None:
    src = YFinanceSource(
        tmp_path, downloader=lambda *a, **k: pd.DataFrame(), polite_delay=0, sleep=lambda s: None
    )
    with pytest.raises(ValueError):
        src.fetch("X.NS", "2021-01-01", "2021-02-01")
    bad = YFinanceSource(
        tmp_path,
        downloader=lambda *a, **k: pd.DataFrame({"Close": [1.0]}),
        polite_delay=0,
        sleep=lambda s: None,
    )
    with pytest.raises(ValueError, match="missing"):
        bad.fetch("Y.NS", "2021-01-01", "2021-02-01")


def test_bhavcopy_source_routes_by_format_and_caches(tmp_path: Path) -> None:
    legacy_calls, udiff_calls = [], []

    def legacy(day: date, dest: Path) -> Path:
        legacy_calls.append(day)
        p = dest / "fo.csv"
        p.write_text(LEGACY)
        return p

    def udiff(day: date) -> pd.DataFrame:
        udiff_calls.append(day)
        return udiff_frame() if day.day == 27 else pd.DataFrame()

    src = NSEFOBhavcopySource(
        tmp_path,
        legacy_downloader=legacy,
        udiff_downloader=udiff,
        polite_delay=0,
        sleep=lambda s: None,
    )
    days = [date(2020, 1, 3), date(2025, 11, 27), date(2025, 11, 28)]
    out = src.fetch_range(days)
    out2 = src.fetch_range(days)
    assert legacy_calls == [date(2020, 1, 3)] and len(udiff_calls) == 2
    assert len(out) == 3 and len(out2) == 3
    assert src.cache_path(date(2025, 11, 28)).exists()  # empty day cached too


def test_bhavcopy_errors_reported_via_callback(tmp_path: Path) -> None:
    def broken(day: date) -> pd.DataFrame:
        raise ConnectionError("nse said no")

    src = NSEFOBhavcopySource(
        tmp_path, udiff_downloader=broken, polite_delay=0, sleep=lambda s: None
    )
    errs: dict[date, str] = {}
    out = src.fetch_range([date(2025, 1, 2)], on_error=lambda d, e: errs.update({d: str(e)}))
    assert out.empty and list(out.columns) == FO_COLUMNS and date(2025, 1, 2) in errs
    with pytest.raises(ConnectionError):
        src.fetch_range([date(2025, 1, 3)])


def test_expiry_revision_is_not_a_roll() -> None:
    """NSE revised BANKNIFTY's 2024-03-28 expiry to 2024-03-27: same contract, no roll."""
    c = contracts_fixture()
    late = c["trade_date"] >= pd.Timestamp("2021-01-22")
    jan = c["expiry"] == pd.Timestamp("2021-01-28")
    c.loc[late & jan, "expiry"] = pd.Timestamp("2021-01-27")  # revised from the 22nd
    cont = build_continuous(c, "NIFTY")
    assert cont.loc["2021-01-22", "roll"] == 0
    assert cont.loc["2021-01-22", "close"] == cont.loc["2021-01-22", "close_unadj"]  # no factor
    assert int(cont["roll"].sum()) == 1  # only the genuine Jan -> Feb roll
