"""The strategy interface.

A strategy is a function from point-in-time data (a :class:`~qbt.data.handler.DataView`)
to *scores* - one real number per symbol, or ``None`` for "no change". It knows
nothing about cash, orders, brokers or databases. Turning scores into positions
is the job of a :class:`~qbt.portfolio.construction.Sizer`.

Adding a strategy::

    from pydantic import BaseModel
    from qbt.strategy import Strategy, register

    @register
    class MyIdea(Strategy):
        name = "my_idea"
        rationale = "Why this should earn a premium."
        class Params(BaseModel):
            lookback: int = 20
        def warmup(self) -> int:
            return self.params.lookback
        def generate(self, view):
            px = view.window("close", self.params.lookback)
            return dict(zip(view.symbols, px[-1] / px[0] - 1))
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel, ConfigDict

from qbt.data.handler import DataView


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Strategy(ABC):
    name: ClassVar[str]
    rationale: ClassVar[str] = ""
    Params: ClassVar[type[BaseModel]] = NoParams
    #: sizer used unless the backtest config overrides it
    default_sizer: ClassVar[str] = "long_only_equal"
    default_sizer_params: ClassVar[dict[str, float]] = {}

    def __init__(self, **params: Any) -> None:
        self.params: Any = self.Params(**params)

    def warmup(self) -> int:
        """Number of bars that must have closed before :meth:`generate` is called."""
        return 0

    def should_rebalance(self, view: DataView) -> bool:
        return True

    @abstractmethod
    def generate(self, view: DataView) -> Mapping[str, float] | None:
        """Return scores per symbol from data <= ``view.now``, or ``None`` to hold."""

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "rationale": self.rationale,
            "params": self.params.model_dump(),
            "default_sizer": self.default_sizer,
        }


_REGISTRY: dict[str, type[Strategy]] = {}


S = TypeVar("S", bound=type[Strategy])


def register(cls: S) -> S:
    if not getattr(cls, "name", None):
        raise ValueError("strategy class needs a `name`")
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        raise ValueError(f"duplicate strategy name {cls.name!r}")
    _REGISTRY[cls.name] = cls
    return cls


def get_strategy(name: str) -> type[Strategy]:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown strategy {name!r}; registered: {sorted(_REGISTRY)}") from None


def list_strategies() -> dict[str, type[Strategy]]:
    return dict(sorted(_REGISTRY.items()))
