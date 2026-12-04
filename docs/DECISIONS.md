# Decisions log

Design decisions and the reason for each, in roughly chronological order. When a later decision
replaces an earlier one, the earlier entry is struck through and points to its replacement.

## Initial design

* **Daily bars only.** Free sources give end-of-day data. The config accepts only
  `frequency: "1d"` rather than pretending to support intraday.
* **Event priorities `MARKET < FILL < SIGNAL < ORDER` within a timestamp**, plus a queue that
  refuses to schedule into the past. This makes "signal at t fills at t" structurally impossible
  instead of relying on discipline.
* **Look-ahead guard by physical absence.** The strategy's `DataView` buffers are filled one row
  per bar, so future rows are NaN even if a strategy bypasses the API.
* **Scores, not orders, from strategies.** Sizing (`portfolio/construction.py`) and risk limits
  are separate, so one alpha can be evaluated under several construction rules.
* **Cancel-replace on every new signal.** Open orders are cancelled before new targets become
  orders, so GTC or `latency > 1` orders are never double counted.
* **Cash-funded buys are clipped at fill time** to available cash, with sells processed first.
  A gap-up open can never push an equity-only account into negative cash. The broker keeps 0.2%
  headroom so a fill's own costs cannot either.
* ~~**Futures accounting**: same cash convention as equities; margin is a constraint, not a cash
  movement; no interest on cash.~~ Replaced by variation-margin settlement and interest on cash
  (see "Improvement pass").
* **Dated cost schedule.** STT and exchange charges changed several times in the sample; the cost
  model applies the schedule in force on each fill date.
* **NSE session calendar = `^NSEI` timestamps** for validation. NSE does not publish a stable
  machine-readable holiday history.
* **Universe = current NIFTY 50 constituents**, the only list freely available as a file.
  Survivorship bias is flagged next to every result that uses it; see `docs/LIMITATIONS.md`.
* **Long-only equities.** Overnight shorting of Indian cash equities is not generally possible;
  `Instrument.shortable=False` and the risk layer rejects such shorts.
* **`.gitignore` anchors `/data/`.** An unanchored `data/` also ignored `src/qbt/data/`.
* **Real-data test fixture.** `tests/fixtures/REAL_nse_daily_sample_2023_2024.csv` (6 symbols,
  2 years, ~200 KB, labelled real) lets integration tests run offline on real prices. All
  generated test data is labelled `SYNTHETIC`.
* **`equal_weight` benchmark.** With survivorship bias in the universe, the fair comparison for
  an equity strategy is a passive benchmark on the same universe, not the index.
* **Research windows use warm-up history before the window** (strategy `warmup()` + 5 bars) and
  score only returns inside it. Parameters are never chosen with out-of-sample data.
* **Invalid grid points count as trials** in sweeps: they were tried.
* **Python 3.11 compatibility.** PEP 695 generics were replaced by `TypeVar`.

## Fixes after the first independent code review

A reviewer given only the code reported nine findings. Each was reproduced or reasoned through:

1. **Back-adjusted futures leaked future roll ratios** into position size, costs and margin.
   Fixed: forward adjustment for signals; execution, sizing, costs and margin on traded prices;
   rolls are two real trades. Test: `tests/regression/test_futures_lookahead.py`.
2. **Margin check ignored same-bar fills in other futures.** Fixed with a running margin total.
3. **Participation cap used the same day's volume at the open.** Fixed: previous bar's volume;
   orders wait when there is none.
4. **Roll timing contradicted the docs.** Fixed; rolls happen when fewer than 3 weekdays remain.
   NSE expiry-date revisions were being treated as rolls (BANKNIFTY 2024); fixed.
5. **Exit on a roll day pays the roll round trip as well.** Not fixed: small and conservative;
   documented in LIMITATIONS.
6. **Walk-forward dropped each fold's first OOS return and crashed on tiny final folds.** Fixed.
7. **Headline metrics included the flat warm-up period.** Fixed: everything is scored from a
   common live date.
8. **Index benchmark overcharged** (equity-delivery STT instead of ETF STT). Fixed.
9. **`:memory:` repository broken; runs stuck in `running` after a restart.** Fixed.

## Improvement pass (December 2026)

Triggered by a second, external review; findings and verdicts are in `docs/REVIEW_TRIAGE.md`.
Entries below are added as each phase lands.

### Repository hygiene

* **Agent and resume material removed from the tracked tree.** The overnight build report,
  the resume-facts generator and its output, and the resume-claims mapping are not engineering
  documentation; they now live only in a local, gitignored `private/` folder. Git history is not
  rewritten.
* **`docs/` consolidated.** Five core documents (ARCHITECTURE, STATISTICS, DATA_AND_COSTS,
  LIMITATIONS, DECISIONS), plus `REVIEW_TRIAGE.md` and `REFERENCES.md`, which the improvement
  brief requires separately (licence citations and the review record). `NSE_DATA.md` became
  `DATA_AND_COSTS.md`. `SELF_REVIEW.md` was folded into LIMITATIONS → "Known weaknesses".
* **`CLAUDE.md` and `.claude/skills/` kept.** They are working contributor guidance: the
  correctness checklist for engine changes, the NSE data rules and the verification sequence.
  They were rewritten in neutral terms, without resume or report language. The README states that
  the project was developed with AI assistance.
* **Author name stays in `LICENSE` and `pyproject.toml`.** That is copyright and package
  metadata, not chatter. The GitHub URL also contains the account name.
