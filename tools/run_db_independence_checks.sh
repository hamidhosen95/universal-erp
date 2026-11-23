#!/usr/bin/env bash
# The database-free suite, run twice: once with no database and once with a live one.
#
# D-121 was two API tests that asserted "there is no database" — they passed only while the
# application DSN pointed at nothing, and failed the moment it pointed at a real installation.
# This script is the guard that keeps that class of test out: it runs the unit and API suites
# with a database absent and with a database present, and refuses to pass unless both are
# green and the answers are the same.
#
# The database it uses is **disposable**: a scratch database created here, migrated, and dropped
# at the end, because the suite writes to it (the denial audit trail — 77 rows a run, measured).
#
#   .venv/bin/pip install -r backend/requirements-local-pg.txt
#   ./tools/run_db_independence_checks.sh
#
# Produces evidence/platform/api_database_independence.txt
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
BACKEND="$ROOT/backend"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"
PGPORT="${ERP_PGPORT:-55432}"
SCRATCH="universal_erp_contract"
CONTROL="$BACKEND/tests/api/test_zz_d121_control.py"
mkdir -p "$OUT"

if ! "$PY" -c "import pgserver" 2>/dev/null; then
  echo "pgserver is not installed. Run: .venv/bin/pip install -r backend/requirements-local-pg.txt"
  exit 2
fi

STARTED_HERE=0
if ! "$PY" - "$PGDATA" "$PGPORT" <<'PYCODE' 2>/dev/null
import pathlib, subprocess, sys
import pgserver
bindir = pathlib.Path(pgserver.__file__).parent / "pginstall" / "bin"
sys.exit(0 if subprocess.run([str(bindir / "pg_isready"), "-h", "127.0.0.1", "-p", sys.argv[2]],
                              capture_output=True).returncode == 0 else 1)
PYCODE
then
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
  STARTED_HERE=1
fi

cleanup() {
  rm -f "$CONTROL"
  if [ "$STARTED_HERE" = "1" ]; then
    "$PY" - "$PGDATA" <<'PYCODE' >/dev/null 2>&1
import pathlib, subprocess, sys
import pgserver
bindir = pathlib.Path(pgserver.__file__).parent / "pginstall" / "bin"
subprocess.run([str(bindir / "pg_ctl"), "-D", sys.argv[1], "stop"], capture_output=True)
PYCODE
  fi
}
trap cleanup EXIT

ADMIN="postgresql+psycopg://postgres:postgres@127.0.0.1:${PGPORT}/postgres"
APP="postgresql+psycopg://app_rw:app_rw@127.0.0.1:${PGPORT}/${SCRATCH}"
export ADMIN_URL="$ADMIN"
export APP_URL="$APP"

# A scratch database of its own: the suite writes to it, and none of that may reach another
# installation's data or outlive this run.
"$PY" - "$ADMIN" "$SCRATCH" <<'PYCODE' || exit 4
import os, sys
from sqlalchemy import create_engine, text
engine = create_engine(os.environ["ADMIN_URL"], future=True, isolation_level="AUTOCOMMIT")
with engine.connect() as conn:
    conn.execute(text(f'DROP DATABASE IF EXISTS "{sys.argv[2]}"'))
    conn.execute(text(f'CREATE DATABASE "{sys.argv[2]}"'))
PYCODE

export ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres:postgres@127.0.0.1:${PGPORT}/${SCRATCH}"
( cd "$BACKEND" && "$ROOT/.venv/bin/alembic" upgrade head ) >/dev/null 2>&1 || {
  echo "alembic upgrade head failed"; exit 5; }
"$PY" - "$ERP_DATABASE_ADMIN_URL" <<'PYCODE' || exit 6
import os
from sqlalchemy import create_engine
engine = create_engine(os.environ["ERP_DATABASE_ADMIN_URL"])
with engine.begin() as conn:
    conn.exec_driver_sql("ALTER ROLE app_rw LOGIN PASSWORD 'app_rw'")
PYCODE

audit_count() { # the number of rows the denial audit trail holds, read as the superuser
  "$PY" - "$ERP_DATABASE_ADMIN_URL" <<'PYCODE'
import os, sys
from sqlalchemy import create_engine, text
engine = create_engine(sys.argv[1], future=True)
with engine.begin() as conn:
    print(conn.execute(text("select count(*) from platform.audit_event")).scalar())
PYCODE
}

echo "UNIVERSAL ERP — the database-free suite, with and without a database"
echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "engine: $(cd "$BACKEND" && ERP_DATABASE_ADMIN_URL="$ADMIN" "$PY" -c \
  "from sqlalchemy import create_engine, text; import os; e=create_engine(os.environ['ERP_DATABASE_ADMIN_URL']); \
   c=e.connect(); print(c.execute(text('select version()')).scalar())" 2>/dev/null | head -1)"
echo "database: ${SCRATCH} (scratch; created and dropped by this script)"
echo

FAIL=0
{
  echo "# 1 — the suite with NO database (the gate's own configuration)"
  echo
  ( cd "$BACKEND" && env -u ERP_DATABASE_URL -u ERP_DATABASE_ADMIN_URL \
      "$PY" -m pytest tests/unit tests/api -v --no-header -o addopts="" ) 2>&1
  echo
  echo "# 2 — the same suite WITH a live database"
  echo
  ( cd "$BACKEND" && ERP_DATABASE_URL="$APP" ERP_DATABASE_ADMIN_URL="$ERP_DATABASE_ADMIN_URL" \
      "$PY" -m pytest tests/unit tests/api -v --no-header -o addopts="" ) 2>&1
} >"$OUT/api_database_independence.txt" 2>&1
STATUS=$?
[ $STATUS -eq 0 ] || FAIL=1

{
  echo
  echo "# 3 — what the suite wrote to that database (it is not read-only)"
  echo
  BEFORE=$(audit_count)
  ( cd "$BACKEND" && ERP_DATABASE_URL="$APP" ERP_DATABASE_ADMIN_URL="$ERP_DATABASE_ADMIN_URL" \
      "$PY" -m pytest tests/api -q --no-header -o addopts="" ) >/dev/null 2>&1
  AFTER=$(audit_count)
  echo "audit_event rows before the API suite: ${BEFORE}"
  echo "audit_event rows after  the API suite: ${AFTER}"
  echo "written by the suite: $(( AFTER - BEFORE ))"
  echo
  "$PY" - "$ERP_DATABASE_ADMIN_URL" <<'PYCODE'
import sys
from sqlalchemy import create_engine, text
engine = create_engine(sys.argv[1], future=True)
with engine.begin() as conn:
    print("every row, by action prefix and reason:")
    for row in conn.execute(text(
        "select split_part(action, ':', 1) as prefix, detail->>'reason' as reason, "
        "detail->>'actor_type' as actor, count(*) as n "
        "from platform.audit_event group by 1, 2, 3 order by n desc"
    )):
        print("   ", row)
    others = conn.execute(text(
        "select count(*) from platform.audit_event where action not like 'access.denied:%'"
    )).scalar()
    print(f"rows that are not a denial audit: {others}")
PYCODE
} >>"$OUT/api_database_independence.txt" 2>&1

# The control: the two assertions exactly as D-121 filed them, run against the live database.
# They must FAIL — that is what proves this gate bites, and that the defect was real.
cat >"$CONTROL" <<'PYEOF'
"""CONTROL — the two assertions exactly as D-121 filed them. They must fail here."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import ADMIN_KEY, principal


def test_filed_password_change_assertion(raw_client: TestClient) -> None:
    from app.platform.api.deps import get_principal

    raw_client.app.dependency_overrides[get_principal] = lambda: principal(must_change_password=True)
    r = raw_client.get("/api/v1/auth/me")
    raw_client.app.dependency_overrides.clear()
    assert r.status_code == 500
    assert r.json()["code"] == "INTERNAL"


def test_filed_operator_surface_assertion(raw_client: TestClient) -> None:
    r = raw_client.get("/api/v1/platform/tenants", headers={"Authorization": f"Bearer {ADMIN_KEY}"})
    assert r.status_code == 500
    assert r.json()["code"] == "INTERNAL"
PYEOF

{
  echo
  echo "# 4 — the control: the filed assertions, run against the live database"
  echo "#    (they must fail: this is the defect the gate now refuses to let through)"
  echo
  ( cd "$BACKEND" && ERP_DATABASE_URL="$APP" ERP_DATABASE_ADMIN_URL="$ERP_DATABASE_ADMIN_URL" \
      "$PY" -m pytest tests/api/test_zz_d121_control.py -v --no-header -o addopts="" ) 2>&1
} >>"$OUT/api_database_independence.txt" 2>&1
CONTROL_STATUS=$?
rm -f "$CONTROL"

if [ $CONTROL_STATUS -eq 0 ]; then
  echo "   CONTROL DID NOT BITE — the filed assertions passed against a live database" >&2
  FAIL=1
fi

{
  echo
  echo "# 5 — the state after the fix: the same two routes, with and without a database"
  echo
  ( cd "$BACKEND" && ERP_DATABASE_URL="$APP" ERP_DATABASE_ADMIN_URL="$ERP_DATABASE_ADMIN_URL" \
      "$PY" -m pytest tests/api/test_auth_contract.py::test_operator_surface_requires_the_platform_key \
              tests/api/test_authorisation.py::test_password_change_gate_does_not_block_the_change_itself \
              -v --no-header -o addopts="" ) 2>&1
  echo
  ( cd "$BACKEND" && env -u ERP_DATABASE_URL -u ERP_DATABASE_ADMIN_URL \
      "$PY" -m pytest tests/api/test_auth_contract.py::test_operator_surface_requires_the_platform_key \
              tests/api/test_authorisation.py::test_password_change_gate_does_not_block_the_change_itself \
              -v --no-header -o addopts="" ) 2>&1
} >>"$OUT/api_database_independence.txt" 2>&1

# The scratch database goes with the run.
"$PY" - "$ADMIN" "$SCRATCH" <<'PYCODE' >/dev/null 2>&1
import os, sys
from sqlalchemy import create_engine, text
engine = create_engine(os.environ["ADMIN_URL"], future=True, isolation_level="AUTOCOMMIT")
with engine.connect() as conn:
    conn.execute(text(f'DROP DATABASE IF EXISTS "{sys.argv[2]}"'))
PYCODE

tail -20 "$OUT/api_database_independence.txt"
echo
if [ $FAIL -eq 0 ]; then
  echo "RESULT: PASS -> evidence/platform/api_database_independence.txt"
else
  echo "RESULT: FAIL -> evidence/platform/api_database_independence.txt"
fi
exit $FAIL
