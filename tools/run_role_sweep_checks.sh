#!/usr/bin/env bash
# The sweep, the retirement and the chunked backfill, end to end (epic E44, ADR-0053, closing D-113, D-114, D-115).
#
# Starts the local PostgreSQL if it is stopped, boots the real API under uvicorn, and runs
# `backend/tools/role_sweep_check.py`, which **builds the installation the three defects describe** — a permission this
# build has never heard of, granted and then retired; a tenant that is missing the grants a newer release added; and
# the same backfill written in chunks — before asking the product what it thinks. Writes
# `evidence/platform/role_sweep.txt`.
#
#   ./tools/run_role_sweep_checks.sh
#   ERP_SWEEP_TENANT=load-api ERP_SWEEP_PORT=8791 ./tools/run_role_sweep_checks.sh
#
# Not in `run_platform_checks.sh`: it starts a server and writes to the database it points at, which is a deliberate
# act and not a side effect of a test gate.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/role_sweep.txt"
TENANT="${ERP_SWEEP_TENANT:-sweep-api}"
PORT="${ERP_SWEEP_PORT:-8767}"
JWT="${ERP_JWT_SECRET:-api-load-secret-value}"
OPERATOR_KEY="${ERP_PLATFORM_ADMIN_KEY:-sweep-operator-key-1234}"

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

# The tenant the run is measured on: one with an OWNER, so the revocation's audit row has somebody to name.
if ! PYTHONPATH="$ROOT/backend" ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
  ERP_JWT_SECRET="$JWT" "$PY" -c "
import sys
import uuid

from sqlalchemy import create_engine, text

from app.platform.config import get_settings
from app.platform.db.engine import init_engines
from app.platform.identity.service import create_user
from app.platform.tenancy.schemas import TenantCreate
from app.platform.tenancy.service import provision_tenant

settings = get_settings()
init_engines(settings)
# The admin engine, not the runtime one: without a tenant context set, RLS makes the runtime role count zero tenants
# and report a populated installation as an empty one.
admin = create_engine(str(settings.database_admin_url), future=True)
with admin.connect() as conn:
    present = conn.execute(
        text('SELECT count(*) FROM platform.tenant WHERE slug = :s'), {'s': sys.argv[1]}
    ).scalar()
admin.dispose()
if not present:
    print('-- provisioning tenant', sys.argv[1])
    tenant = provision_tenant(
        TenantCreate(
            slug=sys.argv[1],
            name='Sweep Trading',
            region='bd-dhaka-1',
            created_by=uuid.uuid4(),
        )
    )
    # An owner who may act: the first-login gate would refuse every call this run makes, and the run is about
    # authority, not about passwords.
    create_user(
        tenant_id=tenant.id,
        email='owner@acme.test',
        display_name='Owner',
        actor_type='HUMAN',
        role_codes=['OWNER'],
        password='sweep-owner-password-1234',
        actor=None,
        must_change_password=False,
    )
" "$TENANT"; then
  echo "could not provision the tenant $TENANT (is the schema at head?)"
  exit 1
fi

(
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_PLATFORM_ADMIN_KEY="$OPERATOR_KEY" \
    "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --log-level warning \
    >"/tmp/erp-sweep-api.log" 2>&1 &
  echo $! >/tmp/erp-sweep-api.pid
)
SERVER_PID="$(cat /tmp/erp-sweep-api.pid)"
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
    ERP_PLATFORM_ADMIN_KEY="$OPERATOR_KEY" \
    "$PY" tools/role_sweep_check.py --base-url "http://127.0.0.1:$PORT" --tenant "$TENANT"
} >"$OUT" 2>&1
status=$?
stop_server

if [ "$status" -ne 0 ] || ! grep -q "D-113: closed" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -30 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT  (retired grant named and removed, installation swept, backfill chunked)"
