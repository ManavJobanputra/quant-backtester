"""Fetch the real NSE datasets used by the reference backtests into ``data/``.

* NIFTY 50 current constituents (``.NS``) + ``^NSEI`` + ``^NSEBANK`` daily bars from
  Yahoo Finance (split/dividend adjusted).
* NSE F&O bhavcopy (index futures rows only) for NIFTY and BANKNIFTY, one request per
  trading day with a polite delay, turned into forward-adjusted continuous
  front-month series ``NIFTY_FUT`` and ``BANKNIFTY_FUT``.
* ``rates``: India 3-month interbank rate (OECD via FRED, monthly) -> daily risk-free
  series ``IN_3M`` (one-month publication lag; two known-bad months interpolated).
* ``benchmark``: ``NIFTYBEES.NS`` (NIFTY 50 index ETF, distribution-adjusted by Yahoo), the
  investable total-return proxy for NIFTY 50.
* ``pit``: daily bars for every stock that was in NIFTY 50 at some point since 2015
  (``qbt.data.universe.nifty50_membership_intervals``), for the survivorship analysis.

Everything is cached under ``data/cache``; re-running only downloads what is missing.
Raw and processed data are gitignored (never committed).

Usage::

    python scripts/fetch_data.py --what equities
    python scripts/fetch_data.py --what futures --fo-start 2019-01-01
    python scripts/fetch_data.py --what rates
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from qbt.data.futures import build_continuous
from qbt.data.rates import prepare_monthly_rf
from qbt.data.sources import FRED_INDIA_3M, FredSource, NSEFOBhavcopySource, YFinanceSource
from qbt.data.store import LocalStore
from qbt.data.universe import load_universe, nifty50_membership_intervals
from qbt.logging_config import configure_logging

log = logging.getLogger("fetch_data")

INDEX_TICKERS = ["^NSEI", "^NSEBANK"]
BENCHMARK_TICKERS = ["NIFTYBEES.NS"]


def _fetch_symbols(root: Path, symbols: list[str], start: str, end: str) -> dict[str, object]:
    src = YFinanceSource(root / "cache")
    store = LocalStore(root)
    ok, failed = [], {}
    for sym in symbols:
        try:
            df = src.fetch(sym, start, end)
            store.save(sym, df)
            ok.append(sym)
            log.info("fetched", extra={"symbol": sym, "rows": len(df)})
        except Exception as exc:
            failed[sym] = repr(exc)[:200]
            log.error("fetch failed", extra={"symbol": sym, "error": repr(exc)[:200]})
    return {"ok": ok, "failed": failed}


def fetch_rates(root: Path) -> dict[str, object]:
    monthly = FredSource(root / "cache").fetch(FRED_INDIA_3M)
    daily, overrides = prepare_monthly_rf(monthly)
    LocalStore(root).save_rates("IN_3M", daily)
    return {
        "series": FRED_INDIA_3M,
        "source": "OECD Financial Market data via FRED (fredgraph.csv)",
        "first": str(monthly.index[0].date()),
        "last": str(monthly.index[-1].date()),
        "months": len(monthly),
        "overrides_pct": overrides,
        "lag_months": 1,
    }


def fetch_pit(root: Path, start: str, end: str) -> dict[str, object]:
    """Former NIFTY 50 members (current members are fetched with the equities)."""
    current = {f"{s}.NS" for s in load_universe("nifty50")}
    former = sorted(set(nifty50_membership_intervals()) - current)
    return _fetch_symbols(root, former, start, end)


def fetch_equities(root: Path, start: str, end: str) -> dict[str, object]:
    src = YFinanceSource(root / "cache")
    store = LocalStore(root)
    symbols = [f"{s}.NS" for s in load_universe("nifty50")] + INDEX_TICKERS
    ok, failed = [], {}
    for sym in symbols:
        try:
            df = src.fetch(sym, start, end)
            store.save(sym, df)
            ok.append(sym)
            log.info("fetched", extra={"symbol": sym, "rows": len(df)})
        except Exception as exc:
            failed[sym] = repr(exc)[:200]
            log.error("fetch failed", extra={"symbol": sym, "error": repr(exc)[:200]})
    return {"ok": ok, "failed": failed}


def fetch_futures(root: Path, start: str, end: str) -> dict[str, object]:
    store = LocalStore(root)
    nifty = store.load("^NSEI", start, end)  # trading calendar = NIFTY index sessions
    days = [d.date() for d in nifty.index]
    src = NSEFOBhavcopySource(root / "cache", polite_delay=1.0)
    errors: dict[str, str] = {}

    def on_error(d: date, exc: Exception) -> None:
        errors[d.isoformat()] = repr(exc)[:200]
        log.error("bhavcopy failed", extra={"day": d.isoformat(), "error": repr(exc)[:200]})

    total = len(days)
    for i, d in enumerate(days):
        if i % 50 == 0:
            log.info("progress", extra={"done": i, "total": total})
        src.fetch_range([d], on_error=on_error)
    contracts = src.fetch_range([d for d in days if d.isoformat() not in errors])
    out: dict[str, object] = {
        "days_requested": total,
        "days_failed": len(errors),
        "failed_days": errors,
    }
    for sym in ("NIFTY", "BANKNIFTY"):
        cont = build_continuous(contracts, sym)
        cont = cont.drop(columns=["expiry"]).assign(expiry=cont["expiry"].astype(str))
        store.save(f"{sym}_FUT", cont)
        out[sym] = {
            "rows": len(cont),
            "first": str(cont.index[0].date()),
            "last": str(cont.index[-1].date()),
            "rolls": int(cont["roll"].sum()),
        }
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", default="data")
    p.add_argument(
        "--what",
        choices=["equities", "futures", "rates", "benchmark", "pit", "all"],
        default="all",
    )
    p.add_argument("--start", default="2015-01-01")
    p.add_argument("--end", default="2026-12-01", help="exclusive end for yfinance")
    p.add_argument("--fo-start", default="2019-01-01")
    args = p.parse_args(argv)
    configure_logging()
    root = Path(args.root)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if args.what in ("equities", "all"):
        manifest["equities"] = {
            "start": args.start,
            "end_exclusive": args.end,
            **fetch_equities(root, args.start, args.end),
        }
    if args.what in ("rates", "all"):
        manifest["rates"] = fetch_rates(root)
    if args.what in ("benchmark", "all"):
        manifest["benchmark"] = _fetch_symbols(root, BENCHMARK_TICKERS, args.start, args.end)
    if args.what in ("pit", "all"):
        manifest["pit"] = fetch_pit(root, args.start, args.end)
    if args.what in ("futures", "all"):
        end_incl = str((pd.Timestamp(args.end) - pd.Timedelta(days=1)).date())
        manifest["futures"] = {
            "start": args.fo_start,
            **fetch_futures(root, args.fo_start, end_incl),
        }
    manifest["fetched_at_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    root.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))
    print(
        json.dumps(
            {k: v for k, v in manifest.items() if k != "futures"}
            | {
                "futures": {
                    k: v for k, v in manifest.get("futures", {}).items() if k != "failed_days"
                }
            },
            indent=2,
            default=str,
        )[:4000]
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
