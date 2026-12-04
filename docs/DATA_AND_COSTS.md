# Data and costs

Where the data comes from, how it is cleaned, and how trading costs are modelled. The contributor checklist for data changes is `.claude/skills/nse-data-handling/SKILL.md`.

## What is fetched (`python scripts/fetch_data.py`)

| Dataset | Symbols | Source | Range requested |
|---|---|---|---|
| NSE equities | current NIFTY 50 constituents as `SYMBOL.NS` (`src/qbt/data/universes/nifty50.csv`) | Yahoo Finance (`yfinance`, `auto_adjust=True`) | 2015-01-01 → 2026-11-30 |
| Indices | `^NSEI` (NIFTY 50), `^NSEBANK` (NIFTY BANK) | Yahoo Finance | 2015-01-01 → 2026-11-30 |
| Index futures | NIFTY, BANKNIFTY (`FUTIDX` / `IDF` rows) | NSE F&O bhavcopy, one file per session | 2019-01-01 → 2026-11-30 |
| Former NIFTY 50 members | every stock in the index at some point since 2015 (`--what pit`) | Yahoo Finance | 2015-01-01 → 2026-11-30 |
| Total-return benchmark | `NIFTYBEES.NS` (NIFTY 50 index ETF) | Yahoo Finance, distribution-adjusted | 2015-01-01 → 2026-11-30 |
| Risk-free rate | `INDIR3TIB01STM` (India 3-month interbank, monthly) | OECD via FRED CSV | 2011-11 → latest |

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

## Calendar, holidays and bad bars

NSE equity sessions are Monday-Friday except exchange holidays, plus occasional special sessions
(Diwali Muhurat trading; Budget-day Saturday sessions). The engine iterates over the union of the
bars it is given; the validation layer compares each symbol against a session calendar derived
from `^NSEI`. Yahoo's `^NSEI` lacks a few real sessions (e.g. some 1 January sessions), so stocks
show a small number of `extra_session` flags (counts in RESULTS.md) - reported, not "fixed".

Three data problems are handled explicitly:

* **Stale zero-volume bars** (hard rule `stale_no_trade`, dropped). Yahoo fills some days with a
  flat bar (O = H = L = C = previous close, volume 0). On 2026-01-15, an NSE holiday, all 50
  stocks have one. On 2025-03-18, a normal session (NIFTY +1.45%), 49 of 50 stocks have one.
  Before the fix, orders filled on these bars at the stale price. The broker now also never
  fills on a zero-volume bar.
* **Scale glitches** (hard rule `scale_glitch`, dropped): a short run of bars at a different
  price scale that reverts, e.g. `NIFTYBEES.NS` printed at 1/10 of its price on 2019-12-19/20
  around a unit split.
* **Muhurat sessions** (`qbt.data.calendar`). One-hour Diwali sessions carry 9–15% of a normal
  day's volume (measured on the NIFTY 50 names). Prices from them mark positions, but no order
  is matched on them and their volume is not used for the next day's participation cap.

## Survivorship and the point-in-time universe

The default equity universe is today's NIFTY 50 applied to 2015-2026: survivorship-biased. A
point-in-time alternative is available:

* `src/qbt/data/universes/nifty50_changes.csv` lists every NIFTY 50 inclusion and exclusion from
  2015 to 2026 with its effective date and source: NSE Indices' archived inclusion/exclusion
  file up to 2020-07, NSE Indices press releases after that, and Wikipedia as a secondary
  cross-check. Only the facts (dates and symbols) are stored, not the documents.
* `qbt.data.universe.nifty50_membership` rebuilds the member list for every date by undoing
  the changes backwards from the current list. The reconstruction has 50 members on every date,
  or 51 between 2016-04-01 and 2017-09-28, when the index had 51 securities. The compiled lists
  matched archived constituent files of 2015-10-01, 2018-10-28, 2020-09-10 and 2021-06-15.
* **Usage.** `symbols=["NIFTY50_EVER"]` with `universe_filter="nifty50_pit"` adds an `in_index`
  column. The engine then gives non-members no weight, so a stock is bought only while it is in
  the index and sold when it leaves.
* **Coverage gaps** (reported in RESULTS.md):
  * **Missing from Yahoo:** former members that were delisted or merged. These are CAIRN, HDFC,
    IDFC and TATAMTRDVR, plus LTIM, for which Yahoo returned no data.
  * **Omitted:** temporary index inclusions of demerged entities.
  * **Survivorship fix is therefore partial:** HDFC Ltd in particular was a large index weight
    until its 2023 merger.
* Some tickers were renamed since they left or joined the index; `YAHOO_RENAMES` maps them
  (INFRATEL → INDUSTOWER, IBULHSGFIN → SAMMAANCAP, ZOMATO → ETERNAL).

## Benchmarks

* **`equal_weight_nifty50`.** Today's constituents, equal weight, monthly rebalance. It is the
  primary benchmark because it shares the strategies' survivorship bias, so "strategy minus
  benchmark" removes much of it.
* **`nifty50_etf_total_return`.** Buy and hold `NIFTYBEES.NS`, the NIFTY 50 index ETF. Yahoo
  adjusts its prices for distributions, so this is an investable total-return proxy, net of
  the ETF's fees and tracking error. It is costed as an ETF: 0.001% STT on the sale.
* **NIFTY 50 TRI (official).** niftyindices.com publishes the official Total Return Index, but
  its terms of use forbid automated collection, so it is not fetched by any script.
* **`buy_and_hold_nifty_index` (`^NSEI`).** A price index, without dividends. It is kept only as
  a labelled reference; it understates total return by roughly the dividend yield (~1.2%/yr
  against NIFTYBEES over 2016-2026).

## Shorting and lots

* Cash equities: lot size 1, not shortable overnight (`Instrument.shortable = False`).
* Index futures: shortable, margin 12% of notional (static assumption). Orders are rounded to
  the lot in force on the last fetched day (NIFTY 65, BANKNIFTY 30); the full history of lots
  observed in the UDiFF files is tabulated in RESULTS.md.

## Costs

`src/qbt/config/nse_costs.toml` is a dated schedule: the row in force on a fill's date applies.
Every row records its `source` URL, the `accessed` date, a `verified` flag and a `note`. A test
(`tests/unit/test_costs_slippage.py`) checks every change date: the day before uses the old row,
the effective date uses the new one.

Components charged on each fill:

| Charge | Who pays | Basis |
|---|---|---|
| Brokerage | both | discount-broker tariff: ₹0 for equity delivery; min(rate, ₹20) per F&O order |
| STT (Securities Transaction Tax) | per segment and side | % of turnover, set by the Finance Act |
| Exchange transaction charge | both | % of turnover, set by NSE circulars |
| SEBI turnover fee | both | ₹ per crore of turnover, SEBI gazette |
| Stamp duty | buyer | % of turnover, Indian Stamp Act (uniform from 2020-07-01) |
| Service tax / GST | both | % of (brokerage + exchange charge + SEBI fee) |

### Audit (December 2026)

The rates were re-checked against primary documents: NSE and NSE Clearing circulars (which quote
the Finance Acts and SEBI gazettes with their assent dates), and the CGST rate notification. The
Finance Act texts themselves were not reachable (`incometaxindia.gov.in` returned 403), so STT
rests on NSE's circulars that reproduce the section 98 table. Values that changed in the audit:

| Item | Old schedule | Audited | Source |
|---|---|---|---|
| Equity exchange charge 2021-01-01 → 2023-03-31 | 0.00322% | **0.00345%** | NSE/FA/46730 |
| Equity exchange charge 2023-04-01 → 2024-03-31 | 0.00322% | **0.00325%** | NSE/FA/56129 |
| Equity exchange charge from 2026-03-01 | 0.00297% | **0.00307%** (IPFT folded in) | NSE/FA/73061 |
| Futures exchange charge 2021-01-01 → 2023-03-31 | 0.0019% | **0.0020%** | NSE/FA/46730 |
| Futures exchange charge 2023-04-01 → 2024-03-31 | 0.00183% | **0.0019%** | NSE/FA/56129 |
| Futures exchange charge 2024-04-01 → 2024-09-30 | 0.00183% | **0.00188%** | NSE/FA/61137 |
| Futures exchange charge from 2026-03-01 | 0.00173% | **0.00183%** | NSE/FA/73061 |
| SEBI fee before 2019-04-01 | ₹10/crore | **₹20/crore (to 2017-03-31), ₹15/crore** | NSE/FA/34501, NSE/FA/40632 |
| Tax on charges before 2017-07-01 | 18% GST | **service tax 12.36% / 14% / 14.5% / 15%** | secondary (tax sites) |
| Futures brokerage before 2020-05 | 0.03% (cap ₹20) | **0.01% (cap ₹20)** | archived broker tariff |

Confirmed unchanged: equity delivery STT 0.1% both sides throughout; futures STT 0.01% →
0.0125% (2023-04-01, Finance Act 2023) → 0.02% (2024-10-01, Finance (No.2) Act 2024) → 0.05%
(2026-04-01, Finance Act 2026, NSE circular FATAX73524); ETF-unit sale STT 0.001% seller; uniform
2024-10-01 exchange charges 0.00297% / 0.00173% (NSE/FA/64232; this was the figure previously
flagged UNVERIFIED); stamp duty 0.015% delivery / 0.002% futures from 2020-07-01.

Still unverified (rows have `verified = false` and say why):

* **Stamp duty before 2020-07-01** was set by each state; the uniform rate is used.
* **The start date of the pre-2021 exchange slabs** (₹3.25 and ₹1.90 per lakh) was not found; an
  archived 2016 broker tariff shows the same figures.
* **Service-tax rates before July 2017** come from secondary tax sites, not CBIC notifications.
* **Futures brokerage change (0.01% → 0.03%)** is dated only by archived tariff snapshots
  (between 2020-04-01 and 2020-05-13). The ₹20 cap binds for every order the reference runs
  place, so the rate itself does not affect results.
* **Zero delivery brokerage** is verified from 2015-12-01; earlier dates are warm-up only.
* **Not modelled:** clearing charges, the NSE IPFT contribution 2023-04 to 2026-02 (not billed
  as a separate line by the broker), DP charges on delivery sales, concessional exchange rates
  for non-NIFTY-100 stocks, and the temporary 50% SEBI-fee cut (June 2020 to March 2021).

Options STT (premium 0.05% → 0.0625% → 0.1% → 0.15%; exercise 0.125% → 0.15%) was checked for
documentation only; options are not modelled.
