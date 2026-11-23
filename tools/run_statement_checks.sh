#!/usr/bin/env bash
# The statements, measured on a company (epic E45, ADR-0054).
#
# The accounting engine's performance table has carried one row for weeks — "Statements: not measured end to end:
# the balance sheet still cannot render on the load instrument's chart (`FIN-MAPPING-INCOMPLETE`)" — because the only
# book anybody had was a shape rather than a company: a hundred assets, a hundred liabilities, no equity, no revenue,
# no expense, and not one account mapped.
#
# This run builds the company the row needs and measures it:
#
#   1. `backend/tools/load_ledger.py` writes the book (a chart with all five account types, every account mapped
#      through the audited door, the opening position through the staged import, and the volume written as the five
#      ordinary events a company writes) and then measures the four statements on it — at the size of a company's year
#      and at production size — and answers whether they agree and whether the refusal still stands.
#      -> `evidence/finance/statement_measurements.txt`
#   2. the integration proof: the figures worked out by hand, the four statements agreeing, the equation following
#      the account types and not the captions, the refusal naming the account that has no mapping, and the close.
#      -> `evidence/finance/integration_statements_measured.txt`
#
#   ./tools/run_statement_checks.sh
#   ERP_STATEMENT_ENTRIES=510000 ./tools/run_statement_checks.sh
#
# Not in `run_platform_checks.sh`: it writes a book of a million lines into the database it points at, which is a
# deliberate act and not a side effect of a test gate.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT_MEASUREMENTS="$ROOT/evidence/finance/statement_measurements.txt"
OUT_FINANCE="$ROOT/evidence/finance/integration_statements_measured.txt"
ENTRIES="${ERP_STATEMENT_ENTRIES:-510000}"
PGPORT="${ERP_PGPORT:-55432}"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:$PGPORT/erp}"
TEST_DSN="${ERP_TEST_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/erp_test}"
TEST_ADMIN_DSN="${ERP_TEST_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:$PGPORT/erp_test}"
JWT="${ERP_JWT_SECRET:-integration-test-secret-value}"

mkdir -p "$(dirname "$OUT_MEASUREMENTS")" "$(dirname "$OUT_FINANCE")"

if ! "$PY" -c "import pgserver" 2>/dev/null; then
  echo "pgserver is not installed. Run: .venv/bin/pip install -r backend/requirements-local-pg.txt"
  exit 2
fi

PGDIR="$ROOT/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"

if ! "$PGDIR/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  echo "-- starting PostgreSQL from $PGDATA on port $PGPORT"
  "$PGDIR/pg_ctl" -D "$PGDATA" -l /tmp/erp-pg.log \
    -o "-p $PGPORT -c listen_addresses=127.0.0.1 -k /tmp" start >/dev/null 2>&1
  for _ in $(seq 1 40); do
    "$PGDIR/pg_isready" -h /tmp -p "$PGPORT" >/dev/null 2>&1 && break
    sleep 0.25
  done
fi

echo "-- rebuilding the measurement database: the instrument measures one book, and a second one would be a second book"
PATH="$PGDIR:$PATH" bash "$ROOT/backend/tools/reset_ledger_db.sh" erp >/dev/null || exit 1

{
  echo "# The statements, measured on a company — raw output (epic E45, ADR-0054)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# the numbers below are measured on this machine, not a target: a shared CI box and a laptop disagree by 2-3x"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    "$PY" tools/load_ledger.py run --entries "$ENTRIES"
} >"$OUT_MEASUREMENTS" 2>&1
status=$?

if [ "$status" -ne 0 ]; then
  echo "RESULT: FAIL -> $OUT_MEASUREMENTS"
  tail -30 "$OUT_MEASUREMENTS"
  exit 1
fi

# The agreement and the refusal are the point of the run; if either is missing, the run has proved nothing.
if ! grep -q "the balance sheet, by account type" "$OUT_MEASUREMENTS" ||
   ! grep -q "FIN-MAPPING-INCOMPLETE" "$OUT_MEASUREMENTS"; then
  echo "RESULT: FAIL -> $OUT_MEASUREMENTS  (the statements did not agree, or the refusal did not stand)"
  tail -30 "$OUT_MEASUREMENTS"
  exit 1
fi

{
  echo "# The statements, measured on a company — the integration proof (epic E45, ADR-0054)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_TEST_DATABASE_URL="$TEST_DSN" ERP_TEST_DATABASE_ADMIN_URL="$TEST_ADMIN_DSN" \
    ERP_JWT_SECRET="$JWT" \
    "$PY" -m pytest -v --no-header -o addopts="" tests/integration/test_statements_measured.py
} >"$OUT_FINANCE" 2>&1
status=$?

if [ "$status" -ne 0 ]; then
  echo "RESULT: FAIL -> $OUT_FINANCE"
  tail -30 "$OUT_FINANCE"
  exit 1
fi

echo "RESULT: PASS"
echo "   -> $OUT_MEASUREMENTS  (the four statements on a company, at production size, and whether they agree)"
echo "   -> $OUT_FINANCE  (the figures worked out by hand, the agreement, the captions, the refusal, the close)"
