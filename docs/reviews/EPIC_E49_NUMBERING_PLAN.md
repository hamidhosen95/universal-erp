# E49 — Per-document-type company number series (ADR-0059)

**Status: E49.1 sequence declaration/configuration is implemented; E49.2 has three narrow consumers; E49.3 now supports reasoned controlled/free skips and a scheduled gap report, while fiscal-year reset remains unimplemented.** Owner decision: number business documents in separate series per company and document type rather than pooling numbers with unreviewed gaps (ADR-0059, 14 November 2026). No throughput benefit is claimed, and no declared sequence is seeded.

The current implementation adds `fin.numbering_sequence`, a surrogate ID with null-safe unique scope, human-only declaration/list/shape APIs, and database-enforced company scope and authorization. Only `PURCHASE_ORDER`, `GOODS_RECEIPT`, and `SUPPLIER_BILL` may be configured, with `NEVER` reset and non-`STRICT` gap policy. E49.2 allocates for a company-scoped AP `BILL` created and posted in one service transaction when the caller omits `document_no`, for receipts against company-scoped purchase orders when the caller omits `receipt_no`, and for company purchase orders only on approved release when the draft omits `order_no`; explicit numbers are preserved. Each automatic path requires an idempotency key and binds replay to its canonical request. Draft AP bills, AP credit notes, and AR documents remain caller-numbered. No backfill or ownership inference occurs. Statutory document types, strict numbering, fiscal resets, and branch scope fail closed pending their explicit review/consumer controls. Migration `0051` repairs the initial nullable-key design and installs the authorization/shape gate; `0052` grants a constrained transactional allocator for AP bills; `0053` stores AP replay keys/fingerprints; `0054` extends the allocator to goods receipts and stores receipt replay keys/fingerprints; `0055` adds draft PO idempotency and assigns an omitted company PO number only on approved release; `0056` records explicitly reasoned CONTROLLED/FREE skips and adds `GAP_REPORT` plus manager notification. PGlite exercises canonical DDL, transactional sequential allocation, and controlled gap behavior; it is not native PostgreSQL evidence. Native migration/service/concurrency proof remains pending. Fiscal-year reset remains disabled pending confirmed-calendar readiness and serialized first-use design.

## 1. The decision being implemented

| Rule (ADR-0059) | What it means for this epic |
|---|---|
| Separate series by **company + document type**, with fiscal-year and branch dimensions where policy requires | The sequence table's key gains the document type (and optional fiscal year / branch) beside tenant + company |
| Allocation is **transactional and auditable**; a retry cannot duplicate; a cancellation keeps its number; gaps follow the declared legal-integrity mode | Reuse ADR-0009's `SELECT … FOR UPDATE` allocation inside the posting transaction; strict sequences stay strict |
| **Internal posting order is not a customer-facing document number** | `fin.entry_sequence` / `entry_no` keeps its identity as the ledger's internal order; no document number is inferred from it and no statutory claim is attached to it |
| **Company scope comes first** | Satisfied: E48 delivered company ownership on accounts, journals, AR/AP documents, periods, POs, receipts and approval/matching scope; migration head is `0042` |
| The capacity benefit is a **hypothesis until measured** | No performance claim in this epic's acceptance; any future claim needs ADR-0056 repeated-observation evidence |
| Legal numbering rules are **jurisdiction-specific data** | Sequence shape (prefix, padding, reset, strictness, branch scope) is declared data, review-gated for statutory classes, never code |

## 2. Current numbering inventory (what exists today)

1. **`fin.journal_entry.entry_no`** — one gapless per-tenant counter (`fin.entry_sequence`),
   allocated under row lock at posting (ADR-0039 measured ~9 ms/allocation). It is the **ledger's
   internal order**, not a document identity. Unchanged by this epic.
2. **Human-facing document numbers** today are **caller-supplied strings** with uniqueness checks:
   `prc.purchase_order.order_no`, `prc.goods_receipt.receipt_no`, `fin.ar_document.document_no`,
   `fin.ap_document.document_no` (+ per-company supplier-reference uniqueness, migration `0031`).
   E49.2 now allocates three narrow subsets: company-scoped AP `BILL` documents created with immediate
   posting and no caller-supplied number; goods receipts against company-scoped orders; and company
   purchase orders when a draft is approved. Every other document remains caller-numbered for now.
3. `fin.numbering_sequence` stores company/document-type declarations and their prefix, padding,
   reset and gap policy. It has no seeded rows. The consumers are immediate-post AP, atomic company
   receipts, and PO release; all other human-facing document paths remain caller-numbered.

Honest boundary: allocation now exists for those three paths only. E49 must expand consumer coverage
without weakening existing uniqueness constraints or claiming unreleased lifecycle semantics.

## 3. Design

### 3.1 Sequence table (migration `0043_numbering`, SQL `1285_numbering.sql`; authority repair `0051` / `1286_numbering_authority.sql`)

```sql
CREATE TABLE fin.numbering_sequence (
    id               uuid PRIMARY KEY,
    tenant_id        uuid NOT NULL REFERENCES platform.tenant (id),
    company_id       uuid NOT NULL,               -- composite FK to platform.organisation_unit
    document_type    text NOT NULL,               -- closed list (see 3.2)
    fiscal_year_id   uuid,                        -- optional: required when reset_rule = FISCAL_YEAR
    branch_id        uuid,                        -- optional: future, no branch model exists yet
    prefix           text,
    padding          smallint NOT NULL DEFAULT 6 CHECK (padding BETWEEN 1 AND 18),
    reset_rule       text NOT NULL CHECK (reset_rule IN ('NEVER','FISCAL_YEAR')),
    gap_policy       text NOT NULL CHECK (gap_policy IN ('STRICT','CONTROLLED','FREE')),
    next_value       bigint NOT NULL DEFAULT 1,
    last_issued_at   timestamptz,
    version          integer NOT NULL DEFAULT 1,
    CONSTRAINT numbering_sequence_scope_uniq UNIQUE NULLS NOT DISTINCT
        (tenant_id, company_id, document_type, fiscal_year_id, branch_id)
);
```

- **Allocation** is the same shape as the ledger counter: one `UPDATE … RETURNING` on the
  sequence row under row lock, inside the caller's posting transaction; allocation and the
  document commit or fail together. A rollback takes the number with it — **STRICT sequences
  therefore need the cancellation-consumes-number rule instead** (see 3.4).
- **`document_no` rendering** is a pure function of declared data: `prefix || lpad(value, padding)`.
  Never string concatenation scattered in service code; the render lives in one SQL function and
  one Python mirror with a drift test.
- **Immutability**: a `BEFORE UPDATE` trigger refuses any change to identity columns
  (`tenant_id`, `company_id`, `document_type`, `fiscal_year_id`, `branch_id`, `reset_rule`,
  `gap_policy`); prefix/padding changes refuse while the sequence has issued numbers (a changed
  prefix would rewrite the meaning of issued numbers).
- **RLS**: tenant-scoped like every other configuration table, with the company FK checked by
  trigger against `platform.organisation_unit` (`unit_type = 'COMPANY'`), per E48's established
  pattern (migrations `0035`–`0038`).
- **Uniqueness remains the final arbiter**: the existing `UNIQUE (tenant_id, …, document_no)`
  constraints keep working; a sequence cannot produce a duplicate because allocation is
  serialised, and a caller-supplied number that collides with an allocated one is refused by the
  same constraint.

### 3.2 Document-type closed list (v1)

| `document_type` | Source table | Gap policy default | Notes |
|---|---|---|---|
| `PURCHASE_ORDER` | `prc.purchase_order` | CONTROLLED | internal commitment |
| `GOODS_RECEIPT` | `prc.goods_receipt` | CONTROLLED | internal fact |
| `SALES_INVOICE` | `fin.ar_document` | STRICT | statutory class — review-gated |
| `CREDIT_NOTE` | `fin.ar_document` | STRICT | statutory class — review-gated |
| `DEBIT_NOTE` | `fin.ar_document` | STRICT | statutory class — review-gated |
| `SUPPLIER_BILL` | `fin.ap_document` | FREE | internal AP document; statutory numbering is the *supplier's*, not ours |
| `PAYMENT`/`RECEIPT` voucher classes | future | STRICT | not in v1 |

The list is **data** (a reference table seeded by migration and mirrored in Python for
validation), so adding a type is a migration, not a code change. Strictness defaults are
provisional policy, not statutory claims; Bangladesh statutory classes carry the ADR-0013
review gate — nothing here may be used for statutory output until reviewed.

### 3.3 Sequence declaration and use flow

1. A human with `finance.settings.manage` (human-only) declares a sequence for
   `(company, document_type[, fiscal_year])` — create, and change prefix/padding only before
   first use. The product ships **zero declared sequences** (the tenant decides, per the
   ADR-0013 pattern).
2. A document draft is created **without** a document number (or with an explicit
   caller-supplied number, which is checked for collision and refused on conflict — existing
   behaviour unchanged).
3. When a document is **released/approved/posted** (the existing state transitions), the service
   asks the sequence for the next number inside the same transaction. An allocated number is
   written once and is immutable afterwards; a refusal before allocation burns nothing.
4. Idempotency: an allocation attempt carries the document's existing idempotency key path — a
   retried *release* finds the document already numbered and returns the same number, never a
   second one. (Same discipline as E38's gate: the refusal costs nothing.)

### 3.4 Gaps, cancellation and the gap report

- **STRICT**: a cancelled document keeps its number; the cancellation event records
  `cancelled-with-number`. STRICT configuration and skip operations remain disabled until those
  cancellation controls are proven for a consumer.
- **CONTROLLED/FREE**: a human with `finance.numbering.manage` may intentionally skip the exact
  current counter only by supplying an optimistic `expected_next_value` and a reason of at least
  eight non-space characters. The counter advance and immutable `fin.numbering_gap` record commit
  together; an exact retry by the same actor returns the original gap, while a changed reason or
  stale counter conflicts. The gap row retains the rendered number, reason, actor,
  and timestamp. Normal allocations still commit with their document, so an application rollback
  consumes neither a number nor an unexplained gap. The `GAP_REPORT` scheduled action reads one consistent snapshot of the permanent gap history and sends a deduplicated warning to numbering managers; the read API
  is restricted to numbering managers, uses a tenant/company-scoped keyset cursor to expose all history, and returns
  not-found for an invalid or out-of-scope cursor. This report covers gaps made through the supported product path;
  direct superuser edits remain outside the application audit contract.

### 3.5 Fiscal-year reset

`reset_rule = FISCAL_YEAR` requires an approved company fiscal calendar and a stable fiscal-year
identity. The current E48 model supplies a confirmed `fiscal_calendar_variant` string and monthly
`fin.fiscal_period` rows, but no fiscal-year entity or canonical date-to-year resolver; a monthly
period ID or a calendar-year guess is not a safe substitute. Add that governed identity/resolver
before enabling the mode. Then, at year boundary, the sequence row for the new year is **created by
the first allocation** — resolving `(company, doc type, effective fiscal year)` and inserting on
miss under the same lock discipline. No cron creates numbers nobody asked for. No fiscal-year
sequence may be declared or allocated before that model and its confirmation/concurrency tests exist.

### 3.6 What E49 deliberately does NOT do

- No change to `fin.entry_sequence` / `entry_no` — the ledger's internal order keeps its
  contract; its throughput ceiling (D-123's batch door already answered it) is untouched.
- No renumbering or backfill of existing documents: historical caller-supplied numbers keep
  their meaning; a tenant that wants sequences starts them going forward. The migration adds
  tables and columns; it writes no document rows.
- No branch dimension yet (no branch model exists); the column is nullable and unused.
- No statutory claim: STRICT classes carry the review gate; the Bangladesh accountant review
  (the standing localisation gate) must see the invoice sequence design before any VAT output.
- No removal of caller-supplied numbering — a valid number supplied by a trusted caller stays
  legal; the sequence is offered, not imposed.
- No performance claim (ADR-0059 §5; ADR-0056 governs any future measurement).

## 4. Implementation slices

| Slice | Migration | Content | Proof |
|---|---|---|--- |
| E49.1 — sequence configuration | `0043_numbering` / SQL `1285_numbering.sql`; hardening in `0051` / `1286_numbering_authority.sql` | Company-owned sequence table with surrogate ID and null-safe scope uniqueness; human-only create/list and optimistic pre-use shape update; raw counter writes are revoked. Current API supports non-statutory `PURCHASE_ORDER`, `GOODS_RECEIPT`, `SUPPLIER_BILL`, `NEVER` reset and non-`STRICT` policies only. | PGlite: null-scope uniqueness, legacy key repair, permission checks, statutory fail-closed, no raw counter update. Unit/API and static checks pass; native PostgreSQL migration/service coverage passed in CI run `52272655516` (PostgreSQL 16; head `2ee2d60`). |
| E49.2 — consumers (partial) | `0052` / SQL `1287_numbering_allocation.sql`; `0053` / SQL `1288_ap_document_idempotency.sql`; `0054` / SQL `1289_numbering_goods_receipt.sql`; `0055` / SQL `1290_numbering_purchase_order.sql` | Immediate create-and-post company AP `BILL` may omit `document_no`; company receipts against company orders may omit `receipt_no`; company PO drafts may omit `order_no`, which is allocated only after approval policy passes. All preserve explicit caller numbers and allocate within the document transaction. Allocator supports only `SUPPLIER_BILL`, `GOODS_RECEIPT`, and `PURCHASE_ORDER`; padding exhaustion and overlong shapes refuse rather than truncate. Tenant-scoped idempotency keys serialize create/release retries; exact fingerprints return the existing record, and changed-payload key reuse returns 409. Draft AP bills, credits, and AR lifecycles remain caller-numbered. | PGlite applies canonical SQL through `1290` and directly checks transactional sequential allocation for all three types; it does not prove service idempotency or native PostgreSQL migration behavior. Python/API checks cover the three response contracts. Native integration coverage includes AP allocation/replay, company receipt allocation/GR/IR pairing/replay, PO allocation only on approved release, draft/release replay, changed create-payload conflict, cross-order release-key conflict, and six concurrent PO releases asserting an exact serialized range. Local PostgreSQL URLs remain unconfigured; the native integration cases passed on PostgreSQL 16 in CI run `52272655516` at head `2ee2d60`. |
| E49.3 — reasoned gaps (partial); fiscal reset deferred | `0056` / SQL `1291_numbering_gaps.sql` | Human-only optimistic skip for CONTROLLED/FREE sequences, exact same-actor/same-reason replay, immutable gap history with reason/actor/number, manager-only keyset-paginated read API (page limit 500) backed by tenant- and company-order indexes, closed `GAP_REPORT` job action, and deduplicated notification. STRICT and FISCAL_YEAR remain disabled; no calendar reset or statutory-numbering behavior is enabled. | PGlite verifies the permissioned function path and denies an unprivileged human without moving the counter, CONTROLLED and FREE reasoned skips, exact FREE replay without duplicate gap/audit history and changed-reason conflict, persisted gap reason/actor, DDL reapplication preserves gap history, empty/single-snapshot/102-row capped gap reports, consistent summary/sample, exact same-actor replay without another gap-history row, changed-reason and different-actor conflicts, stale-counter conflict, next allocation after the gap, skip-exhaustion refusal without a counter advance, direct insert/update/delete denial, and action registration. Python/API/job tests cover contracts, one-query snapshot mapping, notification dedupe, and stripping reason/actor details from job output and notification payloads. Authored native integration coverage exercises CONTROLLED and FREE reasoned skips, two concurrent exact skip retries, one audit event across concurrent and later retries, a different-actor replay conflict with no extra audit, service- and direct-SQL non-manager denials that leave counter/history/audit unchanged, cross-tenant gap-history isolation, app-role insert/update/delete denial and privileged UPDATE/DELETE trigger refusal, keyset pagination/cursor stability after new inserts/invalid- and cross-company-cursor refusal, concurrent skip/report snapshot consistency, repeat `GAP_REPORT` dedupe per report key and no-repeat privacy, including a fresh alert after a new gap, and a native PostgreSQL call of the real downgrade guard against retained gap history. The downgrade is opt-in and unit-tested to refuse by default; retention guards cover recorded gaps, declared `GAP_REPORT` jobs, and retained `NUMBERING_GAPS` notifications. CI uses a unit-tested JUnit gate and fails if required E49 PostgreSQL integration cases are absent or skipped; native PostgreSQL migration/RLS/integration proof passed on PostgreSQL 16 in CI run `52272655516` at head `2ee2d60`. |

## 4a. Acceptance criteria (all must pass to call E49 done)

1. Two sessions allocating from one sequence concurrently produce a gapless interleave with no
   duplicates and no lost updates (same harness shape as E30's counter race).
2. A retried release/post returns the same `document_no` and does not consume a second number
   (idempotency proven by test, not asserted by design).
3. STRICT sequence: after N cancellations the issued range contains every number; the gap report
   reads zero for it. CONTROLLED: an injected gap is reported with its reason.
4. `fin.entry_sequence` behaviour is byte-identical before/after (regression pinned by test).
5. E10's procure-to-pay month and E14's order-to-cash month pass unchanged — every literal
   figure the same, because nothing about existing postings moves.
6. Cross-company: company A cannot read, declare or allocate from company B's sequences
   (negative control included).
7. The epic ships zero declared sequences and zero statutory claims; the sequence-default
   table marks statutory classes review-gated.
8. No historical document number is modified by any migration (asserted in the migration
   report: `count(changed rows) = 0`).

## 5. Risks

| Risk | Mitigation |
|---|---|
| Hot-sequence contention (the very thing ADR-0039 measured on the ledger counter) | Same design as the counter: row lock, allocation inside the posting transaction. If a company's invoice sequence is ever the bottleneck, the declared fallback is per-branch sequences (ADR-0009), which the schema already anticipates with `branch_id` |
| Sequence rows and fiscal years drift (a company with no calendar declares FISCAL_YEAR reset) | The declaration trigger refuses `reset_rule = FISCAL_YEAR` unless the company has a confirmed fiscal calendar (E48's confirmation gate) |
| Caller-supplied numbers colliding with allocated ones | The existing UNIQUE constraints refuse; the allocation function never reads caller values — two independent doors, one outcome |
| Prefix change after issue rewriting history's meaning | Refused by trigger once `next_value > 1` |
| The "capacity benefit" becoming folklore | The plan states the hypothesis is unmeasured; acceptance criteria contain no throughput number; any measurement needs ADR-0056 discipline |

## 6. Out of scope (deferred, named)

Branch-scoped sequences (needs the branch model), customer-facing voucher classes beyond the
four source tables, statutory e-invoicing number formats (Bangladesh review gate), document-flow
graph persistence (ADR-0009 §5 — separate epic), and any UI work (no frontend exists).
