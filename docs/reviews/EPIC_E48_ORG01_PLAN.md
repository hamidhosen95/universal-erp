# E48 — Organisation scope first (ORG-01)

**Status: in progress; owner review and production evidence remain required.** Owner decision: build the
multi-company organisation model before adding more business data (ADR-0057). This is not a delivered epic, and
D-51, D-59 and D-62 remain open until company scope reaches their consuming records.

## 1. Decisions recorded

The owner selected three directions on 14 November 2026:

| Decision | Selected direction | Record |
|---|---|---|
| E07-8 / D-51 / D-59 / D-62 | Build `ORG-01` before more business data; keep tenant as the security boundary and add companies within it | ADR-0057 |
| D-93 | Require a different human to approve every GR/IR write-off, restore and catch-up, for every amount | ADR-0058 |
| ADR-0039 numbering option | Separate business-document sequences by company and document type; do not pool numbers with unreviewed gaps | ADR-0059 |

The latter two decisions follow the organisation model so their requests and sequences can carry company scope. They are
direction decisions, not implemented controls. The existing one-person GR/IR actions and current sequence code remain
unchanged until their migration and negative controls are ready.

## 2. Product boundary

Implement the organisation portion of ORG-01, not the entire Organisation & Master Data tier. The acceptance target is
FR-ORG-001 and FR-ORG-002:

- The hierarchy is `group → legal entity → company → business unit → branch → department → cost centre → profit
  centre`.
- Nodes are tenant-owned, effective-dated, and answerable as of a supplied business date.
- Company configuration includes functional currency, fiscal calendar variant, chart of accounts, tax-registration
  set, and sealing/lock dates.
- Each company-owned finance record names a company in addition to its tenant. A composite tenant/company reference
  and RLS ensure a company from another tenant cannot be used.
- Approval policy, procurement matching, and GR/IR account consumers move to company scope in the same programme;
  an organisation tree without these consumers is not closure of their defects.
- **Downstream authority dependency (E49, design only):** physical-return approval requires company-specific human authority in addition to the dedicated E49 permission. **Recorded model direction:** represent that authority through an active company-scoped role assignment, separate from the `inventory.return.approve` permission; tenant-level permission alone is insufficient. ORG-01 must define the reusable authority primitive and its active/revoked lifecycle; E49 will consume it and evaluate authority at decision time. A role assignment added before decision may authorize a pending request; revocation before decision blocks it; revocation after a completed decision does not rewrite that decision. **Recorded administration direction:** an administrator already authorized for a company may grant/revoke any existing company-scoped role only within that same company; cross-company grants are disallowed, and the operation must be audited. No separate approval for a role grant is required; same-company administrators may assign any existing company-scoped role to themself, with the operation audited. The role assignment establishes company authority only and does not replace `inventory.return.approve`. The company setup/confirmation flow is the selected bootstrap path for designating the initial company administrator. A different human, designated by the owner, must explicitly approve the initial company-admin designation in addition to the company-setup confirmation; the owner’s delegation, approver authority, and evidence must be recorded in setup. The owner may designate a human delegate rather than personally approve. The owner-designated approver may also be the initial-admin nominee. **Recorded evidence-storage decision:** keep the owner-supplied delegation document in the owner's controlled repository; store only a stable repository/document reference, SHA-256 digest, reviewer identity, validation outcome, and timestamp in the setup audit. The digest supports integrity checking but does not establish the document's authority or validity. A separate human reviewer, authorized by the owner and possessing relevant legal, compliance, or corporate-governance expertise, validates that evidence before the owner-designated human approves the initial-admin designation; the reviewer must differ from both the setup confirmer and the initial-admin approver. **Recorded qualification-evidence direction:** retain an owner-supplied or organization-controlled credential/experience evidence reference plus reviewer attestation, keeping the underlying evidence outside ERP. Qualified review must still define accepted credential types and any equivalent qualifications; the retention schedule, repository safeguards, exact role definitions, and implementation lifecycle details remain subject to the E48 owner and qualified legal/privacy review. No implementation of the company-scoped role-assignment model or E49 returns is authorized by this dependency note.

**E49-specific role coordination (design only):** E49 requires a company-scoped quality-administrator role for maintaining a company's item condition-to-disposition matrix. Unlike the general company-admin role-assignment direction above, each quality-admin grant and revocation is requested by one owner-designated human and approved by a different owner-designated human; nominee is distinct from both and cannot hold the company-admin role. No self-grant or self-approval. The appointment evidence remains outside ERP; its external reference/digest is omitted from this role's minimal audit record. Audit company, nominee, requester, approver, reason, timestamps, and previous/new assignment status. Grant authority begins at the second approval; revocation takes effect at its second approval and immediately blocks new or pending/uncommitted edits, while effective matrix versions and completed inspection decisions remain immutable. A current formal credential from a verifiable issuer, relevant to quality inspection, product safety, or the regulated product, is required. A qualified reviewer may accept an equivalent qualification only by documenting the equivalency and its scope. Retain underlying credential and verification evidence outside ERP in a restricted company-controlled repository under a qualified legal/privacy-approved retention schedule and applicable law; preserve artifacts when required by legal hold, with no fixed duration selected here. Limit access to named authorized quality/HR/legal personnel; log access grants, revocations, and evidence changes; review named access at least annually and record the outcome/changes. Requester submits evidence and attests eligibility; a qualified independent third-party verifier, distinct from nominee/requester/approver and without a conflict impairing verification, checks issuer/authenticity and relevance and discloses conflicts; the distinct owner-designated approver confirms before granting. ERP stores stable evidence reference, SHA-256 and verification status, not credential content. Credential validity and independent verification are confirmed at grant; no scheduled periodic recheck is required while assignments remain active. At recorded expiry or when revocation/unverifiability becomes known, suspend all of that person's company-scoped quality-admin assignments immediately and bar new proposals. Already-submitted proposals may finish distinct approval only while the assignment itself remains active; role revocation invalidates that administrator's pending/uncommitted proposals. Active approved versions and inspection snapshots/decisions remain intact. Before edits resume, require current valid credential and full two-human reappointment approvals separately for each affected company assignment. Matrix maintenance is separately controlled: the quality administrator submits each company/item matrix change and a different owner-designated human approves it. Approved changes activate immediately at the distinct owner-designated approval timestamp. Completed inspection-evidence submission snapshots the active matrix version ID, immutable ruleset SHA-256, matched rule ID and immutable applicable-rule copy; the final decision binds inspection/source, company/item, quantity/condition, disposition, captured version/rule, checker/time/outcome and resulting movement/journal references. The captured snapshot determines disposition eligibility even if a pair is later removed; at decision, evaluate editor/checker separation against the latest active version's corresponding company/item pair. Activation and evidence submission serialize under the same tenant/company/item lock: activation-first captures the new version, submission-first retains the prior snapshot. Concurrent matrix changes serialize under the same tenant/company/item lock and are revalidated against the latest active version; stale proposals must be rebased and resubmitted for distinct approval. All matrix changes, including rollback, create a new approved version; never edit/delete version contents in place. The minimal change audit stores tenant/company/item, prior/new version IDs, requester, approver, and timestamps; ruleset contents are separately versioned. Include an external evidence reference and SHA-256 only for exceptional or delegated approvals. Prior versions and completed decisions remain immutable. Treat the appointment/change rules as role-specific policies to be resolved in E48's reusable authority/lifecycle model; exact credential/equivalency criteria, evidence retention/validation controls, implementation-level snapshot/concurrency proof, and implementation authorization remain open.

Party, product, UoM, currency-rate, analytic-dimension, pricing, DOA-engine and intercompany accounting modules are
not delivered merely by creating the organisation tree. `intercompany` flags are metadata only; no elimination or
intercompany posting is included.

## 3. Proposed implementation phases

### E48.1 — Inventory and schema contract

1. Enumerate every tenant-owned finance table, FK, unique index, RLS policy, trigger and service that owns or reads a
   company-level fact.
2. Specify hierarchy temporal semantics, as-of lookup, parent/child validity rules, company configuration versioning,
   and composite tenant/company FKs before writing the migration.
3. Map current tenant-level functional currency, periods/calendar, chart, tax registrations, lock dates, matching
   setting, GR/IR account and approval policies to a company-level owner. Do not infer missing statutory values.
4. Decide the legacy-data mapping and rollback policy with evidence from the existing schema. A migration must refuse
   ambiguous ownership rather than attaching history to a guessed legal entity.

Initial inventory is recorded in `docs/reviews/E48_ORG01_SCHEMA_INVENTORY.md`. It confirms that tenant currency and
fiscal-year defaults live in `platform.tenant_setting`, periods and close status live in `fin.fiscal_period`, accounts
have no chart identity table, company registrations have no dedicated table, GR/IR control is one row per tenant, and
approval policies are tenant-scoped. This is repository evidence, not a live-database audit.

On 14 November 2026 the owner clarified that effective intervals use half-open `[effective_from, effective_to)` dates;
backdated corrections are allowed only through a human-authorized, reasoned, audited correction workflow that retains
prior values; and accounts belong directly to the company, whose chart is its account set (no separate chart entity).
Confirmation must bind to the specific company-configuration version and become stale when required settings change.
E48.1's initial hierarchy and correction contract is reflected in the first migration; remaining inventory work is to
review finance ownership of shared masters and produce a rollback/count report before finance-scope DDL.

### E48.2 — Organisation domain and API

Initial unit-model slice is implemented in migration `0028` / `backend/sql/113_organisation.sql` and
`backend/app/platform/organisation/`: tenant-owned unit identity, half-open effective versions, bitemporal recorded history,
forced tenant RLS, same-tenant composite parent references, parent-level/interval checks, database permission checks,
human-only create/revise routes, audited reasoned backdating, as-of reads and version history. The PostgreSQL 16
integration proof creates the company hierarchy and confirms configurations; canonical DDL also passes the PGlite
isolation suite. Production RLS and company-specific concurrency probes remain outstanding.

The next implementation slice adds `0029` / `backend/sql/114_company_configuration.sql` and
`backend/app/platform/organisation/company_service.py`: effective/recorded-time configuration revisions, human-only
reasoned corrections, exact-version confirmations, confirmation-time account-set fingerprinting, company-owned account
assignment, and a database gate called when a company-scoped journal entry is posted. Configuration and confirmation
tables use forced tenant RLS; account and journal headers have optional company ownership for the legacy transition.
The manual journal API can name a company, and reversal entries retain that company. The gate rejects company-scoped
postings unless the effective configuration and current account-set snapshot have a human confirmation and every line
uses an account owned by that company.

CI run `45354787850` applied Alembic through `0032` on PostgreSQL 16 and passed all four jobs; static analysis,
Python unit/API tests, and the PGlite isolation/negative-control suites also pass. PostgreSQL 16 integration coverage
creates two confirmed companies with distinct currencies, declares company AR/AP controls, verifies scoped AR/AP
postings carry company scope onto their generated journals and matching company periods, and exercises currency/account
ownership guards. CI run `45349149063` proved a scoped manual journal posts with confirmed company accounts, rejects an
account owned by the other company, and refuses posting after the confirmed account-set snapshot becomes stale. New
coverage in `45354787850` additionally proves company calendars can overlap the legacy calendar and each other, scoped
postings do not fall back to a tenant period, database guards reject period/journal company mismatches and reassignment,
and company-period close/result-transfer paths remain blocked until their consumers are scoped. This is CI evidence only:
production-equivalent preflight, company-specific concurrency probes, and production RLS/data validation have not run. Existing account ownership is not backfilled, other subledger entries are
not yet assigned company scope, and nullable `company_id` means the legacy/non-company transition remains open.
Account-set changes intentionally stale the old confirmation fingerprint, but the set is not itself bitemporal.
Retirement operations and owner-supplied company bootstrap/configuration also remain open. Do not
silently treat a region, tenant slug or display name as a legal registration.

### E48.3 — Finance company scope and migration

Progress: optional company identifiers exist on `fin.account`, `fin.journal_entry`, `fin.ar_document` and
`fin.ap_document` (migrations `0029` and `0030`). Migration `0031` adds company-specific AR/AP control declarations
with database ownership/type checks, RLS, locking against concurrent declaration changes, and read/write API support.
Scoped AR/AP documents resolve the effective company functional currency for their document date; the database rejects
missing or mismatched company currencies and uses the tenant currency only for legacy unscoped documents. Company-owned
control accounts are required for scoped documents, while tenant controls remain for unscoped records. Scoped document
creation checks company-owned control/tax/line accounts and propagates scope onto invoice, receipt, bill and payment
journal entries. AP supplier-reference uniqueness now applies separately per company (with the legacy tenant-wide rule
retained for unscoped bills); duplicate searches and document lists can be filtered by company. Company-filtered AR/AP
reconciliation and aging now compare documents and ledger entries only within
the requested company; calls without a company retain the legacy unscoped-only view. Period-close subledger steps also
fail on posted scoped documents with missing/mismatched controls or missing effective currency. Migration `0033` adds
company-owned AR/AP aging edges behind the existing tenant RLS boundary. `/ar/buckets` and `/ap/buckets` accept an
explicit company scope for reads and writes; scoped AR/AP aging resolves only that company's edges and refuses when
missing rather than inheriting legacy tenant thresholds. The original tenant bucket row and unscoped API behavior remain
unchanged; no aging ownership is inferred or backfilled. Unit proofs cover both service paths and API scope, while a
PostgreSQL integration proof is added for distinct company/tenant bucket sets and database edge validation; PostgreSQL
execution of that new proof is still pending. Migration `0034` scopes approval policies and requests to a company while
retaining tenant RLS: a company action looks up only its company's policy, its request must name the same company as
its subject, and a tenant policy is never a company fallback. Finance journal and AP bill/payment gates pass their
company scope. Migration `0034` initially blocked company PO and period-close approvals; migration `0036` enabled company PO approval
because the order subject carries exact immutable ownership. Migration `0044` deliberately restores the company PO policy
and request block until the remaining PO approval consumers are scoped, while enabling company period-close approval only
after its close consumers were scoped. PostgreSQL integration coverage now proves company policy lookup and exact subject
matching for supported actions, and that company PO policy creation remains rejected. The database requires posted
subledger/journal company equality and checks account ownership; credit set-offs and payment journals cannot cross
company boundaries; the manual journal gate still binds to the exact confirmed configuration and current account-set fingerprint. Reversals preserve their source
company. Migration `0032` adds optional company ownership to fiscal periods, tenant/company-specific code uniqueness
and overlap guards, and posting-time validation that a journal and its period name the same scope. Scoped postings
require an exact company period; a tenant legacy period is not an implicit fallback. Existing periods remain tenant-owned
and are not backfilled. Company-period close, checklist, and result-transfer paths deliberately fail closed because the
close checklist, GR/IR, mappings and other close consumers are still tenant-scoped. Migration `0035` adds explicit
company procurement-matching settings and human confirmation under tenant RLS; company AP bills resolve only their own
confirmed setting, never a tenant fallback. Migration `0036` adds optional company ownership to purchase-order headers,
checks company-owned line accounts, enables exact-company PO approval policies/requests, and filters PO/receipt reads by
scope. Company bills can only match a PO in the same scope. Migration `0036` keeps company receipts explicitly blocked
at both service and database layers until GR/IR accounts, accrual journals and reconciliation are company-scoped.
Migration `0037` adds an additive `prc.company_control_account` declaration plus company settings routes, with forced
tenant RLS, exact-company account/liability checks and a visible `receipts_enabled=false` response. Migration `0038`
adds explicit company scope to receipt headers and lines, checked against their exact PO/receipt parent; it does not
backfill history or lift the receipt guard. Migration `0039` blocks direct company journal postings to a declared GR/IR
account and refuses a declaration against an account with a nonzero balance. Company-scoped open-schedule and
reconciliation reads now use exact company filters and direct company ledger rows because the rollup is not
company-keyed; responses state `receipts_enabled=false` and cannot yet reconcile company receipt activity. Migration
`0040` makes the posting-time leg proof use an explicit company declaration and exact company-owned receipt/AP sources,
while the separate receipt and company-journal gates remain closed. The company accrual draft builder now resolves
only the exact company declaration, checks company-owned line accounts, and uses the selected company's exact fiscal
period and effective functional currency; this does not enable receipt posting. Migration `0041` also blocks company
write-off, restore, and catch-up writes in service and SQL. Migration `0042` adds parent-checked company ownership
and company-aware read helpers to release/catch-up records without backfilling old rows; approval-backed company writes
remain disabled under ADR-0058. Migrations `0043` and `0044` provide company-keyed reporting and exact-company
close checklist inputs, reconciliation/balance checks, result transfer and approval proof. `reporting.run_close` is the
company close path; direct `service.close_period` remains fail-closed for company periods. Company PO approval remains
explicitly blocked: migration `0044` blocks company policy/request creation, and migration `0045` blocks service and
direct SQL approval transitions. The current branch also proves exact period API selector forwarding and expands
`backend/tools/company_scope_preflight.py` to count explicit/legacy procurement and GR/IR ownership plus receipt, line,
release and catch-up parent-scope mismatches. The preflight is revision-gated at `0045+`, transaction-read-only and
observational only; it does not authorize writes or backfills. CI run `45578812457` passed all four jobs on PostgreSQL 16,
including integration, database-backed unit/API, static analysis and isolation/authority checks. This validates tested
code, not production data, the production-equivalent preflight, or company-specific production concurrency/RLS.
Company receipt, release/catch-up and direct GR/IR posting writes remain blocked; no provisional companies or ownership
backfill have been applied.

1. Add company scope to the remaining finance headers and company-owned setup rows; retain database-enforced tenant and
   company consistency rather than accepting arbitrary caller values.
2. Complete fiscal-calendar variant validation and company-scoped close steps; finish company receipt/accrual,
   order-to-bill matching and GR/IR accounting/reconciliation scope while retaining tenant RLS. `0037` establishes
   company GR/IR declaration configuration only; receipt, release and reconciliation consumers are still outstanding.
   Company PO ownership is implemented in `0036`, but company PO approval remains blocked by `0044`/`0045` pending its
   remaining consumers; AP-document matching policy and AP/journal approval scope are in `0035` and `0034`.
   Migration `0044` now supports company period-close approvals after exact-scope consumer proof; direct service close
   remains blocked. Company PO approvals remain blocked pending their remaining consumers.
3. Backfill existing rows only under the approved mapping; prove every migrated row has exactly one in-tenant company,
   balances and projections remain identical, and no posted history or document number changes.
4. Keep a migration report with per-tenant counts, unresolved values and a failure mode that rolls back atomically.

### E48.4 — Consumer proofs and defect closure

- Draft the implementation-derived downstream contract in `docs/architecture/ORG-01_API_CONTRACT.md`. It is not frozen
  until owner review, production-equivalent preflight and the outstanding RLS/concurrency evidence are complete.
- Re-run finance contracts, RLS and negative controls on PostgreSQL; add cross-company and cross-tenant probes. The
  read-only ownership preflight refuses Alembic revisions below `0045`, verifies the company PO approval-block trigger is enabled, and starts a PostgreSQL `READ ONLY` transaction.
  It reports explicit/legacy company ownership for procurement and GR/IR rows and parent-scope mismatches, without
  inferring ownership or authorizing writes/backfills. PostgreSQL CI run `45578812457` passed all four jobs, including
  the disposable-database integration contract. A production-equivalent run and retained JSON evidence remain
  outstanding because `ERP_DATABASE_ADMIN_URL` is not configured in this workspace; do not infer ownership or backfill
  before an owner reviews the production-equivalent report.
- Migration `0043` adds `fin.account_company_rollup`, maintained by database triggers with a backfill, verifier and
  operator-only rebuild; company-selectable trial balance and statements read that exact projection. Legacy report
  readers subtract the company projection from the existing tenant aggregate, preserving the unscoped ledger view.
  PostgreSQL CI run `45546499276` applied migration `0043` and passed all four jobs, including integration tests for
  projection parity and company/legacy report separation. This verifies the tested implementation, not production data,
  production-equivalent preflight or company-specific concurrency. A GR/IR-specific direct ledger scan is not a substitute
  for reporting across finance consumers.
- Prove a tenant with two companies can use distinct chart/calendar/currency/GR/IR/matching/approval settings and
  cannot read or mutate the other company's records through a scoped API.
- Close D-51, D-59 and D-62 individually only after their respective consumers, historical data and evidence are
  company-aware. Org CRUD alone does not close them.
- Freeze the ORG-01 API contract for downstream modules (13 dependents in the catalogue); publish migration,
  ownership, and as-of semantics before starting E49/E50.

## 4. Non-goals and sequencing

- No bypass of RLS, no company-as-tenant split, no automatic intercompany journals, no consolidations, no HR reporting
  tree, and no silent backfill from guessed legal information.
- E49 will implement per-document-type company sequences under ADR-0059 after company ownership is stable.
- E50 will implement mandatory maker-checker staging for GR/IR releases under ADR-0058 after company scope is stable.
- The numbering throughput benefit is unproven. Any future claim is subject to ADR-0056's repeated-observation rule.

## 5. Legacy-company migration decision

The owner selected **one clearly marked provisional legacy company per existing tenant**. E48 may backfill existing
finance rows to that provisional company and copy only values already present in the tenant configuration. The record
must preserve which values were copied and which are missing; it must not describe a tenant name or region as a
verified legal registration.

The provisional company remains visibly unconfirmed. **New company-scoped postings stay blocked** until an authorized
human confirms its legal identity and required company configuration. Existing posted history remains readable and
unchanged; migration must not renumber documents, rewrite entry IDs, or alter the accounting answer. New tenants start
with the same explicit company-setup flow rather than inheriting a hidden legal identity.

The completeness predicate and human-only confirmation/audit path are implemented in the Python service and SQL draft;
confirmation records bind to one exact configuration version and the account-set fingerprint at attestation time.
They still require PostgreSQL execution and concurrency/RLS verification. Configuration writes, account assignment,
confirmation and posting share a tenant/company advisory lock, but its behavior is only parser- and contract-tested. The
read-only operator instrument (`backend/tools/company_scope_preflight.py`) requires numeric Alembic revision `0045` or
later and opens a PostgreSQL `READ ONLY` transaction. It reports source values, ownership and history counts, companies with incomplete current configurations, missing current company hierarchy versions, invalid company-to-legal-entity parents, non-company configuration targets, confirmation-to-configuration scope mismatches, company confirmations attributed to missing, cross-tenant, or non-human actors, or stale company account-set confirmation fingerprints, explicit/legacy account counts, company accounts with invalid owners, account parent-company scope mismatches, ledger history, or account-rollup drift, journal lines with missing tenant-matched entries or accounts and line/account company-scope mismatches in either direction (company or legacy entries), explicit/legacy journal-entry counts, journal entries with missing tenant-matched periods or period-scope mismatches, and non-company journal/document owners, explicit/legacy AR/AP document counts, lines with missing tenant-matched documents or accounts, and line-account scope mismatches in either direction and missing tenant-matched document journals and document-to-journal/control/tax-account scope mismatches, company/legacy AR/AP allocation counts with missing target/source/journal parents and parent-scope mismatches and AP withholding-account scope mismatches in either direction, company/legacy approval policy and request counts with invalid approver permissions, company PO actions that remain blocked, non-company owners, request-to-subject scope mismatches, requesters missing from or outside the tenant, approved/rejected requests without a same-tenant human decider or that violate the effective policy's second-human rule, requests with invalid decision evidence, and cancellations by a non-requester, supported subjects missing tenant-matched parents, null or unrecognized subject types, and action/subject-kind mismatches, company matching-policy confirmation readiness, stale confirmation counts, and confirmations attributed to missing, cross-tenant, or non-human actors, company aging configuration and missing-company counts, company-versus-legacy fiscal periods and invalid company-period owners, close runs or checklist steps with missing tenant-matched parents, closed company periods with missing close runs, incomplete checklist steps, or required approval evidence, posted-entry balance exceptions, explicit/legacy PO counts and company POs already approved and already closed as separate counts, receipt/receipt-line missing tenant-matched parent and GR/IR owner-type checks and company/legacy invoice-match counts, missing tenant-matched invoice-match parent counts, and parent-scope mismatches (including missing referenced rows), separate write-off and restore counts (plus their combined total), catch-up counts, PO-line account-scope mismatches (including missing orders/accounts), separate missing-tenant-parent counts for GR/IR releases and catch-ups, release-to-order scope mismatches (including missing order parents), separate missing-tenant-target counts for GR/IR restores, restore-to-write-off parent mismatches (including missing targets), and tenant-level GR/IR and AR/AP controls split between company-owned, legacy-owned, and missing tenant-matched accounts, company GR/IR declarations with account-ownership mismatches or a non-company target unit, plus company AR/AP controls with mismatched account or company scope. These inventory counts do not infer ownership or
authorize writes/backfills. Its disposable PostgreSQL mechanics are covered in CI run `45578812457`, but it has not
been run against a production-equivalent database: `ERP_DATABASE_ADMIN_URL` is not configured in this workspace. Once
an approved runtime is available, run the tool from `backend/` with `--out` directed to a protected evidence path,
and retain the JSON output for owner review before any migration decision. If an existing tenant lacks a required
source value, that field remains unconfigured and the provisional status cannot be cleared. Provisional-company
creation, source-value copy, ownership backfill, rollback/count evidence and before/after reconciliation are not
implemented yet.
