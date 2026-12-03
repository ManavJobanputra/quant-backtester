"""Module boundaries: the simulation core must not depend on the API, the database or
the network, and strategies only see the strategy interface."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "qbt"

CORE = [
    "events.py",
    "engine.py",
    "orders.py",
    "instruments.py",
    "runner.py",
    "run_config.py",
    "execution",
    "portfolio",
    "analytics",
    "strategy",
    "data/handler.py",
    "data/validation.py",
    "data/futures.py",
    "data/store.py",
    "data/universe.py",
]
FORBIDDEN_IN_CORE = {
    "fastapi",
    "starlette",
    "uvicorn",
    "sqlite3",
    "requests",
    "httpx",
    "urllib",
    "socket",
    "yfinance",
    "jugaad_data",
    "nselib",
    "qbt.api",
    "qbt.persistence",
    "qbt.data.sources",
    "qbt.research",
}


def py_files(entry: str) -> list[Path]:
    p = SRC / entry
    return sorted(p.rglob("*.py")) if p.is_dir() else [p]


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


def violates(mod: str, forbidden: set[str]) -> bool:
    return any(mod == f or mod.startswith(f + ".") for f in forbidden)


@pytest.mark.parametrize(
    "path", [p for e in CORE for p in py_files(e)], ids=lambda p: str(p.relative_to(SRC))
)
def test_core_has_no_io_framework_imports(path: Path) -> None:
    bad = {m for m in imports_of(path) if violates(m, FORBIDDEN_IN_CORE)}
    assert not bad, f"{path.name} imports {bad}"


def test_strategies_depend_only_on_interface() -> None:
    allowed_qbt = {
        "qbt.data.handler",
        "qbt.strategy.base",
        "qbt.strategy",
        "qbt.strategy.reference",
    }
    for p in py_files("strategy"):
        qbt_imports = {m for m in imports_of(p) if m.startswith("qbt")}
        assert qbt_imports <= allowed_qbt, (p.name, qbt_imports - allowed_qbt)


def test_persistence_and_api_are_leaves() -> None:
    for p in SRC.rglob("*.py"):
        rel = p.relative_to(SRC).as_posix()
        if rel.startswith(("api/", "persistence/", "research/")):
            continue
        for m in imports_of(p):
            assert not violates(m, {"qbt.api"}), rel
            if not rel.startswith("api/"):
                assert not violates(m, {"qbt.persistence"}), rel
