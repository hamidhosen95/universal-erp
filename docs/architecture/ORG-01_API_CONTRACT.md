# ORG-01 organisation and company-scope API contract

| Field | Value |
|---|---|
| Status | Draft derived from the implemented API; owner review required before calling the downstream contract frozen |
| Basis | ADR-0057; E48 migrations `0028`–`0044`; current `/api/v1` OpenAPI and PostgreSQL CI |
| Last reviewed against code | 14 November 2026 |

This document states the contract consumers can rely on today and, equally, what the API does **not** enable. It does
not authorize a legacy ownership backfill, represent a legal review, or claim that E48 is complete for production.

## 1. Security and identity

- A tenant remains the security boundary. Every organisation unit and company belongs to one tenant; `company_id`
  never replaces `tenant_id`.
- Company identifiers are UUIDs of tenant-owned organisation units whose `unit_type` is `COMPANY`. Foreign-tenant,
  non-company, and invalid-parent references are refused by service and database checks on the relevant write paths.
- Tenant RLS remains enabled and forced. A client-supplied company UUID is a selector, not authority to cross tenant
  scope. Authorization is still checked against the acting principal and the route's permission.
- No company legal identity, tax registration, currency, calendar, or account ownership is inferred from tenant name,
  slug, region, or account captions.

## 2. Organisation hierarchy and time semantics

The hierarchy types are `GROUP → LEGAL_ENTITY → COMPANY → BUSINESS_UNIT → BRANCH → DEPARTMENT → COST_CENTRE →
PROFIT_CENTRE`, with parent-level and same-tenant validation enforced by the organisation model.

Effective intervals are half-open `[effective_from, effective_to)`. The current hierarchy read is always explicitly
business-dated; when `known_at` is supplied, it also resolves the recorded history as known at that instant. Omitted
`known_at` means the currently recorded view. Backdated corrections require a human-authorized, reasoned and audited
revision that preserves prior recorded versions.

Implemented routes:

| Route | Contract |
|---|---|
| `GET /api/v1/organisation/units?effective_on=...&known_at=...` | Read units effective on the supplied date; `known_at` is optional. |
| `GET /api/v1/organisation/units/{unit_id}/history` | Read identity and all effective/recorded versions. |
| `POST /api/v1/organisation/units` | Create a human-managed unit with an explicit type, code, name, parent and effective start. |
| `POST /api/v1/organisation/units/{unit_id}/versions` | Revise a unit; corrections retain history and a reason. |

## 3. Company configuration and account ownership

A company's effective-dated configuration carries legal name, jurisdiction, functional currency, fiscal-calendar
variant, tax-registration set, sealing dates and lock dates. A missing (`null`) value is not treated as an asserted empty
set or guessed default. `GET /organisation/companies/{company_id}/configuration` requires `effective_on` and supports
`known_at`; the response exposes completeness and confirmation/posting readiness.

`POST /organisation/companies/{company_id}/configuration` writes a new version or a reasoned correction. A change to
required settings makes an old confirmation insufficient for later scoped postings. The confirmation endpoint binds a
human decision to the exact configuration version and current company account-set fingerprint. Adding company accounts
invalidates the summary confirmation state and requires reconfirmation; even if a historical confirmation row remains,
it is not valid for a changed account fingerprint. PostgreSQL integration coverage races account assignment against
confirmation and asserts the resulting state never reports a stale confirmation as valid. Accounts are owned directly
by the company; the set of company-owned accounts is its chart of accounts.

Implemented configuration routes:

- `GET|POST /api/v1/organisation/companies/{company_id}/configuration`
- `POST /api/v1/organisation/companies/{company_id}/configuration/confirm`
- `POST /api/v1/organisation/companies/{company_id}/accounts`

Company-scoped postings must use the company's effective functional currency and company-owned accounts, and must
have a current human confirmation. Existing nullable ownership remains a transition state, not proof that an old row
belongs to a particular company.

## 4. Finance scope

`company_id` on finance records is nullable only for the legacy, unscoped path. On a company-owned write, tenant/company
consistency is database-enforced. Scoped documents use company settings and controls for their business date; tenant
settings are not a fallback for a company-scoped lookup. The supported company reads are exact-company reads. Existing
unscoped report paths exclude company-owned activity rather than silently combining multiple companies.

The current OpenAPI exposes company selectors for:

- `GET /api/v1/finance/periods?company_id=...` (omitted selector returns legacy tenant-owned periods only)
- `GET /api/v1/finance/trial-balance`
- `GET /api/v1/finance/statements/profit-and-loss`
- `GET /api/v1/finance/statements/balance-sheet`
- `GET /api/v1/finance/statements/equity`
- `GET /api/v1/finance/statements/cash-flow`
- AR/AP control, bucket, aging, reconciliation, document list/creation, and AP duplicate lookups where the route schema
  exposes `company_id`.

A supplied `company_id` selects that company only. Omitted scope preserves the existing legacy-only behavior on the
company-aware report/read paths. Company-owned AR/AP aging edges are explicit setup; a missing company row does not
inherit tenant bucket thresholds. Company-specific controls, currencies, account ownership, generated journal scope,
and fiscal-period scope are validated on writes.

Company-selectable statements and trial balance use the company-keyed `fin.account_company_rollup` projection
(migration `0043`). Legacy readers subtract company movements from the tenant aggregate so company transactions do not
leak into the unscoped result. The projection has verifier/rebuild functions; it does not itself authorize a legacy ownership backfill.

## 5. Procurement and GR/IR boundary

Company purchase-order ownership and company matching settings are explicit. Company matching has no tenant fallback
and requires human confirmation of the exact matching-policy version. Company PO line accounts must belong to the
same company. Migration `0048` enables company PO approval only through the exact-company approval policy/request path:
service and database checks require active human `procurement.order.approve`, and any effective company threshold requires
an approved, amount/currency-matching request with an independent human checker. Requests and policies cannot fall back
to tenant or sibling-company scope. The prior fail-closed behavior remains in earlier migrations for safe rollback.

Company GR/IR configuration is company-specific and does not inherit the tenant declaration. Receipts before a company
GR/IR declaration are recorded as unaccrued facts and can be handled by the approved company catch-up flow. After
declaration, each new receipt must carry an exact-company draft accrual journal that posts only after its source legs are
proven; readiness, period, control-account and reconciliation checks remain active. Company write-off, restore and
catch-up actions retain mandatory ADR-0058 maker-checker approval. The company setup/open/reconciliation routes are:

- `GET|PUT /api/v1/procurement/companies/{company_id}/gr-ir`
- `GET /api/v1/procurement/companies/{company_id}/gr-ir/open`
- `GET /api/v1/procurement/companies/{company_id}/gr-ir/reconciliation`

Responses report `receipts_enabled: true`; when the company has no GR/IR declaration, a receipt is explicitly
unaccrued rather than inheriting tenant controls. Once declared, service and database guards require exact-company
accrual and posting proof. Direct company GR/IR journal posting remains blocked; write-off/restore and catch-up execute
only via the approved ADR-0058 workflow. Exact company scope and reconciliation checks remain mandatory.

## 6. Period close and approvals

Company fiscal periods are explicitly company-owned; posting requires an exact matching company period and never falls
back to a tenant period. `POST /api/v1/finance/periods/{period_id}/close-run` runs the scoped close checklist through
`reporting.run_close`. Migration `0044` requires exact-company checklist, reconciliation/balance, result-transfer and
applicable company approval proof before a company period closes. The legacy direct `service.close_period` path remains
fail-closed for company periods; consumers must use the recorded close-run workflow.

Approval records keep tenant/company scope exact. Company requests must match their subject's company; a tenant policy
is not a company fallback. Company period-close approval is supported after the `0044` close-consumer work. Company PO approval now follows the exact-company policy/request workflow described above.

## 7. Migration and rollout boundary

The current schema chain is `0028`–`0048`, including company configuration and finance ownership, controls, periods,
matching/PO ownership, company GR/IR declarations, company-keyed reporting, company period close, exact-company PO
approvals, and company receipt accrual/source proof.
No provisional-company creation, historical ownership assignment, or finance backfill has been run on the production
branch data.

`backend/tools/company_scope_preflight.py` inventories counts without changing data; its tenant inventory is kept in the companion `backend/tools/company_scope_preflight.sql` and executed as one statement to preserve a consistent PostgreSQL snapshot. It refuses numeric Alembic revisions
below `0048`, verifies the exact-scope PO-approval and receipt-accrual triggers are enabled, and sets the PostgreSQL transaction read-only. The report includes companies with incomplete effective configurations, missing current company hierarchy versions, invalid company-to-legal-entity parents, non-company configuration targets, confirmation-to-configuration scope mismatches, company confirmations attributed to missing, cross-tenant, or non-human actors, or stale company account-set confirmation fingerprints, explicit/legacy account counts, company accounts with invalid owners and accounts with cross-company parent-scope mismatches, company-owned accounts with ledger history, company account-rollup drift, journal lines with missing tenant-matched entries or accounts and line/account company-scope mismatches in either direction (company or legacy entries), explicit/legacy journal-entry counts, journal entries with missing tenant-matched periods or period-scope mismatches, and non-company journal/document owners, explicit/legacy AR/AP document counts, lines with missing tenant-matched documents or accounts, and line-account scope mismatches in either direction, AR/AP documents with missing tenant-matched journals and document-to-journal or control/tax-account scope mismatches, company/legacy AR/AP allocation counts, allocations with missing target documents, credit-note sources or journals, and parent-scope mismatches, AP withholding-account scope mismatches in either direction, company/legacy approval policy and request counts, including policies with missing/non-human approver permissions or company PO approval policy counts and requests targeting non-company units, requesters missing from or outside the tenant, and approved/rejected requests without a same-tenant human decider or that violate the effective policy's second-human rule, requests with invalid decision evidence, and cancelled requests not cancelled by their requester, company matching policy/confirmation readiness, stale confirmations, and confirmations attributed to missing, cross-tenant, or non-human actors, company aging-config counts and missing-company counts, invalid company-period owners, close runs or checklist steps with missing tenant-matched parents, and closed company periods missing completed close runs, checklist steps, or required approval evidence, and approval request-to-subject scope mismatches, supported-subject requests with missing tenant-matched parents, requests with null or unrecognized subject types, and requests whose action kind does not match its required subject type. It also reports explicit-versus-legacy PO counts and company POs already approved and already closed as separate counts,
receipt/order and receipt-line parent checks for missing tenant-matched rows, plus procurement rows with non-company owners, company/legacy invoice matches, missing tenant-matched invoice-match parent counts, and parent-scope mismatches (including missing referenced rows), GR/IR write-off and restore rows separately (plus their combined total), catch-up rows, PO-line account-scope mismatches (including missing orders/accounts), separate missing-tenant-parent counts for GR/IR releases and catch-ups, release-to-order scope mismatches (including missing order parents), separate missing-tenant-target counts for GR/IR restores, restore-to-write-off parent mismatches (including missing targets), tenant-level GR/IR and AR/AP controls split between company-owned, legacy-owned, and missing tenant-matched accounts, company GR/IR declarations with account-ownership mismatches or a non-company target unit, and company AR/AP controls with mismatched account or company scope.
These inventory values do not infer ownership or authorize writes/backfills. The optional `--out` path creates a new
0600 file exclusively and refuses to overwrite prior evidence. CI run `45592490301` passed PostgreSQL 16 integration
assertions against real legacy procurement and GR/IR fixtures, company GR/IR declaration inventory, a company
account-assignment versus confirmation race test, and a negative write attempt inside the preflight's read-only
transaction; unit tests also verify protected, non-overwriting report output. This is test evidence, not production data
or production-equivalent ownership evidence. `ERP_DATABASE_ADMIN_URL` is not configured in the workspace, so the
production-equivalent preflight and retained JSON output remain outstanding. Do not backfill or treat any company as
legally confirmed until that output is reviewed and the owner-supplied identity/configuration is confirmed.

## 8. Acceptance and freeze status

This is an implementation-derived draft, not final owner sign-off. Before downstream modules treat it as frozen:

1. Review the API/schema wording against the current OpenAPI and migrations.
2. Run the preflight on a reviewed production-equivalent database and retain its JSON output; reconcile every ambiguous
   ownership count before any backfill.
3. Complete cross-company/cross-tenant production-equivalent RLS and concurrency evidence.
4. Preserve the fail-closed boundaries above until their full consumer workflows have PostgreSQL-backed proofs.
