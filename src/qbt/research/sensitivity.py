"""How much of a result survives realistic frictions?"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from qbt.analytics.metrics import RiskFree
from qbt.research.windows import evaluate_window
from qbt.run_config import BacktestConfig, CostConfig, SlippageConfig
from qbt.runner import run_backtest


def cost_sensitivity(
    base: BacktestConfig,
    frames: Mapping[str, pd.DataFrame],
    *,
    slippage_bps: Sequence[float] = (0.0, 5.0, 10.0, 20.0, 50.0),
    cost_scales: Sequence[float] = (1.0, 2.0),
    window: tuple[str, str] | None = None,
    rf: RiskFree | None = None,
) -> list[dict[str, Any]]:
    """Rows of (scenario, Sharpe, CAGR, costs) for costs off/on, cost multipliers and
    fixed-bps slippage levels. The first row is the frictionless (costs off, no
    slippage) reference - it must never be reported as the headline result."""
    scenarios: list[tuple[str, BacktestConfig]] = [
        (
            "frictionless (costs off, no slippage)",
            base.model_copy(
                update={
                    "costs": CostConfig(enabled=False),
                    "slippage": SlippageConfig(model="none"),
                }
            ),
        ),
        (
            "costs on, no slippage",
            base.model_copy(update={"slippage": SlippageConfig(model="none")}),
        ),
    ]
    for bps in slippage_bps:
        if bps == 0:
            continue
        scenarios.append(
            (
                f"costs on, slippage {bps:g} bps",
                base.model_copy(update={"slippage": SlippageConfig(model="fixed_bps", bps=bps)}),
            )
        )
    for k in cost_scales:
        if k == 1.0:
            continue
        scenarios.append(
            (
                f"costs x{k:g}, slippage {base.slippage.bps:g} bps",
                base.model_copy(update={"costs": CostConfig(enabled=True, scale=k)}),
            )
        )
    scenarios.append(
        (
            "costs on, sqrt-impact slippage",
            base.model_copy(update={"slippage": SlippageConfig(model="volume")}),
        )
    )
    rows = []
    for name, cfg in scenarios:
        if window is not None:
            m = evaluate_window(cfg, frames, window[0], window[1], rf=rf).metrics
        else:
            m = run_backtest(cfg, frames=frames, rf=rf).metrics
        rows.append(
            {
                "scenario": name,
                "sharpe": m["sharpe"],
                "sharpe_rf0": m["sharpe_rf0"],
                "cagr": m["cagr"],
                "max_drawdown": m["max_drawdown"],
                "total_costs": m["total_costs"],
                "annual_turnover": m["annual_turnover"],
            }
        )
    return rows
