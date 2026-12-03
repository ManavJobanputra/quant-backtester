"""FastAPI app: submit, configure and monitor backtests.

Endpoints (OpenAPI docs at ``/docs``)::

    GET    /health
    GET    /strategies
    POST   /backtests                  -> 202 {run_id}
    GET    /backtests                  list runs (optional ?status=)
    GET    /backtests/{run_id}         status + progress + config
    DELETE /backtests/{run_id}
    GET    /backtests/{run_id}/results metrics + equity curve
    GET    /backtests/{run_id}/orders  (?limit=&offset=)
    GET    /backtests/{run_id}/fills
    GET    /backtests/{run_id}/trades

Runs execute in a background thread pool; everything is persisted to SQLite.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal, TypeVar

from fastapi import FastAPI, HTTPException, Query, Request, status
from pydantic import BaseModel

from qbt import __version__
from qbt.api.service import BacktestService, ConfigError, Conflict, Settings
from qbt.logging_config import configure_logging
from qbt.persistence.sqlite import RunNotFound
from qbt.run_config import BacktestConfig


class SubmitResponse(BaseModel):
    run_id: str
    status: Literal["queued"] = "queued"
    links: dict[str, str]


class RunStatus(BaseModel):
    run_id: str
    strategy: str
    label: str | None
    status: Literal["queued", "running", "completed", "failed"]
    progress: float
    created_at: str
    started_at: str | None
    finished_at: str | None
    error: str | None
    data_hash: str | None
    result_hash: str | None
    runtime_s: float | None
    config: dict[str, Any]


T = TypeVar("T")

Limit = Annotated[int, Query(ge=1, le=10_000)]
Offset = Annotated[int, Query(ge=0)]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(os.environ.get("QBT_LOG_LEVEL", "INFO"))
        app.state.service = BacktestService(settings)
        yield
        app.state.service.shutdown(wait=False)

    app = FastAPI(
        title="quant-backtester",
        version=__version__,
        description="Event-driven backtesting engine for NSE equities and index futures.",
        lifespan=lifespan,
    )

    def svc(request: Request) -> BacktestService:
        s: BacktestService = request.app.state.service
        return s

    def guard(fn: Callable[[], T]) -> T:
        try:
            return fn()
        except RunNotFound:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "run not found") from None
        except Conflict as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None

    @app.get("/health")
    def health(request: Request) -> dict[str, Any]:
        s = svc(request)
        return {
            "status": "ok",
            "version": __version__,
            "strategies": len(s.strategies()),
            "local_symbols": len(s.store.symbols()),
            "db_tables": s.repo.table_names(),
        }

    @app.get("/strategies")
    def strategies(request: Request) -> list[dict[str, Any]]:
        return svc(request).strategies()

    @app.post("/backtests", status_code=status.HTTP_202_ACCEPTED)
    def submit(config: BacktestConfig, request: Request) -> SubmitResponse:
        try:
            run_id = svc(request).submit(config)
        except ConfigError as exc:
            raise HTTPException(422, str(exc)) from None
        base = f"/backtests/{run_id}"
        return SubmitResponse(
            run_id=run_id,
            links={
                "status": base,
                "results": f"{base}/results",
                "orders": f"{base}/orders",
                "fills": f"{base}/fills",
                "trades": f"{base}/trades",
            },
        )

    @app.get("/backtests")
    def list_runs(
        request: Request,
        status_: Annotated[
            Literal["queued", "running", "completed", "failed"] | None, Query(alias="status")
        ] = None,
        limit: Limit = 100,
    ) -> list[dict[str, Any]]:
        return svc(request).repo.list_runs(status=status_, limit=limit)

    @app.get("/backtests/{run_id}")
    def get_status(run_id: str, request: Request) -> RunStatus:
        return RunStatus(**guard(lambda: svc(request).status(run_id)))

    @app.delete("/backtests/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete(run_id: str, request: Request) -> None:
        guard(lambda: svc(request).delete(run_id))

    @app.get("/backtests/{run_id}/results")
    def results(run_id: str, request: Request) -> dict[str, Any]:
        return guard(lambda: svc(request).results(run_id))

    def _table(name: str) -> Callable[..., list[dict[str, Any]]]:
        def endpoint(
            run_id: str, request: Request, limit: Limit = 1000, offset: Offset = 0
        ) -> list[dict[str, Any]]:
            s = svc(request)
            guard(lambda: s.status(run_id))
            getter = getattr(s.repo, f"get_{name}")
            rows: list[dict[str, Any]] = getter(run_id, limit=limit, offset=offset)
            return rows

        endpoint.__name__ = f"get_{name}"
        return endpoint

    for name in ("orders", "fills", "trades"):
        app.get(f"/backtests/{{run_id}}/{name}")(_table(name))

    return app


app = create_app()
