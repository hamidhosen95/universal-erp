#!/usr/bin/env bash
# What an authenticated request costs (epic E36, ADR-0045; the instrument is E34's).
#
# E33 filed D-111 with "about eleven milliseconds of platform around a three millisecond report"; E34 counted it —
# `principal_from_token` ran four statements, 2.8 ms, before every route opened a session of its own. E36 changed that
# to two. This script boots the real API over a real book and runs `backend/tools/request_cost.py`, which counts
# statements at the engine (not in a log) and times each stage through HTTP.
#
#   ./tools/run_cost_checks.sh
#   ERP_COST_ENTRIES=50000 ERP_COST_ROUNDS=20 ./tools/run_cost_checks.sh
#
# Not in `run_platform_checks.sh`: it fills a book and takes about a minute.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/request_cost.txt"
TENANT="${ERP_COST_TENANT:-load-api}"
ENTRIES="${ERP_COST_ENTRIES:-300000}"
ROUNDS="${ERP_COST_ROUNDS:-10}"
PORT="${ERP_COST_PORT:-8769}"
JWT="${ERP_JWT_SECRET:-api-load-secret-value}"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"

mkdir -p "$(dirname "$OUT")"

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

# The tenant and its book: the same one the E33/E35 instruments use, so the numbers are comparable across epics.
if ! PYTHONPATH="$ROOT/backend" ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
  ERP_JWT_SECRET="$JWT" "$PY" -c "
import sys
from sqlalchemy import create_engine, text
from app.platform.config import get_settings
from app.platform.db.engine import init_engines
from tools.load_ledger import _tenant, generate

settings = get_settings()
init_engines(settings)
runner = create_engine(str(settings.database_url), future=True, pool_size=8, max_overflow=8)
tenant_id, _accounts, _person = _tenant(runner, keep=True, slug=sys.argv[1])
admin = create_engine(str(settings.database_admin_url), future=True)
with admin.connect() as conn:
    present = int(conn.execute(
        text('SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t'), {'t': str(tenant_id)}
    ).scalar() or 0)
target = int(sys.argv[2])
if present < target:
    generate(str(settings.database_admin_url), admin, entries=target - present, slug=sys.argv[1])
with admin.begin() as conn:
    conn.execute(text('ANALYZE fin.journal_entry'))
    conn.execute(text('ANALYZE fin.journal_line'))
    conn.execute(text('ANALYZE fin.account_rollup'))
admin.dispose()
runner.dispose()
" "$TENANT" "$ENTRIES"; then
  echo "could not provision $TENANT (is the schema at head?)"
  exit 1
fi

(
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --log-level warning \
    >/tmp/erp-cost-api.log 2>&1 &
  echo $! >/tmp/erp-cost-api.pid
)
SERVER_PID="$(cat /tmp/erp-cost-api.pid)"
for _ in $(seq 1 160); do
  curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break
  kill -0 "$SERVER_PID" 2>/dev/null || break
  sleep 0.25
done

{
  echo "# What an authenticated request costs — raw output (epic E36, ADR-0045)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# one 2 vCPU box, one uvicorn process, one PostgreSQL; statements counted at the engine, not in a log"
  echo "# before this epic the same instrument read evidence/platform/request_cost_before_e36.txt"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    "$PY" tools/request_cost.py --base-url "http://127.0.0.1:$PORT" --tenant "$TENANT" --rounds "$ROUNDS"
} >"$OUT" 2>&1

stop_server

if ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT"
