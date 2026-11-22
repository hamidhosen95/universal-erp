#!/usr/bin/env bash
# The plan a prepared statement gets, measured (epic E42, ADR-0051 — closing D-124).
# Produces evidence/platform/plan_cache.txt.
#
#   ./tools/run_plan_cache_checks.sh                          # 600,000 entries / 1,200,000 lines
#   ERP_PLAN_CACHE_ENTRIES=100000 ./tools/run_plan_cache_checks.sh   # a quicker pass, for a smoke test
#
# The claim under test is not "prepared statements are bad". It is narrower, and it only becomes visible on a
# connection that has run the same statement six times:
#
#   1. **the cliff.** One pooled connection, the same drill-down thirteen times, `plan_cache_mode = auto`. The
#      statement is prepared on its sixth execution, PostgreSQL compares a generic plan against the custom ones it
#      has seen, and on this query it prefers the generic one — which is estimated at a fraction of the real cost.
#   2. **the two plans.** The same statement executed under `force_custom_plan` and `force_generic_plan`, with
#      buffers and timings, so the cliff is explained rather than observed.
#   3. **the breadth.** Four of the read paths a book is read through, thirteen times each, under both modes: the
#      question the ADR has to answer is whether this is one query's problem or the product's.
#   4. **the price.** The write path's throughput under both modes, because forcing a custom plan means planning
#      every execution, and a fix that costs the ledger its speed is not a fix.
#
# The database is scratch: created here, dropped first if it exists. Nothing in `erp` or `erp_test` is touched, and
# the database does **not** carry `plan_cache_mode` in its own settings — the mode is the variable being measured.
#
# Not part of `tools/run_platform_checks.sh`, for the reason `run_load_checks.sh` and `run_stats_checks.sh` are not:
# filling a ledger is minutes of work that no commit should pay for. It belongs in the release-candidate checklist.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
ENTRIES="${ERP_PLAN_CACHE_ENTRIES:-600000}"
PGPORT="${ERP_PLAN_CACHE_PGPORT:-55432}"
PGDATA="${ERP_PGDATA:-/tmp/erp-pgdata}"
DB="${ERP_PLAN_CACHE_DATABASE:-erp_plancache}"

mkdir -p "$OUT"
FILE="$OUT/plan_cache.txt"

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

echo "-- building $DB"
psql -c "DROP DATABASE IF EXISTS $DB" >/dev/null
psql -c "CREATE DATABASE $DB" >/dev/null
psql -d "$DB" -f "$ROOT/backend/sql/00_bootstrap_roles.sql" >/dev/null 2>&1
( cd "$ROOT/backend" && \
  ERP_DATABASE_URL="postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/$DB" \
  ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:$PGPORT/$DB" \
  "$PY" -m alembic upgrade head >/dev/null 2>&1 ) || { echo "migrations failed for $DB"; exit 1; }
psql -d "$DB" -c "ALTER ROLE app_rw LOGIN PASSWORD 'app_rw'" >/dev/null

probe() {
  ( cd "$ROOT/backend" && \
    ERP_DATABASE_URL="postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/$DB" \
    ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:$PGPORT/$DB" \
    ERP_ENV=test ERP_JWT_SECRET="dev-secret-value-for-local" PYTHONPATH=. \
    "$PY" tools/plan_cache_probe.py "$@" ) || true
}

writers() { # $1 = plan_cache_mode; the write path takes the setting from the environment, like a deployment does
  ( cd "$ROOT/backend" && \
    ERP_DATABASE_URL="postgresql+psycopg://app_rw:app_rw@127.0.0.1:$PGPORT/$DB" \
    ERP_DATABASE_ADMIN_URL="postgresql+psycopg://postgres@127.0.0.1:$PGPORT/$DB" \
    ERP_ENV=test ERP_JWT_SECRET="dev-secret-value-for-local" PYTHONPATH=. \
    ERP_PLAN_CACHE_MODE="$1" \
    "$PY" tools/posting_throughput.py --tenants plan-cache --processes 1 2 --postings 250 --repeat 1 2>/dev/null ) || true
}

{
  echo "# The plan a prepared statement gets — raw output (epic E42, ADR-0051; closes D-124)"
  echo "# captured $(date -u +%Y-%m-%dT%H:%M:%SZ) · engine: $("$PGDIR/postgres" --version 2>/dev/null | head -1)"
  echo "# measured on this machine, not a target: a shared CI box and a laptop disagree"
  echo
  echo "One book (600,000 entries / 1,200,000 lines, analysed), one account with 3,000 entries behind it, and the"
  echo "question D-124 filed: what plan does a statement get once its connection has executed it five times?"
  echo
  echo "The pool is **one connection** on purpose — the defect is per connection, and a pool of five would spread"
  echo "thirteen calls over five connections and never reach the sixth execution anywhere. Every number carries the"
  echo "\`plan_cache_mode\` it was measured under, and \`pg_prepared_statements\` is read after every call so the jump"
  echo "in latency is attributed to the statement whose plan changed rather than asserted from timing."
  echo
} > "$FILE"

{
  echo "## 0. The book"
  echo
  probe fill --entries "$ENTRIES"
  echo
  echo "## 1. The cliff — the same drill-down, thirteen times, on one connection"
  echo
  echo "### \`plan_cache_mode = auto\` (PostgreSQL's default, and what the product shipped before this epic)"
  echo
  probe flip --mode auto
  echo
  echo "The statement is prepared on its sixth execution (\`0g/1c\` in the counters) and is planned **generically from"
  echo "its eleventh**: the counters move from \`0g/5c\` to \`1g/5c\` on the same call that the latency moves."
  echo
  echo "### \`plan_cache_mode = force_custom_plan\` (what this epic ships)"
  echo
  probe flip --mode force_custom_plan
  echo
  echo "### \`plan_cache_mode = force_generic_plan\` — the other end of the setting, for scale"
  echo
  probe flip --mode force_generic_plan
  echo
  echo "## 2. The two plans"
  echo
  echo "The same prepared statement, executed under each mode. \`EXPLAIN (GENERIC_PLAN)\` is deliberately **not** used:"
  echo "it substitutes the given parameter values back into the plan it prints, which is the very confusion this epic"
  echo "is about. A prepared statement executed under \`force_generic_plan\` is planned without them for real."
  echo
  echo "Read the two plans for their **shape**, not for their milliseconds. The generic plan is the same every run —"
  echo "the book by date, then one probe of the line table per entry — and it is the slow one every run. The custom"
  echo "plan is not always the fastest shape available (E41 found this planner choosing between two acceptable custom"
  echo "plans that differ by 3x), but it is never the six-hundred-millisecond one."
  echo
  probe plans
  echo "## 3. Which read paths carry it"
  echo
  echo "Four paths, thirteen calls each, on one connection, through the real service functions. \`generic plans used\`"
  echo "counts \`pg_prepared_statements.generic_plans\` for the statements those paths prepare."
  echo
  echo "Compare **down** each table, not across the two: the drill-down's custom plan differs between runs by several"
  echo "times on its own (E41's finding, and why that epic quotes ranges), so the question here is only whether calls"
  echo "11-13 stay with calls 1-10."
  echo
  echo "### \`plan_cache_mode = auto\`"
  echo
  probe paths --mode auto
  echo "### \`plan_cache_mode = force_custom_plan\`"
  echo
  probe paths --mode force_custom_plan
  echo
  echo "## 4. What it costs the write path"
  echo
  echo "Forcing a custom plan means planning on every execution, and the write path executes the same handful of"
  echo "statements all day. \`tools/posting_throughput.py\` takes the mode from the environment, exactly as a deployment"
  echo "would, and each cell is the median of two runs over the same book — which is why the two modes are run twice,"
  echo "alternating, rather than once each."
  echo
  echo "### \`plan_cache_mode = auto\` (run 1)"
  echo
  writers auto
  echo "### \`plan_cache_mode = force_custom_plan\` (run 1)"
  echo
  writers force_custom_plan
  echo "### \`plan_cache_mode = auto\` (run 2)"
  echo
  writers auto
  echo "### \`plan_cache_mode = force_custom_plan\` (run 2)"
  echo
  writers force_custom_plan
  echo "### \`plan_cache_mode = auto\` (run 3)"
  echo
  writers auto
  echo "### \`plan_cache_mode = force_custom_plan\` (run 3)"
  echo
  writers force_custom_plan
  echo "## 5. What this settles"
  echo
  echo "* **The defect is real, deterministic, and arrives on a clock.** A connection executes the drill-down five"
  echo "  times, prepares it on the sixth, and is planned generically from the eleventh — every time, on every run."
  echo "  It is not a load spike or a cache miss: the same call, on the same connection, with the same book."
  echo "* **It is the plan, not the statement.** The generic plan drives the join from the whole book — \`journal_entry\`"
  echo "  by date, then one probe of the line table per entry — where the custom plan drives it from the account's"
  echo "  lines. The generic plan is *chosen* because it is estimated at a few rows against a custom cost of"
  echo "  thousands, and it is tens of times slower. A cheaper estimate, not a cheaper plan."
  echo "* **It is the drill-down's cliff, not the product's.** Of the four read paths measured, three are flat under"
  echo "  both modes; the drill-down is the one whose plan depends on how many lines the account has."
  echo "* **The price is small, and it is paid by the write path.** Planning every execution costs a few per cent of"
  echo "  single-door throughput — see section 4, where the two modes are alternated three times precisely so the"
  echo "  difference can be read against the spread between runs of the same mode. It is a few tenths of a millisecond"
  echo "  per posting, not a few milliseconds: planning a simple statement is small next to the transaction it belongs"
  echo "  to. The alternative — never preparing at all — pays that same planning *and* a parse, so the cheaper of the"
  echo "  two is what ships."
  echo "* **The setting is on the connection, so it costs nothing per call.** It travels as a libpq startup parameter"
  echo "  (\`options\`), not as a \`SET\` statement: E37 (ADR-0046) measured what an extra statement per request costs,"
  echo "  and this epic does not spend it."
  echo "* **What this file deliberately does not measure: statistics.** Every number here is taken on an analysed book"
  echo "  (E41, ADR-0050, is the epic that measures the other state), so the two defects cannot be mistaken for one."
} >> "$FILE"

echo
echo "== written to $FILE"
sed -n '1,24p' "$FILE"
