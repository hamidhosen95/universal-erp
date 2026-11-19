#!/usr/bin/env bash
# What the approval gate costs a posting (epic E38, ADR-0047).
#
# E38 closed the second door into the ledger: a manual journal created with `post=true` reached POSTED without asking
# the gate a drafted one asks. The fix is one policy read inside the posting transaction — this script prices it on the
# same harness that produced E30's throughput numbers, and captures the refusal in the same run.
#
#   ./tools/run_gate_checks.sh
#   ERP_GATE_POSTINGS=500 ./tools/run_gate_checks.sh
#
# Not in `run_platform_checks.sh`: it writes a few hundred entries into a book of its own.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/finance/approval_gate_cost.txt"
POSTINGS="${ERP_GATE_POSTINGS:-200}"
JWT="${ERP_JWT_SECRET:-gate-cost-secret-value}"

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

{
  echo "# What the approval gate costs a posting — raw output (epic E38, ADR-0047)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# one 2 vCPU box, one local PostgreSQL, one writer, the real service (guards, projection triggers, audit)"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" tools/approval_gate_cost.py --postings "$POSTINGS"
} >"$OUT" 2>&1

if ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT"
