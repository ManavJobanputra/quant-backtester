"""Test helpers. Everything generated here is SYNTHETIC and used only in tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from qbt.data.store import LocalStore
from qbt.events import Bar, CostBreakdown, FillEvent, Side
from qbt.execution.costs import ZeroCostModel
from qbt.execution.slippage import NoSlippage
from qbt.instruments import AssetClass, Instrument


def synthetic_frames(
    symbols: Sequence[str] = ("SYNTHETIC_A", "SYNTHETIC_B", "SYNTHETIC_C"),
    n: int = 300,
    seed: int = 7,
    start: str = "2020-01-01",
    drift: float = 0.0003,
    vol: float = 0.015,
) -> dict[str, pd.DataFrame]:
    """SYNTHETIC seeded GBM OHLCV on business days. Names should contain 'SYNTHETIC'."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n)
    out: dict[str, pd.DataFrame] = {}
    for k, s in enumerate(symbols):
        r = drift + vol * rng.standard_normal(n)
        close = 100.0 * (1 + 0.1 * k) * np.exp(np.cumsum(r))
        open_ = close * np.exp(0.003 * rng.standard_normal(n))
        high = np.maximum(open_, close) * (1 + np.abs(0.004 * rng.standard_normal(n)))
        low = np.minimum(open_, close) * (1 - np.abs(0.004 * rng.standard_normal(n)))
        vol_ = rng.integers(50_000, 200_000, n).astype(float)
        out[s] = pd.DataFrame(
            {"open": open_, "high": high, "low": low, "close": close, "volume": vol_}, index=idx
        )
    return out


def frame_from_closes(
    closes: Sequence[float], start: str = "2021-01-01", volume: float = 1e9
) -> pd.DataFrame:
    """Flat bars (open=high=low=close) from a close path. SYNTHETIC."""
    c = np.asarray(closes, dtype=float)
    idx = pd.bdate_range(start, periods=len(c))
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": volume}, index=idx)


def make_bar(
    symbol: str = "X",
    ts: str = "2021-01-04",
    o: float = 100,
    h: float = 101,
    lo: float = 99,
    c: float = 100,
    v: float = 1e6,
    roll: bool = False,
    roll_from: float = float("nan"),
    lot_size: float = float("nan"),
) -> Bar:
    return Bar(symbol, pd.Timestamp(ts), o, h, lo, c, v, roll, roll_from, lot_size)


def fill(
    symbol: str,
    side: Side,
    qty: float,
    price: float,
    *,
    ts: str = "2021-01-04",
    fill_id: int = 1,
    order_id: int | None = 1,
    cost: float = 0.0,
    multiplier: float = 1.0,
    is_roll: bool = False,
) -> FillEvent:
    return FillEvent(
        timestamp=pd.Timestamp(ts),
        fill_id=fill_id,
        order_id=order_id,
        symbol=symbol,
        side=side,
        quantity=qty,
        price=price,
        reference_price=price,
        costs=CostBreakdown(brokerage=cost),
        multiplier=multiplier,
        is_roll=is_roll,
    )


EQ = Instrument("X", AssetClass.EQUITY)
FUT = Instrument(
    "F",
    AssetClass.INDEX_FUTURE,
    lot_size=50,
    shortable=True,
    margin_rate=0.1,
    cost_segment="index_futures",
    volume_in_lots=True,
)


def instruments(mapping: Mapping[str, Instrument] | None = None):  # type: ignore[no-untyped-def]
    mapping = dict(mapping or {})

    def get(sym: str) -> Instrument:
        if sym in mapping:
            return mapping[sym]
        if sym.startswith("F"):
            return Instrument(
                sym,
                AssetClass.INDEX_FUTURE,
                lot_size=50,
                shortable=True,
                margin_rate=0.1,
                cost_segment="index_futures",
                volume_in_lots=True,
            )
        return Instrument(sym, AssetClass.EQUITY)

    return get


__all__ = [
    "EQ",
    "FUT",
    "NoSlippage",
    "ZeroCostModel",
    "fill",
    "frame_from_closes",
    "instruments",
    "load_real_sample",
    "make_bar",
    "real_store",
    "synthetic_frames",
]


REAL_SAMPLE = Path(__file__).parent / "fixtures" / "REAL_nse_daily_sample_2023_2024.csv"


def load_real_sample() -> dict[str, pd.DataFrame]:
    """REAL NSE daily bars (6 symbols, 2023-2024) committed as a small test fixture."""
    df = pd.read_csv(REAL_SAMPLE, comment="#", parse_dates=["date"])
    out: dict[str, pd.DataFrame] = {}
    for sym, g in df.groupby("symbol"):
        out[str(sym)] = g.drop(columns="symbol").set_index("date").astype("float64")
    return out


def real_store(root: Path) -> LocalStore:
    store = LocalStore(root)
    for sym, df in load_real_sample().items():
        store.save(sym, df)
    return store
