# EPIC E46 — The suite does not need a missing database

**Status: delivered.** Decision: `ADR-0055-the-suite-does-not-need-a-missing-database.md`. Instrument:
`./tools/run_db_independence_checks.sh` (a scratch PostgreSQL, migrated, and dropped with the run). Reading:
`evidence/platform/api_database_independence.txt`. Guard: the `postgres-contract` job in `.github/workflows/ci.yml`.
**Closes D-121.** Branch `arena/5d478b1f-universal-erp`, cut from `b1bb80e`.

## 1. What D-121 was

E36 found it while running the gate twice — once as the gate runs it, and once with the DSNs exported, which is how
E36 found most of what it found:

> The two configurations are both green and they are not interchangeable, which is **D-121**: two API tests assert a
> `500 INTERNAL` on the grounds that "there is no database here", and answer 200 when `ERP_DATABASE_URL` points at a live
> installation.

The two were:

| test | what it asserted | what the same request answers against a live installation |
|---|---|---|
| `test_password_change_gate_does_not_block_the_change_itself` | `500 INTERNAL` from `GET /api/v1/auth/me` | **200** with the caller's profile |
| `test_operator_surface_requires_the_platform_key` | `500 INTERNAL` from `GET /api/v1/platform/tenants` with the platform key | **200** with the tenant list |

Both were testing the right thing — the password-change gate must not lock a user out of the door that lets them
change their password, and the operator surface must be behind the platform key — and both were asserting it in a way
that only held while nothing was listening. A test that asserts the absence of a server is a test that asserts the
environment. It is indistinguishable from a correct test until the day somebody exports a DSN, which is what happened.

The suite's contract said the opposite. `backend/tests/conftest.py` opens with it: *"Unit and API tests run with **no
database**: services are substituted at the seam."* Two tests were quietly exempt from it, and the exemption was
invisible because **CI never ran the two configurations side by side** — the `static-and-unit` job has no PostgreSQL,
and the `postgres-integration` job runs only `tests/integration`.

## 2. What the two tests were really asking

Both routes are the same shape: a guard, then a service, then a response. The defect was in the third step only.

```
GET /api/v1/auth/me          PrincipalDep ──▶ identity_service.list_users(tenant_id) ──▶ MeResponse
GET /api/v1/platform/tenants require_platform_admin ──▶ tenancy_service.list_tenants(...) ──▶ [TenantRead]
```

The first is a **principal whose password must change**, reaching a route that deliberately uses `PrincipalDep` and not
`require_permission` — the gate is `require_permission`/`ensure_permission`, and `/auth/me` is outside it on purpose,
or the user could never change the password they are required to change. The second is the **operator surface**, behind
a bearer key compared in constant time.

Both tests wanted to know *did the request get through the guard?* and both answered *what did the layer behind it
answer?* — which is a different question, and one whose answer depends on whether a database exists.

## 3. What changed

The house style already had the right answer: `monkeypatch.setattr(module.service, "function", ...)`. Substitute the
service, assert the route's own answer.

**`backend/tests/api/test_authorisation.py` — the password-change gate.** `identity_service.list_users` is replaced by
a function that records the tenant it was asked about and returns nothing. The test then asserts what the route
answered:

```python
monkeypatch.setattr(identity_service, "list_users", _fake_list_users)
as_principal(principal(must_change_password=True))
r = client.get("/api/v1/auth/me")
assert r.status_code == 200
assert r.json()["must_change_password"] is True
assert asked == [TENANT_ID]
```

The gate is proved by the route answering **200** while the principal is flagged `must_change_password` — and the
service having been asked proves the request reached the route rather than stopping at a guard. The answer no longer
depends on whether a server is behind it.

**`backend/tests/api/test_auth_contract.py` — the operator surface.** `tenancy_service.list_tenants` is replaced by a
function that records its arguments and returns nothing. The two refusals stay exactly as they were — a missing
bearer and a wrong bearer are **401** — and the third assertion becomes the one the test was actually about:

```python
assert client.get("/api/v1/platform/tenants").status_code == 401
assert client.get("/api/v1/platform/tenants", headers={"Authorization": "Bearer wrong"}).status_code == 401

monkeypatch.setattr(tenancy_service, "list_tenants", _fake_list_tenants)
r = client.get("/api/v1/platform/tenants", headers={"Authorization": f"Bearer {ADMIN_KEY}"})
assert r.status_code == 200
assert asked == [(50, 0)]
```

The correct key reaches the service; a missing or wrong key never does. That is the guard's decision, and it is the
same answer with a database behind the route or not.

**Nothing else changed.** No route, permission, schema, migration, error code or API operation. The product's behaviour
is identical: `/auth/me` still uses `PrincipalDep`, the operator surface still compares the key in constant time, and
both still reach their services.

One thing was **removed**: the `raw_client` fixture — *"a client that returns 5xx responses instead of re-raising
server exceptions"*. It existed for these two tests, and for no other test in the repository; with the 500 gone, it had
no user. It is also the wrong tool to leave lying around: a fixture that swallows a server exception is an invitation to
assert a 5xx instead of the route's answer, which is the defect itself.

## 4. The reading

The instrument (`./tools/run_db_independence_checks.sh`) creates a scratch database, migrates it with the canonical SQL,
runs the suite **twice** — once with no DSN in the environment, once with the live one — and measures what the suite
wrote. Reading: `evidence/platform/api_database_independence.txt`.

| | unit + API, **no** database | unit + API, **live** database |
|---|---:|---:|
| after the fix | **753 passed** | **753 passed** |
| before the fix (D-121 as filed) | 753 passed | **751 passed, 2 failed** |

The same two requests, after the fix, with and without a database:

```
tests/api/test_auth_contract.py::test_operator_surface_requires_the_platform_key PASSED
tests/api/test_authorisation.py::test_password_change_gate_does_not_block_the_change_itself PASSED
```

**The control.** The filed assertions, run verbatim against the live database, are in the same file and they **fail** —
2 failed. A gate that is only ever shown to be green is a gate nobody has watched bite; this one is watched.

## 5. The safety finding: the suite writes

The second reading of this epic was not in the defect.

Run against a live database, the unit and API suites are **not read-only**. The authorisation guard audits every
refusal it makes — `_record_denial` in `backend/app/platform/api/deps.py` — so a full API run writes the denial audit
trail into whatever database the DSN names. Measured on a fresh database:

```
audit_event rows before the API suite: 77
audit_event rows after  the API suite: 146
written by the suite: 69
```

Every one of the 69 is a denial audit (`access.denied:*` — 44 `ai-human-only` and 25 `missing-permission`; the unit
suite writes 8 more), and **no row is anything else**. That is the product behaving correctly — a refusal is audited — and it
is also a live write into a live installation's data. Three facts follow, and all three are now written down:

1. **The suite may not be run against a database it does not own.** Any gate that runs it against a database must
   create that database, and must be able to throw it away.
2. **The local instrument owns its database.** `tools/run_db_independence_checks.sh` creates `universal_erp_contract`,
   migrates it, and drops it at the end. The scratch database is not a leftover.
3. **CI's new job owns its container.** The `postgres-contract` job has its own `postgres:16` service and its own
   database (`universal_erp_contract`), separate from the integration job's (`universal_erp`). The two gates never
   share a database, and the 69 rows die with the container.

This is why the new CI job is a **separate job** and not a step inside the integration job: sharing one database would
couple two gates, and one suite's migrations would be the other's fixtures.

## 6. The gate

Two jobs now run the same suite, and both must be green:

| job | database | what it proves |
|---|---|---|
| `static-and-unit` | none | the suite is hermetic: it needs nothing to answer |
| `postgres-contract` (new) | a live PostgreSQL 16 in a disposable database | the suite's answers do not depend on the **absence** of a database |

The new job migrates the scratch database with `alembic upgrade head` — the canonical SQL, exactly as the integration
job does — so the routes that reach a session really do reach one, and really do answer **200**. That is the whole
point: the guard must reproduce the configuration that broke the tests, not an approximation of it.

```
migrate → python -m pytest tests/unit tests/api -v        # 753 passed
```

## 7. Defects

| ID | Defect | Status |
|---|---|---|
| **D-121** | (E36) **Two API tests assert the absence of a database.** `test_password_change_gate_does_not_block_the_change_itself` and `test_operator_surface_requires_the_platform_key` expected `500 INTERNAL` from a route that reaches a session, and passed only while the app DSN pointed at nothing. | **Closed.** Both now substitute the service they need and assert the **route's** answer — **200**, with the service asked, and the two 401 refusals kept where they were. The suite has one configuration instead of two, and CI now runs it in both (§6), so the class of test cannot come back unnoticed |

Nothing new is filed by this epic. The safety finding in §5 is a property of the product (a refusal is audited) and it
is now bounded by ownership of the database rather than by a promise.

## 8. What the record now says

| | before E46 | after |
|---|---|---|
| the two tests' question | "what does the layer behind the route answer?" | "what does the route answer, and did it reach the service?" |
| the suite's configurations | **two**, only one of them green with a DSN exported | **one** — 753 passed with and without a database |
| CI | the database-free suite never met a database | a live PostgreSQL 16 runs it, in a disposable database |
| the suite against a live database | unseen | **69 denial-audit rows, every one a refusal**, in a database the run created and drops |
| the filed assertions, run against a live database | the defect | the **control** — 2 failed, on purpose |

**Open defect closed:** **D-121** — two API tests asserted the absence of a database. They now assert the product's
behaviour, and CI proves the suite does not need a missing database.
