#!/usr/bin/env bash
# What the process says it is carrying, measured — epic E43, ADR-0052 (closing D-117 and D-118).
# Produces evidence/platform/capacity_gauge.txt.
#
#   ./tools/run_gauge_checks.sh
#   ERP_GAUGE_ROUNDS=2 ERP_GAUGE_ENTRIES=5000 ./tools/run_gauge_checks.sh   # a quicker pass
#
# Until E43 the API could be asked what it *would* take on (E35's `/health/capacity` reported the limits) and never what
# it *was* taking. Sizing had to be done from outside: `pg_stat_activity` for the connections and a stopwatch for the
# waits. This script measures the inside view against the outside one, in three shapes:
#
#   1. **at rest** — the whole snapshot, so a reader can see what the block contains before watching it move;
#   2. **two observers, one cell** — a load cell at 8 and at 32 clients, sampled simultaneously from inside
#      (`/health/capacity`) and from outside (`pg_stat_activity`): the peaks must agree, or the gauge is decoration;
#   3. **three queues at once** — a two-connection pool under 48 clients, where the handler ceiling (40 threads busy),
#      the thread queue (requests waiting for one) and the pool ceiling (2 checked out) are visible in one sample.
#      That combination is what E35 had to infer; it is the reason D-117 was filed.
#   4. **the budget** — a configuration whose pools cannot fit `max_connections` refuses to boot, and says which
#      numbers made it impossible (D-118). The processes that *do* fit report their arithmetic.
#
# The gauge polls the API it is measuring, so it counts itself: an idle process reports one request in flight, and a
# cell reports one more than it sent. The script says so in the header rather than subtracting a correction nobody can
# check later.
#
# Not part of `tools/run_platform_checks.sh`: it boots servers, fills a book and takes about a minute.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform/capacity_gauge.txt"
ENTRIES="${ERP_GAUGE_ENTRIES:-20000}"
ROUNDS="${ERP_GAUGE_ROUNDS:-6}"
PORT="${ERP_GAUGE_PORT:-8781}"
SAT_PORT="${ERP_GAUGE_SAT_PORT:-8782}"
JWT="${ERP_JWT_SECRET:-gauge-secret-value}"
POOL_TIMEOUT="${ERP_GAUGE_POOL_TIMEOUT:-10}"

APP_DSN="${ERP_DATABASE_URL:-postgresql+psycopg://app_rw:app_rw@127.0.0.1:55432/erp}"
ADMIN_DSN="${ERP_DATABASE_ADMIN_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/erp}"

mkdir -p "$(dirname "$OUT")"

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
psql() { "$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAX "$@"; }

SERVER_PID=""
stop_server() {
  if [ -n "$SERVER_PID" ]; then
    kill "$SERVER_PID" 2>/dev/null
    wait "$SERVER_PID" 2>/dev/null
    SERVER_PID=""
  fi
  # `--workers` children outlive the parent; a stray API would be counted by the outside watcher in the next section.
  pkill -f "uvicorn app.main:app --host 127.0.0.1 --port $1" 2>/dev/null
}
trap 'stop_server "$PORT"; stop_server "$SAT_PORT"' EXIT

start_server() { # start_server <port> <pool> <overflow> <handlers> <workers> <budget_check> [timeout]
  local port="$1" pool="$2" overflow="$3" handlers="$4" workers="$5" budget="$6" timeout="${7:-$POOL_TIMEOUT}"
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_DB_POOL_SIZE="$pool" ERP_DB_MAX_OVERFLOW="$overflow" ERP_DB_POOL_TIMEOUT="$timeout" \
    ERP_HANDLER_THREADS="$handlers" ERP_WORKER_PROCESSES="$workers" ERP_DB_BUDGET_CHECK="$budget" \
    "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" \
    --workers "$workers" --log-level warning >"/tmp/erp-gauge-$port.log" 2>&1 &
  SERVER_PID=$!
  cd "$ROOT" || exit 1
  for _ in $(seq 1 160); do
    curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && return 0
    kill -0 "$SERVER_PID" 2>/dev/null || break
    sleep 0.25
  done
  return 1
}

probe() { # probe <port> <concurrency> <rounds> <scenario>
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_ENV=test "$PY" tools/gauge_probe.py --base-url "http://127.0.0.1:$1" \
    --concurrency "$2" --rounds "$3" --entries "$ENTRIES" --scenario "$4" --quiet
  local rc=$?
  cd "$ROOT" || exit 1
  return $rc
}

capacity() { curl -fsS "http://127.0.0.1:$1/health/capacity" | "$PY" -m json.tool; }

{
  echo "# What the process is carrying — raw output (epic E43, ADR-0052; closes D-117 and D-118)"
  echo "# captured $(date -u '+%Y-%m-%dT%H:%M:%SZ') · engine: $("$PGDIR/psql" -h /tmp -p "$PGPORT" -U postgres -qtAc 'select version()' | cut -d, -f1)"
  echo "# measured on this machine, not a target: one box, one PostgreSQL, $ROUNDS requests per client per cell"
  echo
  echo "Two observers sample the same cell: **inside** is \`GET /health/capacity\` (E43's \`load\` block), **outside** is"
  echo "\`pg_stat_activity\` counting the API's own connections — the only view that existed before this epic. The gauge"
  echo "polls the API it measures, so it counts itself: an idle process reports **one** request in flight."
  echo
  echo "The server's own limits: $(psql -c "SELECT current_setting('max_connections') || ' max_connections, ' || current_setting('superuser_reserved_connections') || ' superuser_reserved'" 2>/dev/null)"
  echo
} > "$OUT"

{
  echo "## 1. At rest — the whole snapshot"
  echo
  if ! start_server "$PORT" 5 5 0 1 true; then
    echo "the API did not start; see /tmp/erp-gauge-$PORT.log"
  else
    echo "# ERP_DB_POOL_SIZE=5 ERP_DB_MAX_OVERFLOW=5 ERP_WORKER_PROCESSES=1, no load"
    echo
    capacity "$PORT"
    echo
    echo "## 2. Two observers, one cell — does the gauge agree with the server?"
    echo
    echo "# default pool 5 + 5, anyio's 40 handlers, drill-down at 8 and 32 clients"
    echo
    echo "| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting | pool checked out | server connections | gauge samples | statuses |"
    echo "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"
    probe "$PORT" 8 "$ROUNDS" "GET drill-down (year)"
    probe "$PORT" 32 "$ROUNDS" "GET drill-down (year)"
    echo
    echo "\`pool checked out\` plateauing at the pool's own ceiling while thirty-two clients are in flight is E33's"
    echo "ceiling, read from inside the process for the first time. \`threads busy\` above \`pool checked out\` is the"
    echo "queue between the two: requests holding a handler thread and waiting for a connection."
    echo
    stop_server "$PORT"
  fi
  echo "## 3. Three queues at once — the state E35 could only infer"
  echo
  echo "# ERP_DB_POOL_SIZE=2 ERP_DB_MAX_OVERFLOW=0 ERP_DB_POOL_TIMEOUT=1, 48 clients"
  echo
  if ! start_server "$SAT_PORT" 2 0 0 1 true 1; then
    echo "the API did not start; see /tmp/erp-gauge-$SAT_PORT.log"
  else
    echo "| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting | pool checked out | server connections | gauge samples | statuses |"
    echo "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"
    probe "$SAT_PORT" 48 3 "GET drill-down (year)"
    echo
    echo "\`threads busy\` at the limiter's limit, \`threads waiting\` above zero and \`pool checked out\` pinned at the"
    echo "pool's own size: the handler ceiling, the thread queue and the connection ceiling in one sample. Before E43"
    echo "the API could not report any of the three."
    echo
    stop_server "$SAT_PORT"
  fi
  echo "## 4. The connection budget — a configuration that cannot fit refuses to boot"
  echo
  echo "# ERP_DB_POOL_SIZE=40 ERP_DB_MAX_OVERFLOW=40 ERP_WORKER_PROCESSES=16 against the server's own numbers:"
  echo "# $(psql -c "SELECT current_setting('max_connections') || ' max_connections - ' || current_setting('superuser_reserved_connections') || ' superuser-reserved'" 2>/dev/null) available"
  echo
  if start_server "$PORT" 40 40 0 16 true; then
    echo "UNEXPECTED: the API started over budget"
    stop_server "$PORT"
  else
    echo '```'
    grep -h "PLATFORM-DB-BUDGET" "/tmp/erp-gauge-$PORT.log" | head -1
    echo '```'
    echo
    echo "(printed once per worker process — every one of the 16 refused; the line above is the first)"
  fi
  echo
  echo "### what fits on the same server"
  echo
  echo "| worker processes | connections per worker | total needed | available | operators' reserve | fits |"
  echo "|---:|---:|---:|---:|---:|---|"
  cd "$ROOT/backend" || exit 1
  PYTHONPATH=. ERP_DATABASE_URL="$APP_DSN" ERP_DATABASE_ADMIN_URL="$ADMIN_DSN" ERP_JWT_SECRET="$JWT" \
    ERP_ENV=test "$PY" - <<'PY'
from app.platform.capacity import connection_budget, server_limits
from app.platform.db.engine import dispose_engines, init_engines
from app.platform.config import Settings

init_engines()  # the servers' own numbers, read the way the application reads them
max_connections, reserved = server_limits()  # the same read the refusal above made
rows = []
for workers in (1, 2, 4, 8):
    budget = connection_budget(
        Settings(worker_processes=workers), max_connections=max_connections, superuser_reserved=reserved
    )
    rows.append(budget)
    print(
        f"| {workers} | {budget['per_worker']} | {budget['needed']} | {budget['available']} | "
        f"{budget['operator_reserve']} | {'yes' if budget['fits'] else 'no'} |"
    )

# The prose is derived from the rows above, so it cannot drift from the table it describes.
fitting = [r for r in rows if r["fits"]]
over = [r for r in rows if not r["fits"]]
first = rows[0]
default = Settings()
parts = [
    f"the default ({first['worker_processes']} worker, {default.db_pool_size} + {default.db_max_overflow} per engine)"
    f" needs {first['needed']} of {first['available']}"
]
for row in fitting[1:]:
    parts.append(f"{row['worker_processes']} workers need {row['needed']}")
if over:
    parts.append(
        f"{over[0]['worker_processes']} workers need {over[0]['needed']}, which does not fit"
    )
print()
print("On this server: " + "; ".join(parts) + ".")
dispose_engines()
PY
  cd "$ROOT" || exit 1
  echo
  echo "The sentence above the table is this server's arithmetic, not a rule: the last row is the first worker count"
  echo "that does not fit, and until this epic it would have started, answered healthy, and exhausted the server under"
  echo "enough load."
  echo
  echo "## 5. What this settles"
  echo
  echo "* **The process can answer what it is carrying.** Requests in flight, handler threads busy and waiting, and its"
  echo "  own pool's checked-out count are in one response, and the pool's number agrees with the server's count of the"
  echo "  connections it lent out."
  echo "* **The two queues are now visible at the same time.** E35 chose 'add processes' over 'cut the handlers' from"
  echo "  outside observation; section 3 shows both queues in a single sample, which is the feedback signal D-117 said"
  echo "  was missing."
  echo "* **A budget that cannot fit is refused, not discovered later.** The refusal names the workers, the connections"
  echo "  per worker, the operator reserve and the server's own number, so the reader can check the arithmetic that"
  echo "  stopped them."
  echo "* **The budget check trusts a declared number, and says so.** A process cannot see uvicorn's \`--workers\`"
  echo "  flag; it knows how many workers the deployment *said* it runs (\`ERP_WORKER_PROCESSES\`). A start that passes"
  echo "  \`--workers 4\` while declaring one worker is four times over budget and looks fine — which is why the setting"
  echo "  and the flag are written side by side in \`DEPLOYMENT.md\`, and why the refusal names the setting."
  echo "* **What this file does not claim:** that the gauge is free (it is one response, no statement of its own — the"
  echo "  budget is read once at startup and the pool is read rather than asked), or that the numbers are a target — they"
  echo "  are this box on this day."
} >> "$OUT"
