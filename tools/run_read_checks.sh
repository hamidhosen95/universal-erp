#!/usr/bin/env bash
# Readers (epic E31, ADR-0040) — what a report costs when thirty people are reading one.
#
# Starts the local PostgreSQL if it is stopped, fills a tenant to the requested size if it is smaller, runs
# `backend/tools/load_readers.py` and writes `evidence/platform/load_readers.txt`. Not in `run_platform_checks.sh`:
# filling a ledger takes longer than a commit should.
#
#   ./tools/run_read_checks.sh                     # 500,000 entries, 16 readers, 5 rounds
#   ERP_READ_ENTRIES=100000 ./tools/run_read_checks.sh
#
# Environment: ERP_READ_ENTRIES, ERP_READ_ROUNDS, ERP_READ_READERS, ERP_DATABASE_URL, ERP_DATABASE_ADMIN_URL,
# ERP_PGDATA, ERP_PGPORT.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/load_readers.txt"
ENTRIES="${ERP_READ_ENTRIES:-500000}"
READERS="${ERP_READ_READERS:-16}"
ROUNDS="${ERP_READ_ROUNDS:-5}"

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
  echo "# Readers — raw output (epic E31, ADR-0040)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · $READERS readers · $ROUNDS rounds · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# measured on this machine, not a target: a shared CI box and a laptop disagree by 2-3x"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" \
    ERP_JWT_SECRET="${ERP_JWT_SECRET:-load-test-secret-value}" \
    "$PY" tools/load_readers.py --entries "$ENTRIES" --readers "$READERS" --rounds "$ROUNDS"
} >"$OUT" 2>&1
status=$?

if [ $status -ne 0 ] || ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT"
