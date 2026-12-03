"""API behaviour: validation, status codes, failures, listing, strategies, health."""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from qbt.api.app import create_app
from qbt.api.service import BacktestService, Settings
from qbt.run_config import BacktestConfig

from helpers import real_store


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    real_store(tmp_path / "data")
    app = create_app(Settings(db_path=tmp_path / "q.db", data_dir=tmp_path / "data", max_workers=1))
    with TestClient(app) as c:
        yield c


def wait_done(c: TestClient, run_id: str) -> dict:  # type: ignore[type-arg]
    for _ in range(400):
        st = c.get(f"/backtests/{run_id}").json()
        if st["status"] in ("completed", "failed"):
            return st  # type: ignore[no-any-return]
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_health_and_strategies(client: TestClient) -> None:
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["local_symbols"] == 6
    assert set(h["db_tables"]) >= {
        "runs",
        "configs",
        "orders",
        "fills",
        "trades",
        "metrics",
        "equity_curve",
    }
    strategies = {s["name"]: s for s in client.get("/strategies").json()}
    assert "xs_momentum" in strategies
    assert "lookback" in strategies["xs_momentum"]["params_schema"]["properties"]
    assert client.get("/openapi.json").status_code == 200


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"strategy": "nope", "symbols": ["INFY.NS"]}, 422),
        ({"strategy": "ma_crossover", "symbols": ["NOTHERE.NS"]}, 422),
        (
            {"strategy": "ma_crossover", "symbols": ["INFY.NS"], "params": {"fast": 9, "slow": 3}},
            422,
        ),
        ({"strategy": "ma_crossover", "symbols": ["INFY.NS"], "sizer": "magic"}, 422),
        ({"strategy": "ma_crossover", "symbols": []}, 422),
        ({"strategy": "ma_crossover", "symbols": ["INFY.NS"], "frequency": "1m"}, 422),
        ({"strategy": "ma_crossover", "symbols": ["INFY.NS"], "unknown_field": 1}, 422),
    ],
)
def test_submit_validation(client: TestClient, body: dict, code: int) -> None:  # type: ignore[type-arg]
    assert client.post("/backtests", json=body).status_code == code


def test_unknown_run_404s(client: TestClient) -> None:
    for path in ("", "/results", "/orders", "/fills", "/trades"):
        assert client.get(f"/backtests/deadbeef{path}").status_code == 404
    assert client.delete("/backtests/deadbeef").status_code == 404


def test_configured_run_with_costs_off_and_results(client: TestClient) -> None:
    body = {
        "strategy": "buy_and_hold",
        "symbols": ["^NSEI"],
        "costs": {"enabled": False},
        "slippage": {"model": "none"},
        "start": "2023-06-01",
        "label": "bench",
    }
    run_id = client.post("/backtests", json=body).json()["run_id"]
    st = wait_done(client, run_id)
    assert st["status"] == "completed" and st["label"] == "bench"
    assert st["config"]["costs"]["enabled"] is False
    res = client.get(f"/backtests/{run_id}/results").json()
    assert res["metrics"]["total_costs"] == 0
    assert res["equity_curve"][0]["ts"].startswith("2023-06-01")


def test_failed_run_reports_error(client: TestClient) -> None:
    body = {"strategy": "ma_crossover", "symbols": ["INFY.NS"], "start": "2030-01-01"}
    run_id = client.post("/backtests", json=body).json()["run_id"]
    st = wait_done(client, run_id)
    assert st["status"] == "failed" and "no data" in st["error"]
    assert client.get(f"/backtests/{run_id}/results").status_code == 409
    assert client.delete(f"/backtests/{run_id}").status_code == 204


def test_running_run_cannot_be_deleted_and_deleted_queued_run_is_skipped(tmp_path: Path) -> None:
    real_store(tmp_path / "data")
    svc = BacktestService(
        Settings(db_path=tmp_path / "s.db", data_dir=tmp_path / "data", max_workers=1)
    )
    cfg = BacktestConfig(strategy="buy_and_hold", symbols=["INFY.NS"])
    run_id = "manual"
    svc.repo.create_run(run_id, cfg)
    svc.repo.set_status(run_id, "running")
    with pytest.raises(Exception, match="running"):
        svc.delete(run_id)
    svc.repo.set_status(run_id, "queued")
    svc.delete(run_id)
    svc._execute(run_id, cfg)  # deleted before start: must be a no-op
    assert not svc.repo.exists(run_id)
    rid = svc.submit(cfg)
    svc.wait(rid, timeout=60)
    assert svc.status(rid)["status"] == "completed"
    svc.shutdown()


def test_list_filter(client: TestClient) -> None:
    ids = [
        client.post("/backtests", json={"strategy": "buy_and_hold", "symbols": ["TCS.NS"]}).json()[
            "run_id"
        ]
        for _ in range(2)
    ]
    for i in ids:
        wait_done(client, i)
    runs = client.get("/backtests", params={"limit": 10}).json()
    assert {r["run_id"] for r in runs} >= set(ids)
    assert client.get("/backtests", params={"status": "failed"}).json() == []
    assert client.get("/backtests", params={"status": "bogus"}).status_code == 422
