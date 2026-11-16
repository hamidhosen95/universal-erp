# UNIVERSAL ERP — platform backend

Phase 1: **E01** tenancy and row-level-security isolation, **E02** identity,
authorisation, the AI-authority boundary and the audit trail, **E04** the accounting core —
chart of accounts, one posting engine, an immutable ledger, fiscal periods and the R&D
dimension — **E04b** statements, period close and opening balances, **E04c** the statement of
changes in equity, the indirect cash-flow statement, comparatives and drill-down, **E04d**
the notes, schedules and the complete statement package, **E05** parties and receivables —
invoices that post through that same engine, receipts that settle them, an aging report and a
reconciliation that refuses when the subledger and the ledger disagree — **E06** payables:
supplier bills, payments (with optional withholding), supplier credits, duplicate detection and the
same aging/reconciliation pair, built so that **one trigger function implements each invariant for
both sides** rather than two copies of it — **E07** the approval kernel: a tenant declares a
threshold, and above it **a maker can never be the checker**, refused by the database with the
service bypassed — **E08** procurement slice 1: a purchase order, a goods receipt and an **exact
three-way match**, so a bill can no longer be paid for goods that were never ordered, never arrived
or arrived at a different price — and **E09** the GR/IR accrual: a delivery posts
`DR <order line account> / CR GR/IR` and the bill reverses it, so goods received and not yet
invoiced sit on the balance sheet in the period they arrived, with the leg **recomputed from the
documents** and refused if it disagrees — and **E10** the procure-to-pay month proved end to end:
order → release → deliveries → return → bills → payments with tax withheld → a closed period → a
December that clears the accrual, every figure checked against arithmetic done by hand from the
documents (`tests/integration/test_p2p_flow.py`).

The approval kernel is **slice 1** of `PLT-16`: one request, one decision, tenant-wide thresholds.
There is no organisation model, so there is no routing by company, branch or cost centre, no
delegation and no escalation — and the product ships **zero** policies, because a control limit is
the tenant's decision, not ours.

Procurement is **slice 1 too**, and it says so everywhere: no item master and no unit of measure, so
no stock and no valuation; no tolerance, so a bill a paisa off the agreed price is refused rather
than passed. Matching is **off by default** — a tenant writes `procurement.matching_required` to turn
the posting gate on, the same "no control limit in code" stance as the zero approval policies. The
order never posts a journal: the bill is what creates a liability.

The accrual follows the same stance. A tenant **declares** the account goods are accrued to (one row,
a postable `LIABILITY` that is not the supplier control account); with no declaration there is no
accrual, and the API, the close step and the delivery record all say so rather than implying a
balance. What makes it a control rather than a number is `prc.assert_grir_leg()`: at the moment an
entry is posted it recomputes the expected movement through the account from the receipt lines or the
match rows and refuses any difference above `0.00005`, so a service bug, a hand-written journal or a
direct edit is caught with the service bypassed. The close gained a fifth step, `GRIR_RECONCILED`,
which **reconciles** the ledger against the valued open schedule and passes when they agree — an open
balance is what the account is for. Still absent: stock, valuation, landed cost, FX revaluation, an
amendment path and a write-off (**D-60**: an accrual that will never reverse is reported,
indefinitely).

**No operational module exists beyond that slice** (no sales orders, no inventory, no payroll)
and nothing here is `PRODUCTION_READY`. The statements are produced from a tenant's own mapping and
classification, but no mapping, caption or cash-flow category has been validated by an
accountant, so no statutory value is claimed.

## What it does

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /health` | none | liveness |
| `GET /health/ready` | none | readiness — database reachable, platform schema present |
| `POST /api/v1/auth/login` | credentials | exchange email + password for tokens |
| `POST /api/v1/auth/refresh` | refresh token | rotate a single-use refresh token |
| `POST /api/v1/auth/logout` | refresh token | revoke a refresh token |
| `POST /api/v1/auth/change-password` | token | change password, end other sessions |
| `GET /api/v1/auth/me` | token | the authenticated caller |
| `GET /api/v1/tenancy/settings` | token + `tenancy.tenant.read` | tenant settings, read under RLS |
| `PATCH /api/v1/tenancy/settings/{key}` | token + `tenancy.settings.write` (human only) | change a setting, audited |
| `GET/POST /api/v1/identity/users` | token + `identity.user.read/manage` | users, roles, AI service identities |
| `POST /api/v1/identity/users/{id}/roles` | token + `identity.user.manage` | grant a role |
| `DELETE /api/v1/identity/users/{id}/roles/{code}` | token + `identity.user.manage` | revoke a role |
| `GET /api/v1/identity/roles`, `/permissions` | token + `identity.role.read` | role and permission catalogue |
| `GET /api/v1/audit/events` | token + `audit.event.read` | the tenant's audit trail |
| `POST/GET /api/v1/platform/tenants` | platform admin key | provision and list tenants |
| `POST /api/v1/platform/tenants/{id}/bootstrap-owner` | platform admin key | first owner + one-time password |
| `POST /api/v1/platform/tenants/{id}/suspend|activate|terminate` | platform admin key | tenant lifecycle |
| `GET/POST /api/v1/finance/accounts` | token + `finance.account.read/manage` (manage human only) | chart of accounts |
| `GET/POST /api/v1/finance/periods`, `POST …/{id}/close` | token + `finance.entry.read`, `finance.period.manage/close` (human only) | fiscal periods and the period lock |
| `GET/POST /api/v1/finance/rd-projects`, `POST …/{id}/close` | token + `finance.account.read`, `finance.rd_project.manage` (human only) | the governed R&D dimension |
| `POST /api/v1/finance/entries` | token + `finance.entry.draft`; **`finance.entry.post` when `post: true`** | create an entry, and post it when asked |
| `POST /api/v1/finance/entries/{id}/post` | token + `finance.entry.post` (human only) | post a draft |
| `POST /api/v1/finance/entries/{id}/reverse?reason=…` | token + `finance.entry.reverse` (human only) | reverse a posted entry with a linked mirror |
| `GET /api/v1/finance/entries`, `/{id}`, `/trial-balance` | token + `finance.entry.read` | read the books |
| `GET/POST /api/v1/finance/sections`, `POST …/sections/bootstrap` | token + `finance.account.read/manage` (manage human only) | statement line definitions |
| `GET/PUT /api/v1/finance/mappings`, `DELETE …/mappings/{code}` | token + `finance.account.read/manage` | account → statement-line map |
| `GET /api/v1/finance/statements/profit-and-loss`, `/balance-sheet` | token + `finance.entry.read` | the two statements (each refuses while a balance is unmapped); both accept a comparison period |
| `GET /api/v1/finance/statements/equity`, `/cash-flow` | token + `finance.entry.read` | changes in equity (tied to the result) and the indirect cash-flow statement (reconciled to the cash accounts) |
| `GET /api/v1/finance/accounts/{code}/ledger` | token + `finance.entry.read` | drill-down: the posted lines behind an account's movement |
| `GET /api/v1/finance/notes`, `GET /finance/statements/notes`, `GET /finance/statements/package` | token + `finance.entry.read` | the notes, their schedules and the complete set of statements |
| `POST /api/v1/finance/notes`, `PUT …/notes/{code}` | token + `finance.account.manage` (human only) | write or retire a note (the text is the tenant's) |
| `POST /api/v1/finance/sections/{code}/cashflow-category`, `POST …/accounts/{code}/cash-flag` | token + `finance.account.manage` (human only) | classify a section for cash flow, declare an account as cash |
| `POST /api/v1/finance/periods/{id}/close-run` | token + `finance.period.close` (human only) | close a period through the recorded checklist |
| `POST /api/v1/finance/closing-entries` | token + `finance.period.close` (human only) | close **one period's** result into retained earnings (the entry names the period) |
| `POST /api/v1/finance/imports/opening`, `POST …/imports/{id}/post` | token + `finance.entry.draft`, then `finance.entry.post` (human only) | stage an opening-balance batch, then post it |
| `/api/v1/finance/ar/*` and `/api/v1/finance/ap/*` (28 routes) | token + `finance.ar.*` / `finance.ap.*`; post, settle/pay and control-account declaration are human-only | parties, invoices/bills, allocations, aging and the reconciliation that refuses |
| `/api/v1/platform/approval-policies` | token + `platform.approval.read` / `.manage` (human only) | read and declare a threshold (effective-dated, audited) |
| `POST/GET /api/v1/platform/approval-requests`, `/pending`, `/{id}` | token + `platform.approval.request` / `.read` | ask for approval, read the queue (only what the caller may decide), read one request |
| `POST …/approval-requests/{id}/{approve,reject,cancel}` | token + `platform.approval.decide` (human only); cancel is the requester's | the one decision — refusal of the maker, of an AI actor and of a second decision is enforced in the database |
| `GET /api/v1/platform/approval-gate` | token + `platform.approval.read` | preview: would this action need approval, and does one exist? |
| `GET/POST /api/v1/procurement/orders`, `GET/PUT /orders/{no}` | token + `procurement.order.read` / `.draft` | list, draft and read a purchase order; replace a **draft's** lines (an approved order is frozen) |
| `POST …/orders/{no}/{approve,cancel,close}` | token + `procurement.order.approve` / `.manage` (human only) | release the commitment (through the E07 gate when a threshold applies), cancel an unreceived order, or close with a written reason |
| `GET …/orders/{no}/match`, `GET /api/v1/procurement/receipts/unmatched` | token + `procurement.order.read` | the three-way line (ordered / received / billed) and the two exception lists |
| `GET/POST /api/v1/procurement/receipts` | token + `procurement.order.read` / `procurement.receipt.post` (human only) | list deliveries and record one, in the receiver's own name; a correction is an opposite receipt |
| `POST /api/v1/procurement/matches` | token + `finance.ap.draft` | claim received quantity for a **draft** bill line; posting settles the claim, and the gate refuses the over-bill |
| `GET /api/v1/procurement/gr-ir` | token + `procurement.settings.read` | whether this tenant accrues goods received, and to which account |
| `PUT /api/v1/procurement/gr-ir` | token + `procurement.settings.manage` (**human only**) | declare, re-point or withdraw the account — refused while it holds value or after un-accrued deliveries |
| `GET /api/v1/procurement/gr-ir/open` | token + `procurement.order.read` | the **valued open schedule**: received − billed per order line, at the order price |
| `GET /api/v1/procurement/gr-ir/reconciliation` (`?strict=true`) | token + `finance.entry.read` | the ledger balance against the schedule, with the difference and `agrees`; strict refuses a disagreement |

Interactive docs: run the app and open `/docs` (disabled when `ERP_ENV` is `staging`/`prod`).

## Run it

```bash
python3 -m venv .venv                                  # from the repository root
.venv/bin/pip install -r backend/requirements-dev.txt
cd backend
ERP_PLATFORM_ADMIN_KEY=local-dev-key ERP_JWT_SECRET=local-dev-secret \
  ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

A PostgreSQL server is required for anything that touches data. With no database the app
starts and reports `{"status": "unavailable"}` at `/health/ready` — it does not pretend
to be ready.

## Configuration

Environment only, prefix `ERP_`. Defaults are development values and the settings object
**refuses to start in staging/prod** with development secrets in place.

| Variable | Default | Notes |
|---|---|---|
| `ERP_ENV` | `dev` | `dev` \| `test` \| `staging` \| `prod` |
| `ERP_DATABASE_URL` | localhost/`app_rw` | runtime role — subject to RLS |
| `ERP_DATABASE_ADMIN_URL` | localhost/`app_ddl` | DDL/provisioning role — BYPASSRLS |
| `ERP_PLATFORM_ADMIN_KEY` | dev value | operator key (min 8 chars) |
| `ERP_JWT_SECRET` | dev value | token signing key (min 16 chars) |
| `ERP_ACCESS_TOKEN_TTL_SECONDS` | `900` | short-lived access tokens |
| `ERP_REFRESH_TOKEN_TTL_SECONDS` | `43200` | refresh window |
| `ERP_LOGIN_MAX_ATTEMPTS` | `5` | failed logins before a temporary lock |

## Layout

```
app/platform/config.py           settings, two database identities, environment guardrails
app/platform/ids.py              UUIDv7 (RFC 9562), monotonic within a millisecond
app/platform/errors.py           RFC 9457 problem+json, stable error codes
app/platform/db/                 engines, tenant context, canonical-SQL migrations
app/platform/tenancy/            tenant registry, settings, lifecycle
app/platform/identity/           passwords, tokens, permission catalogue, users, roles
app/platform/audit/              append-only audit trail
app/platform/approval/           the gate: policy, request, decision — maker≠checker enforced in the database
app/procurement/                 purchase orders, goods receipts, the three-way match (E08), the GR/IR accrual (E09)
app/finance/                     posting engine, chart of accounts, periods, R&D dimension
app/finance/reporting.py         statement mapping, P&L, balance sheet, equity, cash flow, drill-down, close, imports
app/platform/api/deps.py         authentication and authorisation guards (one place)
sql/                             canonical schema, roles, RLS policies, triggers, seeds
migrations/                      Alembic revisions over that SQL
tests/unit|api|integration       pytest suites (integration needs a live PostgreSQL)
tests/rls/                       isolation evidence harness (node + PGlite = real PostgreSQL)
```

## How authorisation works

1. A route declares `Depends(require_permission("identity.user.manage"))`.
2. The guard verifies the bearer token, then **re-reads the tenant, the user, the roles and
   the permissions from the database** — a revoked role takes effect on the next request.
3. If the caller is an AI actor and the permission is human-only, the request is refused
   with `AUTH-AI-DENIED` before it reaches the service.
4. The database holds the same rule: a trigger refuses to grant a human-only permission to
   an AI identity, so the boundary survives an application bug.
5. A consequential action then asks a second question: `require_approval()` reads the tenant's
   policy and, if one is in force above the amount, refuses `409 APPROVAL-REQUIRED` until a
   **different human** holds `platform.approval.decide` and has said yes. That refusal is also a
   trigger: `approval_request` refuses a decision whose `decided_by` is the requester, and refuses
   any decision when no actor is in the transaction scope.

## Changing the schema

1. Edit or add a file in `backend/sql/` (idempotent).
2. Add an Alembic revision naming the file.
3. Update the ORM mapping; `tests/unit/test_schema_model_drift.py` fails if they disagree.
4. Every new tenant table needs `ENABLE` **and** `FORCE ROW LEVEL SECURITY` plus a policy —
   the same test enforces it.
5. The ledger is not schema-editable by convention: `fin.journal_entry` and `fin.journal_line`
   have **no `DELETE` grant**, and posted rows are immutable by trigger. A change that needs to
   rewrite history is a design change, not a migration.

## Verifying

```bash
cd backend
../.venv/bin/ruff check . && ../.venv/bin/ruff format --check .
../.venv/bin/mypy
../.venv/bin/python -m pytest                     # 479 passed, 264 skipped without a database (743 with one)
cd tests/rls && npm install && npm test           # isolation, ledger/reporting/analytics/notes/receivables/payables/approval invariants and their negative controls
```

The integration suite needs a live PostgreSQL. Without Docker, use the bundled one:

```bash
.venv/bin/pip install -r backend/requirements-local-pg.txt
./tools/run_pg_integration_checks.sh              # 266 tests on real PostgreSQL 16
```

Or everything at once from the repository root: `./tools/run_platform_checks.sh`.

## Honest status

* **Proven:** tenant isolation (fail-closed, real engine), the AI authority boundary
  (three layers, including the database), audit immutability, token verification,
  password hashing, the error contract, strict typing, lint and the live HTTP surface.
* **Proven for the statements:** a report never silently omits an unmapped account, the
  balance sheet is checked against the accounting equation, a period closes only through a
  recorded checklist, and an opening-balance batch is validated before it posts.
* **Proven for the ledger:** entries balance per currency or cannot be stored, a posted entry
  cannot be edited or deleted, a closed period refuses postings, a closed R&D project refuses
  allocations, a replay of an idempotency key does not post twice, and money stays exact to
  four decimals. Each is asserted on a real engine, with a negative control showing the guard
  is what stops it (`evidence/finance/`).
* **Proven for equity, cash flow and drill-down:** the cash-flow statement reconciles to the
  movement on the accounts declared as cash (checked against a raw SQL sum), equity ties to the
  result before and after a closing entry, an unclassified section blocks the statement, a
  closing entry closes exactly one period, and a drill-down balance equals the statement line.
  Five negative controls show each new guard is load-bearing (`evidence/finance/`).
* **Proven for the notes:** the product ships no disclosure text at all; a policy note without
  its own words is refused, a schedule is computed and checked against the statement it explains,
  a note cannot explain the other statement's caption, a schedule cannot be emptied, and a
  printed note is retired rather than deleted. Coverage names every caption that is still
  unexplained. Four negative controls and 23 invariants on a real engine.
* **Proven for receivables (E05):** an invoice posts one balanced journal through the same engine
  and then appears in the trial balance and the profit and loss; the control account is declared
  by a human and a document cannot name another one; open amounts are derived from the allocations
  by a trigger, not typed; over-allocation, cross-party settlement, a receipt without a journal
  and a foreign currency are all refused; a posted document cannot be edited, re-posted or deleted;
  and the aging report **refuses itself** (`FIN-AR-UNRECONCILED`) when the subledger and the
  ledger disagree. 41 invariants and 22 negative-control assertions on a real engine, 35
  integration tests on native PostgreSQL.
* **Proven for payables (E06):** a supplier bill posts one balanced journal through the same engine
  and appears in the trial balance and the balance sheet as a liability; partial, final and
  over-allocation form a chain whose third payment is refused; a payment to the wrong supplier, a
  draft target, a payment without the account the money left, and a foreign currency are all
  refused; a payment may withhold tax and still settles the bill gross; the same supplier reference
  cannot be posted twice while a draft may share it; and `/ap/aging` **refuses itself**
  (`FIN-AP-UNRECONCILED`) when the subledger and the ledger disagree. The interesting proof is the
  parity harness: each AR trigger and its AP counterpart resolve to the **same `pg_proc` oid** and
  the side arrives as `TG_ARGV[0]`, so the six E05 per-side bodies are gone rather than merely
  unused. 35 invariants, 16 negative-control assertions (4 controls) and 21 parity assertions
  against a real engine, 32 integration tests on native PostgreSQL. What is **not** proven: that
  the payment should have been made (no three-way matching, D-44) or that one person should not be
  able to make it alone (no payment approval, D-49).
* **Proven for the flow (E10):** one November, walked whole — 100 units ordered at 120, two
  deliveries, a return, two bills, two payments with 2% withheld, and a close with the accrual still
  open. Expense 9,600, bank 91,768, GR/IR 1,200, tax withheld 168, subledger zero and reconciled,
  cash flow −8,232 reconciled, and the balance sheet 91,768 = 1,368 + 90,400. December bills the last
  ten units, the account goes to zero and December closes at zero. Eleven refusals are attempted inside
  that month and none of them writes a journal. The figures are **literals computed from the
  documents**, not read back from the code under test; the one defect it found (a receipt into a
  closed period answering with a finance code) is fixed and recorded in `docs/reviews/EPIC_E10.md`.
* **Proven here:** the 266 integration tests run on real PostgreSQL 16.2 through
  `tools/run_pg_integration_checks.sh`, connected as the runtime role so RLS applies.
* **Not implemented:** every operational module (sales, purchase, inventory, manufacturing,
  payroll), the **content** of the notes and the statutory note list (the mechanism exists, the
  words must come from an accountant), equity component analysis (capital/reserves/dividends as
  separate columns), VAT returns, history import, reporting-currency translation, SSO/OIDC
  federation, MFA, email delivery, the ops console, and per-tenant encryption keys.
* **Not verified:** no chart of accounts, statement mapping, VAT treatment or fiscal calendar
  has been approved by an accountant. That review blocks real data.
