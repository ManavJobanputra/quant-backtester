"""Bar iteration and the look-ahead guard.

:class:`DataHandler` owns the full aligned panel. Strategies never see it; they
get a :class:`DataView` whose buffers are filled *one row at a time* as the
engine advances. Rows for future bars physically contain NaN in the view's
buffers, and every accessor that could address the future raises
:class:`LookAheadError`. So the guard holds against both API misuse (raises) and
poking at internals (only NaN is there to find).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

import numpy as np
import pandas as pd

from qbt.events import Bar

PRICE_FIELDS = ("open", "high", "low", "close", "volume")
#: Optional columns used for *execution* (not needed by strategies). When present
#: (continuous futures), bars handed to the broker carry the traded (unadjusted)
#: prices while the strategy's view keeps the adjusted signal prices.
EXEC_FIELDS = (
    "roll",
    "open_unadj",
    "high_unadj",
    "low_unadj",
    "close_unadj",
    "roll_from_open",
    "lot_size",
)
#: Optional point-in-time universe membership (1 = in the index on that date). Strategies
#: may read it; the engine also masks the scores of non-members (see Engine._on_signal).
UNIVERSE_FIELD = "in_index"
DEFAULT_FIELDS = (*PRICE_FIELDS, *EXEC_FIELDS, UNIVERSE_FIELD)


class LookAheadError(RuntimeError):
    """Raised when a strategy asks for data timestamped after the current bar."""


def align_panel(
    frames: Mapping[str, pd.DataFrame],
    fields: Sequence[str] = DEFAULT_FIELDS,
    calendar: pd.DatetimeIndex | None = None,
) -> tuple[pd.DatetimeIndex, tuple[str, ...], dict[str, np.ndarray]]:
    """Align per-symbol frames onto one (T, N) grid; missing bars are NaN."""
    symbols = tuple(sorted(frames))
    if calendar is None:
        idx = pd.DatetimeIndex([])
        for df in frames.values():
            idx = idx.union(pd.DatetimeIndex(df.index))
        calendar = idx
    calendar = pd.DatetimeIndex(calendar).sort_values()
    arrays: dict[str, np.ndarray] = {}
    for f in fields:
        mat = np.full((len(calendar), len(symbols)), np.nan)
        for j, s in enumerate(symbols):
            df = frames[s]
            if f in df.columns:
                mat[:, j] = df[f].reindex(calendar).to_numpy(dtype="float64")
            elif f == "roll":
                mat[:, j] = 0.0
        arrays[f] = mat
    return calendar, symbols, arrays


class DataView:
    """Read-only, point-in-time window onto the panel. Given to strategies."""

    __slots__ = ("_buf", "_col", "_cursor", "_index", "symbols")

    def __init__(self, index: pd.DatetimeIndex, symbols: tuple[str, ...], fields: Sequence[str]):
        self._index = index
        self.symbols = symbols
        self._col = {s: j for j, s in enumerate(symbols)}
        self._buf = {f: np.full((len(index), len(symbols)), np.nan) for f in fields}
        self._cursor = -1

    # -- engine side ---------------------------------------------------------
    def _publish(self, i: int, rows: Mapping[str, np.ndarray]) -> None:
        if i != self._cursor + 1:
            raise RuntimeError("DataView must advance one bar at a time")
        for f, row in rows.items():
            self._buf[f][i, :] = row
        self._cursor = i

    # -- strategy side -------------------------------------------------------
    @property
    def now(self) -> pd.Timestamp:
        if self._cursor < 0:
            raise LookAheadError("no bar has closed yet")
        return pd.Timestamp(self._index[self._cursor])

    @property
    def bar_index(self) -> int:
        return self._cursor

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(self._buf)

    def _field(self, field: str) -> np.ndarray:
        try:
            return self._buf[field]
        except KeyError:
            raise KeyError(f"unknown field {field!r}; have {sorted(self._buf)}") from None

    def window(self, field: str, n: int) -> np.ndarray:
        """Last ``n`` rows (<= now) of ``field`` as a read-only (n', N) array."""
        if n <= 0:
            raise ValueError("n must be positive")
        end = self._cursor + 1
        out = self._field(field)[max(0, end - n) : end]
        out.flags.writeable = False
        return out

    def latest(self, field: str = "close") -> np.ndarray:
        return (
            self.window(field, 1)[-1] if self._cursor >= 0 else np.full(len(self.symbols), np.nan)
        )

    def history(self, field: str, n: int) -> pd.DataFrame:
        end = self._cursor + 1
        start = max(0, end - n)
        return pd.DataFrame(
            self.window(field, n), index=self._index[start:end], columns=list(self.symbols)
        )

    def price(self, symbol: str, field: str = "close") -> float:
        return float(self.latest(field)[self._col[symbol]])

    def bar(self, symbol: str, offset: int = 0) -> dict[str, float]:
        """Bar of ``symbol`` at ``now + offset``; ``offset > 0`` is look-ahead."""
        if offset > 0:
            raise LookAheadError(f"requested bar now+{offset} for {symbol}")
        i = self._cursor + offset
        if i < 0:
            raise IndexError("offset before the first bar")
        j = self._col[symbol]
        return {f: float(b[i, j]) for f, b in self._buf.items()}

    def at(self, ts: pd.Timestamp | str, field: str = "close") -> np.ndarray:
        """Cross-section of ``field`` at timestamp ``ts`` (must be <= now)."""
        ts = pd.Timestamp(ts)
        if self._cursor < 0 or ts > self.now:
            raise LookAheadError(f"requested {ts} but now is {self._index[max(self._cursor, 0)]}")
        i = int(self._index.searchsorted(ts, side="right")) - 1
        if i < 0:
            raise IndexError(f"{ts} before first bar")
        out: np.ndarray = self._field(field)[i]
        out.flags.writeable = False
        return out


class DataHandler:
    """Iterates bars in time order and publishes them to a :class:`DataView`."""

    def __init__(
        self,
        frames: Mapping[str, pd.DataFrame],
        *,
        fields: Sequence[str] = DEFAULT_FIELDS,
        calendar: pd.DatetimeIndex | None = None,
    ) -> None:
        if not frames:
            raise ValueError("no data")
        present = set().union(*(df.columns for df in frames.values()))
        fields = tuple(f for f in fields if f in PRICE_FIELDS or f == "roll" or f in present)
        self.index, self.symbols, self._arrays = align_panel(frames, fields, calendar)
        self.fields = tuple(fields)
        self.view = DataView(self.index, self.symbols, self.fields)

    def __len__(self) -> int:
        return len(self.index)

    def bars_at(self, i: int) -> dict[str, Bar]:
        ts = pd.Timestamp(self.index[i])
        a = self._arrays
        out: dict[str, Bar] = {}
        for j, s in enumerate(self.symbols):
            c = a["close"][i, j]
            if not np.isfinite(c):
                continue
            ohlc = []
            for f in ("open", "high", "low", "close"):
                v = float(a[f][i, j])
                if f"{f}_unadj" in a:  # tradable price (continuous futures)
                    u = float(a[f"{f}_unadj"][i, j])
                    v = u if np.isfinite(u) else v
                ohlc.append(v)
            out[s] = Bar(
                symbol=s,
                timestamp=ts,
                open=ohlc[0],
                high=ohlc[1],
                low=ohlc[2],
                close=ohlc[3],
                volume=float(np.nan_to_num(a["volume"][i, j])),
                roll=bool(np.nan_to_num(a["roll"][i, j])) if "roll" in a else False,
                roll_from=float(a["roll_from_open"][i, j]) if "roll_from_open" in a else np.nan,
                lot_size=float(a["lot_size"][i, j]) if "lot_size" in a else np.nan,
            )
        return out

    def stream(self) -> Iterator[tuple[int, pd.Timestamp, dict[str, Bar]]]:
        """Yield ``(i, ts, bars)``; the view is advanced to ``i`` before yielding."""
        for i in range(len(self.index)):
            self.view._publish(i, {f: self._arrays[f][i] for f in self.fields})
            yield i, pd.Timestamp(self.index[i]), self.bars_at(i)
