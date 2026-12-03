"""Pre-trade risk limits applied to target weights and to individual orders."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from qbt.instruments import Instrument


@dataclass(frozen=True, slots=True)
class RiskLimits:
    max_gross_leverage: float = 1.0  # sum |w|
    max_position_weight: float = 1.0  # max |w_i|
    allow_short: bool = True  # shorts additionally require instrument.shortable

    def apply(
        self, weights: Mapping[str, float], instrument: Callable[[str], Instrument]
    ) -> dict[str, float]:
        """Clip per-name weights, drop illegal shorts, then scale to the gross cap."""
        out: dict[str, float] = {}
        cap = self.max_position_weight
        for sym, w in weights.items():
            legal = w >= 0 or (self.allow_short and instrument(sym).shortable)
            out[sym] = max(-cap, min(cap, w)) if legal else 0.0
        gross = sum(abs(w) for w in out.values())
        if gross > self.max_gross_leverage > 0:
            k = self.max_gross_leverage / gross
            out = {s: w * k for s, w in out.items()}
        return out

    def check_order_short(
        self, symbol: str, resulting_qty: float, instrument: Callable[[str], Instrument]
    ) -> str | None:
        """Return a rejection reason if the order would create an illegal short."""
        if resulting_qty < -1e-9:
            if not self.allow_short:
                return "shorting disabled by risk limits"
            if not instrument(symbol).shortable:
                return f"{symbol} is not shortable (NSE cash equity)"
        return None
