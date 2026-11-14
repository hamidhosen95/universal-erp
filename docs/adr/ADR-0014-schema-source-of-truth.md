# ADR-0014 — Canonical SQL migrations executed through Alembic

| Status | PROPOSED | Date | 14 Nov 2026 | Related | ADR-0003, ADR-0004, ADR-0008, DATABASE_DESIGN.md §9 |
|---|---|---|---|---|---|

## Context

`DATABASE_DESIGN.md` §9 requires expand/contract migrations, per-tenant execution and a
versioned schema history. The platform also needs protections that an ORM cannot express:
Row Level Security policies, `FORCE ROW LEVEL SECURITY`, role separation (`app_rw` /
`app_ddl`), column-level grants, and triggers that make posted rows and audit records
immutable. If those protections live only in Alembic's Python API they become invisible to
a DBA, cannot be reviewed as SQL, and drift from the tables they protect.

| Option | Strength | Fatal weakness |
|---|---|---|
| A. ORM models as truth, autogenerate | familiar | cannot express policies, grants, role attributes or trigger bodies; autogenerate silently omits them |
| B. inline `op.execute()` per revision | one tool | SQL buried in Python strings; no single reviewable schema file |
| C. canonical SQL files applied by Alembic revisions | SQL reviewable as SQL; one source of truth for migrations *and* tests | two artefacts to keep in step |

## Decision

1. **`backend/sql/*.sql` is the source of truth** for schema and security objects. Files are
   applied in numeric order and must be idempotent.
2. **Alembic owns ordering, execution and version bookkeeping.** A revision names the SQL
   files it applies and contains no schema logic of its own.
3. **One apply function** (`app.platform.db.migrate.apply_sql_files`) is used by Alembic and by
   the isolation harness, so the SQL proven in tests is byte-identical to the SQL shipped.
4. **`alembic.ini` contains no credentials**; the URL comes from `ERP_DATABASE_ADMIN_URL`.
5. **Destructive downgrades require an explicit opt-in** and a verified backup.
6. **`Base.metadata.create_all()` is forbidden everywhere**, including tests.

## Consequences

* Positive: security objects are reviewable as SQL by a security reviewer and a DBA.
* Positive: no autogenerate step can quietly drop a policy.
* Negative: models and SQL can drift. Mitigated by `tests/unit/test_schema_model_drift.py`,
  which fails if any ORM mapping and its `CREATE TABLE` disagree, and if any tenant table
  lacks `ENABLE` + `FORCE` + a policy.

## Alternatives

Options A and B rejected as above. A hand-rolled runner without Alembic rejected because
per-tenant execution and version history are required by `DATABASE_DESIGN.md` §9.

## Approval

No owner approval required: internal engineering decision. It is the mechanism by which
ADR-0003, ADR-0004 and ADR-0008 are actually enforced.
