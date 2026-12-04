"""Static universe definitions shipped with the package."""

from __future__ import annotations

import csv
import io
from importlib import resources

import numpy as np
import pandas as pd


def load_universe(name: str) -> list[str]:
    """Return the NSE symbols (without ``.NS``) of a packaged universe file."""
    text = resources.files("qbt.data").joinpath("universes", f"{name}.csv").read_text("utf-8")
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    return [row["symbol"].strip() for row in reader]


# ---------------------------------------------------------------- point-in-time NIFTY 50

#: NSE symbols in the changes file that trade under a different Yahoo ticker today.
YAHOO_RENAMES: dict[str, str] = {
    "INFRATEL": "INDUSTOWER",  # Bharti Infratel merged into Indus Towers (2020)
    "IBULHSGFIN": "SAMMAANCAP",  # Indiabulls Housing Finance -> Sammaan Capital
    "ZOMATO": "ETERNAL",  # renamed 2025
}


def _yahoo(symbol: str) -> str:
    return f"{YAHOO_RENAMES.get(symbol, symbol)}.NS"


Change = tuple[pd.Timestamp, list[str], list[str]]
Interval = tuple[pd.Timestamp | None, pd.Timestamp | None]


def load_changes(name: str = "nifty50_changes") -> list[Change]:
    """``(effective_date, added, removed)`` events, oldest first (NSE symbols)."""
    text = resources.files("qbt.data").joinpath("universes", f"{name}.csv").read_text("utf-8")
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
    out: list[Change] = []

    def split(s: str) -> list[str]:
        return [x.strip() for x in s.split(";") if x.strip()]

    for row in csv.DictReader(io.StringIO("\n".join(lines))):
        day = pd.Timestamp(row["effective_date"])
        out.append((day, split(row["added"]), split(row["removed"])))
    return sorted(out, key=lambda e: e[0])


def nifty50_membership_intervals() -> dict[str, list[Interval]]:
    """Membership of every NIFTY 50 constituent since 2015 as ``[start, end)`` intervals,
    keyed by Yahoo ticker. ``None`` = open-ended (before 2015 / still a member).

    Reconstructed backwards from the current list (``nifty50.csv``) by undoing each change
    in ``nifty50_changes.csv``.
    """
    current = {_yahoo(s) for s in load_universe("nifty50")}
    members = set(current)
    intervals: dict[str, list[Interval]] = {}
    ends: dict[str, pd.Timestamp | None] = dict.fromkeys(current)
    for day, added, removed in reversed(load_changes()):
        for s in map(_yahoo, added):  # before `day` these were not members
            if s not in members:
                raise ValueError(f"{day.date()}: {s} added but not a member afterwards")
            members.discard(s)
            intervals.setdefault(s, []).append((day, ends.pop(s, None)))
        for s in map(_yahoo, removed):  # before `day` these were members, ending at `day`
            if s in members:
                raise ValueError(f"{day.date()}: {s} removed but still a member afterwards")
            members.add(s)
            ends[s] = day
    for s in members:  # members since before the first event
        intervals.setdefault(s, []).append((None, ends.get(s)))
    return {s: sorted(iv, key=lambda x: (x[0] is not None, x[0])) for s, iv in intervals.items()}


def nifty50_membership(dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Boolean ``(dates x tickers)`` frame: was the ticker a NIFTY 50 member on that date?"""
    idx = pd.DatetimeIndex(dates)
    out = {}
    for s, ivs in nifty50_membership_intervals().items():
        m = np.zeros(len(idx), dtype=bool)
        for start, end in ivs:
            lo = np.ones(len(idx), dtype=bool) if start is None else idx >= start
            hi = np.ones(len(idx), dtype=bool) if end is None else idx < end
            m |= lo & hi
        out[s] = m
    return pd.DataFrame(out, index=idx).sort_index(axis=1)
