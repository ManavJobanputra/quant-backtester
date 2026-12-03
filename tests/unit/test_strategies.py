import math
from collections.abc import Mapping

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from qbt.data.handler import DataHandler, DataView
from qbt.strategy import Strategy, get_strategy, list_strategies, register
from qbt.strategy.reference import (
    BuyAndHold,
    CrossSectionalMomentum,
    IndexFuturesTrend,
    MovingAverageCrossover,
    ZScoreMeanReversion,
    _ema_last,
)

from helpers import frame_from_closes, synthetic_frames


def step_all(
    frames: Mapping[str, pd.DataFrame], strat: Strategy
) -> list[Mapping[str, float] | None]:
    h = DataHandler(frames)
    out: list[Mapping[str, float] | None] = []
    for i, _ts, _bars in h.stream():
        ok = i + 1 >= strat.warmup() and strat.should_rebalance(h.view)
        out.append(strat.generate(h.view) if ok else None)
    return out


def test_registry_contains_reference_strategies() -> None:
    names = set(list_strategies())
    assert {
        "ma_crossover",
        "xs_momentum",
        "zscore_reversion",
        "index_futures_trend",
        "buy_and_hold",
        "equal_weight",
    } <= names
    assert get_strategy("xs_momentum") is CrossSectionalMomentum
    with pytest.raises(KeyError):
        get_strategy("nope")


def test_register_rejects_duplicates_and_nameless() -> None:
    class Dup(Strategy):
        name = "ma_crossover"

        def generate(self, view: DataView) -> Mapping[str, float] | None:
            return None

    with pytest.raises(ValueError, match="duplicate"):
        register(Dup)

    class Nameless(Strategy):
        name = ""

        def generate(self, view: DataView) -> Mapping[str, float] | None:
            return None

    with pytest.raises(ValueError):
        register(Nameless)


def test_params_validated() -> None:
    with pytest.raises(ValidationError):
        MovingAverageCrossover(fast=50, slow=20)
    with pytest.raises(ValidationError):
        CrossSectionalMomentum(lookback=10, skip=20)
    with pytest.raises(ValidationError):
        IndexFuturesTrend(fast=10, slow=5)
    with pytest.raises(ValidationError):
        ZScoreMeanReversion(bogus=1)
    d = MovingAverageCrossover().describe()
    assert d["name"] == "ma_crossover" and d["params"]["slow"] == 200 and d["rationale"]


def test_sma_crossover_signals_on_trend_change() -> None:
    up = list(np.linspace(100, 150, 30)) + list(np.linspace(150, 90, 30))
    s = MovingAverageCrossover(fast=3, slow=10)
    sigs = step_all({"A": frame_from_closes(up)}, s)
    assert all(x is None for x in sigs[:9])
    assert sigs[20] == {"A": 1.0}
    assert sigs[-1] == {"A": 0.0}
    ls = MovingAverageCrossover(fast=3, slow=10, long_only=False)
    assert step_all({"A": frame_from_closes(up)}, ls)[-1] == {"A": -1.0}


def test_ema_crossover_and_ema_helper() -> None:
    x = np.arange(1.0, 101.0).reshape(-1, 1)
    e = _ema_last(x, 10)[0]
    ref = pd.Series(x[:, 0]).ewm(span=10, adjust=False).mean().iloc[-1]
    assert e == pytest.approx(ref)
    assert math.isnan(_ema_last(np.full((5, 1), np.nan), 3)[0])
    s = MovingAverageCrossover(fast=3, slow=10, ma="ema")
    assert s.warmup() == 30
    up = list(np.linspace(100, 200, 40))
    assert step_all({"A": frame_from_closes(up)}, s)[-1] == {"A": 1.0}


def test_symbol_without_history_gets_zero_score() -> None:
    f = synthetic_frames(n=60)
    f["SYNTHETIC_C"] = f["SYNTHETIC_C"].iloc[40:]
    sigs = step_all(f, MovingAverageCrossover(fast=5, slow=30))
    assert sigs[35]["SYNTHETIC_C"] == 0.0  # type: ignore[index]


def test_xs_momentum_ranks_and_rebalances_monthly() -> None:
    n = 40
    frames = {
        "WIN": frame_from_closes(np.linspace(100, 200, n)),
        "MID": frame_from_closes(np.linspace(100, 120, n)),
        "LOSE": frame_from_closes(np.linspace(100, 60, n)),
    }
    s = CrossSectionalMomentum(lookback=20, skip=5, rebalance_every=10)
    sigs = step_all(frames, s)
    fired = [i for i, x in enumerate(sigs) if x is not None]
    assert fired == [20, 30]
    sc = sigs[20]
    assert sc is not None and sc["WIN"] > sc["MID"] > sc["LOSE"]
    exp = frames["WIN"]["close"].iloc[20 - 5] / frames["WIN"]["close"].iloc[0] - 1
    assert sc["WIN"] == pytest.approx(exp)


def test_xs_momentum_nan_for_unlisted() -> None:
    f = synthetic_frames(n=50)
    f["SYNTHETIC_B"] = f["SYNTHETIC_B"].iloc[30:]
    s = CrossSectionalMomentum(lookback=20, skip=2, rebalance_every=5)
    sigs = step_all(f, s)
    assert math.isnan(sigs[25]["SYNTHETIC_B"])  # type: ignore[index]


def test_zscore_reversion_enters_and_exits() -> None:
    closes = [100.0, 101.0] * 15 + [90.0, 92.0, 95.0, 100.5, 101.0, 100.0]
    s = ZScoreMeanReversion(lookback=20, entry_z=2.0, exit_z=0.0, max_hold=10)
    sigs = step_all({"A": frame_from_closes(closes)}, s)
    assert sigs[29] == {"A": 0.0}
    assert sigs[30] == {"A": 1.0}  # drop to 90 -> enter
    assert sigs[31] == {"A": 1.0}
    assert sigs[-3] == {"A": 0.0}  # recovered above mean -> exit


def test_zscore_max_hold_forces_exit() -> None:
    closes = [100.0, 101.0] * 15 + [80.0] + [79.0] * 6
    s = ZScoreMeanReversion(lookback=20, entry_z=2.0, max_hold=3)
    sigs = step_all({"A": frame_from_closes(closes)}, s)
    held = [x["A"] for x in sigs[30:] if x is not None]
    assert held[:3] == [1.0, 1.0, 1.0] and held[3] == 0.0


def test_index_futures_trend_long_short() -> None:
    path = list(np.linspace(100, 150, 60)) + list(np.linspace(150, 80, 60))
    s = IndexFuturesTrend(fast=5, slow=20)
    sigs = step_all({"NIFTY_FUT": frame_from_closes(path)}, s)
    assert sigs[59] == {"NIFTY_FUT": 1.0} and sigs[-1] == {"NIFTY_FUT": -1.0}
    lo = IndexFuturesTrend(fast=5, slow=20, long_only=True)
    assert step_all({"NIFTY_FUT": frame_from_closes(path)}, lo)[-1] == {"NIFTY_FUT": 0.0}


def test_buy_and_hold_only_first_bar() -> None:
    sigs = step_all(synthetic_frames(n=5), BuyAndHold())
    assert sigs[0] == dict.fromkeys(["SYNTHETIC_A", "SYNTHETIC_B", "SYNTHETIC_C"], 1.0)
    assert sigs[1:] == [None] * 4


def test_strategy_too_short_window_returns_none() -> None:
    h = DataHandler({"A": frame_from_closes([1.0, 2.0])})
    next(h.stream())
    assert MovingAverageCrossover(fast=1, slow=5).generate(h.view) is None
    assert CrossSectionalMomentum(lookback=5, skip=1).generate(h.view) is None
    assert ZScoreMeanReversion(lookback=5).generate(h.view) is None


def test_equal_weight_rebalances_on_schedule() -> None:
    from qbt.strategy.reference import EqualWeightRebalanced

    f = synthetic_frames(n=25)
    f["SYNTHETIC_C"] = f["SYNTHETIC_C"].iloc[12:]
    sigs = step_all(f, EqualWeightRebalanced(rebalance_every=10))
    fired = [i for i, s in enumerate(sigs) if s is not None]
    assert fired == [0, 10, 20]
    assert sigs[10]["SYNTHETIC_C"] == 0.0 and sigs[20]["SYNTHETIC_C"] == 1.0  # type: ignore[index]
