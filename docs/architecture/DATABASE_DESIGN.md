# UNIVERSAL ERP — Database Design & Data Dictionary

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for review |
| Target | PostgreSQL 16+ |
| Governed by | ADR-0003 (tenancy), ADR-0004 (accounting core), ADR-0005 (money), ADR-0009 (identity/numbering), ADR-0012 (document layer) |
| Scope of this document | Conventions, schemas, the financial spine and its constraints, partitioning, migration policy, lifecycle |

> These are **design specifications**, not yet-applied migrations. Implementation status is `PLANNED` (see `docs/governance/MODULE_STATUS.md`). DDL below is executable and is the baseline the first migrations must match.

---

## 1. Principles

1. **Schema per module.** `mod_<module_key>` (e.g. `mod_fin_gl`), plus shared `platform` and `ref` schemas. A module's migrations may only create objects in its own schema — enforced by a CI check on migration files.
2. **Tenant-first keys.** Every tenant-scoped aggregate's primary key is `(tenant_id, id)`; the leading column is also the RLS predicate column, so isolation is index-supported rather than a table scan.
3. **No business meaning in surrogate keys.** `id` is `UUIDv7` (ADR-0009); human identity lives in `document_no`/`code`.
4. **Money is `NUMERIC`** (ADR-0005); **time is `TIMESTAMPTZ` in UTC**; **dates are `DATE`** in the entity's local calendar where a statute cares about the calendar date.
5. **Reference data is effective-dated** (`valid_from`, `valid_to`), never overwritten, so a historic report can be reproduced exactly.
6. **Financial rows are append-only.** No `DELETE` grant on ledger and audit schemas for the application role.
7. **Every table has a documented owner, retention class and RLS status** in the data dictionary (§8).

## 2. Standard column sets

```sql
-- every tenant-scoped table
tenant_id      UUID        NOT NULL REFERENCES platform.tenant(id)
-- every auditable table
created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
created_by     UUID        NOT NULL,
updated_at     TIMESTAMPTZ,
updated_by     UUID,
version        INTEGER     NOT NULL DEFAULT 1,   -- optimistic locking
-- every effective-dated configuration table
valid_from     DATE        NOT NULL,
valid_to       DATE,                            -- NULL = open-ended
-- every soft-deletable master-data table (never financial tables)
deleted_at     TIMESTAMPTZ,
deleted_by     UUID
```

`version` is incremented by the repository layer and used with `If-Match` (returns `409` on mismatch).

## 3. Schemas

| Schema | Purpose | Owner module | RLS |
|---|---|---|---|
| `platform` | tenant, user, role, permission, session, audit, outbox, jobs, files, sequences, config | L0 platform | yes (except global reference rows) |
| `ref` | currencies, countries, UoM classes, HS codes, tax categories (shared, non-tenant) | `PA-02`, `PA-03` | no (read-only to all tenants) |
| `mod_org` | organisation tree, parties, product, price lists, dimensions, calendars | L1 | yes |
| `fin` (**as implemented**, E04) | the accounting spine: accounts, periods, R&D dimension, journal entries and lines, entry numbering | `FIN-01/02`, `FIN-05` next | yes (all six tables, ENABLE + FORCE) |
| `prc` (**as implemented**, E08 + E09) | procurement slice 1: purchase orders and lines, goods receipts and lines, the invoice match, and the GR/IR declaration | `PRC-01…PRC-05` slice 1; `PRC-06` accrual | yes (all six tables, ENABLE + FORCE) |
| `mod_fin_gl` | COA, books, periods, vouchers, lines, posting rules, balances (the design target this epic starts) | `FIN-01/02/03/28` | yes |
| `mod_fin_ap`, `mod_fin_ar` | subledgers, open items, aging | `FIN-04/05` | yes |
| `mod_fin_cash`, `mod_fin_bank` | cash/bank accounts, cheques, statements, reconciliation | `FIN-09/10/11/13` | yes |
| `mod_fin_tax` | tax codes, rule versions, returns, certificates | `FIN-17/18` | yes |
| `mod_prc`, `mod_crm`, `mod_inv`, `mod_mfg`, `mod_prj`, `mod_hcm`, `mod_ast`, `mod_rd` | operational modules | L3 | yes |
| `mod_ana` | projections, semantic definitions | L4 | yes |
| `loc` | country pack rule data (versioned) | `PA-13` | no (global, versioned) |
| `audit` | append-only audit log (partitioned) | `PLT-05` | yes (insert-only for app role) |

## 4. The financial spine

### 4.1 Chart of accounts and books

```sql
CREATE TABLE mod_fin_gl.account (
  tenant_id        UUID NOT NULL,
  id               UUID NOT NULL DEFAULT uuid_generate_v7(),
  company_id       UUID NOT NULL,
  code             TEXT NOT NULL,                    -- '1101.001'
  name_i18n_key    TEXT NOT NULL,
  account_type     TEXT NOT NULL CHECK (account_type IN
                     ('ASSET','LIABILITY','EQUITY','REVENUE','EXPENSE','STATISTICAL')),
  normal_balance   TEXT NOT NULL CHECK (normal_balance IN ('DEBIT','CREDIT')),
  parent_id        UUID,
  is_postable      BOOLEAN NOT NULL DEFAULT TRUE,
  currency_restrict TEXT,                            -- NULL = functional currency
  revaluation_flag BOOLEAN NOT NULL DEFAULT FALSE,
  valid_from       DATE NOT NULL,
  valid_to         DATE,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_by       UUID NOT NULL,
  version          INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (tenant_id, id),
  UNIQUE (tenant_id, company_id, code, valid_from)
);
-- a postable account must not have children (checked by trigger on insert/update)
```

**Books** (`mod_fin_gl.book`) hold `book_type` (`STATUTORY|IFRS|MANAGEMENT|TAX`), `posting_mode` (`PRIMARY|ADJUSTMENT`) and a currency policy. A voucher may target one book natively and be mirrored to parallel books via mapped accounts (`account_mapping(book_from, book_to, account_id, mapped_account_id)`).

### 4.2 Vouchers and lines (partitioned)

```sql
CREATE TABLE mod_fin_gl.journal_voucher (
  tenant_id       UUID NOT NULL,
  id              UUID NOT NULL DEFAULT uuid_generate_v7(),
  company_id      UUID NOT NULL,
  book_id         UUID NOT NULL,
  document_type   TEXT NOT NULL,              -- JOURNAL, PAYMENT, RECEIPT, CONTRA, ...
  business_txn    TEXT NOT NULL,              -- SUPPLIER_INVOICE_POSTED, GOODS_RECEIVED, ...
  document_no     TEXT NOT NULL,
  sequence_id     UUID NOT NULL,
  status          TEXT NOT NULL CHECK (status IN
                    ('DRAFT','SUBMITTED','APPROVED','POSTED','REVERSED','CANCELLED')),
  posting_date    DATE NOT NULL,
  document_date   DATE NOT NULL,
  period_id       UUID NOT NULL,
  source_module   TEXT NOT NULL,
  source_doc_id   UUID,
  source_doc_no   TEXT,
  currency        CHAR(3) NOT NULL,
  fx_rate         NUMERIC(20,10) NOT NULL,
  fx_rate_type    TEXT NOT NULL,
  group_currency  CHAR(3),
  group_rate      NUMERIC(20,10),
  description     TEXT,
  reversal_of_id  UUID,
  reversed_by_id  UUID,
  reversal_reason TEXT,
  rule_versions   UUID[] NOT NULL DEFAULT '{}',   -- posting rule versions applied
  posted_at       TIMESTAMPTZ,
  posted_by       UUID,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_by      UUID NOT NULL,
  version         INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (tenant_id, id, posting_date)
) PARTITION BY RANGE (posting_date);

CREATE TABLE mod_fin_gl.journal_line (
  tenant_id       UUID NOT NULL,
  id              UUID NOT NULL DEFAULT uuid_generate_v7(),
  voucher_id      UUID NOT NULL,
  posting_date    DATE NOT NULL,
  line_no         INTEGER NOT NULL,
  account_id      UUID NOT NULL,
  side            TEXT NOT NULL CHECK (side IN ('DEBIT','CREDIT')),
  txn_amount      NUMERIC(20,6) NOT NULL CHECK (txn_amount >= 0),
  func_amount     NUMERIC(20,6) NOT NULL CHECK (func_amount >= 0),
  group_amount    NUMERIC(20,6) NOT NULL DEFAULT 0,
  currency        CHAR(3) NOT NULL,
  base_currency   CHAR(3) NOT NULL,
  line_type       TEXT NOT NULL,                -- NET, TAX, PAYABLE, COGS, ...
  party_id        UUID,
  description     TEXT,
  clearing_ref    UUID,
  PRIMARY KEY (tenant_id, id, posting_date),
  FOREIGN KEY (tenant_id, voucher_id, posting_date)
      REFERENCES mod_fin_gl.journal_voucher (tenant_id, id, posting_date)
);
```

#### Balance invariant (the single most important constraint)

```sql
CREATE OR REPLACE FUNCTION mod_fin_gl.assert_voucher_balanced() RETURNS trigger AS $$
DECLARE bad RECORD;
BEGIN
  SELECT currency, base_currency,
         SUM(CASE WHEN side='DEBIT'  THEN txn_amount  ELSE 0 END) AS dr,
         SUM(CASE WHEN side='CREDIT' THEN txn_amount  ELSE 0 END) AS cr
    INTO bad
  FROM mod_fin_gl.journal_line
  WHERE tenant_id = NEW.tenant_id AND voucher_id = NEW.id
  GROUP BY currency, base_currency
  HAVING SUM(CASE WHEN side='DEBIT' THEN txn_amount ELSE 0 END)
      <> SUM(CASE WHEN side='CREDIT' THEN txn_amount ELSE 0 END)
  LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'POST-BAL-UNBALANCED voucher %', NEW.id
      USING ERRCODE = 'check_violation';
  END IF;
  -- the same check is repeated for func_amount and group_amount per currency
  RETURN NEW;
END; $$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER trg_voucher_balanced
  AFTER INSERT OR UPDATE ON mod_fin_gl.journal_voucher
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION mod_fin_gl.assert_voucher_balanced();
```

Because the trigger is **deferred**, lines may be inserted in any order inside a transaction and the check fires at commit — so an unbalanced voucher can never become visible, and an N-line voucher costs one check rather than N.

#### Immutability

```sql
CREATE OR REPLACE FUNCTION mod_fin_gl.block_posted_mutation() RETURNS trigger AS $$
BEGIN
  IF OLD.status = 'POSTED' AND (
       NEW.posting_date <> OLD.posting_date
    OR NEW.fx_rate      <> OLD.fx_rate
    OR NEW.document_no  <> OLD.document_no) THEN
    RAISE EXCEPTION 'POST-IMMUTABLE posted voucher % cannot be modified', OLD.id;
  END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
```
Plus: the application role has `INSERT, SELECT` only on `journal_line` (no `UPDATE`/`DELETE` grants); corrections are new rows.

### 4.3 Posting rules

```sql
CREATE TABLE mod_fin_gl.posting_rule (
  tenant_id        UUID NOT NULL,
  id               UUID NOT NULL DEFAULT uuid_generate_v7(),
  tenant_scope     TEXT NOT NULL DEFAULT 'tenant',   -- 'tenant' | 'global'
  company_id       UUID,                             -- NULL = any company
  book_type        TEXT NOT NULL,
  module           TEXT NOT NULL,
  document_type    TEXT NOT NULL,
  business_txn     TEXT NOT NULL,
  party_category   TEXT, product_category TEXT, tax_category TEXT,
  warehouse_id     UUID, cost_element TEXT,
  dimension_predicates JSONB NOT NULL DEFAULT '[]',
  variant          INTEGER NOT NULL DEFAULT 1,
  effective_from   DATE NOT NULL,
  effective_to     DATE,
  specificity      INTEGER NOT NULL,
  is_fallback      BOOLEAN NOT NULL DEFAULT FALSE,
  approved_by      UUID,
  approved_at      TIMESTAMPTZ,
  PRIMARY KEY (tenant_id, id),
  UNIQUE (tenant_id, company_id, module, document_type, business_txn, variant, effective_from)
);

CREATE TABLE mod_fin_gl.posting_rule_line (
  tenant_id     UUID NOT NULL,
  rule_id       UUID NOT NULL,
  seq           INTEGER NOT NULL,
  side          TEXT NOT NULL CHECK (side IN ('DEBIT','CREDIT')),
  account_role  TEXT NOT NULL,             -- logical role, resolved via account_determination
  line_type     TEXT NOT NULL,
  amount_basis  TEXT NOT NULL DEFAULT 'NET',   -- NET | TAX_COMPONENT | PAYABLE | GROSS
  description   TEXT,
  condition     JSONB,                      -- e.g. {"tax_component.recoverable": false}
  PRIMARY KEY (tenant_id, rule_id, seq)
);
```

Rules used by a posting are immutable: a trigger forbids changing a `posting_rule_line` or `effective_from` if the rule version appears in any `journal_voucher.rule_versions`. Changes create `variant + 1`.

### 4.4 Dimensions (incl. R&D)

```sql
CREATE TABLE mod_org.dimension (
  tenant_id   UUID NOT NULL,
  id          UUID NOT NULL DEFAULT uuid_generate_v7(),
  code        TEXT NOT NULL,             -- COST_CENTER, PROJECT, RD_PROJECT, ...
  name_i18n   TEXT NOT NULL,
  is_system   BOOLEAN NOT NULL DEFAULT FALSE,
  is_required_for TEXT[] NOT NULL DEFAULT '{}',
  is_balancing BOOLEAN NOT NULL DEFAULT FALSE,
  hierarchy_type TEXT,                    -- FLAT | TREE
  PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, code)
);

CREATE TABLE mod_fin_gl.journal_line_dimension (
  tenant_id   UUID NOT NULL,
  line_id     UUID NOT NULL,
  posting_date DATE NOT NULL,
  dimension_id UUID NOT NULL,
  value_id    UUID NOT NULL,
  PRIMARY KEY (tenant_id, line_id, dimension_id)
);
```

`rd_project` is a first-class master whose IDs are used as `value_id` for the `RD_PROJECT` dimension **and** denormalised onto eligible source documents (`rd_project_id` column on AP lines, PR/PO lines, inventory issues, timesheets, expense lines, MOs, asset acquisitions) so eligibility can be validated before posting.

```sql
CREATE TABLE mod_rd.rd_project (
  tenant_id    UUID NOT NULL,
  id           UUID NOT NULL DEFAULT uuid_generate_v7(),
  company_id   UUID NOT NULL,
  code         TEXT NOT NULL,                      -- RD-2026-014
  name         TEXT NOT NULL,
  classification TEXT NOT NULL CHECK (classification IN
                 ('CUSTOMER_FUNDED','SELF_OWNED','CO_FUNDED','INTERNAL_TOOLING')),
  stage        TEXT NOT NULL,                      -- CONCEPT, FEASIBILITY, GATE_1..n, CLOSED
  state        TEXT NOT NULL CHECK (state IN ('OPEN','ON_HOLD','CLOSED')),
  accounting_policy_profile TEXT NOT NULL CHECK (accounting_policy_profile IN
                 ('EXPENSE_AS_INCURRED','CAPITALISE_ON_CRITERIA','CUSTOMER_RECOVERABLE','DEFERRED_UNTIL_GATE')),
  customer_id  UUID, opportunity_id UUID,
  budget_amount NUMERIC(20,6), budget_currency CHAR(3),
  funding_source TEXT,
  opened_on DATE NOT NULL, closed_on DATE,
  PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, company_id, code)
);
```

### 4.5 Subledger items (AP/AR pattern)

```sql
CREATE TABLE mod_fin_ar.subledger_item (
  tenant_id      UUID NOT NULL,
  id             UUID NOT NULL DEFAULT uuid_generate_v7(),
  company_id     UUID NOT NULL,
  party_id       UUID NOT NULL,
  document_type  TEXT NOT NULL,
  document_id    UUID NOT NULL,
  document_no    TEXT NOT NULL,
  document_date  DATE NOT NULL,
  due_date       DATE,
  currency       CHAR(3) NOT NULL,
  original_amount NUMERIC(20,6) NOT NULL,
  open_amount     NUMERIC(20,6) NOT NULL,
  control_account_id UUID NOT NULL,
  cleared_by      UUID,          -- the settlement document
  cleared_at      TIMESTAMPTZ,
  aging_bucket    TEXT,
  PRIMARY KEY (tenant_id, id),
  CHECK (open_amount >= 0 AND open_amount <= original_amount)
);
CREATE INDEX ON mod_fin_ar.subledger_item (tenant_id, company_id, party_id, due_date)
  WHERE open_amount > 0;
```

Reconciliation query (run nightly and on demand; difference must be exactly zero):

```sql
SELECT a.id AS control_account,
       SUM(jl.func_amount) FILTER (WHERE jl.side='DEBIT')
     - SUM(jl.func_amount) FILTER (WHERE jl.side='CREDIT') AS gl_balance,
       (SELECT SUM(open_amount) FROM mod_fin_ar.subledger_item s
         WHERE s.tenant_id=a.tenant_id AND s.control_account_id=a.id) AS subledger
FROM mod_fin_gl.account a JOIN mod_fin_gl.journal_line jl ON jl.account_id=a.id
WHERE a.tenant_id=$1 AND a.account_type='ASSET' AND a.code LIKE '1103%'
GROUP BY a.id;
```

### 4.6 Inventory valuation (single source of truth for stock value)

```sql
CREATE TABLE mod_inv.stock_ledger (
  tenant_id    UUID NOT NULL,
  id           UUID NOT NULL DEFAULT uuid_generate_v7(),
  company_id   UUID NOT NULL,
  product_id   UUID NOT NULL,
  warehouse_id UUID NOT NULL,
  movement_date DATE NOT NULL,
  movement_type TEXT NOT NULL,            -- RECEIPT, ISSUE, TRANSFER, ADJUSTMENT, REVALUATION
  qty_in       NUMERIC(24,8) NOT NULL DEFAULT 0,
  qty_out      NUMERIC(24,8) NOT NULL DEFAULT 0,
  unit_cost    NUMERIC(20,6),
  value_in     NUMERIC(20,6) NOT NULL DEFAULT 0,
  value_out    NUMERIC(20,6) NOT NULL DEFAULT 0,
  balance_qty  NUMERIC(24,8) NOT NULL,
  balance_value NUMERIC(20,6) NOT NULL,
  cost_layer_id UUID,                     -- FIFO layers
  source_module TEXT NOT NULL, source_doc_no TEXT,
  posted_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, id, movement_date)
) PARTITION BY RANGE (movement_date);
```
`balance_qty`/`balance_value` are maintained under a row lock on `(tenant_id, product_id, warehouse_id)` — the concurrency test (50 parallel issues) proves no negative stock and an exact value.

### 4.7 As implemented in E04 (`backend/sql/50_finance_core.sql`)

The accounting core is built as **one schema, `fin`**, rather than the per-module
`mod_fin_*` split above. The spine is not a module: every later finance module writes through
the same posting engine, and splitting the tables that the engine touches into module schemas
would make the invariant triggers harder to state, not easier. The first operational module
(`FIN-05` receivables) will add its own schema without touching `fin`.

| Table | Kind | Notes |
|---|---|---|
| `fin.account` | chart of accounts | code `^[0-9]{4,10}$` per tenant, five types with a coupled `normal_side`, parent/child, `is_postable` |
| `fin.fiscal_period` | calendar | non-overlapping per tenant, `OPEN`/`CLOSED` with `closed_at` coupling |
| `fin.rd_project` | dimension | `ACTIVE`/`CLOSED`; a closed project accepts no new allocations (ADR-0006) |
| `fin.journal_entry` | voucher header | per-tenant `entry_no`, currency + `fx_rate`, `status DRAFT/POSTED/REVERSED`, `reversal_of_id`/`reversed_by_id`, idempotency key |
| `fin.journal_line` | voucher line | `numeric(20,4)` debit/credit, exactly one side non-zero, **generated** `base_debit`/`base_credit = round(amount × rate, 4)`, optional R&D dimension |
| `fin.entry_sequence` | numbering | one row per tenant, incremented inside the posting transaction (no gaps on rollback, ADR-0009) |

Enforcement, in the database rather than in the application:

| Object | Refuses |
|---|---|
| `fin.assert_period_open` (trigger, insert+update of an entry) | any posting whose date falls in a closed period or in no period |
| `fin.assert_period_no_overlap` (trigger) | overlapping periods, serialised per tenant by `pg_advisory_xact_lock` |
| `fin.guard_entry_immutable` / `fin.guard_line_immutable` | editing a `POSTED` entry or its lines; deleting them |
| `fin.assert_entry_balanced` (`CREATE CONSTRAINT TRIGGER … DEFERRABLE INITIALLY DEFERRED`) | an entry that does not balance per currency, or has fewer than two lines |
| `fin.assert_line_valid` | unknown / summary / inactive account, closed R&D project, currency that disagrees with the entry |

Three deviations from the Phase 0 design are deliberate and recorded here:

1. **Period overlap is a trigger, not `EXCLUDE USING gist`.** `btree_gist` is not present in
   every PostgreSQL distribution we must support (it is absent from the WASM build used for the
   isolation harness). The trigger plus a per-tenant advisory lock gives the same guarantee and
   is asserted in `evidence/finance/ledger_invariants.txt`.
2. **Currencies are `text` with `CHECK (currency ~ '^[A-Z]{3}$')`, not `char(3)`.** `char(n)`
   arrives blank-padded and would make equality comparisons quietly wrong.
3. **`rd_project` lives in `fin`.** The generic `mod_org.dimension` table is still the plan for
   further dimensions; ADR-0006 explicitly scoped one governed dimension first, and a real FK
   is worth more than a generic key-value dimension until a second dimension exists.

### 4.8 As implemented in E04b (`backend/sql/60_finance_reporting.sql`)

Six tables extend `fin` with the reporting layer. They are **not** part of the ledger's
immutability regime: a mapping is configuration and can be corrected, while a close run and a
posted import batch are evidence and cannot.

| Table | Kind | Notes |
|---|---|---|
| `fin.statement_section` | statement definition | statement `BS`/`PL`, caption, side, order, and at most one `is_current_result` and one `is_retained_earnings` line per tenant |
| `fin.account_mapping` | configuration | one section per account; **deletable** (a wrong mapping must be fixable); guarded by `fin.assert_mapping_valid` |
| `fin.close_run` | evidence | one `CLOSED` run per period (`close_run_one_closed_idx`); a `FAILED` run is retained alongside it |
| `fin.close_step` | evidence | the checklist itself — four codes, one row each, never updated |
| `fin.import_batch` | staging | `STAGED` → `POSTED` or `REJECTED`; a posted batch must be balanced **and** point at its entry (CHECK constraints) |
| `fin.import_row` | staging | one non-zero side per row; immutable once the batch is posted |

Two rules are enforced in the database rather than the service, because both are the kind of
mistake that looks like a number rather than an error:

* **`fin.assert_mapping_valid`** — an account may only map to a section of the same tenant, of
  the statement its type belongs to (income/expense → `PL`, everything else → `BS`), and never
  to the computed result line.
* **`fin.guard_section`** — a section that accounts already report into cannot change its
  statement or its special role, so balances cannot be moved between statements by editing a
  caption.

Everything else about statements — completeness of the map, the accounting equation, the
computed period result — is enforced in `app/finance/reporting.py`, where it can refuse with a
message an operator can act on. The split is deliberate: the database blocks what would be
*wrong data*; the application blocks what would be a *misleading report*.

### 4.9 As implemented in E04c (`backend/sql/70_finance_analytics.sql`)

Epic E04c added no tables. It added the three facts that let one ledger be read as an equity
statement and a cash-flow statement, plus the indexes those reports scan.

| Object | Kind | Why |
|---|---|---|
| `fin.account.is_cash` (`account_cash_chk`) | column + check | Cash is declared by a human and can only be an asset. Nothing infers it from code or name |
| `fin.statement_section.cashflow_category` (`section_cashflow_chk`, `section_cashflow_statement_chk`) | column + 2 checks | OPERATING / INVESTING / FINANCING — NULL means "not classified", which blocks the statement; a profit-and-loss section cannot take part |
| `fin.journal_entry.closes_period_id` (`entry_closing_target_chk`) | column + check | A closing entry names the period it closes; an ordinary entry cannot claim one (fixes D-19) |
| `closing_entry_one_per_period` | partial unique index | One **live** closing entry per period; a reversed one no longer blocks a re-run |
| `entry_status_date_idx`, `line_account_entry_idx` | indexes | Ranged aggregation over posted entries; drill-down by account and date |

Two notes on the migration: the columns are declared in the base DDL (`50_finance_core.sql`,
`60_finance_reporting.sql`) **and** added by `70_finance_analytics.sql` with `IF NOT EXISTS`, so a
fresh database and an existing one converge on the same shape. The drift test
(`tests/unit/test_schema_model_drift.py`) compares the ORM against the base DDL and therefore sees
the columns where a reader would look for them.

### 4.10 As implemented in E04d (`backend/sql/80_finance_notes.sql`)

Two tables carry the explanation of the statements. Both are RLS-forced, and neither contains a
single word the product authored.

| Object | Kind | Why |
|---|---|---|
| `fin.note` (+ `note_code_chk`, `note_title_chk`, `note_kind_chk`, `note_applies_chk`, `note_order_chk`, `note_body_chk`, `note_code_uniq`) | table | A note is tenant data: POLICY (text) or SCHEDULE (computed from sections). A policy note must carry text, so an empty disclosure cannot exist |
| `fin.note_section` | table | Cross-reference from a statement caption to its note; PK `(tenant_id, note_id, section_id)` |
| `fin.assert_note_section_valid()` + `trg_note_section_valid` | trigger | Refuses cross-tenant links, cross-statement links, a schedule on the computed result line, a second schedule on one caption, and links to a retired note |
| `fin.guard_note_sections()` + `trg_note_sections_guard` | trigger | A schedule note cannot lose its last caption |

Grants: `fin.note` gets `SELECT, INSERT, UPDATE` — **no `DELETE`**, because withdrawal is
`is_active = false` and a printed note is history. `fin.note_section` also gets `DELETE`, because
a note's scope is configuration, exactly like the account mapping.

### 4.11 As implemented in E05 (`backend/sql/90_finance_ar.sql`)

Six tables, all tenant-scoped, all RLS-enabled **and** forced, all with a policy:

| Table | Key | Holds | Guards |
|---|---|---|---|
| `fin.party` | `id`; unique `(tenant_id, code)` | Code, name, `CUSTOMER`/`SUPPLIER`, optional `payment_terms_days`, tax id, contact fields, `is_active` | `party_code_chk`, `party_type_chk`, `party_terms_chk` (0–365); no `DELETE` grant — retirement is `is_active = false` |
| `fin.ar_control` | `(tenant_id, party_type)` | The **declared** control account | `assert_ar_control_valid` (postable, active, right side of the balance sheet), `assert_ar_control_distinct` (one account cannot be both) |
| `fin.ar_aging` | `tenant_id` | Bucket edges as `integer[]` | `assert_aging_edges()` — starts at 0, strictly increasing, ≤ 12 edges, 0–3650 days |
| `fin.ar_document` | `id`; unique `(tenant_id, document_type, document_no)` | Type, party, dates, currency, control account, tax account, `subtotal`/`tax_amount`/`total_amount`, signed `open_amount`, status, `entry_id` | `assert_ar_document_postable` (declared control account, customer, active, tenant currency, lines sum to the subtotal), `guard_ar_document_immutable` (posted = frozen; `open_amount` is the only field that moves), `touch_versioned` |
| `fin.ar_line` | `(document_id, line_no)` | Income account, description, amount | `assert_ar_line_valid` (same tenant, active, postable, `INCOME`), draft-only |
| `fin.ar_allocation` | `id` | Document, optional source credit note, party, kind, date, amount, journal, reference | `assert_ar_allocation_valid` (posted target, same party, no overshoot, journal required except for a set-off), `apply_ar_allocation` (recomputes both open amounts), `guard_ar_allocation_immutable`; `INSERT, SELECT` only |

The **open item is the document**: `open_amount` lives on `fin.ar_document` (signed — positive
while the customer owes, negative while a credit note is unapplied) instead of in a separate
`subledger_item` table, so there is exactly one place where "how much is still owed" can be wrong.
This supersedes the sketch in §4.5, whose reconciliation joined `code LIKE '1103%'`; the
reconciliation now uses `fin.ar_control`.

### 4.12 As implemented in E06 (`backend/sql/91_finance_ap.sql`)

Payables add **three tables and no renames**. The control account and the aging edges are not
duplicated on the payable side: a payable is a `SUPPLIER` row of `fin.ar_control` — the row E05
created and left unused — and both sides age with the tenant's one set of edges in `fin.ar_aging`.
Both new tables are tenant-scoped, RLS-enabled **and** forced, with one policy each.

| Table | Key | Holds | Guards |
|---|---|---|---|
| `fin.ap_document` | `id`; unique `(tenant_id, document_type, document_no)`; partial unique `(tenant_id, party_id, supplier_reference)` `WHERE status = 'POSTED' AND supplier_reference IS NOT NULL` | `BILL`/`CREDIT_NOTE`, supplier, dates, currency, control account, tax account, `subtotal`/`tax_amount`/`total_amount`, **signed** `open_amount` (negative while owed), status, `entry_id`, `supplier_reference` | `assert_subledger_document_postable('AP')` (declared `SUPPLIER` control account, supplier, active, tenant currency, lines sum to the subtotal, reference present when posting), `guard_subledger_document_immutable('AP')` (posted = frozen **including the reference**; `open_amount` is the only field that moves), `touch_versioned` |
| `fin.ap_line` | `(document_id, line_no)` | Expense or asset account, description, amount | `assert_subledger_line_valid('AP')` (same tenant, active, postable, `EXPENSE` or `ASSET` — never income), draft-only |
| `fin.ap_allocation` | `id` | Document, optional source credit note, supplier, kind, date, amount, journal, `withholding_amount` + `withholding_account_id`, reference | `assert_subledger_allocation_valid('AP')` (posted target, same supplier, no overshoot, journal required except for a set-off, withholding `< amount` and impossible on a write-off), `apply_subledger_allocation('AP')` (recomputes the bill's open amount), `guard_subledger_allocation_immutable('AP')`; `INSERT, SELECT` only |

**One implementation, two sides.** The six `fin.*_subledger_*` trigger functions are shared: each is
attached to the AR table and the AP table and learns which side it is looking at from
`TG_ARGV[0]` (`EXECUTE FUNCTION fin.assert_subledger_document_postable('AP')`), because a
`RETURNS trigger` function cannot have declared arguments. A shared body may not name a column that
only one side's table has — not even in an untaken branch — so payables-only fields are read as
`to_jsonb(NEW) ->> 'supplier_reference'`. The six per-side E05 bodies (`guard_ar_*`, `assert_ar_*`,
`apply_ar_*`) are dropped in the same migration, and `tests/rls/rls_subledger_parity.test.mjs`
asserts that each AR trigger and its AP counterpart resolve to the **same `pg_proc` oid**. The one
invariant therefore has two error names — `FIN-AR-*` on the receivable trigger, `FIN-AP-*` on the
payable one — and that is deliberate: a caller must be able to tell which side refused.

The two `fin.ar_control` guards stay AR-specific in name but validate **both** rows, including the
payable one (`party_type = 'SUPPLIER'` must be a postable, active `LIABILITY` account, distinct from
the receivable account, and immovable once posted bills exist).


### 4.13 As implemented in E08 (`backend/sql/96_procurement.sql`)

Procurement adds **one schema, five tables and not one column on an existing table**. The only
statements outside `prc` are two `ALTER TABLE … DROP/ADD CONSTRAINT` pairs that widen the approval
kernel's closed vocabulary (`PURCHASE_ORDER`, `prc.purchase_order`) and are narrowed back on
downgrade.

| Table | Key | Holds | Guards |
|---|---|---|---|
| `prc.purchase_order` | `id`; unique `(tenant_id, order_no)` | Supplier, currency, order date, promised date, terms, `DRAFT`/`APPROVED`/`CLOSED`/`CANCELLED`, `approved_by`/`approved_at`, `closed_by`/`closed_at`/`close_reason`, memo | `assert_order_valid()` (a draft is created as a draft; a release names a human and needs a line; forward-only transitions; **nothing but the release/closure columns moves after release**; a second approval may not re-sign; closing with quantity outstanding needs a reason; the party is an active `SUPPLIER`), `touch_versioned` |
| `prc.purchase_order_line` | `(order_id, line_no)` | Description, account, `quantity`, `unit_price`, `amount` **generated** as `round(quantity * unit_price, 4)`, and two derived quantities `received_quantity`/`billed_quantity` | `assert_order_line_insert()` (both derived columns are **overwritten on insert**, so a client cannot type them), `assert_order_line_valid()` (draft-only add/remove, account is an active postable `EXPENSE` or `ASSET`, a line with receipts cannot be re-quantified; `DELETE` reads `OLD`), `recount_order_line()` |
| `prc.goods_receipt` | `id`; unique `(tenant_id, receipt_no)` | Order, `received_by`, date, note, `corrects_id` → another receipt | `assert_receipt_valid()` (an actor is in scope and it is the receiver; the order is `APPROVED`; **never edited**; not in a closed period). `INSERT, SELECT` only — no `UPDATE`, no `DELETE` |
| `prc.goods_receipt_line` | `(receipt_id, order_line_id)` | Order line, `quantity` (**negative on a correction**) | `assert_receipt_line_valid()` (same order, sign and `corrects_id` agree, cumulative receipts never exceed the ordered quantity, never below zero, never below what is already billed), `apply_goods_receipt_line()` → `recount_order_line()` |
| `prc.invoice_match` | `id`; unique `(document_line_id)` | Bill line → order line, `quantity`, `matched_by`, `matched_at` | `assert_match_valid()` (an actor is in scope and it is the matcher; the bill is a **draft**; the bill's supplier is the order's; `quantity ≤ received − billed`; the implied unit price equals the order's), `apply_invoice_match()` → `recount_order_line()`. `INSERT, SELECT` only |

**Two derived quantities, two consumptions.** This is the pattern E08 adds to the three the
repository already had: receipts consume the *ordered* quantity and posted bills consume the
*received* one. `prc.recount_order_line()` is the single writer of both columns and is
`SECURITY DEFINER` **only** because `app_rw` holds no `UPDATE` on the line table — the derived
columns are not a client's to write. It is reachable from three triggers and is keyed by primary
key, so it cannot be steered at a row the caller may not see.

**The gate that crosses documents.** `prc.assert_bill_matched()` runs **before** the transition to
`POSTED` on `fin.ap_document` and sums the claim on each order line across *all posted bills plus
this one*; `prc.apply_bill_posting()` runs **after** it and recomputes `billed_quantity`. A match
made while the bill was a draft reserves nothing, which is why the check cannot live in the match
trigger alone: two drafts may each look billable and only one may post. That is what closes
**D-44**.

**What is deliberately absent.** No item, no unit of measure, no stock ledger, no valuation, no
tolerance, no inspection, no blocked bill, no amendment, and no scheduler. The order never posts a
journal. (The `GR/IR` accrual E08 left out is §4.14, built in E09.)

### 4.14 As implemented in E09 (`backend/sql/97_gr_ir.sql`)

The accrual adds **one table, one column and four guards** — and it is the first time a `prc`
function guards a `fin` table other than `fin.ap_document`.

| Object | Key | Holds / does | Guards |
|---|---|---|---|
| `prc.control_account` | `(tenant_id, kind)`; `kind CHECK IN ('GR_IR')` | The account where the dock is accrued, `account_id` → `fin.account`, `declared_by`/`declared_at` | `assert_control_account_valid()` (an actor is in scope; the account is an **active, postable `LIABILITY`**, and **not** the supplier control account; the old account must hold **zero** before a re-point; a **first** declaration is refused while any line still holds received quantity that was never accrued — as of E26 a deferred check, `trg_control_account_stale`, so that a declaration and the catch-up which accrues what came before it can commit together, because the bill against an un-accrued delivery would debit an accrual that was never made), `assert_control_account_removable()` (a declaration that still holds value cannot be withdrawn), `touch_versioned` |
| `prc.goods_receipt.entry_id` → `fin.journal_entry`, unique where not null | — | The entry that accrued this delivery — `NULL` when nothing is declared | `assert_receipt_accrued()`: **declared ⇒ the receipt carries an entry; not declared ⇒ it carries none.** Both directions, because a half-accrued delivery is D-55 again, silently |
| `prc.assert_grir_leg()` — `AFTER UPDATE` trigger on `fin.journal_entry` | — | On the transition to `POSTED`, recomputes what the entry **should** move through the account and refuses any difference above **0.00005** | `trg_journal_entry_grir_leg`. The direction is the document's: a receipt **credits** the account (`Σ receipt lines × order price`), a bill **debits** it (`Σ match rows × order price`), and an entry that touches the account with a `source_type` naming no known document is treated as expected zero — so a hand-written journal is refused. Everything that does not touch the account passes untouched |
| `fin.ap_document` (existing) | — | Unchanged shape | `assert_match_valid()` now also refuses a **credit note** match — a hole found by the leg proof (`docs/reviews/EPIC_E09.md` §1.3) |

**Direction and round-off.** Per receipt line the movement is `round(quantity × unit_price, 4)`; a
correction receipt carries negative quantities and therefore accrues negatively, in its own period,
without touching the original entry. The comparison tolerance is `0.00005` on each side — two orders
of magnitude below the smallest postable unit and far above `numeric` round-off, so a legitimate flow
never trips it and a one-cent error always does.

**Writing an accrual off (epic E24, ADR-0033).** `prc.gr_ir_write_off` is the verb E09 deliberately left
out (**D-60**): one row per release — order line, quantity, the order's `unit_price`, amount, the day, an
8–500 character reason, the journal that carries it, who decided — and a posted entry that **reverses the
accrual where it was made** (`DR` the declared account, `CR` the line's own account). `assert_gr_ir_write_off_valid()`
runs twice, immediately for the row's own arithmetic and at commit (deferrable) for the journal, and
`prc.gr_ir_expected()` counts a write-off as a third kind of document so `assert_grir_leg()` still refuses
any other posting into the account. The row is append-only (`SELECT, INSERT` for `app_rw`, refusals on
`UPDATE`/`DELETE`/`TRUNCATE`), and `prc.gr_ir_written_off(line, as_of)` subtracts it from the schedule at
the date the schedule names.

**Restoring it (epic E25, ADR-0034).** `prc.gr_ir_write_off` carries a direction: `kind` (`WRITE_OFF` |
`RESTORE`) and `restores_id`, which a restore uses to name the write-off it undoes. A restore is the mirror
entry — `DR` the line's own account, `CR` the declared account — bounded by what that write-off released and
by what remains of it; `prc.gr_ir_expected()` returns a signed amount, so `assert_grir_leg()` accepts it
through the same comparison as a receipt or a bill, and `prc.gr_ir_written_off()` reports the **net** standing
released. Both kinds are append-only under the same grant and the same triggers.

**Catching up the deliveries that came first (epic E26, ADR-0035).** `prc.gr_ir_catch_up` is the backfill
**D-61** described: one row per order line, grouped by a `batch_id` that names the act — quantity, the order's
`unit_price`, amount, the accounting date, an 8–500 character reason, the journal and the person — and a posted
entry that is **the accrual that receipt would have made** (`DR` the line's own account, `CR` the declared
account). The bound is recomputed from the documents, never from the caller: `prc.gr_ir_stranded(line)` is the
received quantity whose receipt carries no entry, less `prc.gr_ir_caught_up(line)`, so a repeat is a refusal
rather than a doubled liability. `prc.gr_ir_expected()` gains a fifth arm (`PRC_GRIR_CATCH_UP`, returning a
**negative** amount like a restore), so `assert_grir_leg()` accepts the late accrual through the same
comparison as everything else. And the first-declaration refusal **moves to commit**: `trg_control_account_stale`
is a `DEFERRABLE INITIALLY DEFERRED` constraint trigger that asks at commit whether any line still holds
received quantity that was never accrued (`prc.gr_ir_stale_lines`), which is what lets a declaration and its
catch-up be one transaction — and what keeps a lone declaration refused with E09's code and sentence. Append-only
(`SELECT, INSERT`, with `UPDATE`/`DELETE`/`TRUNCATE` refused by trigger), RLS forced with one policy, an open
period only, `procurement.gr_ir.catch_up` human-only.

**What is deliberately absent.** No stock, no valuation, no landed cost, no FX revaluation of the
accrual, no tolerance, no amendment path, no *edit* of a write-off and no reversal of any of the four journals
(**D-92** is closed by the restore, **D-61** by the catch-up; the record gains directions, not edit paths), no
approval threshold on a release, a restore or a catch-up (**D-93**), no automatic catch-up at declaration (a
person decides, with a reason), and no catch-up into a closed period with or without approval.


## 5. Platform tables (abridged)

| Table | Notes |
|---|---|
| `platform.tenant` | `id`, `slug`, `isolation_mode`, `plan`, `region`, `status`, `ai_processing_policy` |
| `platform.user`, `platform.role`, `platform.permission`, `platform.role_permission`, `platform.user_role` | RBAC; permission strings `module.resource.action` |
| `platform.approval_policy` | **implemented (`0009`, E07)** — which `action_kind` needs approval above which amount, in which currency, which permission the checker must hold, from which date; `requires_second_human`; one live row per `(tenant, kind, currency, effective_from)` |
| `platform.approval_request` | **implemented (`0009`, E07)** — one row per ask: kind, `subject_table` + `subject_id`, amount and currency **as asked**, requester, `REQUESTED`/`APPROVED`/`REJECTED`/`CANCELLED`, decider, decided-at, reason; insert-only for the runtime role except the decision, no `DELETE` |
| `platform.user_scope` | ABAC data scopes (company/branch/department) — **does not exist**; see the note under this table |
| `platform.sod_conflict` | conflicting permission pairs |
| `platform.session`, `platform.api_credential`, `platform.mfa_factor` | auth |
| `audit.audit_log` | partitioned monthly, hash-chained (`prev_hash`, `row_hash`) |
| `platform.outbox`, `platform.event_consumption`, `platform.dead_letter` | eventing |
| `platform.file_object` | `storage_key` = `t/<tenant_id>/<yyyymm>/<uuid>`, checksum, size, mime, ACL, retention |
| `platform.numbering_sequence`, `platform.number_allocation` | legal sequences, gap policy, gap report |
| `fin.entry_drill_idx` (on `fin.journal_entry`) | **implemented (`109`, E32)** — `(id) INCLUDE (tenant_id, entry_no, entry_date, description, source_type, status)`: everything the ledger drill-down reads from the entry, so the line-to-entry probe is an index-only scan. Measured: drill-down 95 → 17–26 ms for one reader, 119 → 34 ms through the service, 1,116 → 301 ms at sixteen readers; write path unchanged within noise (149.7 → 148.9 postings/s on one writer). Its own caveat is D-110: with stale statistics the planner ignores it |
| `platform.job` | **implemented (`0012`, E11)** — one declared job per `(tenant, code)`: an action from a closed list (`CONTROL_RECONCILE`, `NOTIFY_DELIVER`, `WATCH_SCHEDULE`, and — since `108`, E31 — `LEDGER_PROJECTION_CHECK`), enforced at two doors: the trigger's function and the table's constraint (ADR-0019), a schedule (`CRON` five-field or `INTERVAL` ≥ 60 s, exactly one shape), `max_attempts` 1–10, `backoff_seconds` 0–86,400, `next_run_at`; `action`, `schedule_kind`, `tenant_id` and `code` immutable after insert |
| `platform.job_run` | **implemented (`0012`, E11)** — one attempt at one scheduled instant: `PENDING`/`RUNNING`/`SUCCEEDED`/`FAILED`/`DEAD`, `attempt`, `not_before`, `claimed_by`, the error, the handler's `detail` jsonb and `replay_of`. `job_run_active_uniq` (partial unique on live statuses) **is the job lock**; `job_run_instant_uniq` makes one instant one dispatch; a terminal run is history and is never deleted |
| `platform.notification_template` | **implemented (`0013`, E12)** — the wording, as data: `(code, locale)` primary key, severity, subject and body with `{placeholders}`, seeded with `JOB_FAILED` (WARNING) and `JOB_DEAD` (CRITICAL) in `en`. **Global reference data** like `platform.permission` — no `tenant_id`, no RLS, readable by `app_rw`, written by nobody but a migration; a Python mirror and a drift test keep the two in step |
| `platform.notification` | **implemented (`0013`, E12)** — one message per **fact**: template code + locale, the rendered severity/subject/body, the `data` it was rendered from and a `dedupe_key` unique per tenant. Append-only: `app_rw` holds `SELECT, INSERT` and **no `UPDATE`**, and a message cannot be deleted |
| `platform.notification_delivery` | **implemented (`0013`, E12)** — one attempt to reach one person on one channel: `IN_APP` (born `SENT`: the delivery *is* the message) or `EMAIL` (born `PENDING`, swept by `NOTIFY_DELIVER`), with `attempts` 0–10, `not_before`, `sent_at`, `last_error`, the recipient's `read_at`, and — since E27 (`106`) — `permanent` (the last failure was one a retry cannot fix) and `replays` (how many times a person put it back in the queue). `notification_delivery_once_uniq` makes one person one delivery per channel; the read mark is refused unless `app.actor_id` is the person addressed (`NOTIFY-DELIVERY-NOT-YOURS`); the runtime role may update exactly eight columns. `DEAD` is terminal except for one transition, `DEAD → PENDING`, which must count itself in `replays`, clear `permanent`, and keep `attempts` and `last_error` (ADR-0036) |
| `platform.runner` | **implemented (`0014`, E13)** — one row per runner **process**: `runner_id` (the id the process chose), `hostname`, `started_at`, `last_seen_at`, `passes`, `runs_started`. The fleet serves every tenant, so the table is **global** (`SELECT, INSERT` and `UPDATE` on four columns; no `DELETE`) — the second kind of unscoped table, and a *different* one from reference data: it holds nothing about a tenant (ADR-0022 §3). `assert_runner_valid()` refuses a beat that goes backwards, a counter that falls and a rewrite of `runner_id`/`started_at` (`RUNNER-BACKWARDS`, `RUNNER-IMMUTABLE`), because a clock that steps back must not be able to make a dead fleet look alive |
| `platform.feature_flag`, `platform.entitlement` | runtime gating (never on the posting path) |
| `platform.config_value` | effective-dated, versioned, with `changed_by`/`approved_by` |
| `platform.impersonation_log` | actor, subject, reason, window |
| `loc.rule_pack`, `loc.rule`, `loc.rule_review` | country pack data + verification state |

**Which of these exist today.** This table is the design target, not an inventory. In the schema
(`backend/sql/`) the platform tables that exist are `tenant`, `tenant_setting`, `permission`,
`role`, `role_permission`, `app_user`, `user_role`, `refresh_token`, `audit_event`,
`approval_policy`, `approval_request`, `job`, `job_run`, `notification_template`, `notification`,
`notification_delivery` and `runner`. `user_scope`, `sod_conflict`, `session`,
`api_credential`, `mfa_factor`, `outbox`, `event_consumption`, `dead_letter`, `file_object`,
`numbering_sequence`, `number_allocation`, `feature_flag`, `entitlement`, `config_value`,
`impersonation_log` and the `loc` schema do **not** exist. Approval policies are
therefore tenant-wide (defect D-51): without `user_scope` there is no way to say *where* a person
may approve.

## 6. Naming and typing conventions

| Element | Convention | Example |
|---|---|---|
| Schema | `mod_<module_key>` | `mod_fin_gl` |
| Table | singular snake_case | `journal_voucher` |
| PK | `(tenant_id, id)`; `id UUID` v7 | |
| FK | `<entity>_id` | `voucher_id` |
| Money | `NUMERIC(20,6)` + `_currency` alongside | `txn_amount`, `currency` |
| Quantity | `NUMERIC(24,8)` | `qty_in` |
| Timestamp | `TIMESTAMPTZ`, UTC, `_at` | `posted_at` |
| Date (business) | `DATE`, `_date` or `_on` | `posting_date`, `opened_on` |
| Boolean | `is_`, `has_`, `allow_` | `is_postable` |
| Enum | `TEXT` + `CHECK` (not PG `ENUM`, so values can be added by migration without lock) | `status` |
| i18n text | `*_i18n_key` referencing the translation catalogue | `name_i18n_key` |
| Index | `ix_<table>_<cols>`; partial when filtered | `ix_subledger_open` |

**Lint rules enforced in CI:** no `float`/`real`/`double precision` in money columns; every new table in a `mod_*` schema must declare `tenant_id` and an RLS policy; no `SERIAL`; no `TEXT` column named `amount`; no nullable `company_id` on financial tables.

## 7. Partitioning, indexing, performance

| Table | Strategy | Retention |
|---|---|---|
| `journal_voucher`, `journal_line` | RANGE by `posting_date` (monthly); HASH sub-partition on `tenant_id` when a tenant exceeds 20M lines | online; archive > 7 years |
| `audit_log` | RANGE monthly | ≥ 7 years, WORM storage |
| `stock_ledger` | RANGE monthly | online 3 years, archive after |
| `outbox` | RANGE weekly, auto-dropped after 30 days | 30 days |
| `ai_interaction` | RANGE monthly | per tenant policy (default 2 years) |

Indexing rules: every FK indexed; RLS predicate is the leading column; partial indexes for open items (`WHERE open_amount > 0`); covering indexes for the top 20 reporting queries, each justified by an `EXPLAIN` in the migration PR.

## 8. Data dictionary (summary)

The detailed column dictionary is generated per module from the metadata layer (ADR-0012) and published as `docs/generated/DATA_DICTIONARY.md` once models exist. At Phase 0 the spine above is the authoritative dictionary for the tables that every module depends on. Each table carries these attributes in its definition file: `owner_module`, `retention_class` (`FINANCIAL_7Y`, `OPERATIONAL_3Y`, `TRANSIENT_30D`, `PII_ERASABLE`), `rls` (`yes|no`), `pii_fields[]`, `audit_level` (`FULL|SUMMARY|NONE`).

## 9. Migration policy

1. **Expand → deploy → backfill → contract.** No destructive change in one release. Column removal only after the previous release no longer references it.
2. **Backward compatible at all times**: an old application version must run against the new schema during a rolling deploy.
3. **Every migration is reversible or has a documented forward-fix**, with the reason recorded in the migration header.
4. **No destructive migration without a verified backup.** The migration job takes a pre-migration snapshot, records its id, and refuses to proceed if verification fails (master rule).
5. **Per-tenant wave runner** (cloud): migrations run in waves with canary tenants, halt-on-error, and a per-tenant version table (`platform.tenant_schema_version`). Version skew is visible in the ops console.
6. **Tested against production-sized data** before promotion; migration timing is recorded and budgeted (< 5 min per tenant, otherwise online-migration technique required).
7. **Every migration has an owner and a rollback note**; migrations are reviewed like code and never edited after being applied to any environment.

## 10. Backup, recovery, retention

| Aspect | Cloud | On-premise |
|---|---|---|
| Database | PITR (WAL archive), daily full, cross-region copy | Nightly `pg_dump`/physical backup, encrypted, verified |
| Objects | Versioned bucket + lifecycle | Filesystem snapshot + checksum manifest |
| Restore drill | Monthly automated restore to a scratch environment, RTO/RPO recorded | At install and annually, customer-witnessed |
| Retention | Financial 7 years (configurable), audit 7 years, transient 30 days | Per contract |
| Deletion | Tenant termination: export first, then a documented purge with certificate | Same |

## 11. Open design questions

| # | Question | Owner | Default |
|---|---|---|---|
| DBQ-1 | Do we adopt `pg_partman` for partition maintenance or generate partitions ahead in migrations? | Data architect | Generate ahead + a scheduled job; no extension dependency |
| DBQ-2 | Is a group-replication or Patroni HA cluster in scope for Business edition, or single primary + replica? | Owner (cost) | Single primary + replica for v1.0 |
| DBQ-3 | Which fields require application-level encryption (bank details, salary) vs `pgcrypto` column encryption? | Security architect | Application-level AEAD with a KMS-held key |
| DBQ-4 | Warehouse technology at P11: Postgres analytics schema vs ClickHouse? | Architect | Decide at P11 with a measured benchmark |
