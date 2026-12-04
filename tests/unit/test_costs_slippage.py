"""Cost arithmetic against hand-computed values (rates from config/nse_costs.toml)."""

import itertools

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
    # Rates corrected by the Dec-2026 audit: Rs 3.22/lakh applied from 2024-04-01
    # (NSE/FA/61137), Rs 3.25/lakh from 2023-04-01 (NSE/FA/56129). The old test pinned
    # 3.22 for 2023, which was wrong.
    c = M.cost("equity_delivery", Side.BUY, 100_000, pd.Timestamp("2024-06-03"))
    assert c.exchange == pytest.approx(3.22)
    assert c.total == pytest.approx(100 + 3.22 + 0.1 + 15 + 0.18 * 3.32)
    c = M.cost("equity_delivery", Side.BUY, 100_000, pd.Timestamp("2023-06-01"))
    assert c.exchange == pytest.approx(3.25)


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
    # 2022: exchange Rs 2.00/lakh (NSE/FA/46730, from 2021-01-01; the old schedule had 1.90)
    c = M.cost("index_futures", Side.BUY, 2_000_000, pd.Timestamp("2022-01-03"))
    assert c.stt == 0 and c.stamp == pytest.approx(40.0)
    assert c.exchange == pytest.approx(40.0)
    assert c.total == pytest.approx(20 + 40 + 2 + 40 + 0.18 * (20 + 40 + 2))


def test_pre_gst_service_tax_and_old_sebi_fee_hand_computed() -> None:
    # 2016-08-01: service tax 15%, SEBI fee Rs 20/crore, exchange Rs 3.25/lakh
    c = M.cost("equity_delivery", Side.SELL, 100_000, pd.Timestamp("2016-08-01"))
    assert c.sebi == pytest.approx(0.2)
    assert c.exchange == pytest.approx(3.25)
    assert c.gst == pytest.approx(0.15 * (3.25 + 0.2))
    # 2018-06-01: GST 18%, SEBI Rs 15/crore
    c = M.cost("equity_delivery", Side.SELL, 100_000, pd.Timestamp("2018-06-01"))
    assert c.sebi == pytest.approx(0.15) and c.gst == pytest.approx(0.18 * (3.25 + 0.15))


def _rows():  # type: ignore[no-untyped-def]
    for seg in M.segments:
        sched = M.schedule(seg)
        for prev, row in itertools.pairwise(sched):
            yield seg, prev, row
    for name in ("gst", "sebi_fee"):
        sched = M.scalar_schedule(name)
        for prev, row in itertools.pairwise(sched):
            yield name, prev, row


@pytest.mark.parametrize(
    ("name", "prev", "row"),
    list(_rows()),
    ids=lambda x: x if isinstance(x, str) else str(x.effective_from.date()),
)
def test_every_rate_change_date_switches_exactly_on_its_effective_date(name, prev, row) -> None:  # type: ignore[no-untyped-def]
    """One case per dated row in config/nse_costs.toml: the day before uses the previous
    row, the effective date itself uses the new one, and every row names a source."""
    day = row.effective_from
    lookup = M.scalar_at if name in ("gst", "sebi_fee") else M.rates_at
    assert lookup(name, day) == row
    assert lookup(name, day - pd.Timedelta(days=1)) == prev
    assert row.source and prev.source


def test_cost_file_rows_all_record_provenance() -> None:
    import tomllib
    from importlib import resources

    cfg = tomllib.loads(resources.files("qbt.config").joinpath("nse_costs.toml").read_text())
    for key, rows in cfg.items():
        for r in rows:
            assert {"effective_from", "source", "accessed", "verified", "note"} <= set(r), key
            if not r["verified"]:
                assert r["note"], f"unverified {key} row {r['effective_from']} needs a note"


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
