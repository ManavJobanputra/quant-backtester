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
    roll_days_before_expiry: int = 3,
) -> pd.DataFrame:
    """Build a front-month continuous series for signals *and* tradable execution prices.

    Rules (every choice uses only information available on the day itself):

    * **Active contract.** On each date it is the nearest expiry that still has at
      least ``roll_days_before_expiry`` weekdays remaining after today (counting the
      expiry day); otherwise the next expiry. With the default of 3, a contract is
      rolled out of on the session when fewer than 3 weekdays remain, i.e. two
      weekdays before expiry (one weekday of safety margin for exchange holidays,
      which the weekday count ignores).
    * **Execution prices.** ``open_unadj .. close_unadj`` are the actual traded
      prices of the active contract. The engine executes, marks and sizes on these.
    * **Expiry revisions.** If the active expiry changes by <= 7 days and the previous
      expiry no longer trades, the exchange revised the contract's expiry date; this
      is treated as the same contract (no roll).
    * **Roll trades.** ``roll`` is 1 on the first day a new contract is active and
      ``roll_from_open`` holds the *old* contract's open that day (its last close if it
      did not trade). The engine sells/buys the held quantity of the old contract at
      ``roll_from_open`` and re-opens it in the new contract at ``open_unadj`` - two
      real fills with costs and slippage.
    * **Signal prices.** ``open .. close`` are *forward* ratio-adjusted: at each roll
      ``r`` every price from ``r`` on is multiplied by ``close_old[r-1] / close_new[r-1]``
      (both known at the close of ``r-1``). Returns of the held contract are exact,
      levels before the first roll equal traded prices, and - unlike back-adjustment -
      no price ever depends on a roll that has not happened yet.

    Returns a frame indexed by date with ``open, high, low, close`` (adjusted),
    ``volume`` (contracts), ``*_unadj``, ``roll_from_open``, ``expiry``, ``roll``,
    ``lot_size`` and ``adj_factor``.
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

    def price(day: pd.Timestamp, expiry: pd.Timestamp, col: str) -> float:
        g = by_date[day]
        row = g[g.index == expiry]
        if row.empty:
            return float("nan")
        return float(np.asarray(row[col].iloc[0], dtype="float64"))

    rows = []
    for i, (d, e) in enumerate(zip(dates, active, strict=True)):
        vals = {
            k: price(d, e, k) for k in ("open", "high", "low", "close", "contracts", "lot_size")
        }
        rolled = i > 0 and e != active[i - 1]
        if rolled and active[i - 1] not in by_date[d].index and abs((e - active[i - 1]).days) <= 7:
            # Same contract, expiry date revised by the exchange (e.g. BANKNIFTY monthly
            # expiry moved from Thursday to Wednesday in 2024): a continuation, not a roll.
            rolled = False
        roll_from = float("nan")
        if rolled:
            roll_from = price(d, active[i - 1], "open")
            if not (roll_from > 0):  # old contract did not trade today: last close
                roll_from = price(dates[i - 1], active[i - 1], "close")
        rows.append(
            {
                "date": d,
                "open_unadj": vals["open"],
                "high_unadj": vals["high"],
                "low_unadj": vals["low"],
                "close_unadj": vals["close"],
                "volume": vals["contracts"],
                "expiry": e,
                "lot_size": vals["lot_size"],
                "roll": int(rolled),
                "roll_from_open": roll_from,
            }
        )
    out = pd.DataFrame(rows).set_index("date")

    # forward ratio adjustment: factor changes only at rolls, using closes of day r-1
    factor = np.ones(len(out))
    cum = 1.0
    for i in range(len(out)):
        if i > 0 and out["roll"].iloc[i] == 1:
            prev_day = out.index[i - 1]
            old_c = float(out["close_unadj"].iloc[i - 1])
            new_c = price(prev_day, pd.Timestamp(out["expiry"].iloc[i]), "close")
            if old_c > 0 and new_c > 0:
                cum *= old_c / new_c
        factor[i] = cum
    for c in ("open", "high", "low", "close"):
        out[c] = out[f"{c}_unadj"] * factor
    out["adj_factor"] = factor
    out.index.name = "date"
    return out
