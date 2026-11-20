#!/usr/bin/env bash
# What the write path costs at production size (epic E39, ADR-0048).
#
# D-107 carried "≥ 200 vouchers/s, p95 < 120 ms" from E01 and nothing had ever run it against a book that was not a
# test fixture. This script builds two books — a small one and a production-sized one — and measures the same two things
# on both:
#
#   * the profile (`tools/posting_profile.py`): what one posting spends, statement by statement, at each size;
#   * the throughput (`tools/posting_throughput.py`): what N writer processes sustain, measured over a shared window.
#
# The point of running both is that they answer different questions. A posting that does not get slower as the book
# grows can still be slow, and a ledger that needs three processes to reach its target is a deployment rule, not a
# latency property. The evidence file keeps the pair together so neither can be quoted without the other.
#
#   ./tools/run_write_checks.sh
#   ERP_WRITE_LARGE=1000000 ERP_WRITE_POSTINGS=200 ./tools/run_write_checks.sh
#
# Not in `run_platform_checks.sh`: it writes a large book of its own (~1 minute at the default size).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/finance/posting_at_scale.txt"
SMALL="${ERP_WRITE_SMALL:-2000}"
LARGE="${ERP_WRITE_LARGE:-300000}"
PROCESSES="${ERP_WRITE_PROCESSES:-1 2}"
POSTINGS="${ERP_WRITE_POSTINGS:-120}"
JWT="${ERP_JWT_SECRET:-write-cost-secret-value}"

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
  echo "# What a posting costs at production size — raw output (epic E39, ADR-0048)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# $(nproc) vCPU, one local PostgreSQL, the real service (guards, projection triggers, audit) both runs"
  echo
  cd "$ROOT/backend" || exit 1

  echo "== building the books =="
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
        # Books are reused: re-generating them would move the number this file exists to record.
        print(f"  {slug}: reusing the book in place ({have:,} entries; asked for {entries:,})")
        continue
    tenant_id, written = generate(admin_dsn, app, entries=entries, slug=slug)
    print(f"  {slug}: {tenant_id} (+{written:,} entries)")
admin.dispose()
app.dispose()
PY

  echo
  echo "== one posting, statement by statement, at each book size =="
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" tools/posting_profile.py --tenants write-small write-large --postings 40

  echo
  echo "== what the writer processes sustain, sized book and production book =="
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" tools/posting_throughput.py --tenants write-small write-large \
      --processes $PROCESSES --postings "$POSTINGS" --repeat "${ERP_WRITE_REPEAT:-3}"

  echo
  echo "== the shape of a posting, as tests (no stopwatch) =="
  PINS="$(mktemp)"
  PYTHONPATH=. ERP_DATABASE_URL="$TEST_DSN" ERP_DATABASE_ADMIN_URL="$TEST_ADMIN_DSN" \
    ERP_TEST_DATABASE_URL="$TEST_DSN" ERP_TEST_DATABASE_ADMIN_URL="$TEST_ADMIN_DSN" \
    ERP_JWT_SECRET="$JWT" ERP_ENV=test \
    "$PY" -m pytest tests/unit/test_approval_maths.py tests/integration/test_posting_at_scale.py \
      -q --junitxml="$PINS" >/dev/null 2>&1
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
