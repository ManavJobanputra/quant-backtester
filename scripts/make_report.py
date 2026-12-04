"""Render RESULTS.md (and the README results block) from reports/results.json.

No number is typed by hand: every value below is read from the JSON written by
``scripts/run_reference_backtests.py``. Missing values render as "n/a".
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

START, END = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"


def f2(x: Any) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def pct(x: Any, nd: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{nd}f}%"


def inr(x: Any) -> str:
    if x is None:
        return "n/a"
    if abs(x) >= 1e7:
        return f"₹{x / 1e7:.2f} cr"
    if abs(x) >= 1e5:
        return f"₹{x / 1e5:.2f} lakh"
    return f"₹{x:,.0f}"


def ci(x: Any) -> str:
    if not x or x[0] is None:
        return "n/a"
    return f"[{x[0]:.2f}, {x[1]:.2f}]"


def table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def by_key(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["key"]: s for s in d["strategies"]}


def pval(x: Any) -> str:
    return "n/a" if x is None else ("<0.001" if x < 0.001 else f"{x:.3f}")


def verdict(t: dict[str, Any]) -> str:
    """Plain-language reading of a paired test (5% level)."""
    lo, hi = t["ci_mean_active_annual"]
    if t["p_value_one_sided"] < 0.05 and lo > 0:
        return "**beats** the benchmark"
    if t["p_value_two_sided"] < 0.05 and hi < 0:
        return "**trails** the benchmark"
    return "not distinguishable"


SURVIVORSHIP_CAVEAT = (
    "_Beating `nifty50_etf_total_return` (the real index) with a strategy run on **today's** "
    "constituents is what survivorship bias alone produces: the passive equal-weight portfolio "
    "of the same stocks beats the ETF too. The same-universe and point-in-time comparisons are "
    "the ones that control for it._"
)


def benchmark_verdicts(d: dict[str, Any], part: str = "full") -> list[tuple[str, str, str]]:
    out = []
    for s in d["strategies"]:
        for v in s.get("vs_benchmarks", []) or []:
            out.append((s["key"], v["benchmark"], verdict(v[part])))
    return out


def render(d: dict[str, Any]) -> str:
    live = [s for s in d["strategies"] if "skipped" not in s]
    m = d["machine"]
    lines: list[str] = []
    lines.append("# Results\n")
    lines.append(
        f"> **Generated** by `scripts/make_report.py` from `reports/results.json`, which was "
        f"written by `scripts/run_reference_backtests.py` at {d['generated_at_utc']} "
        f"(git `{d.get('git_commit')}`) on {m['cpu']}, {m['logical_cpus']} logical CPUs, "
        f"{f2(m.get('memory_gb'))} GB RAM, Python {m['python']}. Do not edit by hand.\n"
    )
    lines.append("## Read this first\n")
    lines.append(
        "* **Survivorship bias.** The equity universe is the *current* NIFTY 50 list applied "
        "to history. Names that were dropped from the index (often after underperforming) are "
        "missing and recent winners are included from 2015. Absolute returns of the equity "
        "strategies are therefore biased upward. Compare them with the **same-universe "
        "equal-weight benchmark** (`equal_weight_nifty50`), which carries the same bias, not "
        "with the index.\n"
        "* **Daily bars only** (EOD). Fills at the next session's open (or limit/stop); no "
        "intraday fidelity.\n"
        "* **Costs are on** in every headline number: brokerage, STT, exchange charges, SEBI "
        "fee, stamp duty, GST (dated schedule) plus 5 bps slippage per fill. Frictionless "
        "numbers are shown only for comparison.\n"
        "* **Benchmarks.** `equal_weight_nifty50` (same biased universe, dividend-adjusted) is "
        "the primary benchmark for equity strategies; `nifty50_etf_total_return` (NIFTYBEES "
        "index ETF, distributions reinvested, ETF fees included) is the investable total-return "
        "benchmark; `^NSEI` is a **price** index kept only as a labelled reference.\n"
        "* **Risk-free rate.** Sharpe, Sortino, PSR, DSR and the bootstrap use returns in "
        "excess of a daily Indian 3-month rate (details below). Cash, including futures "
        "collateral, earns the same rate. `Sharpe (rf=0)` is shown next to it so the effect "
        "is visible.\n"
        f"* Starting capital {inr(d['capital'])}.\n"
        "* **Common scoring windows.** Data starts earlier (equities 2015, futures 2019) to warm "
        "up indicators; every strategy *and* benchmark is scored only from the same live date "
        "(shown in the period column), so no row compares a flat warm-up with an invested "
        "benchmark.\n"
        "* Futures are executed and marked at the traded prices of the front contract; signals "
        "use a forward-adjusted series; each monthly roll is two real trades. Futures PnL "
        "settles into cash daily (variation margin); initial margin is blocked; a margin call "
        "liquidates at the next open.\n"
    )
    vs = benchmark_verdicts(d)
    if vs:
        lines.append("## Headline: did anything beat its benchmark?\n")
        winners = [f"`{k}` vs `{b}`" for k, b, v in vs if v.startswith("**beats")]
        lines.append(
            "Paired stationary-bootstrap test of daily returns over the full scoring window "
            "(5% level). "
            + (
                "Beats its benchmark: " + ", ".join(winners) + "."
                if winners
                else "**No strategy beats its benchmark at the 5% level.**"
            )
            + "\n"
        )
        lines.append(
            table(
                ["strategy", "benchmark", "verdict (full window)"],
                [[f"`{k}`", f"`{b}`", v] for k, b, v in vs],
            )
        )
        lines.append("")
    rfi = d.get("risk_free")
    if rfi:
        lines.append("## Risk-free rate\n")
        ov = rfi.get("overrides_pct") or {}
        lines.append(
            f"Series `{rfi.get('fred_id')}` ({rfi.get('source')}): India 3-month interbank "
            "rate, monthly, percent per year. Each month's value is applied from the first day "
            f"of the following month (publication lag {rfi.get('lag_months')}), converted to a "
            "daily return as (1 + y)^(1/252) - 1. "
            + (
                "Months replaced by interpolation because the source value is implausible: "
                + ", ".join(f"{k} -> {v:.2f}%" for k, v in ov.items())
                + ". "
                if ov
                else ""
            )
            + "See docs/STATISTICS.md.\n"
        )

    lines.append("## Data actually used\n")
    rows = []
    for name, ds in d["data"].items():
        if not isinstance(ds, dict) or "n_symbols" not in ds:
            continue
        rows.append(
            [
                name,
                str(ds["n_symbols"]),
                ds["first_date"],
                ds["last_date"],
                f"{ds['total_bars']:,}",
                ", ".join(f"{k}: {v}" for k, v in ds["validation_issue_totals"].items()) or "none",
                f"`{ds['data_hash'][:12]}`",
            ]
        )
    lines.append(
        table(
            [
                "dataset",
                "instruments",
                "first bar",
                "last bar",
                "bars",
                "validation flags (soft)",
                "data hash",
            ],
            rows,
        )
    )
    eq = d["data"].get("equities", {})
    if eq.get("symbols_listed_after_start"):
        lines.append(
            "\nListed (on Yahoo) after the start date, so they enter the universe late: "
            + ", ".join(f"{k} ({v})" for k, v in eq["symbols_listed_after_start"].items())
            + "."
        )
    fut = d["data"].get("futures")
    if fut:
        lines.append(
            f"\nFutures: {fut.get('bhavcopy_days_requested')} daily NSE F&O bhavcopies requested, "
            f"{fut.get('bhavcopy_days_failed')} failed; rolls: "
            + ", ".join(f"{k} {v}" for k, v in fut.get("rolls", {}).items())
            + "."
        )
    lines.append("")

    lines.append("## All runs (full scoring period, costs on)\n")
    rows = []
    for s in live:
        f = s["full"]
        rows.append(
            [
                f"`{s['key']}`" + (" *(benchmark)*" if s.get("is_benchmark") else ""),
                s["universe"],
                f"{f['start']} → {f['end']}",
                pct(f["cagr"]),
                f2(f.get("sharpe_rf0")),
                f2(f["sharpe"]),
                ci(s.get("full_sharpe_ci95")),
                f2(s.get("full_psr")),
                pct(f["max_drawdown"]),
                f2(f.get("avg_gross_leverage")),
                f2(f["annual_turnover"]),
                inr(f["total_costs"]),
            ]
        )
    lines.append(
        table(
            [
                "strategy",
                "universe",
                "period",
                "CAGR",
                "Sharpe (rf=0)",
                "Sharpe (excess)",
                "excess Sharpe 95% CI",
                "PSR(SR>0)",
                "max DD",
                "avg gross exposure",
                "turnover/yr",
                "costs paid",
            ],
            rows,
        )
    )
    lines.append(
        "\nSharpe (excess) uses returns minus the risk-free rate; CI: stationary block "
        "bootstrap (1,000 resamples, mean block 20 days). PSR: probability the true excess "
        "Sharpe > 0 given sample length, skew and kurtosis.\n"
    )
    paired = [(s, v) for s in live for v in s.get("vs_benchmarks", []) or []]
    if paired:
        lines.append("## Strategy vs benchmark (paired bootstrap)\n")
        lines.append(
            "Active return = strategy return - benchmark return on the same day. Resampling "
            "keeps each day's pair together (stationary bootstrap, mean block 20 days, "
            "5,000 resamples). p (one-sided): probability of an edge this large if the true "
            "mean active return were zero. The Sharpe difference CI comes from the same "
            "resamples.\n"
        )
        rows = []
        for s, v in paired:
            for part, label in (("full", "full"), ("oos", "OOS")):
                x = v[part]
                rows.append(
                    [
                        f"`{s['key']}`",
                        f"`{v['benchmark']}`",
                        f"{label} {x['start'][:4]}–{x['end'][:4]}",
                        pct(x["mean_active_annual"]),
                        ci([100 * c for c in x["ci_mean_active_annual"]]).replace("]", "]%"),
                        f2(x["information_ratio"]),
                        f2(x["sharpe_difference"]),
                        ci(x["ci_sharpe_difference"]),
                        pval(x["p_value_one_sided"]),
                        verdict(x),
                    ]
                )
        lines.append(
            table(
                [
                    "strategy",
                    "benchmark",
                    "window",
                    "active return / yr",
                    "95% CI",
                    "IR",
                    "Sharpe diff",
                    "Sharpe diff 95% CI",
                    "p (one-sided)",
                    "verdict",
                ],
                rows,
            )
        )
        lines.append("")
    skipped = [s for s in d["strategies"] if "skipped" in s]
    if skipped:
        lines.append(
            "Skipped: " + ", ".join(f"`{s['key']}` ({s['skipped']})" for s in skipped) + "\n"
        )

    lines.append("## In-sample vs out-of-sample\n")
    lines.append(
        "Splits are fixed in advance: equities IS "
        f"{' → '.join(d['splits']['equities']['in_sample'])}, OOS "
        f"{' → '.join(d['splits']['equities']['out_of_sample'])}; futures IS "
        f"{' → '.join(d['splits']['futures']['in_sample'])}, OOS "
        f"{' → '.join(d['splits']['futures']['out_of_sample'])}. Default parameters "
        "(not tuned on either window). Each window is simulated with warm-up history "
        "before it and scored only inside it.\n"
    )
    rows = []
    for s in live:
        i, o = s["in_sample"], s["out_of_sample"]
        rows.append(
            [
                f"`{s['key']}`",
                f2(i["sharpe"]),
                f2(o["sharpe"]),
                pct(i["cagr"]),
                pct(o["cagr"]),
                pct(i["max_drawdown"]),
                pct(o["max_drawdown"]),
            ]
        )
    lines.append(
        table(
            [
                "strategy",
                "IS Sharpe",
                "OOS Sharpe",
                "IS CAGR",
                "OOS CAGR",
                "IS max DD",
                "OOS max DD",
            ],
            rows,
        )
    )
    lines.append("")

    lines.append("## What costs do\n")
    rows = []
    for s in live:
        fr, f = s["frictionless"], s["full"]
        cb = s.get("costs_breakdown", {})
        rows.append(
            [
                f"`{s['key']}`",
                f2(fr["sharpe"]),
                f2(f["sharpe"]),
                pct(fr["cagr"]),
                pct(f["cagr"]),
                inr(cb.get("stt")),
                inr(cb.get("stamp")),
                inr(cb.get("brokerage")),
                inr(sum(cb.get(k, 0) for k in ("exchange", "sebi", "gst"))),
                str(s.get("roll_fills", 0)),
            ]
        )
    lines.append(
        table(
            [
                "strategy",
                "Sharpe frictionless",
                "Sharpe net",
                "CAGR frictionless",
                "CAGR net",
                "STT",
                "stamp",
                "brokerage",
                "exch+SEBI+GST",
                "roll fills",
            ],
            rows,
        )
    )
    lines.append(
        '\n("net" includes 5 bps slippage per fill on top of statutory charges; '
        "slippage is not part of the charge columns.)\n"
    )

    sweeps = [s for s in live if "sweep" in s]
    if sweeps:
        lines.append("## Parameter sweeps: how much of the best result is selection?\n")
        lines.append(
            "Each grid is evaluated **only on the in-sample window**; every attempted "
            "combination counts as a trial (invalid ones included). DSR = deflated Sharpe "
            "ratio (Bailey & López de Prado 2014): the probability that the winner's "
            "excess Sharpe beats the best Sharpe expected from N skill-less trials. 'Effective "
            "N' is the number of independent trials implied by the correlation of the trial "
            "returns (eigenvalue participation ratio); grid neighbours are highly correlated. "
            "'Active DSR' applies the same deflation to the winner's return *over the "
            "benchmark*, which is what matters on a survivorship-biased universe: everything "
            "on it, the benchmark included, has a high absolute Sharpe.\n"
        )
        rows = []
        for s in sweeps:
            sw = s["sweep"]
            rows.append(
                [
                    f"`{s['key']}`",
                    str(sw["n_trials"]),
                    str(sw["n_valid_trials"]),
                    "`" + json.dumps(sw["best_params"]) + "`",
                    f2(sw["best_sharpe"]),
                    f2(sw["expected_max_sharpe_of_noise"]),
                    f2(sw["psr"]),
                    f2(sw["dsr"]),
                    f2(sw.get("n_effective_trials")),
                    f2(sw.get("dsr_effective")),
                    f2((sw.get("active_vs_benchmark") or {}).get("best_information_ratio")),
                    f2((sw.get("active_vs_benchmark") or {}).get("n_effective_trials_active")),
                    f2((sw.get("active_vs_benchmark") or {}).get("dsr_effective")),
                    f2(sw["best_params_oos"]["sharpe"]),
                    f2(s["out_of_sample"]["sharpe"]),
                ]
            )
        lines.append(
            table(
                [
                    "strategy",
                    "trials",
                    "valid",
                    "IS-best params",
                    "IS-best Sharpe",
                    "E[max SR] of noise",
                    "PSR",
                    "DSR (raw N)",
                    "effective N",
                    "DSR (eff. N)",
                    "IS-best IR vs bench",
                    "active eff. N",
                    "active DSR (eff. N)",
                    "OOS Sharpe (IS-best)",
                    "OOS Sharpe (defaults)",
                ],
                rows,
            )
        )
        warns = [
            f"* `{s['key']}`: {s['sweep']['warning']}" for s in sweeps if s["sweep"].get("warning")
        ]
        if warns:
            lines.append("\nWarnings emitted by the sweep runner:\n")
            lines.extend(warns)
        lines.append("")

    wf = d.get("walk_forward")
    if wf:
        lines.append("## Walk-forward (rolling re-selection)\n")
        for name, w in wf.items():
            lines.append(
                f"**`{name}`** — {w['total_trials']} trials across {len(w['folds'])} folds; "
                f"mean IS Sharpe of the selected params {f2(w['is_sharpe_mean'])}, stitched "
                f"OOS Sharpe {f2(w['oos_sharpe_stitched'])}, OOS CAGR "
                f"{pct(w['oos_cagr_stitched'])}, OOS max DD "
                f"{pct(w['oos_max_drawdown_stitched'])} ({w['oos_start']} → {w['oos_end']}).\n"
            )
            rows = [
                [
                    " → ".join(f["train"]),
                    " → ".join(f["test"]),
                    "`" + json.dumps(f["best_params"]) + "`",
                    f2(f["is_sharpe"]),
                    f2(f["oos_sharpe"]),
                    f2(f["dsr"]),
                ]
                for f in w["folds"]
            ]
            lines.append(
                table(["train", "test", "selected", "IS Sharpe", "OOS Sharpe", "DSR"], rows)
            )
            for n in w.get("notes", []):
                lines.append(f"\n> {n}")
            lines.append("")

    cs = [s for s in live if s.get("cost_sensitivity")]
    if cs:
        lines.append("## Cost and slippage sensitivity (full scoring period)\n")
        for s in cs:
            lines.append(f"**`{s['key']}`**\n")
            rows = [
                [
                    r["scenario"],
                    f2(r["sharpe"]),
                    pct(r["cagr"]),
                    pct(r["max_drawdown"]),
                    inr(r["total_costs"]),
                ]
                for r in s["cost_sensitivity"]
            ]
            lines.append(table(["scenario", "Sharpe", "CAGR", "max DD", "charges paid"], rows))
            lines.append("")

    ap = d.get("alpha_pool")
    if ap:
        lines.append("## Alpha pool: correlation and marginal contribution\n")
        lines.append(
            f"Daily returns over the common window {ap['overlap'][0]} → {ap['overlap'][1]} "
            f"({ap['overlap_days']} days). Marginal Sharpe = Sharpe of the equal-weight "
            "pool including the strategy minus the pool without it.\n"
        )
        keys = list(ap["correlation"])
        rows = [[f"`{a}`"] + [f2(ap["correlation"][a][b]) for b in keys] for a in keys]
        lines.append(table(["corr"] + [f"`{k}`" for k in keys], rows))
        lines.append("")
        rows = [
            [
                f"`{k}`",
                f2(v["max_abs_corr"]),
                f2(v["pool_sharpe_without"]),
                f2(v["pool_sharpe_with"]),
                f2(v["marginal_sharpe"]),
                f2(ap.get("corr_to_nifty_etf", {}).get(k)),
            ]
            for k, v in ap["marginal"].items()
        ]
        lines.append(
            table(
                [
                    "strategy",
                    "max abs corr to others",
                    "pool SR without",
                    "pool SR with",
                    "marginal SR",
                    "corr to NIFTY 50 ETF",
                ],
                rows,
            )
        )
        lines.append("")

    sv = d.get("survivorship")
    if sv:
        lines.append("## Survivorship: current constituents vs point-in-time NIFTY 50\n")
        any_s = next(iter(sv.values()))
        lines.append(
            "Point-in-time runs trade every stock that was ever a NIFTY 50 member since 2015, "
            "holding it only while it was in the index (membership rebuilt from NSE Indices "
            "change notices: `src/qbt/data/universes/nifty50_changes.csv`). "
            f"{any_s['tickers_with_data']} of {any_s['tickers_ever_member']} tickers have "
            f"Yahoo data; missing: {', '.join(any_s['missing_tickers']) or 'none'} "
            "(delisted or merged). Member-days covered: "
            f"{pct(any_s['member_day_coverage'])}. The survivorship fix is therefore "
            "**partial**: the missing names include HDFC Ltd (merged into HDFC Bank, a large "
            "index weight until 2023).\n"
        )
        cur = by_key(d)
        rows = []
        for k, v in sv.items():
            c = cur.get(k, {}).get("full", {})
            pv = v.get("vs_benchmark", {}).get("full")
            rows.append(
                [
                    f"`{k}`",
                    f2(c.get("sharpe")),
                    f2(v["full"]["sharpe"]),
                    pct(c.get("cagr")),
                    pct(v["full"]["cagr"]),
                    f2(v["out_of_sample"]["sharpe"]),
                    (
                        f"{pct(pv['mean_active_annual'])}, p={pval(pv['p_value_one_sided'])}"
                        if pv
                        else "(benchmark)"
                    ),
                ]
            )
        lines.append(
            table(
                [
                    "strategy",
                    "Sharpe (current list)",
                    "Sharpe (point-in-time)",
                    "CAGR (current list)",
                    "CAGR (point-in-time)",
                    "OOS Sharpe (PIT)",
                    "active vs PIT equal-weight, full",
                ],
                rows,
            )
        )
        lines.append("")

    lines.append("## Capacity screen (participation in daily volume)\n")
    rows = []
    for s in live:
        c = s.get("capacity", {})
        rows.append(
            [
                f"`{s['key']}`",
                str(c.get("n_fills", 0)),
                pct(c.get("median_participation"), 4),
                pct(c.get("p95_participation"), 4),
                inr(c.get("capacity_at_target")),
            ]
        )
    lines.append(
        table(
            [
                "strategy",
                "fills",
                "median participation",
                "p95 participation",
                "capital at 1% median participation",
            ],
            rows,
        )
    )
    lines.append(
        "\nCrude linear extrapolation from daily volume; ignores intraday liquidity and "
        "impact feedback. An order-of-magnitude screen only.\n"
    )

    rb = d.get("runtime_benchmark")
    if rb:
        lines.append("## Runtime\n")
        lines.append(
            f"{rb['what']}: {rb['bars']} bars × {rb['instruments']} instruments, "
            f"{rb['repeats']} repeats. Median wall time {rb['median_total_s']:.2f} s "
            f"(engine loop {rb['median_engine_s']:.2f} s) on {m['cpu']}. Events processed "
            f"per run: " + ", ".join(f"{k} {v:,}" for k, v in rb["events"].items()) + ".\n"
        )

    if fut and fut.get("carry_vs_spot"):
        lines.append("## Futures vs spot: cost of carry\n")
        lines.append(
            "The futures price embeds the cost of carry (financing minus dividends), so the "
            "futures series rises more slowly than the price index. The engine credits the "
            "risk-free rate on the cash held as collateral, which pays for most of that carry "
            "(see `interest_income` in reports/results.json). Measured over the futures scoring "
            "window:\n"
        )
        rows = [
            [
                k,
                v["spot"],
                pct(v["spot_cagr"]),
                pct(v["futures_cagr"]),
                pct(v["implied_carry_per_year"]),
            ]
            for k, v in fut["carry_vs_spot"].items()
        ]
        lines.append(
            table(
                [
                    "future",
                    "spot index",
                    "spot CAGR (price)",
                    "futures CAGR (adj.)",
                    "implied carry / yr",
                ],
                rows,
            )
        )
        lines.append(
            "\nCompare `index_futures_trend` with `buy_and_hold_nifty_futures` (same "
            "accounting), not with equity strategies.\n"
        )

    if fut and fut.get("lot_sizes_observed_udiff"):
        lines.append("## Futures lot sizes observed in the fetched UDiFF bhavcopies\n")
        rows = [
            [k, str(x["lot_size"]), x["first_seen"], x["last_seen"]]
            for k, v in fut["lot_sizes_observed_udiff"].items()
            for x in v
        ]
        lines.append(table(["symbol", "lot size", "first seen", "last seen"], rows))
        lines.append(
            "\nThe engine uses one static lot size per contract (see docs/LIMITATIONS.md).\n"
        )
    return "\n".join(lines) + "\n"


def readme_block(d: dict[str, Any]) -> str:
    rows = []
    for s in d["strategies"]:
        if "skipped" in s:
            continue
        f = s["full"]
        vb = (s.get("vs_benchmarks") or [None])[0]
        rows.append(
            [
                f"`{s['key']}`" + (" (benchmark)" if s.get("is_benchmark") else ""),
                f"{f['start'][:4]}–{f['end'][:4]}",
                pct(f["cagr"]),
                f2(f.get("sharpe_rf0")),
                f2(f["sharpe"]),
                f2(s["out_of_sample"]["sharpe"]),
                pct(f["max_drawdown"]),
                (
                    f"{pct(vb['full']['mean_active_annual'])} vs `{vb['benchmark']}`, "
                    f"p={pval(vb['full']['p_value_one_sided'])}"
                )
                if vb
                else "",
            ]
        )
    t = table(
        [
            "strategy",
            "period",
            "CAGR (net)",
            "Sharpe rf=0",
            "Sharpe (excess of rf)",
            "OOS Sharpe (excess)",
            "max DD",
            "active return vs benchmark",
        ],
        rows,
    )
    head = []
    for s in d["strategies"]:
        for v in s.get("vs_benchmarks", []) or []:
            x = v["full"]
            head.append(
                f"* `{s['key']}` vs `{v['benchmark']}`: {verdict(x)} "
                f"(active {pct(x['mean_active_annual'])}/yr, 95% CI "
                f"[{pct(x['ci_mean_active_annual'][0])}, {pct(x['ci_mean_active_annual'][1])}], "
                f"p = {pval(x['p_value_one_sided'])})"
            )
    sv = d.get("survivorship") or {}
    cur = by_key(d)
    if sv:
        bits = [
            f"`{k}` {f2(cur[k]['full']['sharpe'])} → {f2(v['full']['sharpe'])}"
            for k, v in sv.items()
            if k in cur
        ]
        any_s = next(iter(sv.values()))
        head.append(
            "* Survivorship: excess Sharpe on today's constituents → on the point-in-time "
            f"NIFTY 50 ({pct(any_s['member_day_coverage'])} of member-days covered): "
            + "; ".join(bits)
        )
    headline = (
        "**Headline.** Paired bootstrap of daily returns over the full scoring window, "
        "excess of the Indian 3-month rate, costs on:\n\n"
        + "\n".join(head)
        + "\n\n"
        + SURVIVORSHIP_CAVEAT
        + "\n\n"
        if head
        else ""
    )
    return (
        f"{START}\n{headline}_Generated from `reports/results.json` "
        f"({d['generated_at_utc']}, Python "
        f"{d['machine']['python']}). Costs on. Equity rows use current NIFTY 50 constituents "
        "(survivorship-biased); the point-in-time comparison, paired tests, sweeps, DSR, "
        f"walk-forward and caveats are in [RESULTS.md](RESULTS.md)._\n\n{t}\n{END}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="reports/results.json")
    ap.add_argument("--out", default="RESULTS.md")
    ap.add_argument("--readme", default="README.md")
    a = ap.parse_args(argv)
    d = json.loads(Path(a.results).read_text())
    Path(a.out).write_text(render(d))
    readme = Path(a.readme)
    if readme.exists():
        text = readme.read_text()
        if START in text and END in text:
            text = re.sub(
                re.escape(START) + ".*?" + re.escape(END),
                lambda _: readme_block(d),
                text,
                flags=re.S,
            )
            readme.write_text(text)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
