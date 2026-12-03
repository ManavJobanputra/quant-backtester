import numpy as np
import pandas as pd
import pytest

from qbt.data.handler import DataHandler, DataView, LookAheadError, align_panel

from helpers import synthetic_frames


def test_align_panel_unions_calendars_with_nan_gaps() -> None:
    a = pd.DataFrame(
        {"open": [1, 2], "high": [1, 2], "low": [1, 2], "close": [1, 2], "volume": [1, 1]},
        index=pd.to_datetime(["2021-01-04", "2021-01-06"]),
    )
    b = pd.DataFrame(
        {"open": [5], "high": [5], "low": [5], "close": [5], "volume": [1]},
        index=pd.to_datetime(["2021-01-05"]),
    )
    idx, syms, arr = align_panel({"B": b, "A": a})
    assert syms == ("A", "B") and len(idx) == 3
    assert np.isnan(arr["close"][1, 0]) and arr["close"][1, 1] == 5
    assert (arr["roll"] == 0).all()


def test_view_only_exposes_published_rows() -> None:
    h = DataHandler(synthetic_frames(n=10))
    v = h.view
    with pytest.raises(LookAheadError):
        _ = v.now
    assert np.isnan(v.latest()).all()
    it = h.stream()
    i, ts, bars = next(it)
    assert v.now == ts and v.bar_index == 0 and set(bars) == set(v.symbols)
    assert v.window("close", 5).shape == (1, 3)
    next(it)
    next(it)
    w = v.window("close", 100)
    assert w.shape == (3, 3) and not w.flags.writeable
    # raw buffers beyond the cursor are physically NaN
    assert np.isnan(v._buf["close"][3:]).all()
    with pytest.raises(ValueError):
        v.window("close", 0)
    with pytest.raises(KeyError):
        v.window("vwap", 1)


def test_view_lookahead_accessors_raise() -> None:
    h = DataHandler(synthetic_frames(n=10))
    it = h.stream()
    for _ in range(3):
        next(it)
    v = h.view
    sym = v.symbols[0]
    with pytest.raises(LookAheadError):
        v.bar(sym, offset=1)
    with pytest.raises(LookAheadError):
        v.at(h.index[5])
    assert v.bar(sym, offset=-1)["close"] == pytest.approx(h._arrays["close"][1, 0])
    with pytest.raises(IndexError):
        v.bar(sym, offset=-10)
    row = v.at(h.index[1])
    assert not row.flags.writeable
    with pytest.raises(IndexError):
        v.at("1999-01-01")
    assert v.price(sym) == pytest.approx(h._arrays["close"][2, 0])
    hist = v.history("close", 2)
    assert list(hist.index) == list(h.index[1:3]) and list(hist.columns) == list(v.symbols)
    assert "close" in v.fields


def test_view_must_advance_one_bar_at_a_time() -> None:
    v = DataView(pd.bdate_range("2021-01-01", periods=3), ("A",), ("close",))
    with pytest.raises(RuntimeError):
        v._publish(1, {"close": np.array([1.0])})


def test_bars_skip_symbols_without_data_and_empty_rejected() -> None:
    f = synthetic_frames(n=5)
    f["SYNTHETIC_A"] = f["SYNTHETIC_A"].iloc[2:]
    h = DataHandler(f)
    assert "SYNTHETIC_A" not in h.bars_at(0) and "SYNTHETIC_A" in h.bars_at(3)
    assert len(h) == 5
    with pytest.raises(ValueError):
        DataHandler({})
