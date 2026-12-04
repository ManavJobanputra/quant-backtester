"""NSE special sessions that are not normal trading days for execution purposes.

**Muhurat trading** is a ceremonial one-hour session held on Diwali (Lakshmi Puja), often
on a weekend or exchange holiday. Its volume is a small fraction of a normal session, so
filling an order "at the next open" on that day with a participation cap based on the
previous full session's volume would be unrealistic. The engine therefore does not match
orders on these dates (orders wait for the next regular session), and their thin volume
is not used as the next session's participation reference. Prices from these sessions
still mark positions.

The dates are announced by NSE in advance each year, so using them is not look-ahead.
Dates marked ``in_data`` were confirmed in the Yahoo equity data used here: across the
NIFTY 50 names, median volume was 9-15% of each stock's trailing 20-session median. The
others are listed for completeness; the Yahoo data has no bar for them.

Special *full* sessions (e.g. the Union Budget Saturday session of 2025-02-01) are normal
trading days and are not listed.
"""

from __future__ import annotations

import pandas as pd

#: date -> description
NSE_MUHURAT_SESSIONS: dict[str, str] = {
    "2015-11-11": "Muhurat trading (Diwali); no bar in the Yahoo data",
    "2016-10-30": "Muhurat trading (Diwali, Sunday); no bar in the Yahoo data",
    "2017-10-19": "Muhurat trading (Diwali); in_data",
    "2018-11-07": "Muhurat trading (Diwali); in_data",
    "2019-10-27": "Muhurat trading (Diwali, Sunday); in_data",
    "2020-11-14": "Muhurat trading (Diwali, Saturday); in_data",
    "2021-11-04": "Muhurat trading (Diwali); in_data",
    "2022-10-24": "Muhurat trading (Diwali); in_data",
    "2023-11-12": "Muhurat trading (Diwali, Sunday); no bar in the Yahoo data",
    "2024-11-01": "Muhurat trading (Diwali); in_data",
    "2025-10-21": "Muhurat trading (Diwali); in_data",
}


def nse_no_trade_sessions() -> frozenset[pd.Timestamp]:
    """Sessions on which the simulated broker does not match orders."""
    return frozenset(pd.Timestamp(d) for d in NSE_MUHURAT_SESSIONS)
