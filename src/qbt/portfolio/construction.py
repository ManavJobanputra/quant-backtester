"""Portfolio construction: scores -> target weights -> order intents.

Strategies emit *scores* (any real numbers per symbol). Sizing is a separate,
swappable step so the same alpha can be evaluated under different
construction rules.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from qbt.events import Side
from qbt.instruments import Instrument


class Sizer(Protocol):
    @property
    def name(self) -> str: ...

    def weights(self, scores: Mapping[str, float]) -> dict[str, float]: ...


@dataclass(frozen=True)
class LongOnlyEqualWeight:
    """Equal weight across all symbols with a strictly positive score."""

    gross: float = 0.98
    name: str = "long_only_equal"

    def weights(self, scores: Mapping[str, float]) -> dict[str, float]:
        longs = sorted(s for s, v in scores.items() if v > 0 and math.isfinite(v))
        w = self.gross / len(longs) if longs else 0.0
        return {s: (w if s in longs else 0.0) for s in scores}


@dataclass(frozen=True)
class TopQuantileLongOnly:
    """Equal weight on the top ``quantile`` fraction of finite scores (ties by symbol)."""

    quantile: float = 0.2
    gross: float = 0.98
    name: str = "top_quantile"

    def weights(self, scores: Mapping[str, float]) -> dict[str, float]:
        finite = [(v, s) for s, v in scores.items() if math.isfinite(v)]
        n = max(1, round(len(finite) * self.quantile)) if finite else 0
        ranked = sorted(finite, key=lambda x: (-x[0], x[1]))[:n]
        chosen = {s for _, s in ranked}
        w = self.gross / n if n else 0.0
        return {s: (w if s in chosen else 0.0) for s in scores}


@dataclass(frozen=True)
class SignedEqualWeight:
    """``sign(score) * gross / N`` - long/short; for single instruments, +-gross."""

    gross: float = 1.0
    name: str = "signed_equal"

    def weights(self, scores: Mapping[str, float]) -> dict[str, float]:
        n = len(scores)
        if n == 0:
            return {}
        return {
            s: (math.copysign(self.gross / n, v) if v and math.isfinite(v) else 0.0)
            for s, v in scores.items()
        }


@dataclass(frozen=True)
class FixedWeightLongOnly:
    """``per_name`` weight for each positive score, scaled down if above ``gross``."""

    per_name: float = 0.1
    gross: float = 0.98
    name: str = "fixed_weight"

    def weights(self, scores: Mapping[str, float]) -> dict[str, float]:
        longs = [s for s, v in scores.items() if v > 0 and math.isfinite(v)]
        w = self.per_name
        if longs and w * len(longs) > self.gross:
            w = self.gross / len(longs)
        return {s: (w if s in longs else 0.0) for s in scores}


SIZERS: dict[str, Callable[..., Sizer]] = {
    "long_only_equal": LongOnlyEqualWeight,
    "fixed_weight": FixedWeightLongOnly,
    "top_quantile": TopQuantileLongOnly,
    "signed_equal": SignedEqualWeight,
}


def make_sizer(name: str, **params: float) -> Sizer:
    try:
        return SIZERS[name](**params)
    except KeyError:
        raise ValueError(f"unknown sizer {name!r}; choose from {sorted(SIZERS)}") from None


@dataclass(frozen=True, slots=True)
class OrderIntent:
    symbol: str
    side: Side
    quantity: float


def target_orders(
    target_weights: Mapping[str, float],
    *,
    equity: float,
    prices: Mapping[str, float],
    holdings: Mapping[str, float],
    instrument: Callable[[str], Instrument],
    min_trade_frac: float = 0.0,
) -> list[OrderIntent]:
    """Convert target weights into lot-rounded order intents.

    * Symbols currently held but absent from ``target_weights`` keep their position.
    * Trades smaller than ``min_trade_frac * equity`` are skipped (no-trade band),
      except trades that fully close a position.
    * Symbols without a valid price are skipped.
    """
    intents: list[OrderIntent] = []
    for sym in sorted(target_weights):
        px = prices.get(sym)
        if px is None or not math.isfinite(px) or px <= 0:
            continue
        inst = instrument(sym)
        unit = px * inst.multiplier
        raw = target_weights[sym] * equity / unit
        lot = inst.lot_size
        target_qty = math.trunc(raw / lot + (1e-9 if raw >= 0 else -1e-9)) * lot
        if target_qty < 0 and not inst.shortable:
            target_qty = 0
        current = holdings.get(sym, 0.0)
        delta = target_qty - current
        if delta == 0:
            continue
        closing = target_qty == 0
        if not closing and abs(delta) * unit < min_trade_frac * equity:
            continue
        intents.append(OrderIntent(sym, Side.BUY if delta > 0 else Side.SELL, float(abs(delta))))
    return intents
