"""Point-in-time universe, risk-free series handling and their wiring through the runner."""

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qbt.data.handler import DataView
from qbt.data.rates import KNOWN_BAD_MONTHS, prepare_monthly_rf
from qbt.data.sources import FRED_INDIA_3M, FredSource, parse_fred_csv
from qbt.data.store import LocalStore, resolve_symbols
from qbt.data.universe import (
    YAHOO_RENAMES,
    load_changes,
    load_universe,
    nifty50_membership,
    nifty50_membership_intervals,
)
from qbt.data.validation import clean_ohlcv, validate_ohlcv
from qbt.instruments import instrument_for
from qbt.run_config import BacktestConfig, FinancingConfig
from qbt.runner import attach_membership, resolve_risk_free, run_backtest
from qbt.strategy.base import Strategy, register

from helpers import synthetic_frames

DATES = pd.bdate_range("2015-01-01", "2026-11-30")


def test_membership_has_50_names_except_the_51_period() -> None:
    m = nifty50_membership(DATES)
    n = m.sum(axis=1)
    wide = (n.index >= "2016-04-01") & (n.index < "2017-09-29")
    assert (n[wide] == 51).all() and (n[~wide] == 50).all()


def test_membership_known_events() -> None:
    m = nifty50_membership(pd.DatetimeIndex(["2023-07-12", "2023-07-13", "2026-11-30"]))
    assert m.loc["2023-07-12", "HDFC.NS"] and not m.loc["2023-07-13", "HDFC.NS"]
    assert m.loc["2023-07-13", "LTIM.NS"]
    current = {f"{YAHOO_RENAMES.get(s, s)}.NS" for s in load_universe("nifty50")}
    assert set(m.columns[m.loc["2026-11-30"]]) == current
    iv = nifty50_membership_intervals()
    assert iv["VEDL.NS"] == [
        (None, pd.Timestamp("2016-04-01")),
        (pd.Timestamp("2017-05-26"), pd.Timestamp("2020-07-31")),
    ]
    assert iv["ETERNAL.NS"] == [(pd.Timestamp("2025-03-28"), None)]  # added as ZOMATO
    assert load_changes()[0][0] == pd.Timestamp("2015-03-27")
    assert "HDFC.NS" in resolve_symbols(["NIFTY50_EVER"])


def test_rf_preparation_overrides_lag_and_conversion() -> None:
    months = pd.date_range("2015-11-01", "2016-04-01", freq="MS")
    raw = pd.Series([7.20, 7.20, 5.80, 5.51, 7.26, 7.00], index=months)
    daily, overrides = prepare_monthly_rf(raw)
    assert set(overrides) == set(KNOWN_BAD_MONTHS)
    assert 7.2 < overrides["2016-01-01"] < 7.3 and 7.2 < overrides["2016-02-01"] < 7.3
    # month m applies from month m+1
    assert daily.index[0] == pd.Timestamp("2015-12-01")
    assert (1 + daily.loc["2016-05-01"]) ** 252 - 1 == pytest.approx(0.07)
    nolag, none = prepare_monthly_rf(raw, bad_months=(), lag_months=0)
    assert none == {} and (1 + nolag.loc["2016-01-01"]) ** 252 - 1 == pytest.approx(0.058)


def test_fred_source_parses_and_caches(tmp_path: Path) -> None:
    calls: list[str] = []
    body = b"observation_date,INDIR3TIB01STM\n2020-05-01,3.9\n2020-06-01,3.31\n2020-07-01,.\n"

    def fake_get(url: str) -> bytes:
        calls.append(url)
        return body

    src = FredSource(tmp_path, http_get=fake_get, sleep=lambda s: None)
    s1 = src.fetch(FRED_INDIA_3M)
    s2 = src.fetch(FRED_INDIA_3M)  # cache hit
    assert len(calls) == 1 and FRED_INDIA_3M in calls[0]
    assert list(s1) == [3.9, 3.31] and s1.equals(s2)
    assert parse_fred_csv(body.decode()).name == "INDIR3TIB01STM"


def test_store_rates_round_trip_and_risk_free_resolution(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    cfg = BacktestConfig(strategy="buy_and_hold", symbols=["X"])
    assert resolve_risk_free(cfg, store) == (0.0, "zero (no stored series)")
    with pytest.raises(FileNotFoundError):
        store.load_rates("IN_3M")
    s = pd.Series([0.0002, 0.0001], index=pd.to_datetime(["2020-01-01", "2020-02-01"]))
    store.save_rates("IN_3M", s)
    rf, label = resolve_risk_free(cfg, store)
    assert label == "series IN_3M" and list(rf) == [0.0002, 0.0001]
    for mode, want in (("zero", "zero"), ("constant", "constant 5.0000%")):
        c = cfg.model_copy(update={"financing": FinancingConfig(risk_free=mode, rf_constant=0.05)})
        assert resolve_risk_free(c, store)[1] == want
    strict = cfg.model_copy(update={"financing": FinancingConfig(risk_free="series")})
    with pytest.raises(ValueError):
        resolve_risk_free(strict, LocalStore(tmp_path / "empty"))
    assert resolve_risk_free(cfg, None, 0.03) == (0.03, "given")


def test_runner_uses_rf_for_metrics_interest_and_hash() -> None:
    frames = synthetic_frames(n=120)
    cfg = BacktestConfig(strategy="buy_and_hold", symbols=list(frames))
    a = run_backtest(cfg, frames=frames)
    b = run_backtest(cfg, frames=frames, rf=0.06)
    assert a.metrics["rf_source"] == "zero (no stored series)" and b.rf_source == "given"
    assert b.metrics["interest_income"] > 0 and a.metrics["interest_income"] == 0
    assert b.metrics["sharpe"] < b.metrics["sharpe_rf0"]
    assert a.data_hash != b.data_hash  # the rate is part of the data snapshot


@register
class _HoldAll(Strategy):
    name = "test_hold_all_pit"
    rationale = "test"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        return dict.fromkeys(view.symbols, 1.0)


def test_engine_holds_only_index_members() -> None:
    frames = synthetic_frames(symbols=["HDFC.NS", "LTIM.NS"], n=40, start="2023-06-20")
    cfg = BacktestConfig(
        strategy="test_hold_all_pit",
        symbols=list(frames),
        universe_filter="nifty50_pit",
        execution={"max_participation": None},
    )
    res = run_backtest(cfg, frames=frames)
    held = res.fills.groupby("symbol")["timestamp"].min()
    # HDFC leaves on 2023-07-13 (sold the next open), LTIM joins that day (bought next open)
    assert held["HDFC.NS"] < pd.Timestamp("2023-07-13") <= held["LTIM.NS"]
    hdfc = res.fills[res.fills.symbol == "HDFC.NS"].sort_values("timestamp")
    last = hdfc.iloc[-1]  # full exit at the open after the effective date, nothing later
    assert last["timestamp"] == pd.Timestamp("2023-07-14") and last["side"] == "SELL"
    curve_ts = res.equity_curve.index
    assert res.equity_curve.loc[curve_ts >= "2023-07-14", "n_positions"].max() == 1
    tagged = attach_membership(frames)
    assert tagged["HDFC.NS"]["in_index"].loc["2023-07-12"] == 1.0
    assert tagged["HDFC.NS"]["in_index"].loc["2023-07-13"] == 0.0
    other = attach_membership({"SYNTHETIC_Z": frames["HDFC.NS"]})
    assert (other["SYNTHETIC_Z"]["in_index"] == 0).all()


def test_scale_glitch_rule_and_etf_costing() -> None:
    idx = pd.bdate_range("2019-12-16", periods=7)
    c = np.array([128.0, 129.0, 12.9, 13.0, 130.0, 129.5, 129.0])
    df = pd.DataFrame(
        {"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e5}, index=idx
    )
    assert validate_ohlcv(df, "SYNTHETIC_ETF").count("scale_glitch") == 2
    clean, _ = clean_ohlcv(df, "SYNTHETIC_ETF")
    assert len(clean) == 5 and clean["close"].min() > 100
    assert instrument_for("NIFTYBEES.NS").cost_segment == "equity_etf"
    assert instrument_for("RELIANCE.NS").cost_segment == "equity_delivery"


def test_inconsistent_change_file_is_rejected(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import qbt.data.universe as u

    day = pd.Timestamp("2020-01-01")
    monkeypatch.setattr(u, "load_changes", lambda name="x": [(day, ["NOTAMEMBER"], [])])
    with pytest.raises(ValueError, match="added but not a member"):
        u.nifty50_membership_intervals()
    monkeypatch.setattr(u, "load_changes", lambda name="x": [(day, [], ["RELIANCE"])])
    with pytest.raises(ValueError, match="removed but still a member"):
        u.nifty50_membership_intervals()


def test_default_http_get_sends_a_user_agent(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import urllib.request

    from qbt.data import sources

    seen = {}

    class Resp:
        def __enter__(self):  # type: ignore[no-untyped-def]
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self) -> bytes:
            return b"ok"

    def fake_urlopen(req, timeout):  # type: ignore[no-untyped-def]
        seen["ua"] = req.get_header("User-agent")
        seen["url"] = req.full_url
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert sources._default_http_get("https://example.org/x.csv") == b"ok"
    assert seen["ua"].startswith("qbt-research") and seen["url"].endswith("x.csv")


def test_sweep_reports_effective_trials_and_active_deflation() -> None:
    from qbt.research import evaluate_window, run_sweep

    frames = synthetic_frames(symbols=["SYNTHETIC_A", "SYNTHETIC_B", "SYNTHETIC_C"], n=400)
    idx = frames["SYNTHETIC_A"].index
    base = BacktestConfig(strategy="ma_crossover", symbols=list(frames))
    bench_cfg = BacktestConfig(strategy="equal_weight", symbols=list(frames))
    bench = evaluate_window(bench_cfg, frames, idx[150], idx[399]).returns
    sw = run_sweep(
        base, {"fast": [5, 10], "slow": [30, 60]}, frames, idx[150], idx[399], benchmark=bench
    )
    s = sw.summary()
    assert 1.0 <= s["n_effective_trials"] <= s["n_trials"] == 4
    act = s["active_vs_benchmark"]
    assert set(act) == {
        "best_information_ratio",
        "psr_active",
        "dsr_active",
        "dsr_effective",
        "n_effective_trials_active",
        "n_trials_beating_benchmark",
    }
    assert 0 <= act["dsr_effective"] <= 1 and s["warning"]
