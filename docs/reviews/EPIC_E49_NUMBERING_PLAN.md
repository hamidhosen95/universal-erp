# E49 — Per-document-type company number series (ADR-0059)

**Status: approved direction; implementation plan for review.** Owner decision: number business
documents in separate series per company and document type rather than pooling numbers with
unreviewed gaps (ADR-0059, 14 November 2026). This plan was drafted after E48.3 merged (PR #59)
and migrations `0041`/`0042` (company GR/IR release block and release scope) landed on `main`;
nothing in this epic is implemented yet, and no throughput benefit is claimed.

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
   There is **no sequence allocation** behind any of them yet — a caller can number documents
   arbitrarily as long as they are unique. That is the gap E49 closes.
3. ADR-0009's declared-sequence model (`numbering_sequence` with prefix/suffix/padding/reset/gap
   policy) is **design, not code** — no such table exists yet. E49 builds it.

Honest boundary: today "numbering" in this product means *uniqueness*, not *allocation*. E49 adds
allocation without weakening any uniqueness constraint that already exists.

## 3. Design

### 3.1 New tables (migration `0043`, SQL `126_numbering.sql`)

```sql
CREATE TABLE fin.numbering_sequence (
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
    PRIMARY KEY (tenant_id, company_id, document_type, fiscal_year_id, branch_id)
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
  `cancelled-with-number`. Gaps are therefore impossible by construction, except a rollback
  between allocation and commit — which is not a gap, because the number never existed. The
  **gap report** is a scheduled job (`GAP_REPORT`, a new closed job action following E11's
  vocabulary) that walks each sequence's issued range against the documents and reports every
  missing number with its recorded reason (rollback events leave a journal-less gap *only* in
  CONTROLLED/FREE, which is exactly what the report exists to say).
- **CONTROLLED/FREE**: gaps are permitted; the report lists them. No unexplained gap may exist
  in a STRICT sequence — the allocation design (allocate-then-commit in one transaction) makes
  that structural, not aspirational.

### 3.5 Fiscal-year reset

`reset_rule = FISCAL_YEAR` requires a declared fiscal-year variant per company (E48's company
calendar). At year boundary the sequence row for the new year is **created by the first
allocation** — the allocation function resolves `(company, doc type, effective fiscal year)` and
inserts on miss under the same lock discipline. No cron creates numbers nobody asked for.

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
| E49.1 — sequence core | `0043` / SQL `126` | `fin.numbering_sequence`, `fin.document_type` reference rows, allocation function (`allocate_document_number(tenant, company, doc_type, fy, idempotency_key) → document_no`), immutability + company-scope triggers, RLS, grants; allocation service + declaration API (human-only) | Unit: allocation is gapless under the lock, retry returns the same number, identity columns immutable, cross-company declaration refused. PostgreSQL integration: concurrent allocation on one sequence (two sessions, E30-style), unique-collision refusal, prefix/padding change refused after first issue |
| E49.2 — consumer wiring | `0044` | Optional `sequence_id`/`sequence_value` columns on the four source tables; release/approve paths for PO + goods receipt and post paths for AR/AP documents call the allocation inside their existing transactions; idempotent release returns the same number; existing uniqueness constraints untouched | Integration: a PO approved twice cannot take two numbers; an AR invoice posted with a sequence gets an immutable number; a caller-supplied colliding number is refused; E10's procure-to-pay month still passes end-to-end with its literal figures **unchanged** |
| E49.3 — gap report and fiscal reset | `0045` | `GAP_REPORT` job action + notification template (E11/E12 vocabulary), the report SQL per sequence, FISCAL_YEAR reset by first-allocation-creates-row | Unit + integration: report finds a deliberately-created CONTROLLED gap; a STRICT sequence cannot be made to show one; new-year first allocation creates the new sequence row under lock |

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
