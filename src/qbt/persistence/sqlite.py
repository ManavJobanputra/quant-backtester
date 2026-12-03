"""SQLite persistence of runs, configs, orders, fills, trades, metrics and equity curves.

The repository depends on the core's :class:`~qbt.runner.BacktestResult`; the core
never imports this module. A new connection is opened per operation, which keeps
the repository safe to use from the API's worker threads.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd

from qbt.run_config import BacktestConfig
from qbt.runner import BacktestResult

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS configs (
    config_hash TEXT PRIMARY KEY,
    config_json TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    run_id       TEXT PRIMARY KEY,
    config_hash  TEXT NOT NULL REFERENCES configs(config_hash),
    strategy     TEXT NOT NULL,
    label        TEXT,
    status       TEXT NOT NULL CHECK (status IN ('queued','running','completed','failed')),
    progress     REAL NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    started_at   TEXT,
    finished_at  TEXT,
    error        TEXT,
    data_hash    TEXT,
    result_hash  TEXT,
    runtime_s    REAL
);
CREATE INDEX IF NOT EXISTS ix_runs_status ON runs(status);
CREATE TABLE IF NOT EXISTS orders (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    order_id INTEGER NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
    order_type TEXT NOT NULL, quantity REAL NOT NULL, limit_price REAL, stop_price REAL,
    tif TEXT NOT NULL, status TEXT NOT NULL, filled_qty REAL NOT NULL,
    avg_fill_price REAL NOT NULL, created_at TEXT NOT NULL, updated_at TEXT, reason TEXT,
    PRIMARY KEY (run_id, order_id)
);
CREATE TABLE IF NOT EXISTS fills (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    fill_id INTEGER NOT NULL, order_id INTEGER, ts TEXT NOT NULL, symbol TEXT NOT NULL,
    side TEXT NOT NULL, quantity REAL NOT NULL, price REAL NOT NULL,
    reference_price REAL NOT NULL, multiplier REAL NOT NULL,
    brokerage REAL NOT NULL, stt REAL NOT NULL, exchange REAL NOT NULL, sebi REAL NOT NULL,
    stamp REAL NOT NULL, gst REAL NOT NULL, total_cost REAL NOT NULL, is_roll INTEGER NOT NULL,
    PRIMARY KEY (run_id, fill_id)
);
CREATE TABLE IF NOT EXISTS trades (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    trade_no INTEGER NOT NULL, symbol TEXT NOT NULL, direction TEXT NOT NULL,
    entry_time TEXT NOT NULL, exit_time TEXT NOT NULL, quantity REAL NOT NULL,
    entry_price REAL NOT NULL, exit_price REAL NOT NULL, pnl REAL NOT NULL,
    costs REAL NOT NULL, holding_bars INTEGER NOT NULL,
    PRIMARY KEY (run_id, trade_no)
);
CREATE TABLE IF NOT EXISTS metrics (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    name TEXT NOT NULL, value REAL, value_text TEXT,
    PRIMARY KEY (run_id, name)
);
CREATE TABLE IF NOT EXISTS equity_curve (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    ts TEXT NOT NULL, equity REAL NOT NULL, cash REAL NOT NULL,
    gross_exposure REAL NOT NULL, net_exposure REAL NOT NULL, n_positions INTEGER NOT NULL,
    traded_notional REAL NOT NULL, costs REAL NOT NULL,
    PRIMARY KEY (run_id, ts)
);
"""

TABLES = ("configs", "runs", "orders", "fills", "trades", "metrics", "equity_curve")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _ts(x: object) -> str | None:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return pd.Timestamp(str(x)).isoformat()


def _records(df: pd.DataFrame) -> list[SimpleNamespace]:
    return [SimpleNamespace(**{str(k): v for k, v in r.items()}) for r in df.to_dict("records")]


def _num(x: object) -> float | None:
    if x is None:
        return None
    f = float(x)  # type: ignore[arg-type]
    return None if math.isnan(f) else f


class RunNotFound(KeyError):  # noqa: N818 - mirrors HTTP 404 semantics
    pass


class SQLiteRepository:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path == ":memory:":
            raise ValueError("in-memory SQLite is not supported (one connection per operation)")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            with self._lock, conn:
                yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------ runs
    def create_run(self, run_id: str, config: BacktestConfig) -> None:
        h = config.config_hash()
        with self._conn() as c:
            c.execute(
                "INSERT OR IGNORE INTO configs(config_hash, config_json, created_at)"
                " VALUES (?,?,?)",
                (h, config.canonical_json(), _now()),
            )
            c.execute(
                "INSERT INTO runs(run_id, config_hash, strategy, label, status, progress,"
                " created_at) VALUES (?,?,?,?, 'queued', 0, ?)",
                (run_id, h, config.strategy, config.label, _now()),
            )

    def set_status(
        self,
        run_id: str,
        status: str,
        *,
        progress: float | None = None,
        error: str | None = None,
    ) -> None:
        sets: list[str] = ["status = ?"]
        args: list[Any] = [status]
        if progress is not None:
            sets.append("progress = ?")
            args.append(progress)
        if status == "running":
            sets.append("started_at = COALESCE(started_at, ?)")
            args.append(_now())
        if status in ("completed", "failed"):
            sets.append("finished_at = ?")
            args.append(_now())
        if error is not None:
            sets.append("error = ?")
            args.append(error)
        with self._conn() as c:
            cur = c.execute(f"UPDATE runs SET {', '.join(sets)} WHERE run_id = ?", (*args, run_id))
            if cur.rowcount == 0:
                raise RunNotFound(run_id)

    def set_progress(self, run_id: str, progress: float) -> None:
        with self._conn() as c:
            c.execute("UPDATE runs SET progress = ? WHERE run_id = ?", (progress, run_id))

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self._conn() as c:
            row = c.execute(
                "SELECT r.*, c.config_json FROM runs r JOIN configs c USING (config_hash)"
                " WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise RunNotFound(run_id)
        d = dict(row)
        d["config"] = json.loads(d.pop("config_json"))
        return d

    def list_runs(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        q = "SELECT run_id, strategy, label, status, progress, created_at, finished_at FROM runs"
        args: list[Any] = []
        if status:
            q += " WHERE status = ?"
            args.append(status)
        q += " ORDER BY created_at DESC, run_id LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    def fail_interrupted(self) -> int:
        """Mark runs left queued/running by a previous process as failed. Returns count."""
        with self._conn() as c:
            return c.execute(
                "UPDATE runs SET status = 'failed', finished_at = ?, error = ?"
                " WHERE status IN ('queued', 'running')",
                (_now(), "interrupted: service restarted before the run finished"),
            ).rowcount

    def delete_run(self, run_id: str) -> bool:
        with self._conn() as c:
            return c.execute("DELETE FROM runs WHERE run_id = ?", (run_id,)).rowcount > 0

    def exists(self, run_id: str) -> bool:
        with self._conn() as c:
            return (
                c.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone() is not None
            )

    # ------------------------------------------------------------------ results
    def save_result(self, run_id: str, res: BacktestResult) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE runs SET data_hash = ?, result_hash = ?, runtime_s = ? WHERE run_id = ?",
                (res.data_hash, res.result_hash, res.runtime_s, run_id),
            )
            c.executemany(
                "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        run_id,
                        int(o.order_id),
                        o.symbol,
                        o.side,
                        o.order_type,
                        float(o.quantity),
                        _num(o.limit_price),
                        _num(o.stop_price),
                        o.tif,
                        o.status,
                        float(o.filled_qty),
                        float(o.avg_fill_price),
                        _ts(o.created_at),
                        _ts(o.updated_at),
                        o.reason,
                    )
                    for o in _records(res.orders)
                ],
            )
            c.executemany(
                "INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        run_id,
                        int(f.fill_id),
                        None if pd.isna(f.order_id) else int(f.order_id),
                        _ts(f.timestamp),
                        f.symbol,
                        f.side,
                        float(f.quantity),
                        float(f.price),
                        float(f.reference_price),
                        float(f.multiplier),
                        float(f.brokerage),
                        float(f.stt),
                        float(f.exchange),
                        float(f.sebi),
                        float(f.stamp),
                        float(f.gst),
                        float(f.total_cost),
                        int(bool(f.is_roll)),
                    )
                    for f in _records(res.fills)
                ],
            )
            c.executemany(
                "INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        run_id,
                        k,
                        t.symbol,
                        t.direction,
                        _ts(t.entry_time),
                        _ts(t.exit_time),
                        float(t.quantity),
                        float(t.entry_price),
                        float(t.exit_price),
                        float(t.pnl),
                        float(t.costs),
                        int(t.holding_bars),
                    )
                    for k, t in enumerate(_records(res.trades), start=1)
                ],
            )
            metric_rows: list[tuple[str, str, float | None, str | None]] = []
            for k, v in res.metrics.items():
                if isinstance(v, bool) or not isinstance(v, int | float):
                    metric_rows.append((run_id, k, None, None if v is None else str(v)))
                else:
                    metric_rows.append((run_id, k, _num(v), None))
            c.executemany("INSERT INTO metrics VALUES (?,?,?,?)", metric_rows)
            ec = res.equity_curve
            c.executemany(
                "INSERT INTO equity_curve VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        run_id,
                        _ts(ts),
                        float(r.equity),
                        float(r.cash),
                        float(r.gross_exposure),
                        float(r.net_exposure),
                        int(r.n_positions),
                        float(r.traded_notional),
                        float(r.costs),
                    )
                    for ts, r in zip(ec.index, _records(ec), strict=True)
                ],
            )

    def get_metrics(self, run_id: str) -> dict[str, Any]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT name, value, value_text FROM metrics WHERE run_id = ? ORDER BY name",
                (run_id,),
            ).fetchall()
        return {
            r["name"]: (r["value"] if r["value_text"] is None else r["value_text"]) for r in rows
        }

    def _rows(
        self, table: str, run_id: str, order: str, limit: int, offset: int
    ) -> list[dict[str, Any]]:
        assert table in TABLES
        with self._conn() as c:
            rows = c.execute(
                f"SELECT * FROM {table} WHERE run_id = ? ORDER BY {order} LIMIT ? OFFSET ?",
                (run_id, limit, offset),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d.pop("run_id", None)
            out.append(d)
        return out

    def get_equity_curve(
        self, run_id: str, limit: int = 100_000, offset: int = 0
    ) -> list[dict[str, Any]]:
        return self._rows("equity_curve", run_id, "ts", limit, offset)

    def get_orders(self, run_id: str, limit: int = 1000, offset: int = 0) -> list[dict[str, Any]]:
        return self._rows("orders", run_id, "order_id", limit, offset)

    def get_fills(self, run_id: str, limit: int = 1000, offset: int = 0) -> list[dict[str, Any]]:
        return self._rows("fills", run_id, "fill_id", limit, offset)

    def get_trades(self, run_id: str, limit: int = 1000, offset: int = 0) -> list[dict[str, Any]]:
        return self._rows("trades", run_id, "trade_no", limit, offset)

    def count(self, table: str, run_id: str) -> int:
        assert table in TABLES
        with self._conn() as c:
            row = c.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id = ?", (run_id,)).fetchone()
        return int(row[0])

    def table_names(self) -> list[str]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
        return [r[0] for r in rows]
