"""Logging, run config, store, universe and persistence edge cases."""

import io
import json
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

from qbt.data.store import LocalStore, resolve_symbols, safe_name, snapshot_hash
from qbt.data.universe import load_universe
from qbt.logging_config import configure_logging, current_context, log_context
from qbt.persistence.sqlite import RunNotFound, SQLiteRepository
from qbt.run_config import BacktestConfig
from qbt.runner import run_backtest

from helpers import synthetic_frames


def test_json_logging_with_context() -> None:
    import logging

    buf = io.StringIO()
    configure_logging("INFO", stream=buf)
    configure_logging("INFO", stream=buf)  # idempotent: single handler
    log = logging.getLogger("qbt.test")
    with log_context(run_id="abc", strategy="s"):
        assert current_context() == {"run_id": "abc", "strategy": "s"}
        log.info("filled", extra={"symbol": "INFY.NS", "qty": 5})
        try:
            raise ValueError("boom")
        except ValueError:
            log.exception("oops")
    assert current_context() == {}
    lines = [json.loads(x) for x in buf.getvalue().strip().splitlines()]
    assert len(lines) == 2
    first = lines[0]
    assert first["msg"] == "filled" and first["run_id"] == "abc" and first["symbol"] == "INFY.NS"
    assert first["level"] == "INFO" and "ts" in first
    assert "ValueError" in lines[1]["exc"]


def test_run_config_validation_and_hash() -> None:
    c = BacktestConfig(strategy="x", symbols=[" INFY.NS ", ""])
    assert c.symbols == ["INFY.NS"]
    assert len(c.config_hash()) == 64 and json.loads(c.canonical_json())["strategy"] == "x"
    for bad in (
        {"symbols": [" "]},
        {"symbols": []},
        {"initial_capital": 0},
        {"execution": {"latency_bars": 0}},
        {"frequency": "1h"},
    ):
        with pytest.raises(ValidationError):
            BacktestConfig(**({"strategy": "x", "symbols": ["A"]} | bad))


def test_store_roundtrip_and_symbols(tmp_path: Path) -> None:
    st = LocalStore(tmp_path)
    assert st.symbols() == []
    df = synthetic_frames(n=10)["SYNTHETIC_A"]
    st.save("^NSEI", df)
    assert (
        st.has("^NSEI") and safe_name("^NSEI") == "IDX_NSEI" and safe_name("M&M.NS") == "MANDM.NS"
    )
    got = st.load("^NSEI", start=str(df.index[2].date()), end=str(df.index[5].date()))
    assert len(got) == 4
    assert st.symbols() == ["IDX_NSEI"]
    with pytest.raises(FileNotFoundError):
        st.load("NOPE")
    assert set(st.load_many(["^NSEI"])) == {"^NSEI"}


def test_universe_and_resolve() -> None:
    u = load_universe("nifty50")
    assert len(u) == 50 and "RELIANCE" in u
    r = resolve_symbols(["NIFTY50", "RELIANCE.NS", "^NSEI"])
    assert len(r) == 51 and r[-1] == "^NSEI" and r.count("RELIANCE.NS") == 1


def test_snapshot_hash_order_independent() -> None:
    f = synthetic_frames(n=10)
    assert snapshot_hash(f) == snapshot_hash(dict(reversed(list(f.items()))))


def test_runner_requires_data_and_respects_dates(tmp_path: Path) -> None:
    cfg = BacktestConfig(strategy="buy_and_hold", symbols=["SYNTHETIC_A"])
    with pytest.raises(ValueError):
        run_backtest(cfg)
    st = LocalStore(tmp_path)
    frames = synthetic_frames(n=30)
    st.save("SYNTHETIC_A", frames["SYNTHETIC_A"])
    d0 = frames["SYNTHETIC_A"].index[10].date()
    res = run_backtest(cfg.model_copy(update={"start": d0}), store=st)
    assert res.equity_curve.index[0] == pd.Timestamp(d0)
    assert res.symbols == ["SYNTHETIC_A"]


def test_runner_sizer_override_and_strict_validation() -> None:
    frames = synthetic_frames(n=60)
    bad = {k: v.copy() for k, v in frames.items()}
    bad["SYNTHETIC_A"].iloc[5, 3] = -1.0
    cfg = BacktestConfig(
        strategy="buy_and_hold",
        symbols=list(frames),
        sizer="fixed_weight",
        sizer_params={"per_name": 0.1},
        slippage={"model": "none"},
    )
    res = run_backtest(cfg, frames=bad)
    assert res.validation["SYNTHETIC_A"]["non_positive_price"] == 1
    assert res.equity_curve["gross_exposure"].iloc[-1] / res.equity_curve["equity"].iloc[-1] < 0.35
    with pytest.raises(ValueError):
        run_backtest(cfg.model_copy(update={"strict_validation": True}), frames=bad)


def test_repository_errors(tmp_path: Path) -> None:
    repo = SQLiteRepository(tmp_path / "x.db")
    with pytest.raises(RunNotFound):
        repo.get_run("missing")
    with pytest.raises(RunNotFound):
        repo.set_status("missing", "running")
    assert repo.delete_run("missing") is False
    assert len(repo.table_names()) == 7
    with pytest.raises(ValueError):
        SQLiteRepository(":memory:")


def test_interrupted_runs_marked_failed_on_service_start(tmp_path: Path) -> None:
    from qbt.api.service import BacktestService, Settings

    repo = SQLiteRepository(tmp_path / "r.db")
    repo.create_run("stuck", BacktestConfig(strategy="buy_and_hold", symbols=["X"]))
    repo.set_status("stuck", "running")
    svc = BacktestService(Settings(db_path=tmp_path / "r.db", data_dir=tmp_path))
    run = svc.status("stuck")
    assert run["status"] == "failed" and "interrupted" in run["error"]
    svc.delete("stuck")
    svc.shutdown()
