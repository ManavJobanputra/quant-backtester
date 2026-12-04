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


# Lot sizes change over time (observed in the fetched UDiFF bhavcopies: NIFTY 25 ->
# 75 -> 65, BANKNIFTY 15 -> 30/35 -> 30). Orders are rounded to one static lot per
# instrument - the lot in force on the last fetched day (2026-11-30). Volume-based
# participation caps use the lot in force on each day when the data has it.
# See docs/LIMITATIONS.md.
FUTURE_SPECS: dict[str, Instrument] = {
    "NIFTY_FUT": Instrument(
        "NIFTY_FUT",
        AssetClass.INDEX_FUTURE,
        lot_size=65,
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


#: Exchange-traded index funds: delivery trades, ETF STT (0.001% on the sale only).
ETF_SYMBOLS = frozenset({"NIFTYBEES.NS"})


def instrument_for(symbol: str, overrides: dict[str, Instrument] | None = None) -> Instrument:
    """Infer an instrument spec from NSE/Yahoo symbol conventions."""
    if overrides and symbol in overrides:
        return overrides[symbol]
    if symbol in FUTURE_SPECS:
        return FUTURE_SPECS[symbol]
    if symbol.startswith("^"):
        return Instrument(symbol, AssetClass.INDEX, cost_segment="equity_etf")
    if symbol in ETF_SYMBOLS:
        return Instrument(symbol, AssetClass.EQUITY, cost_segment="equity_etf")
    return Instrument(symbol, AssetClass.EQUITY)
