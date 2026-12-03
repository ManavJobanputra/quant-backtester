"""Service layer between HTTP and the simulation core.

The FastAPI app only talks to :class:`BacktestService`; the service talks to the
core (:func:`qbt.runner.run_backtest`) and the repository. Swapping FastAPI for a
CLI or a queue consumer would not touch the core.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qbt.data.store import LocalStore, resolve_symbols
from qbt.logging_config import log_context
from qbt.persistence.sqlite import RunNotFound, SQLiteRepository
from qbt.portfolio.construction import SIZERS
from qbt.run_config import BacktestConfig
from qbt.runner import run_backtest
from qbt.strategy import get_strategy, list_strategies

log = logging.getLogger(__name__)


class ConfigError(ValueError):
    pass


class Conflict(RuntimeError):  # noqa: N818 - mirrors HTTP 409
    pass


@dataclass(frozen=True)
class Settings:
    db_path: Path
    data_dir: Path
    max_workers: int = 2

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            db_path=Path(os.environ.get("QBT_DB_PATH", "var/qbt.db")),
            data_dir=Path(os.environ.get("QBT_DATA_DIR", "data")),
            max_workers=int(os.environ.get("QBT_MAX_WORKERS", "2")),
        )


class BacktestService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.repo = SQLiteRepository(settings.db_path)
        recovered = self.repo.fail_interrupted()
        if recovered:
            log.warning("marked interrupted runs as failed", extra={"count": recovered})
        self.store = LocalStore(settings.data_dir)
        self.executor = ThreadPoolExecutor(
            max_workers=settings.max_workers, thread_name_prefix="qbt-run"
        )
        self._futures: dict[str, Future[None]] = {}

    def shutdown(self, wait: bool = True) -> None:
        self.executor.shutdown(wait=wait)

    # ------------------------------------------------------------------ validation
    def validate(self, config: BacktestConfig) -> None:
        try:
            cls = get_strategy(config.strategy)
        except KeyError as exc:
            raise ConfigError(str(exc.args[0])) from None
        try:
            cls(**config.params)
        except Exception as exc:
            raise ConfigError(f"invalid params for {config.strategy}: {exc}") from None
        if config.sizer is not None and config.sizer not in SIZERS:
            raise ConfigError(f"unknown sizer {config.sizer!r}; choose from {sorted(SIZERS)}")
        missing = [s for s in resolve_symbols(config.symbols) if not self.store.has(s)]
        if missing:
            raise ConfigError(
                f"no local data for {missing[:10]}{'...' if len(missing) > 10 else ''}; "
                "run `python scripts/fetch_data.py` (available: "
                f"{len(self.store.symbols())} symbols)"
            )

    # ------------------------------------------------------------------ commands
    def submit(self, config: BacktestConfig) -> str:
        self.validate(config)
        run_id = uuid.uuid4().hex
        self.repo.create_run(run_id, config)
        log.info("run queued", extra={"run_id": run_id, "strategy": config.strategy})
        self._futures[run_id] = self.executor.submit(self._execute, run_id, config)
        return run_id

    def _execute(self, run_id: str, config: BacktestConfig) -> None:
        with log_context(run_id=run_id):
            if not self.repo.exists(run_id):  # deleted while queued
                log.info("run deleted before start")
                return
            self.repo.set_status(run_id, "running", progress=0.0)
            last = [0.0]

            def progress(p: float) -> None:
                now = time.monotonic()
                if p >= 1.0 or now - last[0] > 0.25:
                    last[0] = now
                    self.repo.set_progress(run_id, round(p, 4))

            try:
                res = run_backtest(config, store=self.store, progress=progress)
                if not self.repo.exists(run_id):  # deleted while running
                    log.info("run deleted while running; result discarded")
                    return
                self.repo.save_result(run_id, res)
                self.repo.set_status(run_id, "completed", progress=1.0)
                log.info("run completed", extra={"result_hash": res.result_hash[:12]})
            except Exception as exc:
                log.exception("run failed")
                if self.repo.exists(run_id):
                    self.repo.set_status(run_id, "failed", error=f"{type(exc).__name__}: {exc}")

    def wait(self, run_id: str, timeout: float | None = None) -> None:
        fut = self._futures.get(run_id)
        if fut is not None:
            fut.result(timeout=timeout)

    def delete(self, run_id: str) -> None:
        run = self.repo.get_run(run_id)
        if run["status"] == "running":
            raise Conflict("cannot delete a running backtest")
        self.repo.delete_run(run_id)

    # ------------------------------------------------------------------ queries
    def status(self, run_id: str) -> dict[str, Any]:
        return self.repo.get_run(run_id)

    def results(self, run_id: str) -> dict[str, Any]:
        run = self.repo.get_run(run_id)
        if run["status"] != "completed":
            raise Conflict(f"run is {run['status']}")
        return {
            "run_id": run_id,
            "status": run["status"],
            "data_hash": run["data_hash"],
            "result_hash": run["result_hash"],
            "runtime_s": run["runtime_s"],
            "metrics": self.repo.get_metrics(run_id),
            "equity_curve": self.repo.get_equity_curve(run_id),
            "counts": {t: self.repo.count(t, run_id) for t in ("orders", "fills", "trades")},
        }

    def strategies(self) -> list[dict[str, Any]]:
        out = []
        for name, cls in list_strategies().items():
            out.append(
                {
                    "name": name,
                    "rationale": cls.rationale,
                    "doc": (cls.__doc__ or "").strip(),
                    "default_sizer": cls.default_sizer,
                    "default_sizer_params": cls.default_sizer_params,
                    "params_schema": cls.Params.model_json_schema(),
                }
            )
        return out


__all__ = ["BacktestService", "ConfigError", "Conflict", "RunNotFound", "Settings"]
