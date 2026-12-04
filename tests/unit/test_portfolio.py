import pytest

from qbt.events import Side
from qbt.instruments import AssetClass, Instrument, instrument_for
from qbt.portfolio.construction import (
    FixedWeightLongOnly,
    LongOnlyEqualWeight,
    SignedEqualWeight,
    TopQuantileLongOnly,
    make_sizer,
    target_orders,
)
from qbt.portfolio.portfolio import Portfolio
from qbt.portfolio.risk import RiskLimits

from helpers import fill, instruments


def pf(cash: float = 100_000) -> Portfolio:
    return Portfolio(cash, instruments())


def identity_holds(p: Portfolio) -> None:
    lhs = p.equity()
    rhs = p.initial_cash + p.realised_pnl() + p.unrealised_pnl() - p.total_costs + p.interest
    assert lhs == pytest.approx(rhs, rel=1e-12, abs=1e-6)


def test_initial_cash_must_be_positive() -> None:
    with pytest.raises(ValueError):
        Portfolio(0, instruments())


def test_buy_updates_cash_position_and_avg_price() -> None:
    p = pf()
    p.on_fill(fill("X", Side.BUY, 10, 100, cost=5))
    p.on_fill(fill("X", Side.BUY, 10, 110, cost=5))
    assert p.cash == pytest.approx(100_000 - 1000 - 1100 - 10)
    assert p.positions["X"].quantity == 20
    assert p.positions["X"].avg_price == pytest.approx(105)
    assert p.total_costs == 10 and p.traded_notional == pytest.approx(2100)
    identity_holds(p)


def test_realised_and_unrealised_pnl_long() -> None:
    p = pf()
    p.on_fill(fill("X", Side.BUY, 10, 100))
    p.mark({"X": 120})
    assert p.unrealised_pnl() == pytest.approx(200)
    p.on_fill(fill("X", Side.SELL, 4, 130))
    assert p.positions["X"].realised_pnl == pytest.approx(120)
    assert p.positions["X"].avg_price == 100 and p.positions["X"].quantity == 6
    p.mark({"X": 130})
    assert p.unrealised_pnl() == pytest.approx(180)
    identity_holds(p)


def test_short_position_pnl_and_crossing_zero() -> None:
    p = pf()
    p.on_fill(fill("FUT", Side.SELL, 100, 50))
    # variation margin: a futures sale moves no notional cash (it did before the
    # settlement model; the old assertion was cash == 105_000)
    assert p.position_qty("FUT") == -100 and p.cash == pytest.approx(100_000)
    p.mark({"FUT": 40})
    assert p.unrealised_pnl() == pytest.approx(1000)
    assert p.equity() == pytest.approx(101_000) and p.cash == pytest.approx(100_000)
    p.on_fill(fill("FUT", Side.BUY, 150, 40))  # cover 100 (+1000 realised), long 50 @ 40
    pos = p.positions["FUT"]
    assert pos.realised_pnl == pytest.approx(1000)
    assert pos.quantity == 50 and pos.avg_price == 40
    identity_holds(p)


def test_close_flat_resets_avg() -> None:
    p = pf()
    p.on_fill(fill("X", Side.BUY, 10, 100))
    p.on_fill(fill("X", Side.SELL, 10, 90))
    assert p.positions["X"].quantity == 0 and p.positions["X"].avg_price == 0
    assert p.realised_pnl() == pytest.approx(-100)
    assert p.holdings() == {}
    identity_holds(p)


def test_zero_quantity_fill_is_rejected() -> None:
    with pytest.raises(ValueError, match="must be > 0"):
        fill("FUT", Side.SELL, 0, 100, cost=7, is_roll=True, order_id=None)


def test_exposures_margin_and_weights() -> None:
    p = pf(1_000_000)
    p.on_fill(fill("X", Side.BUY, 100, 1000))
    p.on_fill(fill("FUT", Side.SELL, 50, 2000))
    p.mark({"X": 1000, "FUT": 2000, "BAD": float("nan")})
    assert p.gross_exposure() == pytest.approx(200_000)
    assert p.net_exposure() == pytest.approx(0)
    assert p.margin_used() == pytest.approx(0.1 * 100_000)
    assert p.margin_used(exclude="FUT") == 0
    w = p.weights()
    assert w["X"] == pytest.approx(0.1) and w["FUT"] == pytest.approx(-0.1)


def test_weights_empty_when_equity_non_positive() -> None:
    p = pf(1000)
    p.on_fill(fill("FUT", Side.BUY, 50, 100))
    p.mark({"FUT": 1})
    assert p.equity() < 0 and p.weights() == {}


# ------------------------------------------------------------------ sizers / risk / orders


def test_sizers() -> None:
    s = {"A": 2.0, "B": -1.0, "C": 0.5, "D": float("nan")}
    assert LongOnlyEqualWeight(gross=1.0).weights(s) == {"A": 0.5, "B": 0, "C": 0.5, "D": 0}
    tq = TopQuantileLongOnly(quantile=0.34, gross=1.0).weights(s)
    assert tq["A"] == 1.0 and tq["C"] == 0
    se = SignedEqualWeight(gross=1.0).weights(s)
    assert se == {"A": 0.25, "B": -0.25, "C": 0.25, "D": 0.0}
    fw = FixedWeightLongOnly(per_name=0.6, gross=1.0).weights(s)
    assert fw["A"] == 0.5 and fw["C"] == 0.5
    assert SignedEqualWeight().weights({}) == {}
    assert LongOnlyEqualWeight().weights({"A": -1}) == {"A": 0.0}
    assert TopQuantileLongOnly().weights({}) == {}
    assert make_sizer("top_quantile", quantile=0.5).quantile == 0.5  # type: ignore[attr-defined]
    with pytest.raises(ValueError):
        make_sizer("nope")


def test_risk_limits_clip_and_scale() -> None:
    r = RiskLimits(max_gross_leverage=1.0, max_position_weight=0.4, allow_short=True)
    out = r.apply({"A": 0.9, "B": 0.9, "FUT": -0.9}, instruments())
    assert out["A"] == pytest.approx(1 / 3) and out["FUT"] == pytest.approx(-1 / 3)
    out2 = r.apply({"A": -0.5}, instruments())
    assert out2["A"] == 0  # equities not shortable
    assert RiskLimits(allow_short=False).apply({"FUT": -0.5}, instruments())["FUT"] == 0
    assert r.check_order_short("A", -1, instruments()) is not None
    assert r.check_order_short("FUT", -1, instruments()) is None
    assert RiskLimits(allow_short=False).check_order_short("FUT", -1, instruments())
    assert r.check_order_short("A", 0, instruments()) is None


def test_target_orders_rounding_band_and_close() -> None:
    inst = instruments()
    intents = target_orders(
        {"A": 0.5, "FUT": -0.5, "NOPX": 0.1, "B": 0.0, "C": 0.001, "SHORTEQ": -0.2},
        equity=1_000_000,
        prices={"A": 333.0, "FUT": 1000.0, "B": 10.0, "C": 10.0, "SHORTEQ": 10.0},
        holdings={"B": 100, "KEEP": 5},
        instrument=inst,
        min_trade_frac=0.01,
    )
    got = {i.symbol: (i.side, i.quantity) for i in intents}
    assert got["A"] == (Side.BUY, 1501.0)  # trunc(500_000/333)
    assert got["FUT"] == (Side.SELL, 500.0)  # lot 50
    assert got["B"] == (Side.SELL, 100.0)  # full close ignores the band
    assert "C" not in got  # below the no-trade band
    assert "NOPX" not in got and "KEEP" not in got and "SHORTEQ" not in got


def test_instrument_inference() -> None:
    assert instrument_for("RELIANCE.NS").asset_class is AssetClass.EQUITY
    assert instrument_for("^NSEI").asset_class is AssetClass.INDEX
    nf = instrument_for("NIFTY_FUT")
    assert nf.shortable and nf.uses_margin and nf.lot_size == 65
    custom = Instrument("Z", AssetClass.EQUITY, lot_size=10)
    assert instrument_for("Z", {"Z": custom}).lot_size == 10
