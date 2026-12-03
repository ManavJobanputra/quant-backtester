# Self-review: the 10 weakest points (as a skeptical quant interviewer would see them)

Two passes produced this list: an independent read-only review by a fresh agent that was given
the code but not the author's conclusions (its nine findings and their resolution are in
`docs/DECISIONS.md` → "Review fixes"), and a re-read of the whole repo afterwards. Status:
**fixed**, **mitigated** (reduced and disclosed) or **open** (disclosed, not fixable here).

1. **Survivorship-biased equity universe — open, mitigated.** Current NIFTY 50 constituents
   are applied back to 2015. No free, stable history of index membership exists. Mitigation:
   every equity result sits next to `equal_weight_nifty50`, a passive benchmark on the same
   biased universe, and RESULTS.md leads with the warning. The honest reading is "strategy
   minus same-universe benchmark", not "strategy vs NIFTY".

2. **Futures continuous series leaked future roll ratios — fixed.** Back-adjustment rescaled
   past prices by later rolls, which changed past position sizes/costs (reproduced). Now:
   forward adjustment for signals, traded prices for execution, real two-leg rolls, and a
   regression test that perturbs future contract data and requires identical past fills.

3. **Same-day volume used at the open — fixed.** Participation caps and the impact model now
   use the previous session's volume.

4. **Selection bias in "best parameters" — mitigated.** Sweeps run only on the in-sample
   window, count every trial (invalid ones too), report PSR, DSR against the expected maximum
   of N noise trials, and a bootstrap CI; the IS-best parameters are then shown out of sample
   next to the untuned defaults. Walk-forward re-selects yearly. Open: DSR treats correlated
   grid trials as independent (direction of the error is ambiguous; see LIMITATIONS).

5. **Daily bars and open-price fills — open, disclosed.** No intraday path, spread or queue
   model; limit fills assume no adverse selection. Appropriate for EOD signals only, and the
   README says so.

6. **Cost model is compiled, not sourced from primary circulars — mitigated.** Dated schedules
   with sources and an "UNVERIFIED" flag on the one figure not confirmed; hand-computed tests;
   costs on by default; frictionless numbers shown only for contrast; cost multipliers and a
   slippage grid in the sensitivity tables. Open: brokerage assumes a discount broker; slippage
   is not calibrated to Indian microstructure.

7. **Warm-up dilution and unequal comparison windows — fixed.** All strategies and benchmarks
   are scored from a common live date after the longest warm-up; IS/OOS windows are fixed.

8. **Futures margin and lots are static — open, disclosed.** 12% margin, current lot sizes for
   rounding (historical lots are tabulated). Exposure is sized by notional, so lots affect
   granularity; margin is a constraint rather than a cash flow; no SPAN model.

9. **Statistical tests were mostly inequalities — fixed.** Added a hand-computed PSR value and
   Monte Carlo checks (expected max Sharpe vs simulation; PSR calibration under the null).
   Accounting identities are property-tested; persisted rows are compared with in-memory
   results; the API reproduces the in-process result hash.

10. **Operational simplicity of the API — open, disclosed.** Jobs run in a thread pool inside
    the web process (no cancel, no distributed queue, no auth); runs interrupted by a restart
    are now marked failed on startup. Adequate for a single-user research service, not for
    production.

Smaller items handled in the same pass: walk-forward no longer drops each fold's first OOS
return or crashes on a tiny final fold; NSE expiry-date revisions are no longer mistaken for
rolls; the index benchmark is costed as an ETF; the repository rejects `:memory:`.

What a reviewer should **not** conclude from RESULTS.md: that any reference strategy is a
tradable alpha. They are textbook baselines on free data used to exercise the engine and the
scepticism toolkit. The numbers that matter for the role are the *gaps*: frictionless vs net,
in-sample vs out-of-sample, IS-best vs defaults out of sample, strategy vs same-universe
benchmark, and DSR vs PSR.
