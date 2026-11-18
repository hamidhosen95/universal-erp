#!/usr/bin/env bash
# Runs the live-PostgreSQL integration suite against a real PostgreSQL 16 started locally
# by `pgserver` — no Docker and no system PostgreSQL required. Produces
# evidence/platform/integration_pg16.txt.
#
#   .venv/bin/pip install -r backend/requirements-local-pg.txt
#   ./tools/run_pg_integration_checks.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"
PGPORT="${ERP_PGPORT:-55432}"
mkdir -p "$OUT"

if ! "$PY" -c "import pgserver" 2>/dev/null; then
  echo "pgserver is not installed. Run: .venv/bin/pip install -r backend/requirements-local-pg.txt"
  exit 2
fi

"$PY" - "$PGDATA" "$PGPORT" <<'PYCODE' || exit 3
import pathlib, subprocess, sys, time
import pgserver

pgdata, port = sys.argv[1], sys.argv[2]
pgserver.get_server(pgdata, cleanup_mode=None)          # initialise the cluster if needed
bindir = pathlib.Path(pgserver.__file__).parent / "pginstall" / "bin"
subprocess.run([str(bindir / "pg_ctl"), "-D", pgdata, "stop"], capture_output=True)
subprocess.run(
    [str(bindir / "pg_ctl"), "-D", pgdata,
     "-o", f"-p {port} -k {pgdata} -c listen_addresses=127.0.0.1",
     "-l", "/tmp/erp-pg.log", "start"],
    check=True, capture_output=True,
)
for _ in range(60):
    if subprocess.run([str(bindir / "pg_isready"), "-h", "127.0.0.1", "-p", port],
                      capture_output=True).returncode == 0:
        break
    time.sleep(0.25)
else:
    sys.exit("postgres did not become ready")
PYCODE

export ERP_TEST_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:${PGPORT}/postgres"
export ERP_TEST_DATABASE_URL="postgresql+psycopg://app_rw:app_rw@127.0.0.1:${PGPORT}/postgres"

echo "UNIVERSAL ERP — integration suite on a real PostgreSQL"
echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "admin: postgres@127.0.0.1:${PGPORT} (superuser: migrations, provisioning)"
echo "app:   app_rw@127.0.0.1:${PGPORT} (runtime role: Row Level Security applies)"
echo

{
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration -v --no-header -o addopts=""
} >"$OUT/integration_pg16.txt" 2>&1
STATUS=$?

# The accounting suite again, on its own, verbatim, for the E04 evidence pack.
FINDIR="$ROOT/evidence/finance"
mkdir -p "$FINDIR"
{
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_accounting_core.py -v --no-header -o addopts=""
} >"$FINDIR/integration_accounting_core.txt" 2>&1

{
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_statements_and_close.py -v --no-header -o addopts=""
} >"$FINDIR/integration_statements_and_close.txt" 2>&1

{
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_analytics_and_drilldown.py -v --no-header -o addopts=""
} >"$FINDIR/integration_analytics_and_drilldown.txt" 2>&1

{
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_notes_and_package.py -v --no-header -o addopts=""
} >"$FINDIR/integration_notes_and_package.txt"

{
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_ar_documents.py -v --no-header -o addopts=""
} >"$FINDIR/integration_ar_documents.txt" 2>&1

{
  echo "# payables (epic E06)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_ap_documents.py -v --no-header -o addopts=""
} >"$FINDIR/integration_ap_documents.txt" 2>&1

{
  echo "# approval kernel (epic E07)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_approval_flow.py -v --no-header -o addopts=""
} >"$FINDIR/integration_approval_flow.txt" 2>&1

mkdir -p "$ROOT/evidence/procurement"
PROCOUT="$ROOT/evidence/procurement"
{
  echo "# procurement: slice 1 (epic E08), the GR/IR accrual (epic E09) and the flow (epic E10)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_procurement_orders.py tests/integration/test_procurement_receipts.py tests/integration/test_procurement_matching.py tests/integration/test_grir_accrual.py tests/integration/test_grir_reconciliation.py tests/integration/test_p2p_flow.py -v --no-header -o addopts=""
} >"$PROCOUT/integration_procurement.txt" 2>&1

{
  echo "# the procure-to-pay month, end to end (epic E10)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_p2p_flow.py -v --no-header -o addopts=""
} >"$PROCOUT/integration_p2p_flow.txt" 2>&1

{
  echo "# the order-to-cash month, end to end (epic E14)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_o2c_flow.py -v --no-header -o addopts=""
} >"$FINDIR/integration_o2c_flow.txt" 2>&1

{
  echo "# provenance: where an entry came from, across modules (epic E15)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_trace_flow.py -v --no-header -o addopts=""
} >"$FINDIR/integration_trace_flow.txt" 2>&1

{
  echo "# a year of closes: twelve periods, the retained result, the comparatives (epic E16)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_year_close.py -v --no-header -o addopts=""
} >"$FINDIR/integration_year_close.txt" 2>&1

{
  echo "# the edges: gaps, overlaps, and a lock that used to be a one-way door (epic E17)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_period_boundaries.py -v --no-header -o addopts=""
} >"$FINDIR/integration_period_boundaries.txt" 2>&1

{
  echo "# the set a client receives: the package assembled for a closed year (epic E18)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_package_after_close.py -v --no-header -o addopts=""
} >"$FINDIR/integration_package.txt" 2>&1

{
  echo "# two writers, one ledger: the sequence, the lock and the close (epic E19)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_concurrency.py -v --no-header -o addopts=""
} >"$FINDIR/integration_concurrency.txt" 2>&1

{
  echo "# what a date means: the tenant's day, not the server's (epic E20)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_business_day.py -v --no-header -o addopts=""
} >"$FINDIR/integration_business_day.txt" 2>&1

{
  echo "# the close's two blind spots: payables, and the document nobody finished (epic E23)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_close_both_sides_and_drafts.py -v --no-header -o addopts=""
} >"$FINDIR/integration_close_both_sides.txt" 2>&1

{
  echo "# aging and reconciliation at a date, not at now (epic E22)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_aging_as_at_date.py -v --no-header -o addopts=""
} >"$FINDIR/integration_aging_at_a_date.txt" 2>&1

{
  echo "# the period lock's second door: recording a reversal (epic E21)"
  echo "## engine"
  "$PY" - <<'PYCODE'
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ["ERP_TEST_DATABASE_ADMIN_URL"], future=True)
with engine.connect() as conn:
    print(conn.execute(text("select version()")).scalar())
PYCODE
  echo
  cd "$ROOT/backend" && "$PY" -m pytest tests/integration/test_locked_reversal.py -v --no-header -o addopts=""
} >"$FINDIR/integration_locked_reversal.txt" 2>&1

"$PY" - "$PGDATA" <<'PYCODE' >/dev/null 2>&1
import pathlib, subprocess, sys
import pgserver
bindir = pathlib.Path(pgserver.__file__).parent / "pginstall" / "bin"
subprocess.run([str(bindir / "pg_ctl"), "-D", sys.argv[1], "stop"], capture_output=True)
PYCODE

tail -3 "$OUT/integration_pg16.txt"
echo
tail -2 "$FINDIR/integration_accounting_core.txt"
tail -2 "$FINDIR/integration_statements_and_close.txt"
tail -2 "$FINDIR/integration_analytics_and_drilldown.txt"
tail -2 "$FINDIR/integration_notes_and_package.txt"
tail -2 "$FINDIR/integration_ar_documents.txt"
tail -2 "$FINDIR/integration_ap_documents.txt"
tail -2 "$FINDIR/integration_approval_flow.txt"
tail -2 "$PROCOUT/integration_procurement.txt"
tail -2 "$PROCOUT/integration_p2p_flow.txt"
tail -2 "$FINDIR/integration_o2c_flow.txt"
tail -2 "$FINDIR/integration_trace_flow.txt"
tail -2 "$FINDIR/integration_year_close.txt"
tail -2 "$FINDIR/integration_period_boundaries.txt"
tail -2 "$FINDIR/integration_package.txt"
tail -2 "$FINDIR/integration_concurrency.txt"
tail -2 "$FINDIR/integration_business_day.txt"
tail -2 "$FINDIR/integration_locked_reversal.txt"
tail -2 "$FINDIR/integration_aging_at_a_date.txt"
tail -2 "$FINDIR/integration_close_both_sides.txt"
echo
if [ $STATUS -eq 0 ]; then echo "RESULT: PASS -> evidence/platform/integration_pg16.txt (+ evidence/finance/, evidence/procurement/)"
else echo "RESULT: FAIL -> evidence/platform/integration_pg16.txt"; fi
exit $STATUS
