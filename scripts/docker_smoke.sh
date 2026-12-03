#!/usr/bin/env bash
# External smoke test: start the compose stack, submit a backtest on REAL NSE data
# (mounted from ./data) with curl from outside the container, poll, read results.
# Usage: bash scripts/docker_smoke.sh [--keep]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
BASE=${QBT_URL:-http://127.0.0.1:8000}

if [ ! -f data/processed/daily/RELIANCE.NS.parquet ]; then
  echo "real data missing: run 'make data' first" >&2
  exit 2
fi

docker compose up -d --build
cleanup() { [ "${1:-}" = "--keep" ] || docker compose down >/dev/null 2>&1 || true; }
trap 'cleanup "${KEEP:-}"' EXIT
[ "${1:-}" = "--keep" ] && KEEP=--keep

for i in $(seq 1 60); do
  if curl -fsS "$BASE/health" >/dev/null 2>&1; then break; fi
  sleep 1
  [ "$i" = 60 ] && { docker compose logs api; exit 1; }
done
echo "== health";  curl -fsS "$BASE/health"; echo

BODY='{"strategy":"xs_momentum","symbols":["NIFTY50"],"start":"2016-01-01","end":"2026-11-30","label":"docker-smoke"}'
echo "== submit"
RESP=$(curl -fsS -X POST "$BASE/backtests" -H 'content-type: application/json' -d "$BODY")
echo "$RESP"
RUN_ID=$(echo "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')

for i in $(seq 1 240); do
  STATUS=$(curl -fsS "$BASE/backtests/$RUN_ID" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["status"], d["progress"])')
  echo "status: $STATUS"
  case "$STATUS" in completed*|failed*) break;; esac
  sleep 1
done
case "$STATUS" in completed*) ;; *) docker compose logs api | tail -50; exit 1;; esac

echo "== results (summary)"
curl -fsS "$BASE/backtests/$RUN_ID/results" | python3 -c '
import json,sys
d=json.load(sys.stdin); m=d["metrics"]
print(json.dumps({"run_id": d["run_id"], "result_hash": d["result_hash"], "counts": d["counts"],
  "equity_points": len(d["equity_curve"]),
  "metrics": {k: m.get(k) for k in ["start","end","sharpe","cagr","max_drawdown","annual_turnover","total_costs","n_trades"]}}, indent=2))'
echo "== first 2 fills"
curl -fsS "$BASE/backtests/$RUN_ID/fills?limit=2"; echo
echo "SMOKE TEST: PASS"
