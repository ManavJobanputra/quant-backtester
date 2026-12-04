"""Indian transaction-cost model (brokerage, STT, exchange, SEBI, stamp duty, GST).

Rates live in ``qbt/config/nse_costs.toml`` as *dated schedules*: the schedule in
force on the fill date is applied, so a 2019 trade pays 2019 STT and a 2026 trade
pays the post-Budget-2026 rate. The SEBI turnover fee and the tax on charges (service
tax, then GST from 2017-07-01) are dated account-wide schedules. Every row carries its
source, access date and a ``verified`` flag.
"""

from __future__ import annotations

import bisect
import tomllib
from dataclasses import dataclass
from importlib import resources
from typing import Any, Protocol, TypeVar

import pandas as pd

from qbt.events import CostBreakdown, Side

#: Top-level keys of the cost file that are account-wide dated scalars, not segments.
SCALAR_SCHEDULES = ("gst", "sebi_fee")


@dataclass(frozen=True, slots=True)
class SegmentRates:
    effective_from: pd.Timestamp
    brokerage_rate: float
    brokerage_cap: float
    stt_rate: float
    stt_side: str
    exchange_txn_rate: float
    stamp_rate: float
    stamp_side: str
    source: str = ""
    verified: bool = False


@dataclass(frozen=True, slots=True)
class DatedRate:
    effective_from: pd.Timestamp
    rate: float
    source: str = ""
    verified: bool = False


_T = TypeVar("_T")


def _at(rows: list[_T], starts: list[pd.Timestamp], ts: pd.Timestamp) -> _T:
    i = bisect.bisect_right(starts, pd.Timestamp(ts)) - 1
    return rows[max(i, 0)]


def _applies(side: Side, rule: str) -> bool:
    return rule == "both" or rule == side.value.lower()


class CostModel(Protocol):
    def cost(
        self, segment: str, side: Side, notional: float, ts: pd.Timestamp
    ) -> CostBreakdown: ...


class ZeroCostModel:
    """Costs off. Used only for costs-on vs costs-off comparisons."""

    def cost(self, segment: str, side: Side, notional: float, ts: pd.Timestamp) -> CostBreakdown:
        return CostBreakdown()


class IndianCostModel:
    def __init__(self, config: dict[str, Any] | None = None, *, scale: float = 1.0) -> None:
        if config is None:
            text = resources.files("qbt.config").joinpath("nse_costs.toml").read_text("utf-8")
            config = tomllib.loads(text)
        self.scale = scale  # multiply every charge (cost-sensitivity analysis)
        self._scalars: dict[str, list[DatedRate]] = {}
        for key in SCALAR_SCHEDULES:
            rows = config[key]
            if not isinstance(rows, list):  # a plain number: constant over time
                rows = [{"effective_from": "2000-01-01", "rate": rows}]
            self._scalars[key] = sorted(
                (
                    DatedRate(
                        effective_from=pd.Timestamp(r["effective_from"]),
                        rate=float(r["rate"]),
                        source=str(r.get("source", "")),
                        verified=bool(r.get("verified", False)),
                    )
                    for r in rows
                ),
                key=lambda d: d.effective_from,
            )
        self._schedules: dict[str, list[SegmentRates]] = {}
        for key, val in config.items():
            if isinstance(val, list) and key not in SCALAR_SCHEDULES:
                rates = sorted(
                    (
                        SegmentRates(
                            effective_from=pd.Timestamp(r["effective_from"]),
                            brokerage_rate=float(r["brokerage_rate"]),
                            brokerage_cap=float(r["brokerage_cap"]),
                            stt_rate=float(r["stt_rate"]),
                            stt_side=str(r["stt_side"]),
                            exchange_txn_rate=float(r["exchange_txn_rate"]),
                            stamp_rate=float(r["stamp_rate"]),
                            stamp_side=str(r["stamp_side"]),
                            source=str(r.get("source", "")),
                            verified=bool(r.get("verified", False)),
                        )
                        for r in val
                    ),
                    key=lambda s: s.effective_from,
                )
                self._schedules[key] = rates

    @property
    def segments(self) -> list[str]:
        return sorted(self._schedules)

    def rates_at(self, segment: str, ts: pd.Timestamp) -> SegmentRates:
        sched = self._schedules[segment]
        return _at(sched, [s.effective_from for s in sched], ts)

    def scalar_at(self, name: str, ts: pd.Timestamp) -> DatedRate:
        """``name`` is ``"gst"`` (tax on charges) or ``"sebi_fee"``."""
        rows = self._scalars[name]
        return _at(rows, [r.effective_from for r in rows], ts)

    def schedule(self, segment: str) -> list[SegmentRates]:
        return list(self._schedules[segment])

    def scalar_schedule(self, name: str) -> list[DatedRate]:
        return list(self._scalars[name])

    def cost(self, segment: str, side: Side, notional: float, ts: pd.Timestamp) -> CostBreakdown:
        notional = abs(notional)
        if notional == 0:
            return CostBreakdown()
        r = self.rates_at(segment, ts)
        brokerage = notional * r.brokerage_rate
        if r.brokerage_cap > 0:
            brokerage = min(brokerage, r.brokerage_cap)
        stt = notional * r.stt_rate if _applies(side, r.stt_side) else 0.0
        exchange = notional * r.exchange_txn_rate
        sebi = notional * self.scalar_at("sebi_fee", ts).rate
        stamp = notional * r.stamp_rate if _applies(side, r.stamp_side) else 0.0
        gst = self.scalar_at("gst", ts).rate * (brokerage + exchange + sebi)
        s = self.scale
        return CostBreakdown(
            brokerage=brokerage * s,
            stt=stt * s,
            exchange=exchange * s,
            sebi=sebi * s,
            stamp=stamp * s,
            gst=gst * s,
        )
