"""Same config + same data snapshot => byte-identical result hash."""

import pandas as pd

from qbt.run_config import BacktestConfig
from qbt.runner import run_backtest

from helpers import synthetic_frames


def cfg(**kw) -> BacktestConfig:  # type: ignore[no-untyped-def]
    base = {
        "strategy": "zscore_reversion",
        "params": {"lookback": 10, "entry_z": 1.0},
        "symbols": ["SYNTHETIC_A", "SYNTHETIC_B", "SYNTHETIC_C"],
        "slippage": {"model": "volume"},
    }
    return BacktestConfig(**(base | kw))


def test_identical_runs_identical_hash() -> None:
    frames = synthetic_frames(n=250, vol=0.03)
    a = run_backtest(cfg(), frames=frames)
    b = run_backtest(cfg(), frames={k: v.copy() for k, v in frames.items()})
    assert a.metrics["n_fills"] > 0
    assert a.result_hash == b.result_hash
    assert a.data_hash == b.data_hash
    pd.testing.assert_frame_equal(a.fills, b.fills)


def test_dict_order_of_input_does_not_matter() -> None:
    frames = synthetic_frames(n=150, vol=0.03)
    rev = dict(reversed(list(frames.items())))
    assert (
        run_backtest(cfg(), frames=frames).result_hash
        == run_backtest(cfg(), frames=rev).result_hash
    )


def test_hash_changes_when_config_or_data_changes() -> None:
    frames = synthetic_frames(n=150, vol=0.03)
    base = run_backtest(cfg(), frames=frames)
    other_cfg = run_backtest(cfg(costs={"enabled": False}), frames=frames)
    f2 = {k: v.copy() for k, v in frames.items()}
    f2["SYNTHETIC_A"].iloc[100, 3] *= 1.01
    f2["SYNTHETIC_A"].iloc[100, 1] = max(
        f2["SYNTHETIC_A"].iloc[100, 1], f2["SYNTHETIC_A"].iloc[100, 3]
    )
    other_data = run_backtest(cfg(), frames=f2)
    assert base.result_hash != other_cfg.result_hash
    assert base.data_hash != other_data.data_hash
    assert cfg().config_hash() == cfg().config_hash() != cfg(seed=1).config_hash()
