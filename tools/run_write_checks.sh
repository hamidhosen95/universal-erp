#!/usr/bin/env bash
# Writers (epics E28, E29 and E30) — what a posting costs when somebody else is posting too.
#
# Starts the local PostgreSQL if it is stopped, runs `backend/tools/load_writers.py` against it and writes
# `evidence/platform/load_writers.txt`. It is **not** in `run_platform_checks.sh`: it spends a minute posting several
# thousand entries, which is a release-candidate question rather than a per-commit one.
#
#   ./tools/run_write_checks.sh                  # 100 postings per writer per cell
#   ERP_WRITE_POSTINGS=500 ./tools/run_write_checks.sh
#
# Environment: ERP_WRITE_POSTINGS, ERP_DATABASE_URL, ERP_DATABASE_ADMIN_URL, ERP_PGDATA, ERP_PGPORT.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/load_writers.txt"
POSTINGS="${ERP_WRITE_POSTINGS:-100}"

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

{
  echo "# Writers — raw output (epic E30, ADR-0039)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · $POSTINGS postings per writer per cell · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# measured on this machine, not a target: a shared CI box and a laptop disagree by 2-3x"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
    ERP_JWT_SECRET="${ERP_JWT_SECRET:-load-test-secret-value}" \
    "$PY" tools/load_writers.py --postings "$POSTINGS"
} >"$OUT" 2>&1
status=$?

if [ $status -ne 0 ] || ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT"
