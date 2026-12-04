"""Fail unless the interpreter matches ``[tool.qbt] results-python`` in ``pyproject.toml``.

Published results are generated on one pinned Python version so that a rerun of
``make reproduce`` is comparable (floating-point summation order and library builds can
differ between versions).
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path


def main() -> int:
    want = tomllib.loads(Path("pyproject.toml").read_text())["tool"]["qbt"]["results-python"]
    pinned = Path(".python-version").read_text().strip()
    if pinned != want:
        print(f".python-version ({pinned}) disagrees with pyproject [tool.qbt] ({want})")
        return 1
    have = f"{sys.version_info.major}.{sys.version_info.minor}"
    if want != have:
        print(
            f"make reproduce needs Python {want} (this venv has {have}). "
            f"Recreate it with: make setup PY=python{want}"
        )
        return 1
    print(f"Python {have} matches .python-version")
    return 0


if __name__ == "__main__":
    sys.exit(main())
