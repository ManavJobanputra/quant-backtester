"""Run every reference backtest and research analysis on REAL data -> reports/results.json.

This script is the single source of every number in RESULTS.md and the README.
It never invents values: anything it cannot compute is written as null.

Usage::

    python scripts/fetch_data.py               # once (cached)
    python scripts/run_reference_backtests.py  # ~minutes
    python scripts/make_report.py              # RESULTS.md + README block
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import math
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from qbt.analytics.pool import AlphaPool
from qbt.analytics.stats import bootstrap_sharpe_ci, probabilistic_sharpe_ratio
from qbt.data.store import LocalStore, resolve_symbols, snapshot_hash
from qbt.data.validation import nse_calendar_from_reference, validate_ohlcv
from qbt.logging_config import configure_logging
from qbt.research import (
    cost_sensitivity,
    evaluate_window,
    participation_stats,
    run_sweep,
    walk_forward,
)
from qbt.run_config import BacktestConfig, CostConfig, SlippageConfig
from qbt.runner import BacktestResult, run_backtest

log = logging.getLogger("reference")

# Data starts at *_START; every strategy and benchmark is scored from *_LIVE on, after
# the longest warm-up (300 bars) so no row compares a flat warm-up with an invested one.
EQ_START, EQ_END = "2015-01-01", "2026-11-30"
EQ_LIVE = "2016-04-01"
EQ_IS_END, EQ_OOS_START = "2021-12-31", "2022-01-01"
FUT_START, FUT_END = "2019-01-01", "2026-11-30"
FUT_LIVE = "2020-04-01"
FUT_IS_END, FUT_OOS_START = "2022-12-31", "2023-01-01"
CAPITAL = 10_000_000.0  # Rs 1 crore

STRATEGIES: list[dict[str, Any]] = [
    {
        "key": "ma_crossover_nifty50",
        "universe": "NIFTY50 (current constituents)",
        "config": {
            "strategy": "ma_crossover",
            "params": {"fast": 50, "slow": 200},
            "symbols": ["NIFTY50"],
        },
        "period": (EQ_START, EQ_END, EQ_IS_END, EQ_OOS_START, EQ_LIVE),
        "sweep": {"fast": [20, 50, 100], "slow": [100, 200, 300]},
    },
    {
        "key": "xs_momentum_nifty50",
        "universe": "NIFTY50 (current constituents)",
        "config": {"strategy": "xs_momentum", "symbols": ["NIFTY50"]},
        "period": (EQ_START, EQ_END, EQ_IS_END, EQ_OOS_START, EQ_LIVE),
        "sweep": {"lookback": [63, 126, 252], "skip": [0, 21], "rebalance_every": [21, 63]},
    },
    {
        "key": "zscore_reversion_nifty50",
        "universe": "NIFTY50 (current constituents)",
        "config": {"strategy": "zscore_reversion", "symbols": ["NIFTY50"]},
        "period": (EQ_START, EQ_END, EQ_IS_END, EQ_OOS_START, EQ_LIVE),
        "sweep": {"lookback": [10, 20, 40], "entry_z": [1.5, 2.0, 2.5]},
    },
    {
        "key": "index_futures_trend",
        "universe": "NIFTY_FUT + BANKNIFTY_FUT (continuous, NSE bhavcopy)",
        "config": {"strategy": "index_futures_trend", "symbols": ["NIFTY_FUT", "BANKNIFTY_FUT"]},
        "period": (FUT_START, FUT_END, FUT_IS_END, FUT_OOS_START, FUT_LIVE),
        "sweep": {"fast": [10, 20, 30], "slow": [50, 75, 100]},
        "futures": True,
    },
]
BENCHMARKS: list[dict[str, Any]] = [
    {
        "key": "equal_weight_nifty50",
        "universe": "NIFTY50 (current constituents), monthly rebalanced",
        "config": {"strategy": "equal_weight", "symbols": ["NIFTY50"]},
        "period": (EQ_START, EQ_END, EQ_IS_END, EQ_OOS_START, EQ_LIVE),
    },
    {
        "key": "buy_and_hold_nifty_index",
        "universe": "^NSEI (price index, no dividends)",
        "config": {"strategy": "buy_and_hold", "symbols": ["^NSEI"]},
        "period": (EQ_START, EQ_END, EQ_IS_END, EQ_OOS_START, EQ_LIVE),
    },
    {
        "key": "buy_and_hold_nifty_futures",
        "universe": "NIFTY_FUT (1x notional, rolled)",
        "config": {
            "strategy": "buy_and_hold",
            "symbols": ["NIFTY_FUT"],
            "sizer": "signed_equal",
            "sizer_params": {"gross": 1.0},
        },
        "period": (FUT_START, FUT_END, FUT_IS_END, FUT_OOS_START, FUT_LIVE),
        "futures": True,
    },
]

KEEP = [
    "start",
    "end",
    "bars",
    "total_return",
    "cagr",
    "ann_vol",
    "sharpe",
    "sortino",
    "max_drawdown",
    "calmar",
    "annual_turnover",
    "total_costs",
    "exposure_time",
    "avg_gross_leverage",
    "n_trades",
    "win_rate",
    "n_orders",
    "n_fills",
    "n_rejected",
]


def clean(x: Any) -> Any:
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [clean(v) for v in x]
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.floating | float):
        f = float(x)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(x, pd.Timestamp):
        return str(x.date())
    return x


def pick(m: dict[str, Any]) -> dict[str, Any]:
    return {k: m.get(k) for k in KEEP if k in m}


def machine_info() -> dict[str, Any]:
    cpu = platform.processor()
    with contextlib.suppress(Exception):
        cpu = (
            subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            or cpu
        )
    mem = None
    with contextlib.suppress(Exception):
        mem = (
            int(
                subprocess.run(
                    ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=True
                ).stdout.strip()
            )
            / 2**30
        )
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "memory_gb": mem,
        "python": platform.python_version(),
    }


def git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return None


def data_summary(
    store: LocalStore, symbols: list[str], start: str, end: str, calendar: pd.DatetimeIndex | None
) -> dict[str, Any]:
    frames = store.load_many(symbols, start, end)
    issues: dict[str, int] = {}
    per_symbol_issues: dict[str, dict[str, int]] = {}
    for s, df in frames.items():
        rep = validate_ohlcv(df, s, calendar=calendar)
        summ = rep.summary()
        if summ:
            per_symbol_issues[s] = summ
        for k, v in summ.items():
            issues[k] = issues.get(k, 0) + v
    firsts = {s: df.index[0] for s, df in frames.items() if len(df)}
    late = {
        s: str(d.date())
        for s, d in firsts.items()
        if d > pd.Timestamp(start) + pd.Timedelta(days=10)
    }
    return {
        "n_symbols": len(frames),
        "first_date": str(min(firsts.values()).date()),
        "last_date": str(max(df.index[-1] for df in frames.values()).date()),
        "total_bars": int(sum(len(df) for df in frames.values())),
        "symbols_listed_after_start": late,
        "validation_issue_totals": issues,
        "validation_issues_by_symbol": per_symbol_issues,
        "data_hash": snapshot_hash(frames),
    }


def run_one(spec: dict[str, Any], store: LocalStore, *, research: bool) -> dict[str, Any]:
    start, end, is_end, oos_start, live = spec["period"]
    cfg = BacktestConfig(
        **spec["config"], start=start, end=end, initial_capital=CAPITAL, label=spec["key"]
    )
    frames = store.load_many(resolve_symbols(cfg.symbols), start, end)
    t0 = time.perf_counter()
    win = evaluate_window(cfg, frames, live, end)
    full = win.result
    log.info("full run", extra={"key": spec["key"], "s": round(time.perf_counter() - t0, 2)})
    r = win.returns.to_numpy()
    fills = full.fills
    in_win = fills[fills["timestamp"] >= pd.Timestamp(live)] if len(fills) else fills
    out: dict[str, Any] = {
        "key": spec["key"],
        "strategy": cfg.strategy,
        "universe": spec["universe"],
        "n_instruments": len(full.symbols),
        "config": cfg.model_dump(mode="json"),
        "data_window": [start, end],
        "full": pick(win.metrics),
        "full_psr": probabilistic_sharpe_ratio(r),
        "full_sharpe_ci95": list(bootstrap_sharpe_ci(r, n_boot=1000, seed=cfg.seed)),
        "result_hash": full.result_hash,
        "data_hash": full.data_hash,
        "engine_runtime_s": full.engine_runtime_s,
        "costs_breakdown": {
            k: float(in_win[k].sum()) if len(in_win) else 0.0
            for k in ("brokerage", "stt", "exchange", "sebi", "stamp", "gst")
        },
        "roll_fills": int(in_win["is_roll"].sum()) if len(in_win) else 0,
    }
    nocost = evaluate_window(
        cfg.model_copy(
            update={"costs": CostConfig(enabled=False), "slippage": SlippageConfig(model="none")}
        ),
        frames,
        live,
        end,
    )
    out["frictionless"] = pick(nocost.metrics)
    is_w = evaluate_window(cfg, frames, live, is_end)
    oos_w = evaluate_window(cfg, frames, oos_start, end)
    out["in_sample"] = {"window": [live, is_end], **pick(is_w.metrics)}
    out["out_of_sample"] = {"window": [oos_start, end], **pick(oos_w.metrics)}
    out["capacity"] = participation_stats(in_win, frames, CAPITAL)
    out["_returns"] = win.returns
    if research and "sweep" in spec:
        sw = run_sweep(cfg, spec["sweep"], frames, live, is_end, seed=cfg.seed)
        best_cfg = cfg.model_copy(update={"params": {**cfg.params, **sw.best_params}})
        best_oos = evaluate_window(best_cfg, frames, oos_start, end)
        out["sweep"] = {
            "grid": spec["sweep"],
            "selection_window": [live, is_end],
            **sw.summary(),
            "trials": sw.trials.drop(columns=["error"]).to_dict("records"),
            "best_params_oos": {"window": [oos_start, end], **pick(best_oos.metrics)},
        }
        out["cost_sensitivity"] = cost_sensitivity(cfg, frames, window=(live, end))
    return out


def runtime_benchmark(store: LocalStore, repeats: int) -> dict[str, Any]:
    cfg = BacktestConfig(
        strategy="xs_momentum",
        symbols=["NIFTY50"],
        start=EQ_START,
        end=EQ_END,
        initial_capital=CAPITAL,
    )
    frames = store.load_many(resolve_symbols(cfg.symbols), EQ_START, EQ_END)
    totals, engine = [], []
    res: BacktestResult | None = None
    for _ in range(repeats):
        t0 = time.perf_counter()
        res = run_backtest(cfg, frames=frames)
        totals.append(time.perf_counter() - t0)
        engine.append(res.engine_runtime_s)
    assert res is not None
    return {
        "what": "xs_momentum on 50 NIFTY stocks, daily bars "
        f"{EQ_START}..{EQ_END}, data already in memory",
        "bars": len(res.equity_curve),
        "instruments": len(res.symbols),
        "repeats": repeats,
        "median_total_s": statistics.median(totals),
        "median_engine_s": statistics.median(engine),
        "all_total_s": totals,
        "events": res.event_counts,
    }


def futures_lot_sizes(root: Path) -> dict[str, Any]:
    p = root / "cache" / "nse_fo"
    frames = [pd.read_parquet(f) for f in sorted(p.glob("*.parquet"))]
    frames = [f for f in frames if len(f)]
    if not frames:
        return {}
    df = pd.concat(frames)
    df = df.dropna(subset=["lot_size"])
    out = {}
    for sym, g in df.groupby("symbol"):
        spans = []
        for lot, gg in g.groupby("lot_size"):
            spans.append(
                {
                    "lot_size": int(lot),
                    "first_seen": str(gg["trade_date"].min().date()),
                    "last_seen": str(gg["trade_date"].max().date()),
                }
            )
        out[str(sym)] = sorted(spans, key=lambda x: x["first_seen"])
    return out


def carry_vs_spot(store: LocalStore) -> dict[str, Any]:
    """Measured gap between the index and its (forward-adjusted) continuous future over the
    futures scoring window. The engine credits no interest on idle collateral, so futures
    returns lag spot by roughly this cost of carry."""
    out = {}
    for fut, spot in (("NIFTY_FUT", "^NSEI"), ("BANKNIFTY_FUT", "^NSEBANK")):
        f = store.load(fut, FUT_LIVE, FUT_END)["close"]
        s = store.load(spot, FUT_LIVE, FUT_END)["close"]
        yrs = (len(f) - 1) / 252
        fc = (f.iloc[-1] / f.iloc[0]) ** (1 / yrs) - 1
        sc = (s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1
        out[fut] = {
            "spot": spot,
            "window": [FUT_LIVE, FUT_END],
            "spot_cagr": sc,
            "futures_cagr": fc,
            "implied_carry_per_year": (1 + sc) / (1 + fc) - 1,
        }
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default="data")
    ap.add_argument("--out", default="reports/results.json")
    ap.add_argument("--no-research", action="store_true")
    ap.add_argument("--no-walk-forward", action="store_true")
    ap.add_argument("--repeats", type=int, default=5)
    args = ap.parse_args(argv)
    configure_logging("WARNING")
    logging.getLogger("reference").setLevel("INFO")
    root = Path(args.root)
    store = LocalStore(root)
    manifest = (
        json.loads((root / "manifest.json").read_text())
        if (root / "manifest.json").exists()
        else {}
    )
    t_start = time.perf_counter()
    have_futures = store.has("NIFTY_FUT") and store.has("BANKNIFTY_FUT")

    calendar = nse_calendar_from_reference(store.load("^NSEI", EQ_START, EQ_END))
    eq_syms = resolve_symbols(["NIFTY50"])
    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "machine": machine_info(),
        "capital": CAPITAL,
        "data": {
            "equities": {
                "source": "Yahoo Finance via yfinance, split/dividend adjusted",
                **data_summary(store, eq_syms, EQ_START, EQ_END, calendar),
            },
            "indices": data_summary(store, ["^NSEI", "^NSEBANK"], EQ_START, EQ_END, calendar),
            "fetch_manifest": {k: v for k, v in manifest.items() if k in ("fetched_at_utc",)},
        },
        "splits": {
            "equities": {
                "in_sample": [EQ_LIVE, EQ_IS_END],
                "out_of_sample": [EQ_OOS_START, EQ_END],
            },
            "futures": {
                "in_sample": [FUT_LIVE, FUT_IS_END],
                "out_of_sample": [FUT_OOS_START, FUT_END],
            },
        },
    }
    if have_futures:
        fut_frames = store.load_many(["NIFTY_FUT", "BANKNIFTY_FUT"], FUT_START, FUT_END)
        fm = manifest.get("futures", {})
        report["data"]["futures"] = {
            "source": "NSE F&O bhavcopy (legacy via jugaad-data, UDiFF via nselib)",
            **data_summary(store, ["NIFTY_FUT", "BANKNIFTY_FUT"], FUT_START, FUT_END, calendar),
            "rolls": {s: int(df["roll"].sum()) for s, df in fut_frames.items()},
            "bhavcopy_days_requested": fm.get("days_requested"),
            "bhavcopy_days_failed": fm.get("days_failed"),
            "failed_days": sorted(fm.get("failed_days", {}))[:50],
            "lot_sizes_observed_udiff": futures_lot_sizes(root),
            "carry_vs_spot": carry_vs_spot(store),
        }

    results, pool = [], AlphaPool()
    for spec in STRATEGIES + BENCHMARKS:
        if spec.get("futures") and not have_futures:
            results.append({"key": spec["key"], "skipped": "futures data not available"})
            continue
        res = run_one(spec, store, research=not args.no_research and spec in STRATEGIES)
        rets = res.pop("_returns")
        if spec in STRATEGIES:
            pool.add(spec["key"], rets)
        else:
            pool_bench = rets
            res["is_benchmark"] = True
            if spec["key"] == "buy_and_hold_nifty_index":
                report["_nifty_bh"] = pool_bench
        results.append(res)
    report["strategies"] = results

    # alpha pool on the common (futures) period
    frame = pool.frame()
    if len(frame.columns) > 1:
        corr = frame.corr()
        marg = {}
        for k in frame.columns:
            others = AlphaPool({c: frame[c] for c in frame.columns if c != k})
            ev = others.evaluate(k, frame[k])
            marg[k] = {
                "max_abs_corr": ev["max_abs_corr"],
                "pool_sharpe_without": ev.get("pool_sharpe_without"),
                "pool_sharpe_with": ev.get("pool_sharpe_with"),
                "marginal_sharpe": ev.get("marginal_sharpe"),
            }
        nifty = report.pop("_nifty_bh", None)
        corr_to_nifty = (
            {k: float(frame[k].corr(nifty.reindex(frame.index))) for k in frame.columns}
            if nifty is not None
            else {}
        )
        report["alpha_pool"] = {
            "overlap": [str(frame.index[0].date()), str(frame.index[-1].date())],
            "overlap_days": len(frame),
            "correlation": corr.round(4).to_dict(),
            "marginal": marg,
            "corr_to_nifty_index": corr_to_nifty,
        }
    report.pop("_nifty_bh", None)

    if not args.no_walk_forward and not args.no_research:
        wf: dict[str, Any] = {}
        if have_futures:
            base = BacktestConfig(
                strategy="index_futures_trend",
                symbols=["NIFTY_FUT", "BANKNIFTY_FUT"],
                initial_capital=CAPITAL,
            )
            ff = store.load_many(["NIFTY_FUT", "BANKNIFTY_FUT"], FUT_START, FUT_END)
            wf["index_futures_trend"] = walk_forward(
                base,
                {"fast": [10, 20, 50], "slow": [50, 100, 200]},
                ff,
                train_years=2,
                test_years=1,
                data_start=FUT_LIVE,
            ).summary()
        base = BacktestConfig(strategy="xs_momentum", symbols=["NIFTY50"], initial_capital=CAPITAL)
        ef = store.load_many(eq_syms, EQ_START, EQ_END)
        wf["xs_momentum_nifty50"] = walk_forward(
            base,
            {"lookback": [126, 252], "skip": [0, 21]},
            ef,
            train_years=3,
            test_years=1,
            data_start=EQ_LIVE,
        ).summary()
        report["walk_forward"] = wf

    report["runtime_benchmark"] = runtime_benchmark(store, args.repeats)
    report["script_runtime_s"] = time.perf_counter() - t_start
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(clean(report), indent=2, default=str))
    print(f"wrote {out} in {report['script_runtime_s']:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
