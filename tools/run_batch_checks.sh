#!/usr/bin/env bash
# Many vouchers, one act: what the batch door buys, and what it costs (epic E40, ADR-0049).
#
# E39 left a posting at nine statements and ~7.5 ms, four of them not SQL. D-123 filed the consequence: the way to
# carry more vouchers is to stop paying per voucher. This script measures the shape E40 added against the shape it
# has to beat, on both books, with one and two writers, and then checks that the ledger is still a ledger afterwards —
# numbers gapless, projection agreeing with the lines.
#
#   ./tools/run_batch_checks.sh
#   ERP_BATCH_POSTINGS=2000 ERP_BATCH_REPEAT=3 ./tools/run_batch_checks.sh
#
# Not in `run_platform_checks.sh`: it writes a large book of its own and posts a few thousand vouchers into it.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/finance/batch_posting.txt"
SMALL="${ERP_WRITE_SMALL:-2000}"
LARGE="${ERP_WRITE_LARGE:-300000}"
PROCESSES="${ERP_BATCH_PROCESSES:-1 2}"
BATCHES="${ERP_BATCH_SIZES:-1 50 200}"
POSTINGS="${ERP_BATCH_POSTINGS:-600}"
REPEAT="${ERP_BATCH_REPEAT:-2}"
JWT="${ERP_JWT_SECRET:-batch-cost-secret-value}"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"
TEST_DSN="${ERP_TEST_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp_test}"
TEST_ADMIN_DSN="${ERP_TEST_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp_test}"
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
  echo "# What the batch door buys — raw output (epic E40, ADR-0049)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# $(nproc) vCPU, one local PostgreSQL, the real service (guards, projection triggers, audit) in every cell"
  echo
  cd "$ROOT/backend" || exit 1

  echo "== building the books (reused when they are already there) =="
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" - "$ADMIN_DSN" "$SMALL" "$LARGE" <<'PY'
import sys

from sqlalchemy import create_engine, text

from app.platform.config import get_settings
from app.platform.db.engine import init_engines
from tools.load_ledger import generate

admin_dsn, small, large = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
settings = get_settings()
init_engines(settings)
app = create_engine(str(settings.database_url), future=True)
admin = create_engine(admin_dsn, future=True)
for slug, entries in (("write-small", small), ("write-large", large)):
    with admin.connect() as conn:
        have = conn.execute(
            text(
                "SELECT count(*) FROM fin.journal_entry e JOIN platform.tenant t ON t.id = e.tenant_id "
                "WHERE t.slug = :s"
            ),
            {"s": slug},
        ).scalar_one()
    if have >= entries:
        print(f"  {slug}: reusing the book in place ({have:,} entries; asked for {entries:,})")
        continue
    tenant_id, written = generate(admin_dsn, app, entries=entries, slug=slug)
    print(f"  {slug}: {tenant_id} (+{written:,} entries)")
admin.dispose()
app.dispose()
PY

  echo
  echo "== vouchers per second by shape =="
  echo "# 'vouchers per call' 1 is the single door (POST /finance/entries); 50 and 200 are POST /finance/entries/batch"
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" tools/posting_throughput.py --tenants write-small write-large \
      --processes $PROCESSES --batch $BATCHES --postings "$POSTINGS" --repeat "$REPEAT"

  echo
  echo "== the shape is a test, not a stopwatch =="
  PINS="$(mktemp)"
  PYTHONPATH=. ERP_DATABASE_URL="$TEST_DSN" ERP_DATABASE_ADMIN_URL="$TEST_ADMIN_DSN" \
    ERP_TEST_DATABASE_URL="$TEST_DSN" ERP_TEST_DATABASE_ADMIN_URL="$TEST_ADMIN_DSN" \
    ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" -m pytest tests/integration/test_batch_posting.py tests/api/test_batch_authorisation.py \
      tests/unit/test_posting_doors.py -q --junitxml="$PINS" >/dev/null 2>&1
  "$PY" - "$PINS" <<'PYIN'
import sys
import xml.etree.ElementTree as ET

suite = ET.parse(sys.argv[1]).getroot().find("testsuite")
assert suite is not None
print(
    f"  {suite.get('tests')} tests, {suite.get('failures')} failures, "
    f"{suite.get('errors')} errors, {suite.get('skipped')} skipped"
)
PYIN
  rm -f "$PINS"

  echo
  echo "== the ledger afterwards: numbers gapless, projection agreeing with the lines =="
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" - <<'PY'
from sqlalchemy import create_engine, text

from app.finance import reporting
from app.platform.config import get_settings
from app.platform.db.engine import init_engines

settings = get_settings()
init_engines(settings)
admin = create_engine(str(settings.database_admin_url), future=True)
for slug in ("write-small", "write-large"):
    with admin.connect() as conn:
        tenant_id = conn.execute(
            text("SELECT id FROM platform.tenant WHERE slug = :s"), {"s": slug}
        ).scalar_one()
        count, low, high, distinct = conn.execute(
            text(
                "SELECT count(*), min(entry_no), max(entry_no), count(DISTINCT entry_no) "
                "FROM fin.journal_entry WHERE tenant_id = :t"
            ),
            {"t": str(tenant_id)},
        ).one()
        counter = conn.execute(
            text("SELECT next_no FROM fin.entry_sequence WHERE tenant_id = :t"),
            {"t": str(tenant_id)},
        ).scalar()
    check = reporting.verify_projection(tenant_id)
    print(
        f"  {slug}: {count:,} entries, numbers {low}..{high}, distinct {distinct:,}, "
        f"gapless={count == high == distinct}, counter={counter} (one past the last), "
        f"projection consistent={check.consistent} (drift {check.accounts_with_drift})"
    )
admin.dispose()
PY

  echo
  echo "RESULT: measured"
} >"$OUT" 2>&1

if ! grep -q "RESULT: measured" "$OUT"; then
  echo "RESULT: FAIL -> $OUT"
  tail -20 "$OUT"
  exit 1
fi

if grep -qE "[1-9][0-9]* (failed|error)" "$OUT"; then
  echo "RESULT: FAIL (a pin is red) -> $OUT"
  grep -E "[1-9][0-9]* (failed|error)" "$OUT"
  exit 1
fi

echo "RESULT: PASS -> $OUT"
