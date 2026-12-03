"""NSE index-futures bhavcopy parsing and continuous-contract construction.

Two raw formats exist:

* **legacy** (until early July 2024): ``INSTRUMENT,SYMBOL,EXPIRY_DT,...,CONTRACTS,...``.
  Volume is in *contracts*; no lot size column.
* **UDiFF** (from July 2024): ``FinInstrmTp,TckrSymb,XpryDt,...,TtlTradgVol,NewBrdLotQty``.
  Index futures are ``FinInstrmTp == "IDF"``; volume is in contracts.

Both are normalised to :data:`FO_COLUMNS`.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

FO_COLUMNS = [
    "trade_date",
    "symbol",
    "expiry",
    "open",
    "high",
    "low",
    "close",
    "settle",
    "contracts",
    "open_interest",
    "lot_size",
]


def parse_fo_bhavcopy_legacy(raw: pd.DataFrame, symbols: Sequence[str]) -> pd.DataFrame:
    df = raw.rename(columns=lambda c: str(c).strip())
    df = df[
        (df["INSTRUMENT"].astype(str).str.strip() == "FUTIDX")
        & (df["SYMBOL"].astype(str).str.strip().isin(symbols))
    ]
    out = pd.DataFrame(
        {
            "trade_date": pd.to_datetime(
                df["TIMESTAMP"].astype(str).str.strip(), format="%d-%b-%Y"
            ),
            "symbol": df["SYMBOL"].astype(str).str.strip(),
            "expiry": pd.to_datetime(df["EXPIRY_DT"].astype(str).str.strip(), format="%d-%b-%Y"),
            "open": df["OPEN"].astype(float),
            "high": df["HIGH"].astype(float),
            "low": df["LOW"].astype(float),
            "close": df["CLOSE"].astype(float),
            "settle": df["SETTLE_PR"].astype(float),
            "contracts": df["CONTRACTS"].astype(float),
            "open_interest": df["OPEN_INT"].astype(float),
            "lot_size": np.nan,
        }
    )
    return out.reset_index(drop=True)[FO_COLUMNS]


def parse_fo_bhavcopy_udiff(raw: pd.DataFrame, symbols: Sequence[str]) -> pd.DataFrame:
    df = raw[(raw["FinInstrmTp"].astype(str) == "IDF") & (raw["TckrSymb"].isin(symbols))]
    out = pd.DataFrame(
        {
            "trade_date": pd.to_datetime(df["TradDt"]),
            "symbol": df["TckrSymb"].astype(str),
            "expiry": pd.to_datetime(df["XpryDt"]),
            "open": df["OpnPric"].astype(float),
            "high": df["HghPric"].astype(float),
            "low": df["LwPric"].astype(float),
            "close": df["ClsPric"].astype(float),
            "settle": df["SttlmPric"].astype(float),
            "contracts": df["TtlTradgVol"].astype(float),
            "open_interest": df["OpnIntrst"].astype(float),
            "lot_size": df["NewBrdLotQty"].astype(float),
        }
    )
    return out.reset_index(drop=True)[FO_COLUMNS]


def build_continuous(
    contracts: pd.DataFrame,
    symbol: str,
    *,
    roll_days_before_expiry: int = 2,
) -> pd.DataFrame:
    """Build a ratio back-adjusted front-month continuous series.

    Rules (all decided using information available on the day itself):

    * On each date, the *active* contract is the nearest expiry whose number of
      remaining sessions in the data (strictly after today, up to and including
      expiry) is greater than ``roll_days_before_expiry``; otherwise the next one.
    * When the active contract changes between day ``r-1`` and day ``r``, all
      prices before ``r`` are multiplied by ``close_new[r-1] / close_old[r-1]``
      (ratio back-adjustment). Daily *returns* of the held contract are preserved
      exactly; price *levels* before the last roll are not tradable levels.
    * ``roll`` is 1 on the first day the new contract is active. The engine
      charges a round-trip of transaction costs on held positions on those days.

    Returns a frame indexed by date with ``open, high, low, close, volume``
    (volume in contracts), ``close_unadj``, ``expiry``, ``roll``, ``lot_size``.
    """
    df = contracts[contracts["symbol"] == symbol].copy()
    if df.empty:
        raise ValueError(f"no contracts for {symbol}")
    df = df.sort_values(["trade_date", "expiry"])
    dates = pd.DatetimeIndex(sorted(df["trade_date"].unique()))

    # Weekdays remaining after `day` up to and including `expiry`. Uses only the
    # weekday calendar (known in advance), never the future data itself.
    def sessions_left(day: pd.Timestamp, expiry: pd.Timestamp) -> int:
        return int(
            np.busday_count(
                (day + pd.Timedelta(days=1)).date(), (expiry + pd.Timedelta(days=1)).date()
            )
        )

    by_date = {d: g.set_index("expiry") for d, g in df.groupby("trade_date")}
    active: list[pd.Timestamp] = []
    for d in dates:
        g = by_date[d]
        live = sorted(e for e in g.index if e >= d)
        chosen = next((e for e in live if sessions_left(d, e) >= roll_days_before_expiry), None)
        if chosen is None:  # fall back to the farthest available contract
            chosen = live[-1] if live else max(g.index)
        active.append(pd.Timestamp(chosen))

    rows = []
    for d, e in zip(dates, active, strict=True):
        g = by_date[d]
        r = g[g.index == e].iloc[0]
        vals = {
            k: float(np.asarray(r[k], dtype="float64"))
            for k in ("open", "high", "low", "close", "contracts", "lot_size")
        }
        rows.append(
            {
                "date": d,
                "open": vals["open"],
                "high": vals["high"],
                "low": vals["low"],
                "close": vals["close"],
                "volume": vals["contracts"],
                "close_unadj": vals["close"],
                "expiry": e,
                "lot_size": vals["lot_size"],
            }
        )
    out = pd.DataFrame(rows).set_index("date")
    roll = (out["expiry"] != out["expiry"].shift(1)).astype(int).to_numpy(copy=True)
    roll[0] = 0
    out["roll"] = roll

    # ratio back-adjustment, walking backwards through roll dates
    factor = np.ones(len(out))
    cum = 1.0
    for i in range(len(out) - 1, 0, -1):
        factor[i] = cum
        if out["roll"].iloc[i] == 1:
            prev_day = out.index[i - 1]
            new_e = out["expiry"].iloc[i]
            old_close = out["close"].iloc[i - 1]
            g = by_date[prev_day]
            if new_e in g.index and float(g.loc[new_e, "close"]) > 0 and old_close > 0:
                cum *= float(g.loc[new_e, "close"]) / old_close
    factor[0] = cum
    for c in ("open", "high", "low", "close"):
        out[c] = out[c] * factor
    out["adj_factor"] = factor
    out.index.name = "date"
    return out
