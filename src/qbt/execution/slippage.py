"""Slippage models. Slippage always moves the price *against* the trader."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

from qbt.events import Side


class SlippageModel(Protocol):
    def adjust(
        self, side: Side, price: float, quantity_units: float, bar_volume_units: float
    ) -> float:
        """Return the executed price for ``quantity_units`` at reference ``price``."""
        ...


@dataclass(frozen=True, slots=True)
class NoSlippage:
    def adjust(
        self, side: Side, price: float, quantity_units: float, bar_volume_units: float
    ) -> float:
        return price


@dataclass(frozen=True, slots=True)
class FixedBpsSlippage:
    bps: float = 5.0

    def adjust(
        self, side: Side, price: float, quantity_units: float, bar_volume_units: float
    ) -> float:
        return price * (1 + side.sign * self.bps / 1e4)


@dataclass(frozen=True, slots=True)
class VolumeParticipationSlippage:
    """Square-root market-impact model on top of a fixed half-spread.

    ``impact_bps = base_bps + k_bps * sqrt(qty / bar_volume)``. When bar volume is
    unknown or zero the impact is capped at ``k_bps`` (participation treated as 100%).
    """

    base_bps: float = 2.0
    k_bps: float = 50.0

    def adjust(
        self, side: Side, price: float, quantity_units: float, bar_volume_units: float
    ) -> float:
        participation = (
            1.0 if bar_volume_units <= 0 else min(quantity_units / bar_volume_units, 1.0)
        )
        bps = self.base_bps + self.k_bps * math.sqrt(participation)
        return price * (1 + side.sign * bps / 1e4)


def make_slippage(kind: str, **params: float) -> SlippageModel:
    if kind == "none":
        return NoSlippage()
    if kind == "fixed_bps":
        return FixedBpsSlippage(**params)
    if kind == "volume":
        return VolumeParticipationSlippage(**params)
    raise ValueError(f"unknown slippage model {kind!r}")
