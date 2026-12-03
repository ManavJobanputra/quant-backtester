"""Measure the facts that may appear on a resume and write RESUME_FACTS.md.

Everything here is measured by running something (pytest, coverage, the API app,
the SQLite schema, reports/results.json). Anything not measurable is written as
"not measured".
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def pytest_facts() -> dict[str, Any]:
    py = sys.executable
    # pyproject addopts already include -q; a second -q changes the summary format
    collected = run([py, "-m", "pytest", "--collect-only", "-m", "not network"])
    m = re.search(r"(\d+)(?:/\d+)? tests? collected", collected.stdout + collected.stderr)
    n_collected = int(m.group(1)) if m else None
    cov_json = Path(tempfile.mkdtemp()) / "coverage.json"
    res = run(
        [
            py,
            "-m",
            "pytest",
            "-m",
            "not network",
            "--cov=qbt",
            "--cov-branch",
            f"--cov-report=json:{cov_json}",
            "-p",
            "no:cacheprovider",
        ]
    )
    out_lines = (res.stdout + res.stderr).strip().splitlines()
    tail = next((ln for ln in reversed(out_lines) if re.search(r"\d+ passed", ln)), "")
    passed = re.search(r"(\d+) passed", tail)
    failed = re.search(r"(\d+) failed", tail)
    secs = re.search(r"in ([\d.]+)s", tail)
    cov = json.loads(cov_json.read_text())["totals"] if cov_json.exists() else {}
    by_dir: dict[str, list[int]] = {}
    if cov_json.exists():
        for fname, data in json.loads(cov_json.read_text())["files"].items():
            parts = Path(fname).parts
            key = parts[parts.index("qbt") + 1] if "qbt" in parts else fname
            key = key.removesuffix(".py")
            s = data["summary"]
            agg = by_dir.setdefault(key, [0, 0])
            agg[0] += s["covered_lines"] + s.get("covered_branches", 0)
            agg[1] += s["num_statements"] + s.get("num_branches", 0)
    return {
        "tests_collected": n_collected,
        "tests_passed": int(passed.group(1)) if passed else None,
        "tests_failed": int(failed.group(1)) if failed else 0,
        "suite_seconds": float(secs.group(1)) if secs else None,
        "summary_line": tail,
        "coverage_percent": cov.get("percent_covered"),
        "coverage_by_module": {
            k: round(100 * a / b, 1) for k, (a, b) in sorted(by_dir.items()) if b
        },
        "test_files": sorted(str(p) for p in Path("tests").rglob("test_*.py")),
    }


def api_facts() -> dict[str, Any]:
    from fastapi.routing import APIRoute

    from qbt.api.app import create_app
    from qbt.api.service import Settings

    tmp = Path(tempfile.mkdtemp())
    app = create_app(Settings(db_path=tmp / "x.db", data_dir=tmp / "d"))
    routes = sorted(
        f"{sorted(r.methods)[0]} {r.path}" for r in app.routes if isinstance(r, APIRoute)
    )
    return {"n_endpoints": len(routes), "endpoints": routes}


def db_facts() -> dict[str, Any]:
    from qbt.persistence.sqlite import SQLiteRepository

    repo = SQLiteRepository(Path(tempfile.mkdtemp()) / "x.db")
    tables = repo.table_names()
    return {"n_tables": len(tables), "tables": tables}


def strategy_facts() -> dict[str, Any]:
    from qbt.strategy import list_strategies

    names = list(list_strategies())
    bench = [n for n in names if n in ("buy_and_hold", "equal_weight")]
    return {
        "registered": names,
        "n_registered": len(names),
        "benchmarks": bench,
        "n_alpha_strategies": len(names) - len(bench),
    }


def loc(paths: list[str]) -> int:
    return sum(len(p.read_text().splitlines()) for d in paths for p in Path(d).rglob("*.py"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="reports/results.json")
    ap.add_argument("--out", default="RESUME_FACTS.md")
    ap.add_argument("--json-out", default="reports/resume_facts.json")
    a = ap.parse_args(argv)
    facts: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": run(["git", "rev-parse", "--short", "HEAD"]).stdout.strip() or None,
        "git_commits": int(run(["git", "rev-list", "--count", "HEAD"]).stdout.strip() or 0),
        "pytest": pytest_facts(),
        "api": api_facts(),
        "db": db_facts(),
        "strategies": strategy_facts(),
        "loc": {"src": loc(["src"]), "tests": loc(["tests"]), "scripts": loc(["scripts"])},
    }
    res_path = Path(a.results)
    results = json.loads(res_path.read_text()) if res_path.exists() else None
    facts["results_available"] = results is not None
    if results:
        live = [s for s in results["strategies"] if "skipped" not in s]
        instruments: set[str] = set()
        for s in live:
            from qbt.data.store import resolve_symbols

            instruments.update(resolve_symbols(s["config"]["symbols"]))
        starts = [s["full"]["start"] for s in live]
        ends = [s["full"]["end"] for s in live]
        facts["backtests"] = {
            "n_instruments": len(instruments),
            "instruments_breakdown": {
                "nse_equities": sum(1 for i in instruments if i.endswith(".NS")),
                "indices": sorted(i for i in instruments if i.startswith("^")),
                "index_futures_continuous": sorted(i for i in instruments if i.endswith("_FUT")),
            },
            "date_range": [min(starts), max(ends)],
            "bars_equities": results["data"].get("equities", {}).get("total_bars"),
            "runtime": results.get("runtime_benchmark"),
            "machine": results.get("machine"),
            "n_reference_runs": len(live),
            "sweep_trials": {s["key"]: s["sweep"]["n_trials"] for s in live if "sweep" in s},
            "futures_bhavcopy_days": results["data"]
            .get("futures", {})
            .get("bhavcopy_days_requested"),
        }
    Path(a.json_out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json_out).write_text(json.dumps(facts, indent=2, default=str))
    Path(a.out).write_text(render(facts))
    print(f"wrote {a.out}")
    return 0


def render(f: dict[str, Any]) -> str:
    p, b = f["pytest"], f.get("backtests")
    nm = "not measured"
    cov = p["coverage_percent"]
    strat = f["strategies"]
    rows: list[tuple[str, str, str]] = [
        (
            "pytest tests collected",
            str(p["tests_collected"] or nm),
            "`pytest --collect-only -m 'not network'`",
        ),
        (
            "pytest tests passed / failed",
            f"{p['tests_passed'] or nm} / {p['tests_failed']}",
            f"full suite run (`{p['summary_line']}`)",
        ),
        (
            "line+branch coverage of `src/qbt`",
            f"{cov:.1f}%" if cov is not None else nm,
            "`pytest --cov=qbt --cov-branch`",
        ),
        (
            "strategies in registry",
            f"{strat['n_registered']} ({strat['n_alpha_strategies']} alpha + "
            f"{len(strat['benchmarks'])} benchmarks)",
            "`qbt.strategy.list_strategies()`",
        ),
        (
            "SQLite tables",
            f"{f['db']['n_tables']} ({', '.join(f['db']['tables'])})",
            "schema created by `SQLiteRepository`",
        ),
        ("API endpoints", str(f["api"]["n_endpoints"]), "FastAPI routes (excl. docs/openapi)"),
        ("git commits", str(f["git_commits"]), "`git rev-list --count HEAD`"),
        (
            "lines of Python (src / tests / scripts)",
            f"{f['loc']['src']:,} / {f['loc']['tests']:,} / {f['loc']['scripts']:,}",
            "line count",
        ),
    ]
    if b:
        ib = b["instruments_breakdown"]
        fut = ", ".join(ib["index_futures_continuous"]) or "none"
        rows += [
            (
                "instruments actually backtested",
                f"{b['n_instruments']} ({ib['nse_equities']} NSE equities; indices "
                f"{', '.join(ib['indices'])}; futures {fut})",
                "union of symbols in `reports/results.json`",
            ),
            (
                "date range scored (after warm-up)",
                f"{b['date_range'][0]} → {b['date_range'][1]}",
                "`reports/results.json`; data from 2015-01-01 (equities), 2019-01-01 (futures)",
            ),
            (
                "equity daily bars (NIFTY 50 universe)",
                f"{b['bars_equities']:,}" if b.get("bars_equities") else nm,
                "data summary",
            ),
            (
                "NSE F&O bhavcopy days requested",
                str(b.get("futures_bhavcopy_days") or nm),
                "`data/manifest.json`",
            ),
        ]
        rt, mach = b.get("runtime") or {}, b.get("machine") or {}
        if rt:
            rows.append(
                (
                    "median runtime of reference backtest",
                    f"{rt['median_total_s']:.2f} s ({rt['bars']} bars x {rt['instruments']} "
                    f"instruments, {rt['repeats']} repeats)",
                    f"`time.perf_counter`; {mach.get('cpu')}, {mach.get('logical_cpus')} logical "
                    f"CPUs, {mach.get('memory_gb')} GB RAM",
                )
            )
        else:
            rows.append(("median runtime of reference backtest", nm, ""))
        trials = ", ".join(f"{k}: {v}" for k, v in b["sweep_trials"].items()) or nm
        rows.append(("parameter-sweep trials recorded", trials, "sweep runner"))
    else:
        rows.append(("backtest facts", nm, "run scripts/run_reference_backtests.py"))
    lines = [
        "# Resume facts (measured)\n",
        f"> Generated by `scripts/extract_resume_facts.py` at {f['generated_at_utc']} "
        f"(git `{f['git_commit']}`). Every value below was measured by running code; "
        "do not edit by hand.\n",
        "| fact | value | how it was measured |",
        "|---|---|---|",
    ]
    lines += [f"| {a} | {v} | {h} |" for a, v, h in rows]
    lines.append("\nEndpoints: " + ", ".join(f"`{e}`" for e in f["api"]["endpoints"]))
    by_mod = ", ".join(f"{k} {v}%" for k, v in p["coverage_by_module"].items())
    lines.append("\nCoverage by module: " + by_mod)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
