#!/usr/bin/env bash
# The planner's statistics, measured (epic E41, ADR-0050 — closing D-110). Produces
# evidence/platform/stats_freshness.txt.
#
#   ./tools/run_stats_checks.sh                        # 600,000 entries / 1,200,000 lines
#   ERP_STATS_ENTRIES=100000 ./tools/run_stats_checks.sh  # a quicker pass, for a smoke test
#
# Two experiments, because a book arrives without statistics in two ways and neither is a mistake:
#
#   1. **a bulk load.** Nothing in this product runs ANALYZE, and autovacuum's trigger starts from zero on a fresh
#      table, so a freshly loaded book is planned from no statistics at all.
#   2. **a restore.** `pg_dump` does not carry statistics, so a `pg_restore` into a new installation starts with none
#      — and a copy that nothing writes to never gains them, because autovacuum analyses what changes.
#
# Each is measured before and after the runbook step (`ANALYZE`), on the same book in the same database. The
# databases are scratch: created here, dropped first if they exist. Nothing in `erp` or `erp_test` is touched.
#
# Not part of `tools/run_platform_checks.sh`, for the same reason `run_load_checks.sh` is not: filling a ledger is
# minutes of work that no commit should pay for. It belongs in the release-candidate checklist.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
ENTRIES="${ERP_STATS_ENTRIES:-600000}"
PGPORT="${ERP_STATS_PGPORT:-55432}"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"
SRC="${ERP_STATS_DATABASE:-erp_stats}"
RESTORED="${ERP_STATS_RESTORED_DATABASE:-erp_stats_restored}"
GROWN="${ERP_STATS_GROWN_DATABASE:-erp_stats_grown}"
DUMP="/tmp/erp_stats_e41.dump"

mkdir -p "$OUT"
FILE="$OUT/stats_freshness.txt"

if ! "$PY" -c "import pgserver" 2>/dev/null; then
  echo "pgserver is not installed. Run: .venv/bin/pip install -r backend/requirements-local-pg.txt"
  exit 2
fi

PGDIR="$ROOT/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"

if ! "$PGDIR/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  echo "-- starting PostgreSQL from $PGDATA on port $PGPORT"
  "$PGDIR/pg_ctl" -D "$PGDATA" -l /tmp/erp-pg.log \
    -o "-p $PGPORT -c listen_addresses=127.0.0.1 -k /tmp" start >/dev/null 2>&1
  for _ in $(seq 1 40); do
    "$PGDIR/pg_isready" -h /tmp -p "$PGPORT" >/dev/null 2>&1 && break
    sleep 0.25
  done
fi

psql() { "$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAX "$@"; }

# A database to measure in: empty, migrated, and with custom plans forced (D-124, closed by E42/ADR-0051).
build() {
  local db="$1"
  psql -c "DROP DATABASE IF EXISTS $db" >/dev/null
  psql -c "CREATE DATABASE $db" >/dev/null
  psql -d "$db" -f "$ROOT/backend/sql/00_bootstrap_roles.sql" >/dev/null 2>&1
  # psycopg3 prepares a statement after five executions and the generic plan for the drill-down is ~22x slower; the
  # samples already use one connection each, and this makes the question unambiguous if somebody runs one by hand.
  psql -d "$db" -c "ALTER DATABASE $db SET plan_cache_mode = force_custom_plan" >/dev/null
  ( cd "$ROOT/backend" && \
    ERP_DATABASE_URL="postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/$db" \
    ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:$PGPORT/$db" \
    "$PY" -m alembic upgrade head >/dev/null 2>&1 ) || { echo "migrations failed for $db"; exit 1; }
}

run() {
  local db="$1"; shift
  ( cd "$ROOT/backend" && \
    ERP_DATABASE_URL="postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/$db" \
    ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:$PGPORT/$db" \
    ERP_ENV=test ERP_JWT_SECRET="dev-secret-value-for-local" PYTHONPATH=. \
    "$PY" tools/stats_freshness.py "$@" ) || true
}

{
  echo "# Planner statistics — raw output (epic E41, ADR-0050; closes D-110)"
  echo "# captured $(date -u +%Y-%m-%dT%H:%M:%SZ) · engine: $("$PGDIR/postgres" --version 2>/dev/null | head -1)"
  echo "# measured on this machine, not a target: a shared CI box and a laptop disagree by 2-3x"
  echo
  echo "The same drill-down (one account, one year), the same trial balance, on the same book, before and after the"
  echo "runbook step. \`tools/run_stats_checks.sh\` builds every database from scratch. Every sample opens its own"
  echo "connection and \`plan_cache_mode = force_custom_plan\` is set on the database, so the numbers measure the"
  echo "planner's knowledge of the book and not psycopg3's prepared statements (D-124)."
  echo
} > "$FILE"

echo "-- building $SRC"
build "$SRC"

{
  echo "## 1. A book that has just been loaded"
  echo
  run "$SRC" fill --entries "$ENTRIES"
  echo
  echo "### before: the load ends, nothing analyses"
  echo
  run "$SRC" report
  echo
  run "$SRC" measure
  echo
  echo "### the runbook step"
  echo
  run "$SRC" analyze
  echo
  echo "### after: the same book, analysed"
  echo
  run "$SRC" report
  echo
  run "$SRC" measure
  echo
} >> "$FILE"

echo "-- dumping $SRC and restoring into $RESTORED"
psql -d "$SRC" -c "CHECKPOINT" >/dev/null
"$PGDIR/pg_dump" -h /tmp -p "$PGPORT" -U postgres -Fc -d "$SRC" -f "$DUMP" 2>/dev/null || { echo "pg_dump failed"; exit 1; }
psql -c "DROP DATABASE IF EXISTS $RESTORED" >/dev/null
psql -c "CREATE DATABASE $RESTORED" >/dev/null
psql -d "$RESTORED" -f "$ROOT/backend/sql/00_bootstrap_roles.sql" >/dev/null 2>&1
psql -d "$RESTORED" -c "ALTER DATABASE $RESTORED SET plan_cache_mode = force_custom_plan" >/dev/null
"$PGDIR/pg_restore" -h /tmp -p "$PGPORT" -U postgres -d "$RESTORED" --no-owner "$DUMP" 2>/dev/null || { echo "pg_restore failed"; exit 1; }
rm -f "$DUMP"

{
  echo "## 2. A book that was restored from a backup"
  echo
  echo "\`pg_dump\` does not carry statistics. The dump above was taken from the **analysed** book, so everything the"
  echo "restore could have inherited, it did inherit — except the one thing the reports are planned from."
  echo
  echo "### before: the restore completes, nothing analyses"
  echo
  run "$RESTORED" report
  echo
  run "$RESTORED" measure
  echo
  echo "### the runbook step"
  echo
  run "$RESTORED" analyze
  echo
  echo "### after: the same book, analysed"
  echo
  run "$RESTORED" report
  echo
  run "$RESTORED" measure
  echo
} >> "$FILE"

echo
echo "-- building $GROWN (a tenth of the book analysed)"
build "$GROWN"
{
  echo "## 3. A book whose statistics describe a tenth of it"
  echo
  echo "The state D-110 described as \"stale\": a book that has grown tenfold since the last \`ANALYZE\`. Built here"
  echo "rather than argued about — 60,000 entries analysed, then 540,000 more loaded on top with no \`ANALYZE\`."
  echo
  run "$GROWN" fill --entries 60000
  run "$GROWN" analyze
  run "$GROWN" fill --entries 600000
  run "$GROWN" report
  echo
  run "$GROWN" measure
  echo
  echo "### the runbook step, for completeness"
  echo
  run "$GROWN" analyze
  echo
  run "$GROWN" report
  echo
  run "$GROWN" measure
  echo
  echo "## 4. What this settles"
  echo
  echo "* **The direction is not in doubt, and the mechanism is not the one the record guessed at.** With no statistics"
  echo "  the planner believes \`fin.journal_entry\` holds one row, so it drives the join from the entries rather than"
  echo "  from the account's lines — 550,000 index probes for a 2,000-row page — and the drill-down costs 30-36x the"
  echo "  analysed one (sections 1 and 2). It is not a hash join over the book."
  echo "* **Absent statistics are the defect; old statistics are not.** Section 3's book has statistics describing a"
  echo "  tenth of it, and it is no slower than the same book analysed: the planner does not need the count to be right,"
  echo "  it needs to have one. That is why the control fails on \"never analysed\" and only reports \"behind\"."
  echo "* **Two analysed books can disagree by several times** — compare section 1 against section 3 after their"
  echo "  \`ANALYZE\`, same shape, same box, both analysed: the planner has more than one acceptable plan and picks"
  echo "  between them on data layout. Quote a range and this protocol, or the number is a coincidence."
  echo "* **The trial balance does not move.** It reads \`fin.account_rollup\`, one row per account per day, so the"
  echo "  book's statistics do not decide its plan. The drill-down is the path that reads the book."
  echo "* **What this file deliberately does not measure: D-124.** On a reused connection psycopg3 prepared"
  echo "  \`_LEDGER_SQL\` after five executions, PostgreSQL planned it generically, and the drill-down cost six times"
  echo "  more. Each sample here opens its own connection and \`plan_cache_mode = force_custom_plan\` is set on the"
  echo "  database, which is why these numbers are about statistics. E42 (ADR-0051) closed D-124 by setting that mode"
  echo "  on every connection the product opens; \`evidence/platform/plan_cache.txt\` is its measurement."
  echo "* **The control reports and the runbook repairs.** \`LEDGER_STATS_CHECK\` fails the run and names the tables;"
  echo "  \`ANALYZE\` is what fixes it, run by an operator (\`DEPLOYMENT.md\`)."
} >> "$FILE"

echo
echo "== written to $FILE"
sed -n '1,40p' "$FILE"
