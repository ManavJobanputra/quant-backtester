"""Instrument specifications (lot size, multiplier, shortability, margin, cost segment)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AssetClass(StrEnum):
    EQUITY = "EQUITY"
    INDEX = "INDEX"
    INDEX_FUTURE = "INDEX_FUTURE"


@dataclass(frozen=True, slots=True)
class Instrument:
    symbol: str
    asset_class: AssetClass
    lot_size: int = 1
    multiplier: float = 1.0
    #: Overnight short selling of NSE cash equities is not possible for retail
    #: (only intraday, or via SLB). Shorts are expressed through futures.
    shortable: bool = False
    #: Fraction of notional blocked as margin. 1.0 == fully cash funded.
    margin_rate: float = 1.0
    #: Cost schedule key in ``config/nse_costs.toml``.
    cost_segment: str = "equity_delivery"
    #: True when bar volume is reported in contracts/lots rather than units.
    volume_in_lots: bool = False

    @property
    def uses_margin(self) -> bool:
        return self.margin_rate < 1.0


# Lot sizes change over time (NIFTY: 75 -> 50 -> 25 -> 75 -> 65 ...). The engine
# uses one static lot size per run; see docs/LIMITATIONS.md. Values below are the
# lot sizes observed in the NSE UDiFF bhavcopy of 2025-11-27 (NewBrdLotQty).
FUTURE_SPECS: dict[str, Instrument] = {
    "NIFTY_FUT": Instrument(
        "NIFTY_FUT",
        AssetClass.INDEX_FUTURE,
        lot_size=75,
        shortable=True,
        margin_rate=0.12,
        cost_segment="index_futures",
        volume_in_lots=True,
    ),
    "BANKNIFTY_FUT": Instrument(
        "BANKNIFTY_FUT",
        AssetClass.INDEX_FUTURE,
        lot_size=30,
        shortable=True,
        margin_rate=0.12,
        cost_segment="index_futures",
        volume_in_lots=True,
    ),
}


def instrument_for(symbol: str, overrides: dict[str, Instrument] | None = None) -> Instrument:
    """Infer an instrument spec from NSE/Yahoo symbol conventions."""
    if overrides and symbol in overrides:
        return overrides[symbol]
    if symbol in FUTURE_SPECS:
        return FUTURE_SPECS[symbol]
    if symbol.startswith("^"):
        return Instrument(symbol, AssetClass.INDEX)
    return Instrument(symbol, AssetClass.EQUITY)
