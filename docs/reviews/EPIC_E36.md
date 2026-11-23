# EPIC E36 — One statement for who you are

**Status: delivered.** Decision: `ADR-0045-one-statement-for-who-you-are.md`. Instrument:
`tools/run_cost_checks.sh` (`backend/tools/request_cost.py`, written in E34). Readings:
`evidence/platform/request_cost.txt` (after) and `evidence/platform/request_cost_before_e36.txt` (before).
**Narrows D-111; files D-119.** Branch `arena/95d0318d-universal-erp`, cut from `089f161`.

## 1. Why this epic existed

Every authenticated request begins by asking the database who the token's subject is *now* — deliberately, because a
role removed a minute ago must stop working on the next request, not when the token expires. E33 measured that
beginning and found it cost more than the report it guards; E34 counted it, and left the fix alone because it "changes
the shape of every route".

It does not. It changes the shape of **one function** that every route calls:

| | statements | p50 |
|---|---:|---:|
| `principal_from_token`, before this epic | **4** | 2.8 ms |
| `fin.trial_balance` (the entire report) | 2 | 2.9 ms |

Four statements: `SELECT set_config` for the tenant context, the tenant row, the app user, and roles joined to
permissions. Three of those are reads the request then discards — the tenant row existed to check `status`, the user row
to check `status` and read five columns.

## 2. What changed

One query resolves the tenant, the user, the roles and the permissions, aggregating in SQL:

```sql
SELECT t.status, u.id, u.email, u.status, u.actor_type, u.must_change_password,
       COALESCE(array_agg(DISTINCT r.code) FILTER (WHERE r.code IS NOT NULL), '{}'),
       COALESCE(array_agg(DISTINCT rp.permission_code) FILTER (WHERE rp.permission_code IS NOT NULL), '{}')
  FROM platform.tenant t
  LEFT JOIN platform.app_user u ON u.tenant_id = t.id AND u.id = :user_id
  LEFT JOIN platform.user_role ur ON ur.user_id = u.id
  LEFT JOIN platform.role r ON r.id = ur.role_id
  LEFT JOIN platform.role_permission rp ON rp.role_id = r.id
 WHERE t.id = :tenant_id
 GROUP BY t.status, u.id, u.email, u.status, u.actor_type, u.must_change_password
```

`principal_from_token` is now two statements — `set_config` and that query — and **the tenant context stays**: it is
what makes the query run *through* RLS rather than around it. A `LEFT JOIN` from the tenant keeps the three refusals
distinguishable (`TENANT_UNKNOWN`, `TENANT_NOT_ACTIVE`, `AUTH_TOKEN_INVALID`), and the roles and permissions are still
the tables', never the claims'.

No route, service, permission or schema changed. The login path keeps its own two statements, because it needs the
password hash that the request path must never load.

## 3. The measurement

Same book (300,000 entries), same 2 vCPU box, one uvicorn, three runs each side.

| | statements | p50 | `GET /tenancy/settings` | `GET /finance/trial-balance` |
|---|---:|---:|---:|---:|
| **before** (main @ `089f161`) | 4 | 2.72 – 2.83 ms | 6.9 – 7.1 ms | 8.8 – 9.3 ms |
| **after** | **2** | **1.33 – 1.90 ms** | 5.5 – 5.9 ms | 7.0 – 7.6 ms |

`EXPLAIN (ANALYZE)` on the new statement: **0.49 ms** server-side, index scans on `tenant_pkey`,
`app_user_email_uniq` and the three join keys, 49 heap fetches for the 49 catalogue permissions. The rest of the 1.7 ms
is the round trip and the session — which is the point: there is now one of them instead of three.

## 4. What the tests hold

`tests/integration/test_principal_resolution.py` (**11**, live PostgreSQL):

* **the count** — `principal_from_token` issues exactly **two** statements, counted at the engine through
  `before_cursor_execute`, with the first being `set_config` and the second carrying `platform.role_permission`; a future
  edit that re-adds a round trip fails the suite, not the next stopwatch;
* **the equivalence** — the same principal the three-read version produced, against a reference implementation kept in
  the test, for a user with two roles (`ADMIN`, `MEMBER`, sorted, with their permissions unioned);
* **the edges** — no roles at all; a custom role with no permissions still contributes its name; `must_change_password`
  survives;
* **the refusals** — a suspended user (`AUTH_TOKEN_INVALID`), a suspended tenant (`TENANT_NOT_ACTIVE`), an unknown
  tenant (`TENANT_UNKNOWN`), and a user of tenant A presented under tenant B (`AUTH_TOKEN_INVALID`, decided by RLS and
  not by the query text);
* **the claims are not the answer** — a token claiming `OWNER` with all 49 permissions resolves to a principal holding
  none, because the tables say so;
* **no shortcut around RLS** — a session without tenant context sees no rows, asserted beside the resolution.

## 5. What the gate says

```text
pytest tests/ with ERP_TEST_DATABASE_* (PostgreSQL 16.2) →  1245 passed (was 1234)
pytest tests/ without them (the gate's own configuration) →  704 passed, 541 skipped (was 704 / 530)
bash tools/run_platform_checks.sh                         →  RESULT: PASS — all platform checks green (36/36)
tools/run_cost_checks.sh                                  →  PASS — 2 statements, 1.33–1.90 ms
route inventory (api_smoke.txt)                           →  141 (unchanged)
```

The two configurations are both green and they are not interchangeable, which is **D-121**: two API tests assert a
`500 INTERNAL` on the grounds that "there is no database here", and answer 200 when `ERP_DATABASE_URL` points at a live
installation. Nothing in this epic caused it — it was found by running the gate *with* the DSNs exported, and it is
filed rather than papered over.

**Closed in E46** (ADR-0055): both tests now substitute the service they need and assert the **route's** answer — 200,
with the service asked — so the suite has one configuration instead of two, and CI runs it with and without a database
so the class of test cannot come back unnoticed.

## 6. Defects

| ID | Defect | Status |
|---|---|---|
| **D-111** | (E33) **Every authenticated request costs ~11 ms of platform for a ~3 ms report.** E34 counted the four statements; this epic removed three of them. | **Narrowed, not closed.** Auth is **2 statements / 1.7 ms** (was 4 / 2.8). Of a 7.0–7.6 ms trial balance, ~1.7 ms is authentication, ~1.2 ms is ASGI and the correlation middleware, and **~2 ms is the route's own session** — so the platform still costs more than the 2.6 ms report it guards. The remaining item is D-119 |
| **D-119** | **The request opens two sessions.** `principal_from_token` opens a tenant session and the service opens another; each pays its own `set_config` and its own round trip. Lending the principal's session to the route would remove one — and would move every write's commit boundary to the end of the request, which the approval kernel and ADR-0009's counter depend on. | **Open, Medium** — an epic of its own with a transaction-semantics decision in front of it, not a performance tweak |
| **D-121** | **Two API tests assert the absence of a database.** `test_password_change_gate_does_not_block_the_change_itself` and `test_operator_surface_requires_the_platform_key` expect `500 INTERNAL` from a route that reaches a session, and pass only while the app DSN points at nothing; with `ERP_DATABASE_URL` set to a live installation the same request answers 200 and they fail. Reproduced on `main` as well as here, so it predates this epic. | **Closed in E46** (ADR-0055): both now substitute the service they need and assert the **route's** answer — 200, with the service asked — and the two 401 refusals stay where they were. The suite has one configuration instead of two, and CI runs it with and without a database |
| **D-120** | **Nothing bounds the statements a route may run.** This epic could be written because one instrument measured one function; a new route that opens six statements is invisible until somebody runs `request_cost.py` by hand. | **Open, Low** — the instrument needs to be a gate (per-route statement counts in CI) before "the platform is cheap" is a property rather than a snapshot |

## 7. What is next

Narrowed: **D-111**. Filed: **D-119**, **D-120**, **D-121** (D-121 since closed in E46). Still open and unchanged: the owner decisions (**D-93**,
**ORG-01**/E07-8 with D-62, the numbering trade-off), **D-107**, **D-110**, **D-113**–**D-118**, D-66's
`/health/scheduler` half, **D-73**, **D-94**–**D-105**, the approval kernel, a measurable balance sheet
(`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.
