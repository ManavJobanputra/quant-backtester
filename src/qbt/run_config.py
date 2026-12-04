"""Backtest configuration: one validated, hashable object describing a run."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CostConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    scale: float = Field(1.0, ge=0)


class SlippageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["none", "fixed_bps", "volume"] = "fixed_bps"
    bps: float = Field(5.0, ge=0)
    base_bps: float = Field(2.0, ge=0)
    k_bps: float = Field(50.0, ge=0)


class ExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latency_bars: int = Field(1, ge=1)
    max_participation: float | None = Field(0.1, gt=0, le=1)
    #: "through": a limit fills only if the bar trades at least one tick beyond it;
    #: "touch": the optimistic rule (fills when the bar reaches the limit).
    limit_fill: Literal["through", "touch"] = "through"
    tick_size: float = Field(0.05, gt=0)
    #: Extra cap for limit fills as a fraction of the previous bar's volume.
    limit_participation: float | None = Field(None, gt=0, le=1)
    #: Do not match orders on NSE Muhurat sessions (qbt.data.calendar).
    skip_special_sessions: bool = True


class FinancingConfig(BaseModel):
    """Risk-free rate, interest on cash and futures margin policy.

    ``risk_free``: ``"auto"`` uses the stored Indian 3-month rate series when it exists
    (else 0 and the metrics say so); ``"series"`` requires it; ``"constant"`` uses
    ``rf_constant`` (annual); ``"zero"`` uses 0. The same daily rate is subtracted in
    Sharpe-type metrics and, if ``credit_interest``, credited on cash (including cash
    posted as futures margin).
    """

    model_config = ConfigDict(extra="forbid")
    risk_free: Literal["auto", "series", "constant", "zero"] = "auto"
    rf_constant: float = Field(0.0, ge=-0.05, le=0.5)
    rf_series: str = "IN_3M"
    credit_interest: bool = True
    #: Futures maintenance margin as a multiple of initial margin (1.0: the full initial
    #: margin must be covered by equity at every close, as under SEBI's peak-margin rules).
    maintenance_ratio: float = Field(1.0, gt=0, le=1.0)


class RiskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_gross_leverage: float = Field(1.0, gt=0)
    max_position_weight: float = Field(1.0, gt=0)
    allow_short: bool = True


class BacktestConfig(BaseModel):
    """Everything needed to reproduce a run (together with the data snapshot hash)."""

    model_config = ConfigDict(extra="forbid")

    strategy: str
    params: dict[str, Any] = Field(default_factory=dict)
    symbols: list[str] = Field(min_length=1)
    start: date | None = None
    end: date | None = None
    frequency: Literal["1d"] = "1d"
    initial_capital: float = Field(10_000_000.0, gt=0)  # Rs 1 crore
    sizer: str | None = None
    sizer_params: dict[str, float] = Field(default_factory=dict)
    costs: CostConfig = Field(default_factory=CostConfig)
    slippage: SlippageConfig = Field(default_factory=SlippageConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    financing: FinancingConfig = Field(default_factory=FinancingConfig)
    min_trade_frac: float = Field(0.005, ge=0, lt=1)
    #: "nifty50_pit": only stocks that were NIFTY 50 members on each date may be held
    #: (reconstructed from qbt/data/universes/nifty50_changes.csv); "none": no filter.
    universe_filter: Literal["none", "nifty50_pit"] = "none"
    seed: int = 42
    strict_validation: bool = False
    label: str | None = None

    @field_validator("symbols")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        out = [s.strip() for s in v if s.strip()]
        if not out:
            raise ValueError("symbols must not be empty")
        return out

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def config_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()
