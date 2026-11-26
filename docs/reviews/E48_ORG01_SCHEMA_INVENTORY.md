# E48.1 — Organisation scope inventory

**Status: code/schema inventory; not a migration specification.** This records what the current repository actually stores
before ORG-01 introduces company ownership. Tenant remains the RLS boundary throughout. A row being tenant-scoped does
not make it company-scoped, and no company assignment is safe to infer from a tenant slug, name, or region.

## Current tenant-level configuration and finance facts

| Current fact | Current source | ORG-01 implication |
|---|---|---|
| Locale, timezone, currency, fiscal-year variant | `platform.tenant_setting`; new-tenant defaults in `app/platform/tenancy/service.py` (`currency=BDT`, `fiscal_year_variant=jul-jun`) | Defaults are configuration only. Copy only values that actually exist for a tenant; do not make a default a verified company fact. Each copied value needs provenance. |
| Fiscal periods and close state | `fin.fiscal_period` (`tenant_id`, date range, `OPEN`/`CLOSED`, close actor/time) | Existing periods/close history must remain intact. Calendar variant and sealing policy are not modelled as company-owned configuration today. |
| Chart of accounts | `fin.account`, with tenant-wide account codes and parent links | There is no separate chart identity table. The owner selected direct company ownership: each account will carry its company scope, and the chart is the company's account set. Account IDs/codes remain unchanged; code uniqueness may be strengthened from tenant to company only after collision analysis. |
| Functional currency on postings | `fin.journal_entry.currency` and generated base amounts from line currency/rate; tenant `currency` setting is only a default | Existing posted amounts and generated/base values must not be recalculated or rewritten during scope migration. A company's functional currency must govern new postings without changing the historical source values. |
| Tax registrations | No company registration-set table found. `fin.party.tax_id` is counterparty data, not a company's legal registration. | Never reuse a party tax ID or infer the company's registration set. Missing registrations stay explicitly unconfigured; an authorized company setup must explicitly supply even an empty set. |
| Period sealing / lock dates | Period `status`, `closed_at`, and `closed_by`; no separate company seal/lock-date policy table found | Do not translate a closed period into a legal sealing date. Preserve actual period lifecycle and design company-level policy separately. |
| GR/IR account | Legacy `prc.control_account` (`kind='GR_IR'`) remains one row per tenant; migration `0037` adds a separate `prc.company_control_account` declaration keyed by tenant/company/kind | Company declarations validate exact company account ownership and liability type, but remain configuration-only. They do not inherit the tenant declaration and do not enable receipt/accrual/reconciliation or releases. |
| Procurement matching | `prc.purchase_order`, `purchase_order_line`, `goods_receipt`, `goods_receipt_line`, `invoice_match`; matching validation is in `sql/96_procurement.sql` and `sql/121_company_procurement_orders.sql` | PO headers now accept optional company ownership and company-matched accounts; existing rows remain unscoped. Receipts inherit the PO scope but company receipts fail closed until GR/IR journals and controls are scoped. |
| Approval policies | `platform.approval_policy` effective-dated by tenant/action/currency; requests store tenant/action/subject | Company must become part of the policy lookup and request snapshot; this is a downstream consumer, not solved by an org tree. Existing requests/history must remain queryable. |

## Tenant-owned finance record inventory

These current records carry `tenant_id` and are protected under tenant RLS, but have no `company_id` today. The likely first-wave
company-owned records are shown in bold; exact ownership is still a product/schema decision where noted.

- **Ledger/configuration:** `fin.account`, `fin.fiscal_period`, `fin.journal_entry`; `fin.journal_line` belongs through its journal entry. `fin.entry_sequence` is one counter per tenant and is explicitly downstream E49. `fin.account_rollup` is a derived ledger projection and must continue to agree with its source lines.
- **Subledgers:** `fin.party`, `fin.ar_control`, `fin.ar_aging`, `fin.ar_document` and lines/allocations; `fin.ap_document` and lines/allocations. Company scope for party master data versus transaction headers needs a deliberate ownership rule; posted document scope must be preserved.
- **Procurement / GR/IR:** `prc.control_account`, `purchase_order` and lines, goods receipts and lines, invoice matches, write-offs, and catch-ups. Child rows need composite references to their scoped parent; receipt/catch-up/write-off history must not be renumbered or rewritten.
- **Finance reporting and operations:** `fin.statement_section`, `fin.account_mapping`, close runs/steps, imports/rows, notes/sections, and `fin.rd_project`. Some are company-owned setup, some inherit from a company-owned process, and some may remain tenant-wide; ownership must be resolved before adding foreign keys.
- **Approvals:** `platform.approval_policy` and `platform.approval_request`; company-aware policy matching and subject identity must preserve existing approval history.
- Platform identity, audit, jobs, notifications, tenant settings, and roles remain tenant/platform-owned. ORG-01 must not change tenant isolation or make company an RLS boundary.

The finance and adjacent product DDL reviewed for this inventory is in `backend/sql/50_finance_core.sql`,
`60_finance_reporting.sql`, `80_finance_notes.sql`, `90_finance_ar.sql`, `91_finance_ap.sql`, `95_platform_approval.sql`,
`96_procurement.sql`, `97_gr_ir.sql`, `103_gr_ir_write_off.sql`, `105_gr_ir_catch_up.sql`, and `107_account_rollup.sql`.
Tenant/RLS patterns were cross-checked in `10_platform_tenancy.sql`, `20_platform_identity.sql`, and `30_platform_audit.sql`.

## Existing relational/security enforcement relevant to scope

The reviewed finance/product tables have `ENABLE` and `FORCE ROW LEVEL SECURITY` with policies comparing each row's
`tenant_id` to `app.tenant_id`; `WITH CHECK` applies the same predicate to writes. This tenant policy is mandatory and
must remain after adding company references. Existing policies cover the finance core, reporting/imports, notes,
AR/AP, approvals, procurement, GR/IR write-offs/catch-ups, and ledger rollup.

Existing uniqueness is predominantly tenant keyed: account/party/note codes, period codes, journal entry numbers and
idempotency keys, document numbers (tenant + document type), purchase-order numbers and receipt numbers. Child row
uniqueness is generally keyed by the current header ID plus a line number or business key. E49 must add company and
document type to the relevant business-number keys without altering already-issued values.

A significant schema constraint for E48 is that many cross-table foreign keys currently reference a bare UUID, even
where both tables carry `tenant_id`: examples include journal entry→period, journal line→entry/account, account→parent,
AR/AP document→party/account/entry, procurement headers/children, and GR/IR actions→source/entry. Existing guards
and service code supply important validity checks, but these are not a substitute for the desired composite
`(tenant_id, company_id, referenced_id)` guarantees. The migration must add tenant/company-safe keys in stages, without
removing existing trigger protections until equivalent composite references and negative tests are in place.

Relevant business integrity triggers include period overlap, account hierarchy, journal period/open/immutable/balance
checks, AR/AP postability and immutability, procurement order/receipt/match accounting checks, GR/IR account and ledger
proofs, and derived account rollup maintenance. They must be preserved and retargeted to company configuration where
appropriate; no trigger should be weakened just to make a backfill pass.

Current service/API consumers that need explicit company scope review include:

- `app/finance/service.py`, `app/finance/api.py`: account and period setup, journal posting, period lookup, approval gating.
- `app/finance/reporting.py`, `app/finance/trace.py`: periods, close runs, statements, rollups and ledger drilldown.
- `app/finance/ar.py`, `app/finance/ap.py`, `app/finance/subledger.py`: AR/AP documents, control accounts, party references and posting legs.
- `app/procurement/service.py`, `app/procurement/api.py`, `app/procurement/grir.py`: purchase orders, receipts, matching, GR/IR configuration and releases.
- `app/platform/approval/service.py` and `app/platform/approval/api.py`: tenant-wide effective approval policy and request gating.

This is the first-wave consumer map, not proof that every SQL helper or reporting query has been individually migrated.

## Table/FK/key matrix (current schema)

All rows below remain protected by tenant RLS. The `company treatment` column records the implemented scope and the
remaining E48 work; an implemented field or guard does not mean the table's full consumer set is company-safe.

| Table | Current natural/unique key | Current references relevant to scope | Company treatment to resolve |
|---|---|---|---|
| `fin.account` | `(tenant_id, code)` | `parent_id → fin.account.id` | Chart identity and account ownership; parent must be same tenant/company. |
| `fin.fiscal_period` | partial unique `(tenant_id, code)` for legacy rows; `(tenant_id, company_id, code)` for company rows; overlap trigger is per calendar | composite `(tenant_id, company_id) → platform.organisation_unit` | Migration `0032` adds optional company scope; scoped postings require a matching company period with no legacy fallback. Existing periods stay unscoped; close/checklist/result-transfer remain blocked for company periods until their consumers are scoped. |
| `fin.journal_entry` | `(tenant_id, entry_no)`, `(tenant_id, idempotency_key)` | `period_id`, reversal IDs, closing-period ID by bare UUID | Company on header; period/reversal/close refs composite-scoped. Preserve posted rows. |
| `fin.journal_line` | `(entry_id, line_no)` | entry, account, R&D project by bare UUID | Inherit company from entry; account must belong to entry's company/chart. |
| `fin.entry_sequence` | `tenant_id` primary key | tenant | E49 replaces pooled tenant scope only after E48; never renumber history. |
| `fin.rd_project` | `(tenant_id, code)` | — | Decide company vs tenant-wide analytic master. |
| `fin.statement_section` | `(tenant_id, statement, code)` | tenant | Company reporting setup or tenant-wide template; resolve. |
| `fin.account_mapping` | `(tenant_id, account_id)` | account and statement section by bare UUID | Company/chart-consistent mapping. |
| `fin.close_run` / `fin.close_step` | one `CLOSED` run per tenant/period; `(run_id, code)` | period/run by bare UUID | Inherit company from period and close run. |
| `fin.import_batch` / `fin.import_row` | `(batch_id, row_no)` | journal entry / batch by bare UUID | Company on batch; rows inherit, posted entry must agree. |
| `fin.note` / `fin.note_section` | `(tenant_id, code)`; `(tenant_id, note_id, section_id)` | note/section by bare UUID | Reporting annotation ownership to resolve; no posting ownership implied. |
| `fin.party` | `(tenant_id, code)` | — | Decide whether party master stays tenant-wide or is company-owned/shared. `tax_id` is party data, not company registration. |
| `fin.ar_control` / `fin.company_ar_control` / `fin.ar_aging` | `(tenant_id, party_type)` / `(tenant_id, company_id, party_type)` / `tenant_id` | account by bare UUID; company account ownership is validated in SQL | Tenant control remains for unscoped documents; company control is explicit for scoped AR/AP; aging bucket edges remain tenant-level. |
| `fin.ar_document` / `fin.ap_document` | `(tenant_id, document_type, document_no)`; AP supplier-reference uniqueness split between tenant-unscoped and company-scoped indexes in `0031` | party, accounts, journal entry by bare UUID | Company on document; sequence key and every referenced account/entry become company-aware. |
| AR/AP lines and allocations | line number per document; allocation has no business-number series | document, party, account, entry by bare UUID | Inherit document company; cross-document allocations must be same company unless explicit policy allows otherwise. |
| `platform.approval_policy` | `(tenant_id, action_kind, currency, effective_from)` | approver permission | Add company scope to policy key and lookup; retain tenant RLS. |
| `platform.approval_request` | one open request per tenant/action/subject | user refs; subject is polymorphic UUID/table name | Snapshot company scope at request; existing requests stay unchanged/readable. |
| `prc.purchase_order` | `(tenant_id, order_no)` | party and user IDs | Company on header; party policy and account references must agree. |
| `prc.purchase_order_line` | `(order_id, line_no)` | order and account by bare UUID | Inherit order company; account belongs to same company's chart. |
| `prc.goods_receipt` | `(tenant_id, receipt_no)` | order and correction receipt by bare UUID | Inherit company from order; correction remains same company. |
| `prc.goods_receipt_line` / `prc.invoice_match` | `(receipt_id, order_line_id)` / `(document_line_id)` | receipt/order line/document line/order line by bare UUID | Inherit company through parents; matching must prove company equality. |
| `prc.control_account` | `(tenant_id, kind)` | account by bare UUID | Company-keyed GR/IR configuration, with current ledger proof retained. |
| GR/IR write-off / catch-up | unique journal entry; catch-up `(batch_id, order_line_id)` | order line and journal entry by bare UUID | Company inherited from source order and posting; retain immutable history and maker-checker work. |
| `fin.account_rollup` / `fin.account_company_rollup` | `(tenant_id, account_id, entry_date, closing)` / `(tenant_id, company_id, account_id, entry_date, closing)` | tenant/account; tenant/company/account composite references | Migration `0043` adds the company projection, trigger maintenance, backfill, verifier and operator-only rebuild. Legacy readers subtract company totals from the existing aggregate. PostgreSQL CI run `45546499276` applied migrations through `0043` and passed all four jobs, including integration tests. |

The present FK list and uniqueness above were checked directly against the SQL `CREATE TABLE` blocks. Many tables also have
non-constraint indexes and trigger-maintained invariants; migration implementation must preserve them in canonical SQL and
add explicit tests rather than infer safety from an ORM relationship.

## Proposed temporal contract (to be frozen in E48.1)

Owner clarifications on 14 November 2026 select the following design directions:

- Store unit identity separately from dated versions. Dates are business dates in the tenant's configured timezone.
- Version intervals are half-open `[effective_from, effective_to)`, with a null end meaning open-ended. At most one version
  of an identity can be active on any date; an `as_of` query returns exactly that version or no row.
- Backdated corrections are allowed only through an explicit, human-authorized and audited correction workflow with a
  reason. Ordinary edits do not silently rewrite past effective ownership. The implementation must keep corrected and
  prior-effective values queryable; the exact bitemporal/recorded-history representation remains to be specified.
- A version's parent must be a valid same-tenant unit of the immediately preceding hierarchy level and must exist on every
  date the child version is effective. Parent changes are new dated versions; cycles are structurally impossible if levels
  are enforced.
- Company configuration is separately versioned on the same half-open date semantics. Confirmation records the exact
  config version (or immutable digest); changing any required setting invalidates that confirmation for later posting dates.
  Provisional companies remain unconfirmed until the authorized human confirmation action succeeds.
- The owner selected **accounts directly on the company**: no reusable `chart_of_accounts` entity is introduced. The chart
  is the set of account rows owned by a company. The confirmation predicate therefore requires a nonempty company account
  set, not a chart UUID. Existing account identities/codes must be preserved when attached to the provisional company.

These selections are now reflected in the E48 plan. Before DDL, specify the audited backdated-correction record and parent
coverage constraints; do not implement corrections as unaudited destructive edits.

## Required invariants before the first company-scope migration

1. Every existing finance row remains under its existing tenant RLS policy. A company FK must be composite `(tenant_id, company_id)`; company IDs never authorize cross-tenant access.
2. Existing posted entries, source/document identifiers, numbers, amounts, dates, and projections remain unchanged. Migration backfill adds ownership metadata only; it must not replay postings or alter calculations.
3. Each existing tenant gets exactly one explicitly provisional legacy company, sourced from known tenant configuration only. Store per-field source/provenance and leave unavailable settings missing. A human confirmation gate blocks new company-scoped postings until the legal identity and required configuration are confirmed.
4. Tax IDs on `fin.party` are not company registrations. Tenant display/region/currency defaults are not proof of legal identity or statutory settings.
5. Before finance-scope DDL is frozen, E48.1 must settle company ownership of shared masters/setup, tax-registration representation, and the compatibility/rollback report. The initial unit schema does not yet change finance ownership.

## E48 implementation delta and next evidence step

Repository work since the initial inventory adds `backend/sql/114_company_configuration.sql` / migration `0029` and
`backend/sql/115_subledger_company_scope.sql` / migration `0030`: nullable company ownership on `fin.account`,
`fin.journal_entry`, `fin.ar_document` and `fin.ap_document`; effective/recorded-time company configuration; immutable
human confirmation; tenant RLS; and a posting gate for explicitly company-scoped journal entries. The gate checks the
exact configuration version, the confirmed fingerprint of the current account set, and line-account ownership. Scoped AR/AP documents validate their company-owned accounts and propagate scope to generated journal entries.
Database guards also require credit set-offs and payment journals to stay within the target document's company. Migration
`0031` adds RLS-protected company AR/AP control declarations and effective-company-currency validation; tenant controls and
tenant currency remain the legacy path for unscoped documents. AR/AP reconciliation and aging can filter by company, and
period-close subledger checks reconcile each declared scope while failing on posted scoped documents with missing/mismatched
control or effective currency. AP supplier-reference uniqueness is per company for scoped bills. Aging bucket edges remain
tenant-level. Migration `0032` adds optional company ownership to fiscal periods, with per-company code/overlap rules and
strict journal-period scope matching; it does not backfill legacy periods. Company-period close, checklist and result
transfer are fail-closed pending company-aware close, GR/IR and mapping consumers. Migrations `0035` and `0036` add
explicit company matching policies and optional company PO ownership/approval; company PO lines must use accounts owned by
the same company. Company receipts remain blocked until GR/IR is company-scoped. This is still a first-wave guard, not the
full ownership migration: existing rows are not assigned, and receipt/accrual history, shared masters and close consumers
remain tenant-scoped pending decisions and proofs.

`backend/tools/company_scope_preflight.py` is a read-only, admin-role report for collecting the first migration inputs:
actual source-setting values, existing-company/ownership state, account and journal history counts, subledger/procurement
volume, legacy tenant-level controls, company control rows, company confirmation/posting-readiness counts, currency/control
readiness gaps (including existing scoped documents), tenant-level aging counts, and posted-entry balance exceptions. It marks missing legal/statutory values explicitly and never treats tenant
name/slug/region as legal identity. Run it after `0036` against a production-equivalent database and retain its JSON output
before designing or executing the backfill. The report now counts company-owned and legacy tenant fiscal periods, but
does not decide whether any historical period should be assigned to a company. Its counts do not by themselves prove ledger equality or make a migration
safe; a reviewed backfill still needs before/after reconciliation and a controlled exception for accounts with ledger
history (the regular API intentionally refuses assigning those accounts).

## GR/IR company-scope implementation boundary (inspected after migration 0038)

The tenant GR/IR path is a connected accounting invariant, not just a declaration row. The following consumers currently
resolve the single `prc.control_account` row by `(tenant_id, kind)` and/or aggregate all tenant ledger activity:

- `backend/app/procurement/grir.py`: tenant `read_settings` / `declare`, `gr_ir_account_id`, receipt-accrual construction
  and posting, valued open schedule, `reconcile` / `_ledger_balance`, write-off and restore release records, and catch-up
  preview / execution / history remain tenant-scoped. Migration `0037` adds separate company declaration read/write
  methods, but these are not consumed by the accounting/reconciliation path.
- `backend/sql/97_gr_ir.sql`: legacy declaration/account validity and balance guards, `gr_ir_account` / expected-movement
  functions, receipt-accrual pairing, journal-leg proof, and tenant RLS. Later lifecycle DDL in
  `103_gr_ir_write_off.sql`, `104_gr_ir_write_off_restore.sql`, and `105_gr_ir_catch_up.sql` similarly keys release
  state and guards by tenant/source, not company.
- `backend/app/procurement/api.py` and `schemas.py`: legacy settings, open schedule, reconciliation, write-off, restore,
  and catch-up endpoints still expose no company scope. New `/procurement/companies/{company_id}/gr-ir` setup routes
  are available, and responses explicitly report `receipts_enabled=false` until the remaining consumers are scoped.

Migration `0036` deliberately blocks company-owned receipts in SQL before the legacy tenant accrual trigger can accept
one; the procurement service also rejects the same scope. Migration `0038` adds optional company ownership to receipt
headers and lines, validates exact equality with the parent PO/receipt, and carries the company value through the legacy
service/read contract. Migration `0039` prevents posting company journals directly to a declared GR/IR account and
requires its candidate balance to be zero before declaration. Neither migration backfills rows or implements receipt
accrual, so neither removes either receipt block. Do not remove
or relax the guards until the full vertical slice below is implemented and verified. PO company ownership and AP
matching do not establish GR/IR accounting ownership.

The next GR/IR slice must therefore be staged in this order, retaining the original tenant-keyed declaration and all
legacy-unscoped behavior:

1. **Configuration foundation implemented in migration `0037`**: `prc.company_control_account` has separate
   `(tenant_id, company_id, kind)` identity, forced tenant RLS, exact-company active/postable/liability account checks,
   supplier-control exclusion, human actor requirement and nonzero-balance protection on re-point/withdraw. New settings
   routes never inherit the tenant declaration and return `receipts_enabled=false`. No legacy declaration is copied.
   Migration `0039` also refuses nonzero candidate balances and blocks direct company journal postings to a declared
   company GR/IR account while the supported receipt/release path is unavailable. This does not make the accounting
   consumer company-aware.
2. Migration `0038` carries explicit scope on receipt headers/lines and enforces equality with their PO/receipt;
   it leaves historical rows untouched and retains the receipt block. The accrual draft builder now accepts explicit
   company scope, resolves only the company GR/IR declaration, checks each line account's company, and uses the exact
   company period and effective functional currency. The service/database receipt gates remain closed, so this builder
   is not yet a live company receipt path. Migration `0041` and the service layer refuse company write-off, restore,
   and catch-up operations. Migration `0042` adds nullable explicit company ownership to release/catch-up rows without
   backfilling historical data, verifies parent-scope equality, and adds exact-scope read helpers; write operations
   remain blocked pending ADR-0058 staging. Keep tenant-only documents on the unchanged path.
3. Company open-schedule and reconciliation read paths filter exactly by `(tenant_id, company_id)`; ledger balance reads
   use the selected company's journal rows because `fin.account_rollup` is not company-keyed. Migration `0040` makes the
   posting-time GR/IR leg proof select only the exact company declaration and company-owned receipt/AP match sources;
   the separate posting gate remains closed. Migration `0041` blocks company write-off/restore/catch-up writes, and
   `0042` adds exact parent-linked company IDs plus company-aware read helpers. Legacy unscoped report/catch-up reads
   exclude company PO lines. The ADR-0058 approval workflow and company activity reconciliation remain; do not enable
   company receipts before both are verified. Never fall back to tenant declarations or balances.
4. Implement ADR-0058 as proposal → independent human decision → completion for every write-off, restore and catch-up.
   Snapshot all source lines, quantities, date, reason, company and derived amount; rejected/pending/stale/missing approval
   must create no release row, journal, or consumed entry number. Preserve legacy direct actions only for unscoped records
   until an explicitly reviewed compatibility decision changes them.
5. Only then remove the `0036` company-receipt block. Prove SQL and service-level refusals before that change, as well as
   two-company isolation, cross-company account/receipt/release rejection, tenant RLS, exact period/configuration
   matching, ledger-to-schedule equality, and maker-checker bypass negatives on PostgreSQL 16.

The declaration/settings, exact-company read/report paths, exact-scope posting-time leg proof, and company-scoped
accrual draft construction are implemented. Company receipts remain blocked by service and database guards; no
company receipt accrual can yet post. Company release and catch-up writes are explicitly blocked in service and SQL.
Migration `0042` carries optional company ownership on new release/catch-up rows, enforces exact parent equality, and
provides company-aware read helpers without assigning ownership to historical rows. The ADR-0058 runtime lifecycle remains unimplemented; read-only reconciliation cannot yet reconcile company receipt activity.
Migration `0044` now implements company-period close checklist, scoped result transfer and approval proof, with a PostgreSQL
integration/concurrency proof. Direct `service.close_period` remains fail-closed for company periods. This close work does not
remove either receipt guard. Next implement approval-backed company release operations and verify company activity
reconciliation before considering removal of either receipt guard.

## Verification boundary

This inventory was derived from repository SQL DDL, ORM mappings and service defaults. It is not evidence that a running database has
no out-of-band changes. CI run `45385362974` applied migrations through `0036` and passed all four jobs for commit `b805618`, including PostgreSQL 16 migrations/integration tests, static/unit/API tests, the database-free PostgreSQL suite, and isolation/AI-authority tests. Earlier CI run `45354787850` applied migrations through `0032` and passed all four jobs. PostgreSQL 16 integration coverage includes two-company AR/AP currency, controls, account guards and generated journal scope, plus company-calendar overlap and strict period matching, company-scoped manual posting, cross-company account rejection, period reassignment/close database guards, and stale account-set confirmation refusal. The canonical SQL also passes the PGlite isolation and finance negative-control suites. These checks do not validate production data, out-of-band changes, company-specific concurrency, or a production-equivalent preflight run. For the current fail-closed GR/IR slice, local Ruff, format, mypy, and full unit/API suites pass. CI run `45430284232` applied
migrations through `0042` on PostgreSQL 16 and passed all four jobs, including the complete integration suite and migration
application. Migrations `0040`–`0042` add exact-company posting-leg proof, fail-closed release/catch-up guards, and explicit
parent-linked release ownership/read helpers without removing receipt or journal posting gates. PostgreSQL coverage verifies
company receipt/source and release refusals plus forged-scope rejection. This verifies the current guards and scope columns; it does not verify production data, production-equivalent preflight,
company-specific concurrency, or enabled company receipt accounting/reconciliation. The statement/trial-balance scope slice is implemented in migration `0043` plus exact-company report selectors: company readers use `fin.account_company_rollup`, while legacy readers subtract company activity from the original aggregate. PostgreSQL CI run `45546499276` applied migration `0043` and passed all four jobs, including integration tests exercising company reporting and projection parity. Migration `0044` then added exact-company close checklist/transfer/approval consumers while keeping the direct service close fail-closed. PostgreSQL CI run `45551211442` applied through `0044` and passed all four jobs, including full PostgreSQL integration tests and the company-close concurrency regression. This verifies tested migration/code behavior, not production data, production-equivalent preflight, company-specific production concurrency, or company receipt reconciliation. Neither the projection nor company-period close enables company receipts, release/catch-up writes or direct company GR/IR journals. The read-only preflight now requires numeric Alembic revision `0044` or later and issues `SET TRANSACTION READ ONLY`; its production-equivalent execution and JSON evidence remain outstanding.
