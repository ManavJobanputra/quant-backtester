"""Alpha-research / scepticism toolkit built on top of :func:`qbt.runner.run_backtest`.

* :mod:`.windows` - evaluate a config on a date window (with warm-up history before it)
* :mod:`.sweep` - parameter sweeps that count trials and deflate the best Sharpe
* :mod:`.walkforward` - in-sample selection, out-of-sample evaluation, rolling folds
* :mod:`.sensitivity` - costs on/off and slippage sensitivity
* :mod:`.capacity` - participation-based capacity estimate
"""

from qbt.research.capacity import participation_stats
from qbt.research.sensitivity import cost_sensitivity
from qbt.research.sweep import SweepResult, expand_grid, run_sweep
from qbt.research.walkforward import WalkForwardResult, walk_forward
from qbt.research.windows import WindowResult, evaluate_window

__all__ = [
    "SweepResult",
    "WalkForwardResult",
    "WindowResult",
    "cost_sensitivity",
    "evaluate_window",
    "expand_grid",
    "participation_stats",
    "run_sweep",
    "walk_forward",
]
