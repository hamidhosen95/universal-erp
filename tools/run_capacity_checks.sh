#!/usr/bin/env bash
# Capacity: the connections, the handler threads in front of them, and the queue between (epic E35, ADR-0044).
#
# E33 measured the API through HTTP and found two numbers nobody had chosen: a pool of ten connections (E30's default)
# and anyio's forty worker threads — four handlers per connection. This script boots the real API five ways and records
# what a client sees in each: the medians, the tail, the throughput, the 503s, and the database's own count of the
# connections it actually held. `GET /health/capacity` is captured for every configuration, so a claim about what a
# process was told to do is checked against the process.
#
# **Every cell is measured as N independent repeats** (epic E47, ADR-0056; closing D-116). The cell reports the
# median across the repeats and the **observed range** beside it, and `tools/capacity_interval.py` decides which
# differences those ranges separate — a rule that needs no assumption about the distribution. The verdict is written
# to evidence/platform/capacity_interval.txt.
#
#   ./tools/run_capacity_checks.sh
#   ERP_CAP_REPEATS=7 ERP_CAP_ENTRIES=120000 ./tools/run_capacity_checks.sh
#
# Not in `run_platform_checks.sh`: it fills a book and takes about four minutes.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
ENTRIES="${ERP_CAP_ENTRIES:-300000}"
ROUNDS="${ERP_CAP_ROUNDS:-2}"
REPEATS="${ERP_CAP_REPEATS:-5}"
PORT="${ERP_CAP_PORT:-8767}"
JWT="${ERP_JWT_SECRET:-api-load-secret-value}"
CELLS="$(mktemp -d)/cells"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"

mkdir -p "$(dirname "$OUT")"
mkdir -p "$CELLS"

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

SERVER_PID=""
stop_server() {
  if [ -n "$SERVER_PID" ]; then
    kill "$SERVER_PID" 2>/dev/null
    wait "$SERVER_PID" 2>/dev/null
    SERVER_PID=""
  fi
}
trap stop_server EXIT

start_server() { # start_server <workers>
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_DB_POOL_SIZE="$ERP_DB_POOL_SIZE" ERP_DB_MAX_OVERFLOW="$ERP_DB_MAX_OVERFLOW" \
    ERP_DB_POOL_TIMEOUT="$ERP_DB_POOL_TIMEOUT" ERP_HANDLER_THREADS="$ERP_HANDLER_THREADS" \
    "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" \
    --workers "${1:-1}" --log-level warning >/tmp/erp-capacity-api.log 2>&1 &
  SERVER_PID=$!
  cd "$ROOT" || exit 1
  for _ in $(seq 1 160); do
    curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && return 0
    kill -0 "$SERVER_PID" 2>/dev/null || break
    sleep 0.25
  done
  echo "the API did not start; see /tmp/erp-capacity-api.log"
  tail -20 /tmp/erp-capacity-api.log 2>/dev/null
  return 1
}

instrument() { # instrument <label> <config> <scenarios> <concurrency> <json-out>
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_DB_POOL_SIZE="$ERP_DB_POOL_SIZE" ERP_DB_MAX_OVERFLOW="$ERP_DB_MAX_OVERFLOW" \
    ERP_DB_POOL_TIMEOUT="$ERP_DB_POOL_TIMEOUT" ERP_HANDLER_THREADS="$ERP_HANDLER_THREADS" \
    "$PY" tools/load_api.py --base-url "http://127.0.0.1:$PORT" --entries "$ENTRIES" --rounds "$ROUNDS" \
    --repeats "$REPEATS" --scenarios "$3" --concurrency "$4" --quiet \
    --label "$1" --config "$2" --json-out "$5"
  local rc=$?
  cd "$ROOT" || exit 1
  return $rc
}

section() { # section <label> <title> <pool> <overflow> <handlers> <workers> <config>
  local label="$1" title="$2" pool="$3" overflow="$4" handlers="$5" workers="$6" config="$7"
  echo
  echo "## $label. $title"
  echo "# ERP_DB_POOL_SIZE=$pool ERP_DB_MAX_OVERFLOW=$overflow ERP_HANDLER_THREADS=$handlers uvicorn --workers $workers"
  export ERP_DB_POOL_SIZE="$pool" ERP_DB_MAX_OVERFLOW="$overflow" ERP_HANDLER_THREADS="$handlers"
  export ERP_DB_POOL_TIMEOUT=10
  start_server "$workers" || return 1
  echo "# GET /health/capacity -> $(curl -fsS "http://127.0.0.1:$PORT/health/capacity")"
  echo
  instrument "$label" "$config" trial,drilldown 8 "$CELLS/cells-$label-a.json" || return 1
  instrument "$label" "$config" trial 32 "$CELLS/cells-$label-b.json" || return 1
  stop_server
}

{
  echo "# Capacity: connections, handler threads, and the queue between them — raw output (epic E35, ADR-0044;"
  echo "# epic E47, ADR-0056: every cell is $REPEATS independent repeats, with the observed range beside the median)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h 127.0.0.1 -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# reproduce: ERP_CAP_ENTRIES=$ENTRIES ERP_CAP_ROUNDS=$ROUNDS ERP_CAP_REPEATS=$REPEATS ./tools/run_capacity_checks.sh"
  echo "# measured on this machine, not a target: one 2 vCPU box, one PostgreSQL, $ROUNDS requests per client per cell, $REPEATS repeats per cell"
  echo "# every cell samples pg_stat_activity while it runs: the peak connection count is the ceiling, measured"
  echo "# a cell's number is the MEDIAN across its repeats; the range beside it is the spread the measurement produced"

  section "A" "today's default: pool 5 + 5, anyio's 40 handlers" 5 5 0 1 "pool 5 + 5, 40 handlers, 1 worker" || exit 1
  section "B" "handlers matched to connections: pool 5 + 5, 10 handlers" 5 5 10 1 "pool 5 + 5, 10 handlers, 1 worker" || exit 1
  section "C" "a wider pool: 10 + 10, anyio's 40 handlers" 10 10 0 1 "pool 10 + 10, 40 handlers, 1 worker" || exit 1
  section "D" "matched and wider: 10 + 10, 20 handlers" 10 10 20 1 "pool 10 + 10, 20 handlers, 1 worker" || exit 1
  section "E" "two worker processes: pool 5 + 5 each, anyio's 40 handlers" 5 5 0 2 "pool 5 + 5, 40 handlers, 2 workers" || exit 1
} >"$OUT/capacity.txt" 2>&1

if ! grep -q "GET trial balance" "$OUT/capacity.txt"; then
  echo "RESULT: FAIL -> $OUT/capacity.txt"
  tail -20 "$OUT/capacity.txt"
  exit 1
fi

# The verdict: which differences the observed ranges separate, and which they do not (D-116).
"$PY" - "$CELLS" "$CELLS/all.json" <<'PYCODE'
import json, pathlib, sys
cells_dir, out_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
merged = []
for path in sorted(cells_dir.glob("cells-*.json")):
    merged.extend(json.loads(path.read_text(encoding="utf-8")))
out_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
print(f"{len(merged)} cells merged")
PYCODE

(
  cd "$ROOT/backend" &&
    PYTHONPATH=. "$PY" tools/capacity_interval.py --cells "$CELLS/all.json" \
      --title "The capacity matrix, with its interval"
) >"$OUT/capacity_interval.txt" 2>&1

if ! grep -q "comparisons separated" "$OUT/capacity_interval.txt"; then
  echo "RESULT: FAIL -> $OUT/capacity_interval.txt"
  tail -20 "$OUT/capacity_interval.txt"
  exit 1
fi

echo "RESULT: PASS -> $OUT/capacity.txt (+ $OUT/capacity_interval.txt)"
grep "RESULT:" "$OUT/capacity_interval.txt"
