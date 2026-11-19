#!/usr/bin/env bash
# The API under HTTP load (epic E33, ADR-0042).
#
# Starts the local PostgreSQL if it is stopped, boots the real API under uvicorn, drives it with concurrent HTTP
# clients and writes `evidence/platform/load_api.txt`. Then boots a second server whose pool is a **single
# connection** with a one-second pool timeout, and shows what a saturated API now answers: `503 PLATFORM-BUSY` with a
# `Retry-After`, in a fraction of a second, instead of a thirty-second wait ending in a 500.
#
#   ./tools/run_api_checks.sh                    # 300,000 entries, 1/4/8/16/32 clients, 5 rounds
#   ERP_API_ENTRIES=50000 ERP_API_ROUNDS=3 ./tools/run_api_checks.sh
#
# Not in `run_platform_checks.sh`: it writes a few hundred thousand entries and takes about three minutes.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/load_api.txt"
ENTRIES="${ERP_API_ENTRIES:-300000}"
ROUNDS="${ERP_API_ROUNDS:-5}"
PORT="${ERP_API_PORT:-8765}"
JWT="${ERP_JWT_SECRET:-api-load-secret-value}"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"

mkdir -p "$(dirname "$OUT")"

if ! "$PY" -c "import pgserver" 2>/dev/null; then
  echo "pgserver is not installed. Run: .venv/bin/pip install -r backend/requirements-local-pg.txt"
  exit 2
fi

PGDIR="$ROOT/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"
PGPORT="${ERP_PGPORT:-55432}"

if ! "$PGDIR/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  echo "-- starting PostgreSQL from $PGDATA on port $PGPORT"
  "$PGDIR/pg_ctl" -D "$PGDATA" -l /tmp/erp-pg.log \
    -o "-p $PGPORT -c listen_addresses=127.0.0.1 -k /tmp" start >/dev/null 2>&1
  for _ in $(seq 1 40); do
    "$PGDIR/pg_isready" -h /tmp -p "$PGPORT" >/dev/null 2>&1 && break
    sleep 0.25
  done
fi

SERVER_PID=""
stop_server() {
  if [ -n "$SERVER_PID" ]; then
    kill "$SERVER_PID" 2>/dev/null
    wait "$SERVER_PID" 2>/dev/null
    SERVER_PID=""
  fi
}
trap stop_server EXIT

start_server() {
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
    ERP_JWT_SECRET="$JWT" ERP_DB_POOL_SIZE="$ERP_DB_POOL_SIZE" ERP_DB_MAX_OVERFLOW="$ERP_DB_MAX_OVERFLOW" \
    ERP_DB_POOL_TIMEOUT="$ERP_DB_POOL_TIMEOUT" \
    "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --log-level warning \
    >"/tmp/erp-api.log" 2>&1 &
  SERVER_PID=$!
  cd "$ROOT" || exit 1
  for _ in $(seq 1 120); do
    if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      return 0
    fi
    kill -0 "$SERVER_PID" 2>/dev/null || break
    sleep 0.25
  done
  echo "the API did not start; see /tmp/erp-api.log"
  tail -20 /tmp/erp-api.log 2>/dev/null
  return 1
}

run_instrument() {
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_DB_POOL_SIZE="${ERP_DB_POOL_SIZE:-5}" ERP_DB_MAX_OVERFLOW="${ERP_DB_MAX_OVERFLOW:-5}" \
    ERP_DB_POOL_TIMEOUT="${ERP_DB_POOL_TIMEOUT:-10}" \
    "$PY" tools/load_api.py --base-url "http://127.0.0.1:$PORT" --entries "$ENTRIES" --rounds "$ROUNDS" "$@"
  local status=$?
  cd "$ROOT" || exit 1
  return $status
}

{
  echo "# The API under HTTP load — raw output (epic E33, ADR-0042)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# measured on this machine, not a target: one 2 vCPU box, one uvicorn process, one PostgreSQL"
  echo

  echo "## A. The default deployment: pool 5 + 5, pool timeout 10 s"
  export ERP_DB_POOL_SIZE=5 ERP_DB_MAX_OVERFLOW=5 ERP_DB_POOL_TIMEOUT=10
  start_server || exit 1
  run_instrument
  stop_server

  echo
  echo "## B. A saturated API: pool 1 + 0, pool timeout 1 s, eight clients on the slowest read"
  echo "# What a client sees when there is no connection to be had. Before E33 this was a thirty-second wait and a"
  echo "# 500 INTERNAL; the answer below is the contract ADR-0042 replaced it with."
  export ERP_DB_POOL_SIZE=1 ERP_DB_MAX_OVERFLOW=0 ERP_DB_POOL_TIMEOUT=1
  start_server || exit 1
  run_instrument --scenarios rollup --concurrency 8 --rounds 4
  stop_server
} >"$OUT" 2>&1
status=$?

if [ $status -ne 0 ] || ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

if grep -q "503×" "$OUT"; then
  echo "RESULT: PASS -> $OUT  (a saturated API answered 503 PLATFORM-BUSY)"
else
  echo "RESULT: measured, but the pool of one never saturated -> $OUT"
fi
