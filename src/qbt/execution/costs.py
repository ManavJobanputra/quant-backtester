"""Indian transaction-cost model (brokerage, STT, exchange, SEBI, stamp duty, GST).

Rates live in ``qbt/config/nse_costs.toml`` as *dated schedules*: the schedule in
force on the fill date is applied, so a 2019 trade pays 2019 STT and a 2026 trade
pays the post-Budget-2026 rate.
"""

from __future__ import annotations

import bisect
import tomllib
from dataclasses import dataclass
from importlib import resources
from typing import Any, Protocol

import pandas as pd

from qbt.events import CostBreakdown, Side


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
        self.gst_rate = float(config["gst_rate"])
        self.sebi_fee_rate = float(config["sebi_fee_rate"])
        self.scale = scale  # multiply every charge (cost-sensitivity analysis)
        self._schedules: dict[str, list[SegmentRates]] = {}
        for key, val in config.items():
            if isinstance(val, list):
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
        starts = [s.effective_from for s in sched]
        i = bisect.bisect_right(starts, pd.Timestamp(ts)) - 1
        return sched[max(i, 0)]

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
        sebi = notional * self.sebi_fee_rate
        stamp = notional * r.stamp_rate if _applies(side, r.stamp_side) else 0.0
        gst = self.gst_rate * (brokerage + exchange + sebi)
        s = self.scale
        return CostBreakdown(
            brokerage=brokerage * s,
            stt=stt * s,
            exchange=exchange * s,
            sebi=sebi * s,
            stamp=stamp * s,
            gst=gst * s,
        )
