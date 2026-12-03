"""Deliberately broken strategies. Used ONLY by tests to prove the look-ahead guard.

They are not registered in the strategy registry and are not importable from
``qbt``; they live in the test tree on purpose.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from qbt.data.handler import DataView
from qbt.strategy.base import Strategy


class LookAheadCheater(Strategy):
    """Asks the API for tomorrow's bar and goes long if it is up. Must raise."""

    name = "test_lookahead_cheater"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        out = {}
        for s in view.symbols:
            tomorrow = view.bar(s, offset=1)  # LookAheadError
            out[s] = 1.0 if tomorrow["close"] > view.price(s) else 0.0
        return out


class LookAheadByTimestampCheater(Strategy):
    """Asks for the cross-section at a future timestamp. Must raise."""

    name = "test_lookahead_ts_cheater"

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        nxt = view.now + np.timedelta64(1, "D")
        view.at(nxt)  # LookAheadError
        return None


class InternalsPeekingCheater(Strategy):
    """Bypasses the API and reads the view's raw buffer one row ahead.

    The guard is that future rows are physically NaN in the strategy's buffer, so
    this cheater only ever sees NaN and never trades.
    """

    name = "test_internals_cheater"
    peeked: list[float]

    def __init__(self) -> None:
        super().__init__()
        self.peeked = []

    def generate(self, view: DataView) -> Mapping[str, float] | None:
        buf = view._buf["close"]
        i = view.bar_index + 1
        out = {}
        for j, s in enumerate(view.symbols):
            nxt = float(buf[i, j]) if i < len(buf) else float("nan")
            self.peeked.append(nxt)
            out[s] = 1.0 if np.isfinite(nxt) and nxt > view.price(s) else 0.0
        return out
