"""Alpha pool: how much does a new signal add to the signals we already run?

Registers daily return series by name and reports, for a candidate:

* pairwise correlation to every pool member (aligned on common dates),
* max |correlation| (the usual "is this just X again?" screen),
* marginal contribution: Sharpe of the equal-weight pool with vs without the
  candidate, and the change.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from qbt.analytics.metrics import sharpe_ratio


@dataclass
class AlphaPool:
    series: dict[str, pd.Series] = field(default_factory=dict)

    def add(self, name: str, returns: pd.Series) -> None:
        self.series[name] = returns.astype(float).rename(name)

    def frame(self) -> pd.DataFrame:
        return (
            pd.concat(self.series.values(), axis=1, join="inner") if self.series else pd.DataFrame()
        )

    def correlation_matrix(self) -> pd.DataFrame:
        return self.frame().corr()

    def evaluate(self, name: str, returns: pd.Series, min_overlap: int = 60) -> dict[str, Any]:
        cand = returns.astype(float).rename(name)
        corrs: dict[str, float] = {}
        for k, s in self.series.items():
            if k == name:
                continue
            j = pd.concat([cand, s], axis=1, join="inner").dropna()
            corrs[k] = float(j.iloc[:, 0].corr(j.iloc[:, 1])) if len(j) >= min_overlap else math.nan
        others = {k: v for k, v in self.series.items() if k != name}
        base = (
            pd.concat(others.values(), axis=1, join="inner").dropna() if others else pd.DataFrame()
        )
        out: dict[str, Any] = {"candidate": name, "correlations": corrs}
        finite = [abs(c) for c in corrs.values() if math.isfinite(c)]
        out["max_abs_corr"] = max(finite) if finite else math.nan
        if len(base.columns):
            with_c = pd.concat([base, cand], axis=1, join="inner").dropna()
            sr_without = sharpe_ratio(with_c.iloc[:, :-1].mean(axis=1))
            sr_with = sharpe_ratio(with_c.mean(axis=1))
            out.update(
                pool_sharpe_without=sr_without,
                pool_sharpe_with=sr_with,
                marginal_sharpe=sr_with - sr_without,
                overlap_days=len(with_c),
            )
        return out
