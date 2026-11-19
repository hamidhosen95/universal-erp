#!/usr/bin/env bash
# The permission reconciler, end to end (epic E34, ADR-0043, closing D-106).
#
# Starts the local PostgreSQL if it is stopped, boots the real API under uvicorn, and runs
# `backend/tools/role_reconcile_check.py`, which **builds an upgraded installation** — it declares a `ROLE_RECONCILE`
# job, asks the migration to take the fifth action away, deletes the grants an older release would never have written,
# and then asks the product what it thinks — before measuring what asking costs. Writes
# `evidence/platform/role_reconcile.txt`.
#
#   ./tools/run_role_checks.sh
#   ERP_ROLE_TENANT=load-api ERP_ROLE_PORT=8791 ./tools/run_role_checks.sh
#
# Not in `run_platform_checks.sh`: it starts a server and runs `alembic downgrade`/`upgrade` against the database it
# points at, which is a deliberate act and not a side effect of a test gate.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/role_reconcile.txt"
TENANT="${ERP_ROLE_TENANT:-load-api}"
PORT="${ERP_ROLE_PORT:-8766}"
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

# The tenant D-106 is measured on: an OWNER with a name, so the repair's audit rows have somebody to name.
if ! PYTHONPATH="$ROOT/backend" ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
  ERP_JWT_SECRET="$JWT" "$PY" -c "
import sys
from sqlalchemy import create_engine, text
from app.platform.config import get_settings
from app.platform.db.engine import init_engines
from tools.load_ledger import _tenant

settings = get_settings()
init_engines(settings)
# The admin engine, not the runtime one: without a tenant context set, RLS makes the runtime role count zero tenants
# and report a populated installation as an empty one (the mistake E32 found in its own instrument).
admin = create_engine(str(settings.database_admin_url), future=True)
with admin.connect() as conn:
    present = conn.execute(
        text('SELECT count(*) FROM platform.tenant WHERE slug = :s'), {'s': sys.argv[1]}
    ).scalar()
admin.dispose()
engine = create_engine(str(settings.database_url), future=True, pool_size=4, max_overflow=4)
if not present:
    print('-- provisioning tenant', sys.argv[1])
    _tenant(engine, keep=True, slug=sys.argv[1])
engine.dispose()
" "$TENANT"; then
  echo "could not provision the tenant $TENANT (is the schema at head?)"
  exit 1
fi

(
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --log-level warning \
    >"/tmp/erp-role-api.log" 2>&1 &
  echo $! >/tmp/erp-role-api.pid
)
SERVER_PID="$(cat /tmp/erp-role-api.pid)"
for _ in $(seq 1 120); do
  curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break
  kill -0 "$SERVER_PID" 2>/dev/null || break
  sleep 0.25
done

{
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# measured on this machine, not a target: one 2 vCPU box, one uvicorn process, one PostgreSQL"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    "$PY" tools/role_reconcile_check.py --base-url "http://127.0.0.1:$PORT" --tenant "$TENANT"
} >"$OUT" 2>&1
status=$?
stop_server

if [ $status -ne 0 ] || ! grep -q "consistent: 4 system role(s)" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT  (drift named, repaired and audited, migration round-tripped)"
