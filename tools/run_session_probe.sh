#!/usr/bin/env bash
# Could one request share one transaction? (epic E37, ADR-0046; the question is D-119)
#
# E36 left two sessions on every authenticated request — one for the token's subject, one for the route's service — and
# ADR-0045 refused to merge them without measuring what merging would mean. This runs `backend/tools/request_session_probe.py`
# over the real book in both configurations and writes the table the ADR argues from.
#
#   ./tools/run_session_probe.sh
#   ERP_SESSION_ENTRIES=50000 ERP_SESSION_ROUNDS=20 ./tools/run_session_probe.sh
#
# Not in `run_platform_checks.sh`: it fills a book and takes about a minute.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/request_sessions.txt"
TENANT="${ERP_SESSION_TENANT:-load-api}"
ENTRIES="${ERP_SESSION_ENTRIES:-300000}"
ROUNDS="${ERP_SESSION_ROUNDS:-12}"
JWT="${ERP_JWT_SECRET:-api-load-secret-value}"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"
PGDIR="$ROOT/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"
PGPORT="${ERP_PGPORT:-55432}"

mkdir -p "$(dirname "$OUT")"

if ! "$PGDIR/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  echo "-- starting PostgreSQL from $PGDATA on port $PGPORT"
  "$PGDIR/pg_ctl" -D "$PGDATA" -l /tmp/erp-pg.log \
    -o "-p $PGPORT -c listen_addresses=127.0.0.1 -k /tmp" start >/dev/null 2>&1
  for _ in $(seq 1 40); do
    "$PGDIR/pg_isready" -h /tmp -p "$PGPORT" >/dev/null 2>&1 && break
    sleep 0.25
  done
fi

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
    for table in ('fin.journal_entry', 'fin.journal_line', 'fin.account_rollup'):
        conn.execute(text(f'ANALYZE {table}'))
admin.dispose()
runner.dispose()
" "$TENANT" "$ENTRIES"; then
  echo "could not provision $TENANT (is the schema at head?)"
  exit 1
fi

{
  echo "# Could one request share one transaction? — raw output (epic E37, ADR-0046, the question D-119)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# one 2 vCPU box, one PostgreSQL, the real application driven in-process; statements and commits counted at the"
  echo "# engine. 'per-service' is what ships; 'shared' is the experiment in backend/tools/request_session_probe.py."
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" tools/request_session_probe.py --tenant "$TENANT" --rounds "$ROUNDS"
} >"$OUT" 2>&1

if ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT"
