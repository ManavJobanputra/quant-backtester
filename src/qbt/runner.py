"""High-level entry point: config + data -> engine -> analytics -> :class:`BacktestResult`.

The runner is the only place that knows how all core components fit together;
the API, persistence and research tools call :func:`run_backtest` and nothing
deeper.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from qbt.analytics.metrics import compute_metrics
from qbt.analytics.trades import round_trips
from qbt.data.handler import DataHandler
from qbt.data.store import LocalStore, resolve_symbols, snapshot_hash
from qbt.data.validation import clean_ohlcv
from qbt.engine import Engine, EngineResult
from qbt.execution.costs import CostModel, IndianCostModel, ZeroCostModel
from qbt.execution.slippage import make_slippage
from qbt.logging_config import log_context
from qbt.portfolio.construction import make_sizer
from qbt.portfolio.risk import RiskLimits
from qbt.run_config import BacktestConfig
from qbt.strategy import get_strategy

log = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    config: BacktestConfig
    equity_curve: pd.DataFrame
    orders: pd.DataFrame
    fills: pd.DataFrame
    trades: pd.DataFrame
    metrics: dict[str, Any]
    validation: dict[str, dict[str, int]]
    data_hash: str
    result_hash: str
    runtime_s: float
    engine_runtime_s: float
    symbols: list[str]
    event_counts: dict[str, int] = field(default_factory=dict)

    @property
    def returns(self) -> pd.Series:
        return self.equity_curve["equity"].pct_change().dropna()


def _orders_frame(res: EngineResult) -> pd.DataFrame:
    rows = [
        {
            "order_id": o.order_id,
            "symbol": o.symbol,
            "side": o.side.value,
            "order_type": o.order_type.value,
            "quantity": o.quantity,
            "limit_price": o.limit_price,
            "stop_price": o.stop_price,
            "tif": o.tif.value,
            "status": o.status.value,
            "filled_qty": o.filled_qty,
            "avg_fill_price": o.avg_fill_price,
            "created_at": o.created_at,
            "updated_at": o.updated_at,
            "reason": o.reason,
        }
        for o in res.orders
    ]
    return pd.DataFrame(rows)


def _fills_frame(res: EngineResult) -> pd.DataFrame:
    rows = [
        {
            "fill_id": f.fill_id,
            "order_id": f.order_id,
            "timestamp": f.timestamp,
            "symbol": f.symbol,
            "side": f.side.value,
            "quantity": f.quantity,
            "price": f.price,
            "reference_price": f.reference_price,
            "multiplier": f.multiplier,
            "brokerage": f.costs.brokerage,
            "stt": f.costs.stt,
            "exchange": f.costs.exchange,
            "sebi": f.costs.sebi,
            "stamp": f.costs.stamp,
            "gst": f.costs.gst,
            "total_cost": f.costs.total,
            "is_roll": f.is_roll,
        }
        for f in res.fills
    ]
    return pd.DataFrame(rows)


def result_hash(curve: pd.DataFrame, fills: pd.DataFrame) -> str:
    """Hash of every fill and every equity value, using exact float bit patterns."""
    h = hashlib.sha256()
    equity = curve["equity"].to_numpy(dtype="float64")
    for ts, eq in zip(curve.index, equity, strict=True):
        h.update(f"{pd.Timestamp(ts).isoformat()}|{float(eq).hex()}\n".encode())
    if len(fills):
        q = fills["quantity"].to_numpy(dtype="float64")
        p = fills["price"].to_numpy(dtype="float64")
        c = fills["total_cost"].to_numpy(dtype="float64")
        for k, (fid, sym, side) in enumerate(
            zip(fills["fill_id"], fills["symbol"], fills["side"], strict=True)
        ):
            h.update(
                f"{fid}|{sym}|{side}|{float(q[k]).hex()}|{float(p[k]).hex()}|"
                f"{float(c[k]).hex()}\n".encode()
            )
    return h.hexdigest()


def load_frames(config: BacktestConfig, store: LocalStore) -> dict[str, pd.DataFrame]:
    symbols = resolve_symbols(config.symbols)
    start = str(config.start) if config.start else None
    end = str(config.end) if config.end else None
    return store.load_many(symbols, start, end)


def run_backtest(
    config: BacktestConfig,
    *,
    frames: Mapping[str, pd.DataFrame] | None = None,
    store: LocalStore | None = None,
    progress: Callable[[float], None] | None = None,
    cost_model: CostModel | None = None,
    record_events: bool = False,
) -> BacktestResult:
    t0 = time.perf_counter()
    if frames is None:
        if store is None:
            raise ValueError("provide frames or a store")
        frames = load_frames(config, store)
    strategy_cls = get_strategy(config.strategy)
    strategy = strategy_cls(**config.params)
    with log_context(strategy=config.strategy, config_hash=config.config_hash()[:12]):
        cleaned: dict[str, pd.DataFrame] = {}
        validation: dict[str, dict[str, int]] = {}
        for sym, raw in frames.items():
            df = raw.copy()
            df.index = pd.DatetimeIndex(df.index)
            if config.start:
                df = df[df.index >= pd.Timestamp(config.start)]
            if config.end:
                df = df[df.index <= pd.Timestamp(config.end)]
            if df.empty:
                continue
            clean, rep = clean_ohlcv(df, sym, strict=config.strict_validation)
            cleaned[sym] = clean
            validation[sym] = rep.summary()
            if not rep.ok:
                log.warning("data issues", extra={"symbol": sym, "issues": rep.summary()})
        if not cleaned:
            raise ValueError("no data in the requested range")
        data_hash = snapshot_hash(cleaned)
        if cost_model is None:
            cost_model = (
                IndianCostModel(scale=config.costs.scale)
                if config.costs.enabled
                else ZeroCostModel()
            )
        slip = make_slippage(
            config.slippage.model,
            **(
                {"bps": config.slippage.bps}
                if config.slippage.model == "fixed_bps"
                else {"base_bps": config.slippage.base_bps, "k_bps": config.slippage.k_bps}
                if config.slippage.model == "volume"
                else {}
            ),
        )
        sizer_name = config.sizer or strategy_cls.default_sizer
        sizer_params = config.sizer_params or (
            strategy_cls.default_sizer_params if config.sizer is None else {}
        )
        engine = Engine(
            DataHandler(cleaned),
            strategy,
            make_sizer(sizer_name, **sizer_params),
            initial_cash=config.initial_capital,
            cost_model=cost_model,
            slippage=slip,
            risk=RiskLimits(**config.risk.model_dump()),
            latency_bars=config.execution.latency_bars,
            max_participation=config.execution.max_participation,
            min_trade_frac=config.min_trade_frac,
            progress=progress,
            record_events=record_events,
        )
        res = engine.run()
        curve = res.equity_curve
        bar_of = {ts: i for i, ts in enumerate(curve.index)}
        trades = round_trips(res.fills, bar_of)
        metrics = compute_metrics(curve, trades)
        metrics["n_orders"] = len(res.orders)
        metrics["n_fills"] = sum(1 for f in res.fills if not f.is_roll)
        metrics["n_rejected"] = sum(1 for o in res.orders if o.status.value == "REJECTED")
        fills = _fills_frame(res)
        out = BacktestResult(
            config=config,
            equity_curve=curve,
            orders=_orders_frame(res),
            fills=fills,
            trades=trades,
            metrics=metrics,
            validation=validation,
            data_hash=data_hash,
            result_hash=result_hash(curve, fills),
            runtime_s=time.perf_counter() - t0,
            engine_runtime_s=res.runtime_s,
            symbols=sorted(cleaned),
            event_counts=res.event_counts,
        )
        log.info(
            "backtest finished",
            extra={"sharpe": metrics["sharpe"], "result_hash": out.result_hash[:12]},
        )
        return out
