"""Static universe definitions shipped with the package."""

from __future__ import annotations

import csv
import io
from importlib import resources


def load_universe(name: str) -> list[str]:
    """Return the NSE symbols (without ``.NS``) of a packaged universe file."""
    text = resources.files("qbt.data").joinpath("universes", f"{name}.csv").read_text("utf-8")
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    return [row["symbol"].strip() for row in reader]
