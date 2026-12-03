"""Full pipeline on REAL data: data -> engine -> strategy -> orders -> fills -> portfolio ->
analytics -> SQLite -> API readback, asserting persisted rows equal in-memory results."""

import time
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from qbt.api.app import create_app
from qbt.api.service import Settings
from qbt.persistence.sqlite import SQLiteRepository
from qbt.run_config import BacktestConfig
from qbt.runner import run_backtest

from helpers import load_real_sample, real_store

SYMS = ["RELIANCE.NS", "INFY.NS", "HDFCBANK.NS", "TCS.NS", "ICICIBANK.NS"]


@pytest.fixture(scope="module")
def result():  # type: ignore[no-untyped-def]
    cfg = BacktestConfig(
        strategy="ma_crossover",
        params={"fast": 10, "slow": 50},
        symbols=SYMS,
        initial_capital=5_000_000,
        slippage={"model": "volume"},
    )
    return run_backtest(cfg, frames={s: load_real_sample()[s] for s in SYMS})


def test_pipeline_produces_consistent_accounting(result) -> None:  # type: ignore[no-untyped-def]
    m = result.metrics
    assert m["n_fills"] > 10 and m["n_trades"] > 0
    assert result.validation and all(isinstance(v, dict) for v in result.validation.values())
    # final equity == initial + realised trade pnl + open position pnl - costs is implied by
    # the property tests; here check costs and fills agree across representations
    assert result.fills["total_cost"].sum() == pytest.approx(result.equity_curve["costs"].sum())
    filled = result.orders.groupby("order_id")["filled_qty"].first()
    by_order = result.fills.groupby("order_id")["quantity"].sum()
    pd.testing.assert_series_equal(by_order, filled.loc[by_order.index], check_names=False)
    # every fill happens strictly after the bar its order was created on
    created = result.orders.set_index("order_id")["created_at"]
    assert (
        result.fills["timestamp"].to_numpy() > created.loc[result.fills["order_id"]].to_numpy()
    ).all()


def test_persisted_rows_match_in_memory(result, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    repo = SQLiteRepository(tmp_path / "qbt.db")
    repo.create_run("r1", result.config)
    repo.save_result("r1", result)
    repo.set_status("r1", "completed", progress=1.0)
    assert repo.count("orders", "r1") == len(result.orders)
    assert repo.count("fills", "r1") == len(result.fills)
    assert repo.count("trades", "r1") == len(result.trades)
    eq = repo.get_equity_curve("r1")
    assert len(eq) == len(result.equity_curve)
    assert [r["equity"] for r in eq] == pytest.approx(list(result.equity_curve["equity"]))
    fills = repo.get_fills("r1", limit=100_000)
    assert [f["price"] for f in fills] == pytest.approx(list(result.fills["price"]))
    metrics = repo.get_metrics("r1")
    assert metrics["sharpe"] == pytest.approx(result.metrics["sharpe"])
    assert metrics["start"] == result.metrics["start"]
    run = repo.get_run("r1")
    assert run["result_hash"] == result.result_hash
    assert run["config"] == result.config.model_dump(mode="json")


def test_api_end_to_end_submit_poll_fetch(tmp_path: Path, result) -> None:  # type: ignore[no-untyped-def]
    real_store(tmp_path / "data")
    app = create_app(
        Settings(db_path=tmp_path / "api.db", data_dir=tmp_path / "data", max_workers=1)
    )
    with TestClient(app) as c:
        body = result.config.model_dump(mode="json")
        r = c.post("/backtests", json=body)
        assert r.status_code == 202
        run_id = r.json()["run_id"]
        for _ in range(300):
            st = c.get(f"/backtests/{run_id}").json()
            if st["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert st["status"] == "completed", st
        assert st["progress"] == 1.0
        res = c.get(f"/backtests/{run_id}/results").json()
        # the API run reproduces the in-process run exactly (determinism across layers)
        assert res["result_hash"] == result.result_hash
        assert res["metrics"]["sharpe"] == pytest.approx(result.metrics["sharpe"])
        assert res["counts"]["fills"] == len(result.fills)
        assert len(res["equity_curve"]) == len(result.equity_curve)
        trades = c.get(f"/backtests/{run_id}/trades", params={"limit": 5}).json()
        assert len(trades) == min(5, len(result.trades))
        orders = c.get(f"/backtests/{run_id}/orders", params={"limit": 3, "offset": 1}).json()
        assert [o["order_id"] for o in orders] == [2, 3, 4]
        assert c.get("/backtests", params={"status": "completed"}).json()[0]["run_id"] == run_id
        assert c.delete(f"/backtests/{run_id}").status_code == 204
        assert c.get(f"/backtests/{run_id}").status_code == 404
