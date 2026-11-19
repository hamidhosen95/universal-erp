# EPIC E37 — One transaction per service call, not one per request

**Status: delivered.** Decision: `ADR-0046-one-transaction-per-service-call.md`. Experiment:
`backend/tools/request_session_probe.py`, wrapped by `tools/run_session_probe.sh`; reading:
`evidence/platform/request_sessions.txt`. Budget: `backend/tests/integration/test_request_budget.py`.
**Closes D-119 and D-120.** Branch `arena/d36fa0a0-universal-erp`, cut from `02fb244`.

## 1. Why this epic existed

E36 removed three of the four reads that sat in the session every request opens to find out who its token belongs to.
What it could not remove is the **second session**: the route's service opens its own, sets the tenant context again, and
commits work that was only read. ADR-0045 refused to merge the two — services own their commit boundary, and the approval
kernel and the ledger depend on where a transaction ends — and filed **D-119** rather than leave the refusal implicit.

A refusal without a number is the thing this programme keeps refusing to do. So: measure it, and either take it or close
it.

## 2. What was measured

The real application, in-process, over the real 300,000-entry book, in two configurations — `per-service` (what ships)
and `shared` (one session per request, joined by every `tenant_session`, committed when the response is ready). Two runs,
twelve calls per route.

| route | per-service: statements / set_config / commits / ms | shared: statements / set_config / commits / ms |
|---|---|---|
| `GET /tenancy/settings` | 4 / 2 / 2 / 5.46 – 5.79 | 3 / 1 / 1 / 5.21 – 5.36 |
| a route calling two services | 6 / 3 / 3 / 6.20 – 6.68 | 4 / 1 / 1 / 5.16 – 5.70 |
| `GET /finance/trial-balance` | 4 / 2 / 2 / 7.25 – 7.70 | 3 / 1 / 1 / 6.87 – 7.64 |
| `GET /finance/accounts/1001/ledger` | 6 / 2 / 2 / 48.1 – 52.9 | 5 / 1 / 1 / 45.8 – 49.5 |

The statements are exact: `set_config` appears exactly once per transaction, so a request costs `2 × its transactions`,
and sharing removes **one statement, one `set_config` and one commit per service call**. The time is much less
impressive: **0.25–0.43 ms** on a single-service read, about **1 ms** where a route calls two services, and nothing
measurable on the drill-down, where the query dominates.

## 3. What it would have cost

Three probes, one per meaning, run in both configurations:

| probe | per-service (today) | shared |
|---|---|---|
| two writes in one request | 200, both present, two commits | 200, both present, **one** commit |
| a write, then the request fails (4xx) | 422, the write survives | 422, the write survives |
| a write, then a failure the route catches, 200 | 200, the write survives | **200, the write is gone** |

The last row is silent data loss: under a shared session, a service that rolls back after a refused write rolls back
everything the request did before it, and the route still answers 200. The middle row disposes of the argument that
sharing would make requests atomic — it does not, because nothing decides what a 4xx means for a write that preceded it.
Today's behaviour (a write survives a later failure in the same request) is what every route here is written against.

## 4. The decision

**Keep one transaction per service call.** 5 % of a short read does not buy a change of meaning, and the meaning that
changes is the one the product's write paths rely on. D-119 is **closed as decided**, not deferred — with the condition
that would reopen it: if request latency ever becomes dominated by platform work at scale (the E33 load run says it is
not: the platform is ~11 ms of a 251 ms p95 that is waiting for a connection), or if the product decides it wants
request-level atomicity as a *feature*, which is a different epic with an error contract.

## 5. What the epic leaves behind

- **The experiment, kept.** `tools/request_session_probe.py` installs the shared-session configuration by rebinding
  `tenant_session` in the modules that imported it by name — the one artefact of prototyping; a real implementation would
  edit that function. Running it again is one command, so this decision can be re-measured instead of re-argued.
- **The budget, as a test.** `tests/integration/test_request_budget.py` (3 tests, live PostgreSQL) drives the real app
  and asserts, per request: four statements and two transactions for an authenticated read, and the invariant behind the
  count — `set_config == commits` and `statements == 2 × commits`. A route that quietly grows a session now fails a test.
  This closes **D-120**.
- **A design rule where a runtime tweak used to be**: a request's cost is its number of service calls, so the way to make
  a route cheaper is to ask the database once.

## 6. What the gate says

```text
pytest tests/ with ERP_TEST_DATABASE_* (PostgreSQL 16.2) →  1248 passed (was 1245)
pytest tests/ without them (the gate's configuration)    →  704 passed, 544 skipped (was 704 / 541)
bash tools/run_platform_checks.sh                        →  PASS — all platform checks green
tools/run_session_probe.sh                               →  PASS — 2 runs, tables above
route inventory (api_smoke.txt)                          →  141 (unchanged)
ruff / ruff format / mypy --strict                       →  clean
```

No production code changed. No migration. No route added: the probes live in the experiment, registered on a copy of the
application created inside the tool, never on `app.main`.

## 7. Defects

| ID | Defect | Status |
|---|---|---|
| **D-119** | (E36) **The request opens two sessions** — one to resolve the token's subject, one for the route's service, each paying its own `set_config` and its own commit. | **Closed, decided** (ADR-0046): merging them saves 0.25–0.43 ms on a read and costs the meaning of a partial write. Measured in `evidence/platform/request_sessions.txt`, re-runnable with `tools/run_session_probe.sh` |
| **D-120** | (E36) **Nothing bounds the statements a route may run**, so every performance claim rested on remembering to run an instrument. | **Closed**: `test_request_budget.py` asserts the per-request statement and transaction budget against a live database, and the `set_config == commits` invariant behind it |
| **D-121** | (E36) Two API tests assert a `500 INTERNAL` "because there is no database" and answer 200 against a live `ERP_DATABASE_URL`; the suite therefore has two configurations and only one of them is green with the DSN exported. | **Open, Low** — unchanged this epic; found again while running the suite both ways (both configurations pass, but for different reasons) |

## 8. What is next

Closed: **D-119**, **D-120**. Still open and unchanged: the owner decisions (**D-93**, **ORG-01**/E07-8 with D-62, the
numbering trade-off), **D-107**, **D-110**, **D-113**–**D-118**, **D-121**, D-66's `/health/scheduler` half, **D-73**,
**D-94**–**D-105**, the approval kernel, a measurable balance sheet (`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.
