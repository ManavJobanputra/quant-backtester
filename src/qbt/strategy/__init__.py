"""Strategy interface, registry and reference strategies."""

from qbt.strategy import reference as _reference  # noqa: F401  (registers strategies)
from qbt.strategy.base import Strategy, get_strategy, list_strategies, register

__all__ = ["Strategy", "get_strategy", "list_strategies", "register"]
