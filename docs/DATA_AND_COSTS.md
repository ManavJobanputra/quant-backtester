# Data and costs

Where the data comes from, how it is cleaned, and how trading costs are modelled. The contributor checklist for data changes is `.claude/skills/nse-data-handling/SKILL.md`.

## What is fetched (`python scripts/fetch_data.py`)

| Dataset | Symbols | Source | Range requested |
|---|---|---|---|
| NSE equities | current NIFTY 50 constituents as `SYMBOL.NS` (`src/qbt/data/universes/nifty50.csv`) | Yahoo Finance (`yfinance`, `auto_adjust=True`) | 2015-01-01 → 2026-11-30 |
| Indices | `^NSEI` (NIFTY 50), `^NSEBANK` (NIFTY BANK) | Yahoo Finance | 2015-01-01 → 2026-11-30 |
| Index futures | NIFTY, BANKNIFTY (`FUTIDX` / `IDF` rows) | NSE F&O bhavcopy, one file per session | 2019-01-01 → 2026-11-30 |

Everything is cached under `data/cache/` (gitignored); processed per-symbol parquet files live in
`data/processed/daily/`; `data/manifest.json` records what was fetched and which days failed.
Measured counts (bars, failed days, rolls, lot sizes) are in RESULTS.md.

## Symbol conventions

* Yahoo: `RELIANCE.NS` (NSE), `^NSEI`, `^NSEBANK`. Symbols with `&` (e.g. `M&M.NS`) are stored as
  `MANDM.NS.parquet` on disk.
* NSE bhavcopy: `NIFTY`, `BANKNIFTY` with an expiry date per contract.
* Engine: continuous futures are `NIFTY_FUT`, `BANKNIFTY_FUT` (`qbt.instruments.FUTURE_SPECS`).

## F&O bhavcopy formats

| | Legacy (until 2024-07-05) | UDiFF (from 2024-07-08) |
|---|---|---|
| file | `foDDMMMYYYYbhav.csv` (zip) | `BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv` |
| library | `jugaad_data.nse.bhavcopy_fo_save` | `nselib.derivatives.fno_bhav_copy` |
| index futures filter | `INSTRUMENT == "FUTIDX"` | `FinInstrmTp == "IDF"` |
| expiry column | `EXPIRY_DT` (`30-Jan-2020`) | `XpryDt` (ISO) |
| volume | `CONTRACTS` | `TtlTradgVol` (contracts) |
| open interest | `OPEN_INT` | `OpnIntrst` |
| lot size | not present | `NewBrdLotQty` |

`nselib` returns empty frames for pre-UDiFF dates, which is why two libraries are used.
NSE intermittently rejects automated requests (one day returned a non-zip payload during the
initial fetch); requests are retried with exponential backoff and spaced by 1 s, and any day still
failing is recorded and skipped.

## Expiries and rolls

* Expiry dates are read from the files, never computed. (NSE moved index-derivative expiries from
  Thursday to Tuesday in 2025; holidays move expiry to the previous session. Reading the column
  makes these rule changes irrelevant to the code.)
* Front month = nearest expiry with at least 3 weekdays remaining after today (counting the
  expiry day); the series rolls to the next contract when fewer remain, i.e. two weekdays before
  expiry. Only the weekday calendar (known in advance) is used.
* **Expiry revisions.** NSE occasionally revises a live contract's expiry (e.g. BANKNIFTY monthly
  expiry moved from Thursday to Wednesday in 2024, so the March 2024 contract changed from
  2024-03-28 to 2024-03-27 mid-life). A change of ≤ 7 days where the old date no longer trades is
  treated as the same contract, not a roll. Before this rule, BANKNIFTY showed 97 "rolls" with a
  minimum gap of 3 days; after it, both NIFTY and BANKNIFTY show one roll per month.
* **Two price sets per bar.** `*_unadj` columns are the traded prices of the active contract
  (used for execution, sizing, costs, margin and marking). `open..close` are *forward*
  ratio-adjusted for signals: from each roll on day r, prices are multiplied by
  `close_old(r−1) / close_new(r−1)`. Unlike back-adjustment, no adjusted price depends on a later
  roll, which an independent review showed would otherwise leak future roll ratios into position
  sizes and costs.
* **Roll trades.** On a roll day the engine closes the held quantity of the old contract at its
  open (`roll_from_open`; its previous close if it did not trade) and reopens it in the new
  contract at the new contract's open.

## Calendar and holidays

NSE equity sessions are Monday-Friday except exchange holidays, plus occasional special sessions
(Diwali Muhurat trading; Budget-day Saturday sessions). The engine iterates over the union of the
bars it is given; the validation layer compares each symbol against a session calendar derived
from `^NSEI`. Yahoo's `^NSEI` lacks a few real sessions, so stocks show a small number of
`extra_session` flags (counts in RESULTS.md) - reported, not "fixed".

## Shorting and lots

* Cash equities: lot size 1, not shortable overnight (`Instrument.shortable = False`).
* Index futures: shortable, margin 12% of notional (static assumption). Orders are rounded to
  the lot in force on the last fetched day (NIFTY 65, BANKNIFTY 30); the full history of lots
  observed in the UDiFF files is tabulated in RESULTS.md.
