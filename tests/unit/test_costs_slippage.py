"""Cost arithmetic against hand-computed values (rates from config/nse_costs.toml)."""

import pandas as pd
import pytest

from qbt.events import CostBreakdown, Side
from qbt.execution.costs import IndianCostModel, ZeroCostModel
from qbt.execution.slippage import (
    FixedBpsSlippage,
    NoSlippage,
    VolumeParticipationSlippage,
    make_slippage,
)

M = IndianCostModel()
D_2025 = pd.Timestamp("2025-01-10")


def test_equity_delivery_buy_2025_hand_computed() -> None:
    c = M.cost("equity_delivery", Side.BUY, 100_000, D_2025)
    # STT 0.1% = 100; exch 0.00297% = 2.97; SEBI 1e-6 = 0.10; stamp 0.015% = 15;
    # GST 18% of (0 + 2.97 + 0.10) = 0.5526
    assert c.brokerage == 0
    assert c.stt == pytest.approx(100.0)
    assert c.exchange == pytest.approx(2.97)
    assert c.sebi == pytest.approx(0.10)
    assert c.stamp == pytest.approx(15.0)
    assert c.gst == pytest.approx(0.5526)
    assert c.total == pytest.approx(118.6226)


def test_equity_delivery_sell_has_no_stamp() -> None:
    c = M.cost("equity_delivery", Side.SELL, 100_000, D_2025)
    assert c.stamp == 0 and c.total == pytest.approx(103.6226)


def test_equity_schedule_before_oct_2024_uses_old_exchange_rate() -> None:
    c = M.cost("equity_delivery", Side.BUY, 100_000, pd.Timestamp("2023-06-01"))
    assert c.exchange == pytest.approx(3.22)
    assert c.total == pytest.approx(100 + 3.22 + 0.1 + 15 + 0.18 * 3.32)


def test_futures_sell_2025_brokerage_cap_and_stt() -> None:
    c = M.cost("index_futures", Side.SELL, 2_000_000, D_2025)
    assert c.brokerage == pytest.approx(20.0)  # min(0.03% * 2e6 = 600, 20)
    assert c.stt == pytest.approx(400.0)  # 0.02%
    assert c.exchange == pytest.approx(34.6)
    assert c.stamp == 0
    assert c.total == pytest.approx(20 + 400 + 34.6 + 2 + 0.18 * (20 + 34.6 + 2))


@pytest.mark.parametrize(
    ("day", "stt"),
    [("2022-01-03", 200.0), ("2023-06-01", 250.0), ("2025-01-10", 400.0), ("2026-05-01", 1000.0)],
)
def test_futures_stt_schedule_by_date(day: str, stt: float) -> None:
    assert M.cost("index_futures", Side.SELL, 2_000_000, pd.Timestamp(day)).stt == pytest.approx(
        stt
    )


def test_futures_buy_pays_stamp_not_stt() -> None:
    c = M.cost("index_futures", Side.BUY, 2_000_000, pd.Timestamp("2022-01-03"))
    assert c.stt == 0 and c.stamp == pytest.approx(40.0)
    assert c.total == pytest.approx(20 + 38 + 2 + 40 + 0.18 * (20 + 38 + 2))


def test_small_futures_order_brokerage_below_cap() -> None:
    c = M.cost("index_futures", Side.BUY, 10_000, D_2025)
    assert c.brokerage == pytest.approx(3.0)


def test_scale_and_zero_and_dates_before_first_schedule() -> None:
    double = IndianCostModel(scale=2.0).cost("equity_delivery", Side.BUY, 100_000, D_2025)
    assert double.total == pytest.approx(2 * 118.6226)
    assert ZeroCostModel().cost("equity_delivery", Side.BUY, 1e6, D_2025).total == 0
    assert M.cost("equity_delivery", Side.BUY, 0, D_2025).total == 0
    early = M.rates_at("index_futures", pd.Timestamp("1990-01-01"))
    assert early.effective_from == pd.Timestamp("2000-01-01")
    assert set(M.segments) == {"equity_delivery", "equity_etf", "index_futures"}
    etf = M.cost("equity_etf", Side.SELL, 100_000, D_2025)
    assert etf.stt == pytest.approx(1.0) and etf.stamp == 0


def test_cost_breakdown_add() -> None:
    a = CostBreakdown(brokerage=1, stt=2, exchange=3, sebi=4, stamp=5, gst=6)
    assert (a + a).total == 42


def test_slippage_models_move_price_against_trader() -> None:
    assert NoSlippage().adjust(Side.BUY, 100, 1, 1) == 100
    f = FixedBpsSlippage(10)
    assert f.adjust(Side.BUY, 100, 1, 1) == pytest.approx(100.1)
    assert f.adjust(Side.SELL, 100, 1, 1) == pytest.approx(99.9)
    v = VolumeParticipationSlippage(base_bps=2, k_bps=50)
    assert v.adjust(Side.BUY, 100, 100, 10_000) == pytest.approx(100 * (1 + (2 + 50 * 0.1) / 1e4))
    assert v.adjust(Side.SELL, 100, 1, 0) == pytest.approx(100 * (1 - 52 / 1e4))
    assert v.adjust(Side.BUY, 100, 400, 100) == pytest.approx(100 * (1 + 52 / 1e4))  # capped


def test_make_slippage() -> None:
    assert isinstance(make_slippage("none"), NoSlippage)
    assert make_slippage("fixed_bps", bps=3).adjust(Side.BUY, 100, 1, 1) == pytest.approx(100.03)
    assert isinstance(make_slippage("volume"), VolumeParticipationSlippage)
    with pytest.raises(ValueError):
        make_slippage("magic")
