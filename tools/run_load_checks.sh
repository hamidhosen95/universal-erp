#!/usr/bin/env bash
# The ledger under load (epics E28 and E29; ADR-0037, ADR-0038) — fills one tenant's ledger and times the paths a
# month-end uses, including the same report computed with and without the projection the statements read.
# Produces evidence/platform/load_ledger.txt.
#
#   .venv/bin/pip install -r backend/requirements-dev.txt -r backend/requirements-local-pg.txt
#   ./tools/run_load_checks.sh                       # 500,000 entries / 1,000,000 lines
#   ERP_LOAD_ENTRIES=50000 ./tools/run_load_checks.sh # a quick pass
#
# Not part of `tools/run_platform_checks.sh`, deliberately: a gate that takes two minutes to fill a ledger is a gate
# nobody runs on every commit. This is the instrument a release candidate is measured with, and the numbers it writes
# are the ones ADR-0037 argues from.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
ENTRIES="${ERP_LOAD_ENTRIES:-500000}"
DSN="${ERP_LOAD_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
LOAD_DSN="${ERP_LOAD_SUPERUSER_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_LOAD_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"

mkdir -p "$OUT"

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

{
  echo "# The ledger under load — raw output (epics E28 and E29)"
  if [ "$ENTRIES" = "0" ]; then
    echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · measuring the book already in the database · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  else
    echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · requested=$ENTRIES entries · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  fi
  echo "# the numbers below are measured on this machine, not a target: a shared CI box and a laptop disagree by 2-3x"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH="$ROOT/backend" ERP_DATABASE_URL="$DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
    ERP_JWT_SECRET="load-checks-secret-value" ERP_PLATFORM_ADMIN_KEY="load-checks-admin-key" \
    "$PY" tools/load_ledger.py run --entries "$ENTRIES" --load-dsn "$LOAD_DSN"
  echo
  echo "# hosts: one local container, one database, no connection pool warm-up between measurements"
} >"$OUT/load_ledger.txt" 2>&1

tail -3 "$OUT/load_ledger.txt"
if grep -qE "^RESULT: measured" "$OUT/load_ledger.txt"; then
  echo "RESULT: PASS -> evidence/platform/load_ledger.txt"
  exit 0
fi
echo "RESULT: FAIL -> evidence/platform/load_ledger.txt"
exit 1
