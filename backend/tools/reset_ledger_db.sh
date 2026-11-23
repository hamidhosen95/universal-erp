#!/usr/bin/env bash
# Drop and rebuild the verification database (`erp`) at the current head.
# Used by the statement instrument, which measures one book and refuses to measure a second.
#
#   ./backend/tools/reset_ledger_db.sh          # rebuild `erp`
#   ./backend/tools/reset_ledger_db.sh erp_test # rebuild the test database
#
# The PostgreSQL binaries come from the local `pgserver` install (the same one the other instruments use), and
# the cluster is the one on `ERP_PGPORT` (55432 by default).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PGPORT="${ERP_PGPORT:-55432}"
DB="${1:-erp}"

PGDIR="$ROOT/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"
if [ ! -x "$PGDIR/dropdb" ]; then
  echo "pgserver is not installed. Run: .venv/bin/pip install -r backend/requirements-local-pg.txt"
  exit 2
fi
export PATH="$PGDIR:$PATH"
export PGPORT

dropdb -h 127.0.0.1 -p "$PGPORT" -U postgres --if-exists "$DB"
createdb -h 127.0.0.1 -p "$PGPORT" -U postgres -E UTF8 "$DB"

cd "$ROOT/backend"
ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:$PGPORT/$DB" \
  "$ROOT/.venv/bin/alembic" upgrade head >/dev/null
"$ROOT/.venv/bin/python" - "$DB" "$PGPORT" <<'PY'
import sys

from sqlalchemy import create_engine

db, port = sys.argv[1], sys.argv[2]
engine = create_engine(f"postgresql+psycopg://postgres@127.0.0.1:{port}/{db}")
with engine.begin() as conn:
    conn.exec_driver_sql("ALTER ROLE app_rw LOGIN PASSWORD 'app_rw'")
engine.dispose()
PY
echo "rebuilt $DB at head"
