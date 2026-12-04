---
name: nse-data-handling
description: How this repo sources and treats Indian market data - NSE symbol conventions (.NS, ^NSEI, ^NSEBANK), trading calendar and holidays, F&O lot sizes and expiry rules, legacy vs UDiFF F&O bhavcopy formats, rate limits and caching, adjusted vs unadjusted prices. Use when fetching data, adding instruments, or touching src/qbt/data/ or src/qbt/instruments.py.
---

# NSE data handling

## Sources (all free, no accounts)

| Data | Library | Notes |
|---|---|---|
| NSE equities / indices, daily | `yfinance` | `RELIANCE.NS`, `^NSEI` (NIFTY 50), `^NSEBANK` (NIFTY BANK). `auto_adjust=True` -> split+dividend adjusted OHLC. |
| F&O bhavcopy before 2024-07-08 | `jugaad-data` `bhavcopy_fo_save` | legacy `foDDMMMYYYYbhav.csv`; volume in contracts; no lot-size column |
| F&O bhavcopy from 2024-07-08 | `nselib.derivatives.fno_bhav_copy` | UDiFF; index futures are `FinInstrmTp == "IDF"`; has `NewBrdLotQty` |
| NIFTY 50 constituents | `nselib.capital_market.nifty50_equity_list` | *current* list only -> survivorship bias |

Code: `src/qbt/data/sources.py` (network), `src/qbt/data/futures.py` (parsing, continuous
contracts), `scripts/fetch_data.py` (orchestration).

## Politeness and caching rules

* Every response is cached under `data/cache/` (gitignored). A cache hit never touches the network.
* NSE: one request per trading day, `polite_delay=1.0s`, exponential backoff (`retry`),
  4 attempts. NSE often rejects bursts and non-browser clients - never parallelise NSE calls.
* Only request *trading* days: the session calendar is taken from `^NSEI` bars.
* Never commit raw data. The only committed market data is the small labelled real-data
  sample in `tests/fixtures/` used by integration tests.

## Calendar

* NSE trades Mon-Fri except exchange holidays (published yearly by NSE). We approximate the
  session calendar by the timestamps of `^NSEI` (`nse_calendar_from_reference`).
* Special sessions (Muhurat trading on Diwali, occasional Saturday sessions such as budget days)
  appear as sessions. Validation flags bars on dates not in the calendar (`extra_session`) and
  calendar sessions with no bar (`missing_session`).

## F&O conventions

* Index futures expiry: last Tuesday of the month since 2025-09 (previously last Thursday;
  NSE moved derivative expiries in 2025). If expiry is a holiday it moves to the previous
  trading day. We never compute expiries ourselves - they are read from the bhavcopy `XpryDt` /
  `EXPIRY_DT` column.
* Weekly options exist for NIFTY only (BANKNIFTY weeklies were discontinued in Nov 2024).
  Not used by any reference strategy.
* Lot sizes change over time (SEBI/NSE revise them periodically; the UDiFF `NewBrdLotQty`
  column shows the size in force on each day). The engine uses one static lot size per
  instrument (`qbt.instruments.FUTURE_SPECS`) - a documented limitation; see
  `docs/DATA_AND_COSTS.md` for the lot sizes actually observed in the fetched data.
* Continuous series (`NIFTY_FUT`, `BANKNIFTY_FUT`): front month, roll when < 3 weekdays remain.
  Execution/sizing/costs/margin use `*_unadj` (traded prices); signals use forward ratio-adjusted
  `open..close` (never back-adjust: it leaks later roll ratios into the past). Rolls are two
  real trades. Expiry-date revisions (≤ 7 days, old date gone) are not rolls.

## Adjusted vs unadjusted

* Equities: adjusted (dividends reinvested into price). Volume from Yahoo is not split-adjusted
  consistently - treat the participation cap as approximate.
* Indices (`^NSEI`): price index, **no dividends** - a buy-and-hold benchmark on it understates
  total return by roughly the dividend yield.
* Futures: forward ratio-adjusted for signals; `*_unadj` columns are the traded prices.

## Shorting

Overnight short selling of NSE cash equities is not available to most participants (only
intraday or via SLB). `Instrument.shortable=False` for equities; shorts go through futures.
