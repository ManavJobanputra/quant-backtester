# Statistics: what each number means and what it does not

All statistics live in `src/qbt/analytics/` (`metrics.py`, `stats.py`) and `src/qbt/research/`.
Returns are daily simple returns of the equity curve; annualisation uses 252 sessions.

## Risk-free rate

**Why.** A Sharpe ratio measures reward per unit of risk *over the riskless alternative*. Indian
short rates were 3–8% over 2015–2026, so a zero risk-free rate flatters every Sharpe in this
repository by roughly `rf / volatility`: about 0.4 for a 15%-volatility equity book at 6%.

**Series.** `INDIR3TIB01STM` on FRED: OECD Financial Market data, India 3-month interbank rate,
monthly, percent per year (fetched by `scripts/fetch_data.py --what rates`, no API key). The
OECD does not name the instrument; the levels track 91-day Treasury-bill cut-off yields closely.
Alternatives were checked and rejected:

* RBI and DBIE publish 91-day T-bill auction results, but offer no stable, scriptable download.
* FBIL publishes rate benchmarks, but no history download was found.
* FRED's "call money" series (`IRSTCI01INM156N`) appears to be the policy-corridor ceiling, not
  a traded rate.

**Processing** (`qbt.data.rates.prepare_monthly_rf`):

1. **Two implausible months are replaced** by time interpolation of their neighbours:
   2016-01 (5.80%) and 2016-02 (5.51%), when the neighbouring months and T-bill yields were about
   7.2%. The replacements are recorded in `reports/results.json` → `risk_free.overrides_pct`.
2. **One-month publication lag.** Month *m*'s average applies from the first day of month
   *m + 1*, so every rate used on a date had already been published.
3. **Daily rate** `(1 + y/100)^(1/252) − 1`, carried forward to every session.

**Where it is used.** One daily series is used consistently in two places:

* **Metrics.** It is subtracted from daily returns before Sharpe, Sortino, PSR, DSR and the
  bootstrap CIs. `sharpe_rf0` keeps the zero-rate figure.
* **Accounting.** It is credited as interest on the account's cash, including cash posted as
  futures margin (`FinancingConfig.credit_interest`).

A portfolio that sits in cash therefore has an excess return of about zero. A futures
position, whose price embeds the financing cost, is compared fairly with a cash-equity
position.

**Configuration.** `financing.risk_free` takes one of four values:

* `auto` (default): uses the stored series if it exists, otherwise 0, and the label says so.
* `series`: requires the stored series.
* `constant`: uses `rf_constant` (annual).
* `zero`.

## Sharpe, PSR and the bootstrap CI

* **Sharpe** = mean(excess) / sd(excess) × √252.
* **PSR** (Bailey & López de Prado 2012) is the probability that the *true* Sharpe exceeds a
  threshold, given the sample length *n*, skewness *γ₃* and kurtosis *γ₄* of the returns. With
  per-period Sharpe *SR*, the standard error is (Mertens 2002):
  `σ(SR) = sqrt((1 − γ₃·SR + (γ₄ − 1)/4 · SR²) / (n − 1))` and `PSR = Φ((SR − SR*) / σ(SR))`.
  Tiny example: daily SR 0.06 (≈ 0.95 annual), n = 2,500, γ₃ = −0.5, γ₄ = 8 gives
  σ ≈ 0.0201 and PSR(SR* = 0) = Φ(2.98) ≈ 0.999.
* **Bootstrap CI.** A stationary bootstrap (Politis & Romano 1994) resamples blocks of days with
  geometric length (mean 20 days), so autocorrelation and volatility clustering survive. This is
  done 1,000–5,000 times; the 2.5% and 97.5% quantiles of the resampled Sharpe give the CI.

## Strategy vs benchmark: the paired bootstrap

The question for an equity strategy is not "is its Sharpe positive?" but "is it better than
holding the benchmark?". `qbt.analytics.stats.paired_bootstrap` works on the **active return**
`d_t = r_strategy,t − r_benchmark,t`. It resamples *days*, keeping each day's pair together, so
the strong correlation between strategy and benchmark is preserved: that correlation is what
makes a small edge detectable or not. It reports:

* the mean active return per year and its CI;
* the tracking error, and the **information ratio** IR = mean(d) / sd(d) × √252, with its CI;
* the **Sharpe difference** SR(strategy) − SR(benchmark) and its CI, from the same resamples;
* **p-values** from the bootstrap distribution re-centred on the null. `p (one-sided)` is the
  share of resamples where `mean* − mean ≥ mean`: how often an edge this large would appear if
  the true edge were zero.

**Verdict in RESULTS.md.** "beats" if the one-sided p < 0.05 and the CI of the mean active
return is above 0; "trails" if the two-sided p < 0.05 and the CI is below 0; otherwise "not
distinguishable". Unit tests on SYNTHETIC series check two things: zero planted edge gives a CI
that contains 0, and an 8%/yr planted edge is detected.

The risk-free rate cancels in `d_t`. It matters only for the two Sharpe ratios.

## Sweeps, trial counting and the deflated Sharpe ratio

Choosing the best of N parameter sets inflates its Sharpe even when no set has skill. The
**deflated Sharpe ratio** (Bailey & López de Prado 2014) is the PSR measured against the Sharpe
expected from the best of N skill-less trials:

`E[max SR] ≈ sd(SR_trials) · ((1 − γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e)))`, γ = 0.5772.

**Raw vs effective N.** Neighbouring grid points (e.g. a 50/200 vs a 50/300 moving-average
crossover) produce nearly the same returns. Counting them as independent overstates N. The
effective number of independent trials comes from the eigenvalues λ of the trial-return
correlation matrix, via the participation ratio `N_eff = (Σλ)² / Σλ²`:

* N uncorrelated trials give N_eff = N;
* N identical trials give N_eff = 1;
* 3 clusters of 3 near-identical trials give ≈ 3 (unit-tested).

RESULTS reports DSR under both counts. Fewer effective trials mean *less* deflation; the raw
count is the conservative one. Neither is exact: the trial-Sharpe variance is estimated from the
same correlated trials, which shrinks it.

## Why a DSR near 1.0 on this universe is not evidence of alpha

DSR asks whether a Sharpe ratio is distinguishable from the best of N skill-less trials **with a
true Sharpe of zero**. On today's NIFTY 50 constituents applied back to 2016, the universe
itself has a large positive Sharpe: survivorship bias put the winners in. Two consequences:

* **Every strategy inherits that Sharpe.** Any long-only strategy on this universe, including
  the passive equal-weight benchmark, clears a zero-skill hurdle easily. A DSR near 1 then says
  "this is better than nothing", not "this is better than holding the universe".
* **The right null is the benchmark.** So RESULTS also reports the **active DSR**: the same
  deflation applied to the winner's return over the same-universe benchmark, with the
  information ratios of all trials as the noise dispersion. The paired bootstrap above answers
  the same question without selection.

Survivorship bias is reduced, not removed, by the point-in-time universe described in
`docs/DATA_AND_COSTS.md`.

## Out-of-sample discipline

* **Fixed splits.** In-sample and out-of-sample dates are fixed in
  `scripts/run_reference_backtests.py` and were not tuned.
* **Sweeps see only the in-sample window.** They run on that window only, and `evaluate_window`
  slices the data *before* the engine sees it.
* **Walk-forward re-selects per fold.** Parameters are re-selected on each training window and
  then evaluated on the next year; OOS returns are stitched.
* **Leak test.** `tests/regression/test_oos_leakage.py` shuffles every return after the selection
  window. It asserts that the selected parameters, every trial's metrics, PSR, DSR and the
  effective N are unchanged, and that walk-forward fold choices before the cut-off are unchanged.

## Known limits of these statistics

* **Sample length.** Every test assumes the past is representative. ~10 years of daily data is
  ~2,600 observations: enough to reject a large edge, not to confirm a small one.
* **Block length.** The bootstrap block length (mean 20 days) is a choice, not estimated from
  the data, and the sensitivity of the CIs to it has not been measured.
* **Multiple testing across strategies.** Four strategies × two benchmarks × two windows are
  reported. No family-wise correction is applied to the p-values. Read a single p ≈ 0.04 with
  that in mind.
