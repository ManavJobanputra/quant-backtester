SHELL := /bin/bash
PY ?= python3
VENV := .venv
BIN := $(VENV)/bin
COV_MIN ?= 85

.PHONY: setup lint format typecheck test test-fast data backtests report reproduce verify \
        docker-build docker-up docker-down docker-smoke secret-scan clean

setup:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -e '.[data,dev]'

lint:
	$(BIN)/ruff check src tests scripts
	$(BIN)/ruff format --check src tests scripts

format:
	$(BIN)/ruff format src tests scripts
	$(BIN)/ruff check --fix src tests scripts

typecheck:
	$(BIN)/mypy

test:
	$(BIN)/pytest -m "not network" --cov=qbt --cov-branch --cov-report=term-missing:skip-covered \
		--cov-report=xml --cov-fail-under=$(COV_MIN)

test-fast:
	$(BIN)/pytest -m "not network" -x -q

data:
	$(BIN)/python scripts/fetch_data.py

backtests:
	$(BIN)/python scripts/run_reference_backtests.py

report:
	$(BIN)/python scripts/make_report.py

# Rebuild every number in RESULTS.md and the README from cached data (no network),
# on the Python version pinned in .python-version.
reproduce:
	$(BIN)/python scripts/check_python.py
	$(BIN)/python scripts/run_reference_backtests.py
	$(BIN)/python scripts/make_report.py

verify: lint typecheck test

docker-build:
	docker build -t quant-backtester:latest .

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

docker-smoke:
	bash scripts/docker_smoke.sh

secret-scan:
	bash scripts/secret_scan.sh

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml build dist
