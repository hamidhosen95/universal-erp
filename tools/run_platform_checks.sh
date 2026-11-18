#!/usr/bin/env bash
# Phase 1 platform verification — epic E01 (tenancy, RLS) and epic E02 (identity,
# authorisation, AI authority, audit). Produces the raw evidence committed under
# evidence/platform/, plus the accounting evidence under evidence/finance/ (epic E04).
# Usage: ./tools/run_platform_checks.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/evidence/platform"
BACKEND="$ROOT/backend"
SMOKE_PORT=8099
SMOKE_URL="http://127.0.0.1:$SMOKE_PORT"
FAIL=0

mkdir -p "$OUT"
money() { printf '%s' "$1"; }

echo "UNIVERSAL ERP — Phase 1 platform verification"
echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "python: $("$PY" -V 2>&1)"
echo "node: $(node -v 2>/dev/null || echo 'not installed')"
echo

FINDIR="$ROOT/evidence/finance"
mkdir -p "$FINDIR"

PROCDIR="$ROOT/evidence/procurement"
mkdir -p "$PROCDIR"

runp() { # same as runf(), but the artefact belongs to the procurement evidence set (epic E08)
  local label="$1" file="$2"; shift 2
  echo "== $label =="
  if "$@" >"$PROCDIR/$file" 2>&1; then
    echo "   PASS -> evidence/procurement/$file"
  else
    echo "   FAIL -> evidence/procurement/$file"; FAIL=1
  fi
}

runf() { # same as run(), but the artefact belongs to the accounting evidence set
  local label="$1" file="$2"; shift 2
  echo "== $label =="
  if "$@" >"$FINDIR/$file" 2>&1; then
    echo "   PASS -> evidence/finance/$file"
  else
    echo "   FAIL -> evidence/finance/$file"; FAIL=1
  fi
}

run() { # run <label> <outfile> <cmd...>
  local label="$1" file="$2"; shift 2
  echo "== $label =="
  if "$@" >"$OUT/$file" 2>&1; then
    echo "   PASS -> evidence/platform/$file"
  else
    echo "   FAIL -> evidence/platform/$file"; FAIL=1
  fi
}

run "static analysis (ruff)"        ruff.txt        "$ROOT/.venv/bin/ruff" check "$BACKEND" --output-format=concise
run "formatting (ruff format)"      ruff_format.txt "$ROOT/.venv/bin/ruff" format --check "$BACKEND"
run "type checking (mypy strict)"   mypy.txt        bash -c "cd '$BACKEND' && '$ROOT/.venv/bin/mypy'"

echo "== tests (unit + API) =="
( cd "$BACKEND" && "$PY" -m pytest -v --no-header -o addopts="" >"$OUT/pytest.txt" 2>&1 )
if [ $? -eq 0 ]; then echo "   PASS -> evidence/platform/pytest.txt"
else echo "   FAIL -> evidence/platform/pytest.txt"; FAIL=1; fi

echo "== tests (AI authority boundary, verbatim) =="
( cd "$BACKEND" && "$PY" -m pytest -v --no-header -o addopts="" \
    tests/unit/test_permissions.py tests/api/test_authorisation.py >"$OUT/ai_authority.txt" 2>&1 )
if [ $? -eq 0 ]; then echo "   PASS -> evidence/platform/ai_authority.txt"
else echo "   FAIL -> evidence/platform/ai_authority.txt"; FAIL=1; fi

if command -v node >/dev/null 2>&1; then
  ( cd "$BACKEND/tests/rls" && { [ -d node_modules ] || npm install --no-audit --no-fund --silent >/dev/null 2>&1; } )
  run "isolation on real PostgreSQL"  rls_isolation.txt  bash -c "cd '$BACKEND/tests/rls' && node rls_isolation.test.mjs"
  run "isolation negative control"    rls_mutation.txt   bash -c "cd '$BACKEND/tests/rls' && node rls_mutation.test.mjs"
  runf "ledger invariants on real PostgreSQL" ledger_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_finance.test.mjs"
  runf "ledger negative controls" ledger_negative_controls.txt bash -c "cd '$BACKEND/tests/rls' && node rls_finance_control.test.mjs"
  runf "reporting invariants on real PostgreSQL" reporting_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_reporting.test.mjs"
  runf "reporting negative controls" reporting_negative_controls.txt bash -c "cd '$BACKEND/tests/rls' && node rls_reporting_control.test.mjs"
  runf "analytics invariants on real PostgreSQL" analytics_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_analytics.test.mjs"
  runf "analytics negative controls" analytics_negative_controls.txt bash -c "cd '$BACKEND/tests/rls' && node rls_analytics_control.test.mjs"
  runf "notes invariants on real PostgreSQL" notes_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_notes.test.mjs"
  runf "notes negative controls" notes_negative_controls.txt bash -c "cd '$BACKEND/tests/rls' && node rls_notes_control.test.mjs"
  runf "receivables invariants on real PostgreSQL" ar_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_ar.test.mjs"
  runf "receivables negative controls" ar_negative_controls.txt bash -c "cd '$BACKEND/tests/rls' && node rls_ar_control.test.mjs"
  runf "payables invariants on real PostgreSQL" ap_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_ap.test.mjs"
  runf "payables negative controls" ap_negative_controls.txt bash -c "cd '$BACKEND/tests/rls' && node rls_ap_control.test.mjs"
  runf "subledger parity, one implementation two sides" subledger_parity.txt bash -c "cd '$BACKEND/tests/rls' && node rls_subledger_parity.test.mjs"
  runf "approval kernel on real PostgreSQL" approval_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_approval.test.mjs"
  runf "approval control, the threshold is the tenant's" approval_control.txt bash -c "cd '$BACKEND/tests/rls' && node rls_approval_control.test.mjs"
  runp "procurement invariants on real PostgreSQL" procurement_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_procurement.test.mjs"
  runp "procurement control, matching is the tenant's" procurement_control.txt bash -c "cd '$BACKEND/tests/rls' && node rls_procurement_control.test.mjs"
  runp "GR/IR accrual invariants on real PostgreSQL" grir_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_grir.test.mjs"
  runp "GR/IR accrual control, each guard load-bearing" grir_control.txt bash -c "cd '$BACKEND/tests/rls' && node rls_grir_control.test.mjs"
  runp "scheduler invariants on real PostgreSQL" jobs_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_jobs.test.mjs"
  runp "scheduler control, every guard load-bearing" jobs_control.txt bash -c "cd '$BACKEND/tests/rls' && node rls_jobs_control.test.mjs"
  run "notification invariants on real PostgreSQL" notification_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_notifications.test.mjs"
  run "notification control, every guard load-bearing" notification_control.txt bash -c "cd '$BACKEND/tests/rls' && node rls_notifications_control.test.mjs"
  run "supervision invariants on real PostgreSQL" supervision_invariants.txt bash -c "cd '$BACKEND/tests/rls' && node rls_supervision.test.mjs"
  run "supervision control, every guard load-bearing" supervision_control.txt bash -c "cd '$BACKEND/tests/rls' && node rls_supervision_control.test.mjs"
else
  echo "== isolation evidence =="; echo "   SKIP — node not installed"
fi

runf "accounting tests (unit + API)" pytest_accounting.txt bash -c "cd '$BACKEND' && '$PY' -m pytest -v --no-header -o addopts=\"\" tests/unit/test_finance_contracts.py tests/unit/test_statement_maths.py tests/unit/test_analytics_maths.py tests/unit/test_notes_maths.py tests/unit/test_ar_maths.py tests/unit/test_ap_maths.py tests/unit/test_approval_maths.py tests/api/test_finance_authorisation.py tests/api/test_finance_reporting_authorisation.py tests/api/test_ar_authorisation.py tests/api/test_ap_authorisation.py tests/unit/test_trace_checks.py tests/api/test_trace_api.py tests/unit/test_schema_model_drift.py tests/unit/test_package_checks.py tests/unit/test_clock.py tests/unit/test_aging_as_of_maths.py tests/api/test_aging_as_of_route.py tests/unit/test_close_steps.py"

runp "procurement and GR/IR tests (contracts, orders, receipts, matching, accrual, write-off, restore, API)" pytest_procurement.txt bash -c "cd '$BACKEND' && '$PY' -m pytest -v --no-header -o addopts=\"\" tests/unit/test_procurement_maths.py tests/unit/test_procurement_api.py tests/unit/test_grir_maths.py tests/unit/test_grir_api.py tests/integration/test_procurement_orders.py tests/integration/test_procurement_receipts.py tests/integration/test_procurement_matching.py tests/integration/test_grir_accrual.py tests/integration/test_grir_reconciliation.py tests/integration/test_grir_write_off.py tests/integration/test_p2p_flow.py"

echo "== live API smoke test =="
(
  cd "$BACKEND"
  ERP_ENV=test ERP_PLATFORM_ADMIN_KEY=ci-smoke-key-1234 ERP_JWT_SECRET=ci-smoke-secret-value \
    "$ROOT/.venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port "$SMOKE_PORT" \
    --log-level warning >/tmp/erp_smoke_server.log 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 40); do
    curl -fsS "$SMOKE_URL/health" >/dev/null 2>&1 && break
    sleep 0.25
  done
  {
    echo "## GET /health"
    curl -s -i "$SMOKE_URL/health"
    echo; echo "## GET /health/ready  (no database in this environment)"
    curl -s -i "$SMOKE_URL/health/ready"
    echo; echo "## GET /api/v1/tenancy/settings  (no token)"
    curl -s -i "$SMOKE_URL/api/v1/tenancy/settings" -H 'X-Correlation-Id: smoke-001'
    echo; echo "## GET /api/v1/tenancy/settings  (forged token)"
    curl -s -i "$SMOKE_URL/api/v1/tenancy/settings" -H 'Authorization: Bearer not.a.jwt'
    echo; echo "## POST /api/v1/platform/tenants  (no operator key)"
    curl -s -i -X POST "$SMOKE_URL/api/v1/platform/tenants" -H 'Content-Type: application/json' \
      -d '{"slug":"acme-trading","name":"Acme Trading","region":"bd-dhaka-1","created_by":"0192f0aa-0000-7000-8000-000000000001"}'
    echo; echo "## POST /auth/login  (invalid payload -> problem+json validation document)"
    curl -s -i -X POST "$SMOKE_URL/api/v1/auth/login" -H 'Content-Type: application/json' \
      -d '{"tenant_slug":"acme-trading","email":"not-an-email","password":"x"}'
    echo; echo "## route inventory (from /openapi.json)"
    curl -s "$SMOKE_URL/openapi.json" | "$PY" -c \
      "import json,sys; d=json.load(sys.stdin); [print(m.upper(), p) for p,v in sorted(d['paths'].items()) for m in v]"
  } >"$OUT/api_smoke.txt" 2>&1
  kill "$SERVER_PID" 2>/dev/null
  wait "$SERVER_PID" 2>/dev/null
)
if grep -q "AUTH-MISSING" "$OUT/api_smoke.txt" && grep -q "VALIDATION-FAILED" "$OUT/api_smoke.txt"; then
  echo "   PASS -> evidence/platform/api_smoke.txt"
else
  echo "   FAIL -> evidence/platform/api_smoke.txt"; FAIL=1
fi

echo
if [ "$FAIL" -eq 0 ]; then echo "RESULT: PASS — all platform checks green"
else echo "RESULT: FAIL — see evidence/platform/"; fi
exit "$FAIL"
