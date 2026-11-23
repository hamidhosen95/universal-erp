# ADR-0055 — The suite does not need a missing database

| Field | Value |
|---|---|
| Status | ACCEPTED |
| Date | 23 November 2026 |
| Related | ADR-0010 (test strategy and release gates), `docs/reviews/EPIC_E36.md` (D-121), `docs/reviews/EPIC_E46.md` |

## Context

The unit and API suites run **with no database**: services are substituted at the seam and identity is injected
through FastAPI's dependency overrides. That is a deliberate contract, stated in `backend/tests/conftest.py`, and it
is what lets the suite be fast, hermetic and identical on every machine.

Two API tests broke the contract without noticing. `test_password_change_gate_does_not_block_the_change_itself` and
`test_operator_surface_requires_the_platform_key` asserted **`500 INTERNAL`** — not because the route refuses, but
because "there is no database in this suite". The second clause is the defect: the answer they asserted was the
*absence of a server*, not the behaviour of the product. They passed in the gate's own configuration and failed the
moment the application DSN pointed at a real installation, where the same two requests answer **200**. The suite had
two configurations and only one of them was green with the DSN exported (D-121, filed by E36).

Nothing caught it, because **CI never ran the database-free suite with a database present**. The `static-and-unit` job
has no PostgreSQL and the `postgres-integration` job runs only `tests/integration`, so the two configurations were
never both exercised. A test that passes only because a server is missing is a test that asserts the environment
rather than the code, and it is indistinguishable from a correct test until the day someone exports a DSN.

There was a second, quieter finding behind it. Run against a live database, the suite is **not read-only**: the
authorisation guard audits every refusal it makes (`_record_denial` in `backend/app/platform/api/deps.py`), so a full
API run writes the denial audit trail — **69 rows** (44 `ai-human-only`, 25 `missing-permission`), every one of them `access.denied:*`. That is the product behaving
correctly, and it is also a live write into whatever database the DSN names. Any gate that runs the suite against a
database must therefore own that database.

## Decision

1. **The unit and API suites are database-free by contract.** No test in them may depend on the *absence* of a
   database, and none may assert a status produced by that absence (`500 INTERNAL` "because there is no database" is
   the shape the defect took). The suite's answer to a request is the same whether or not a server is behind it.
2. **A test that needs a service substitutes it at the service seam** — `monkeypatch.setattr(module.service, "function", ...)`
   — and asserts the **route's** answer (status and body), never the layer behind the route. A route that reaches a
   service is proved by the service having been asked, and by the response the route built from its answer.
3. **CI runs the unit and API suites twice.** Once with no database (the `static-and-unit` job), and once against a
   **live PostgreSQL 16** (the `postgres-contract` job). Both must be green. A test that passes only while the DSN
   points at nothing fails the second job.
4. **The live database is disposable.** The job creates a scratch database, migrates it with the canonical SQL
   (`alembic upgrade head`), and the job's container is discarded with the run. The suite's writes — the denial audit
   trail, 69 rows a run, measured — may not reach another installation's data or outlive the job. The integration job
   keeps its own container and its own database; the two never share one.
5. **The gate is proved by a control.** The filed assertions, run verbatim against a live database, must **fail**. The
   evidence file carries that control, so the gate is shown to bite rather than merely shown to be green.

## Consequences

- The suite has **one** configuration, and it is the one the gate runs. A future test that reaches for the absence of a
  database fails in CI within a run, not in a developer's shell on the day a DSN is exported.
- A live-DB job is added to CI: one more PostgreSQL container and about ninety seconds. It buys the failure mode that
  used to be invisible.
- The suite is **not** read-only against a live database, and the record now says so with a number (69 rows) rather
  than an assurance. The local instrument (`tools/run_db_independence_checks.sh`) creates, migrates and drops its own
  scratch database for the same reason.
- The house style for a database-free route test is a service seam, not a mocked session and not an error code. A
  future test that wants the database's own behaviour belongs in `tests/integration`, which is where the database is
  the subject rather than the absence of one.

## Alternatives

- **Assert "anything but 403 `PASSWORD_CHANGE_REQUIRED`"** (the fix E36 proposed when it filed D-121). Rejected: it
  would pass for a route that answered `500`, `404` or `200` for the wrong reason, which is the same defect in weaker
  form. The route's own answer is asserted instead.
- **Delete the two tests.** Rejected: the password-change gate and the operator key are load-bearing decisions, and the
  suite must hold them.
- **Run the whole suite (including `tests/integration`) in one live-DB job.** Rejected: the integration suite migrates
  the database it runs against, so sharing one database with the contract job would couple two gates and make one
  suite's migrations the other's fixtures.
- **Make the suite read-only by suppressing the denial audit in tests.** Rejected: the audit trail is the product's
  behaviour, and a gate that disables it to make a database quiet is a gate that no longer proves the product.

## Approval

Owner approval not required: this changes how the suite is written and which gate runs, not what the product does. No
route, permission, schema, migration or API operation changed.
