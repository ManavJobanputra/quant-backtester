"""Local on-disk store of processed daily bars (one parquet file per symbol).

Layout::

    <root>/processed/daily/<SAFE_SYMBOL>.parquet   # index: date; cols: open high low close volume

The store is the boundary between "fetching" (network, :mod:`qbt.data.sources`)
and "simulation" (offline, deterministic). Backtests only ever read the store.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from qbt.data.universe import load_universe, nifty50_membership_intervals


def safe_name(symbol: str) -> str:
    return symbol.replace("^", "IDX_").replace("/", "_").replace("&", "AND")


class LocalStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.daily_dir = self.root / "processed" / "daily"

    def path(self, symbol: str) -> Path:
        return self.daily_dir / f"{safe_name(symbol)}.parquet"

    def save(self, symbol: str, df: pd.DataFrame) -> Path:
        self.daily_dir.mkdir(parents=True, exist_ok=True)
        p = self.path(symbol)
        df.to_parquet(p)
        return p

    def has(self, symbol: str) -> bool:
        return self.path(symbol).exists()

    def load(self, symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        p = self.path(symbol)
        if not p.exists():
            raise FileNotFoundError(
                f"no local data for {symbol!r} at {p}; run `python scripts/fetch_data.py` first"
            )
        df = pd.read_parquet(p)
        df.index = pd.DatetimeIndex(df.index)
        if start is not None:
            df = df[df.index >= pd.Timestamp(start)]
        if end is not None:
            df = df[df.index <= pd.Timestamp(end)]
        return df

    def load_many(
        self, symbols: Iterable[str], start: str | None = None, end: str | None = None
    ) -> dict[str, pd.DataFrame]:
        return {s: self.load(s, start, end) for s in symbols}

    # -- risk-free rate series (daily simple returns; see qbt.data.rates) ----------
    def rates_path(self, name: str) -> Path:
        return self.root / "processed" / "rates" / f"{safe_name(name)}.parquet"

    def save_rates(self, name: str, rf_daily: pd.Series) -> Path:
        p = self.rates_path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        rf_daily.rename("rf_daily").to_frame().to_parquet(p)
        return p

    def has_rates(self, name: str) -> bool:
        return self.rates_path(name).exists()

    def load_rates(self, name: str) -> pd.Series:
        p = self.rates_path(name)
        if not p.exists():
            raise FileNotFoundError(
                f"no risk-free series {name!r} at {p}; run scripts/fetch_data.py"
            )
        s = pd.read_parquet(p)["rf_daily"].astype(float)
        s.index = pd.DatetimeIndex(s.index)
        return s.sort_index()

    def symbols(self) -> list[str]:
        if not self.daily_dir.exists():
            return []
        return sorted(p.stem for p in self.daily_dir.glob("*.parquet"))


def resolve_symbols(symbols: Iterable[str]) -> list[str]:
    """Expand universe aliases. ``"NIFTY50"`` -> the 50 current ``.NS`` tickers;
    ``"NIFTY50_EVER"`` -> every ticker that was a NIFTY 50 member at some point since 2015
    (use with ``universe_filter="nifty50_pit"``)."""
    out: list[str] = []
    for s in symbols:
        if s.upper() == "NIFTY50":
            out.extend(f"{u}.NS" for u in load_universe("nifty50"))
        elif s.upper() == "NIFTY50_EVER":
            out.extend(sorted(nifty50_membership_intervals()))
        else:
            out.append(s)
    # de-duplicate, keep order
    return list(dict.fromkeys(out))


def snapshot_hash(frames: dict[str, pd.DataFrame]) -> str:
    """Content hash of a data snapshot (symbol order independent)."""
    h = hashlib.sha256()
    for sym in sorted(frames):
        df = frames[sym]
        h.update(sym.encode())
        h.update(pd.util.hash_pandas_object(df, index=True).to_numpy().tobytes())
    return h.hexdigest()
