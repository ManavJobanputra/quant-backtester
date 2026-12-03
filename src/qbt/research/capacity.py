"""Participation-based capacity estimate (crude, daily-bar level).

For each fill we compute ``participation = fill units / bar volume units``. If a
strategy's median participation at capital ``C`` is ``p``, and participation scales
linearly with capital, the capital at which median participation reaches
``target`` is ``C * target / p``. This ignores intraday liquidity, price impact
feedback and changing ADV - it is an order-of-magnitude screen, not a capacity model.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from qbt.instruments import Instrument, instrument_for


def participation_stats(
    fills: pd.DataFrame,
    frames: Mapping[str, pd.DataFrame],
    capital: float,
    *,
    target: float = 0.01,
    instrument: Callable[[str], Instrument] = instrument_for,
) -> dict[str, Any]:
    trades = fills[(fills["quantity"] > 0)] if len(fills) else fills
    parts: list[float] = []
    for row in trades.itertuples(index=False):
        sym = str(row.symbol)
        df = frames.get(sym)
        ts = pd.Timestamp(str(row.timestamp))
        if df is None or ts not in df.index:
            continue
        inst = instrument(sym)
        vol = float(np.asarray(df.loc[ts, "volume"], dtype="float64"))
        units = vol * (inst.lot_size if inst.volume_in_lots else 1)
        if units > 0:
            parts.append(float(np.asarray(row.quantity, dtype="float64")) / units)
    if not parts:
        return {
            "n_fills": 0,
            "median_participation": float("nan"),
            "p95_participation": float("nan"),
            "capacity_at_target": float("nan"),
            "target": target,
        }
    arr = np.asarray(parts)
    med = float(np.median(arr))
    return {
        "n_fills": len(arr),
        "median_participation": med,
        "p95_participation": float(np.quantile(arr, 0.95)),
        "max_participation": float(np.max(arr)),
        "target": target,
        "capacity_at_target": capital * target / med if med > 0 else float("inf"),
    }
