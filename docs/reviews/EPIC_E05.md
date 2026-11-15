# Epic E05 — Parties and receivables (AR)

| Field | Value |
|---|---|
| Epic | E05 — the first document that **creates** a journal: parties + accounts receivable (`PA-10` partial, `FIN-05`) |
| Phase | P2 — finance core |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review.** Not `PRODUCTION_READY`: the first real invoice in this system is the first time the reporting stack meets a document it did not create, and no accountant has reviewed the control-account or aging decisions |
| Evidence | `evidence/finance/` — `ar_invariants.txt`, `ar_negative_controls.txt`, `integration_ar_documents.txt`, `migration_0007.txt`, `pytest_accounting.txt` |
| Decisions | ADR-0004 (single posting path), ADR-0008 (AI drafts only), ADR-0013 (tenant data, no statutory values in code), ADR-0005 (decimal money) |
| Migrations | `0007_receivables` (applies `backend/sql/90_finance_ar.sql`) |
| Plan | `docs/reviews/EPIC_E05_AR_PLAN.md` (the scope gate written before any code) |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| Party master (slice) | `fin.party` + `party_code_chk`, `party_type_chk`, `party_terms_chk` | A customer with a code, a name, optional standing terms, contact fields and a retirement flag. **No currency column** — the books are single-currency (D-22) and a per-party currency would invite an FX model this product does not have |
| Declared control account | `fin.ar_control` + `fin.assert_ar_control_valid()` + `fin.assert_ar_control_distinct()` | The receivables account is named by a human. It must be a postable, active `ASSET` account of the same tenant, it cannot be shared with the payables declaration, and it cannot be moved while posted documents live on it |
| Aging buckets | `fin.ar_aging` + `fin.assert_aging_edges(array)` | Bucket edges are tenant data (`{0,31,61,91}`), stored as edges so a gap or an overlap is unrepresentable. The product ships no threshold |
| Document | `fin.ar_document` + `fin.assert_ar_document_postable()` + `fin.guard_ar_document_immutable()` | Invoice / credit note / debit note: party, dates, currency, control account, tax *amount*, computed totals, one journal, one open amount. A posted document is frozen |
| Lines | `fin.ar_line` + `fin.assert_ar_line_valid()` | The income side of the document. Each line must post to an active `INCOME` account of the tenant, and lines stop existing the moment the document is posted |
| Settlement | `fin.ar_allocation` + `fin.assert_ar_allocation_valid()` + `fin.apply_ar_allocation()` + `fin.guard_ar_allocation_immutable()` | A receipt, a write-off or another credit note applied to an open document. Open amounts are **recomputed from the allocations**, never typed; an allocation is insert-only for the application role |
| Reconciliation | `GET /finance/ar/reconciliation`, `ar.reconcile()` | Subledger open total versus the control account's ledger balance, computed two different ways. A difference is a **refusal** (`FIN-AR-UNRECONCILED`), and the aging report will not print while it stands |
| Aging report | `GET /finance/ar/aging`, `ar.age()` | Per-party buckets by **due date**, with the tenant's own edges; an item not yet due sits in the first bucket rather than in a negative one |
| API | 14 new routes (52 finance routes in total) | parties (list/create/amend), control (read/declare), buckets (read/set), documents (create/replace/list/read/post), allocations, aging, reconciliation |
| Guard rails | 14 new `FIN-*` codes (79 in total) | `FIN-PARTY-*`, `FIN-AR-CONTROL-*`, `FIN-AR-DOCUMENT-*`, `FIN-AR-LINE-INVALID`, `FIN-AR-IMMUTABLE`, `FIN-AR-OVER-ALLOCATED`, `FIN-AR-ALLOCATION-INVALID`, `FIN-AR-AGING-INVALID`, `FIN-AR-UNRECONCILED` |
| Permissions | 7 new (`finance.party.read/manage`, `finance.ar.read/draft/post/settle/manage`) | Drafting is delegable; posting a document, settling it with money and declaring the control account are human-only (ADR-0008) |

## 2. What is working

* **An invoice posts through the same engine as a manual entry.** `POST /finance/ar/documents`
  with `post: true` writes a normal `fin.journal_entry` (`source_type = 'AR_DOCUMENT'`) using the
  ledger's own primitives: the entry gets a sequenced number, the balance guard, the period lock
  and the account-eligibility rules apply unchanged, and the entry is as immutable as any other.
  A test asserts the journal's three legs: control debited `total`, income credited `subtotal`,
  tax credited `tax_amount`.
* **The invoice reaches the statements with no extra work.** The integration suite posts an
  invoice and then reads the trial balance (`1200` at 1150, `4000` at 1000) and the profit and
  loss statement (`PL-INCOME` at 1000). There is no "document report" that could disagree with
  the ledger, because there is no second ledger.
* **The control account is declared, never inferred.** No code in this epic contains a code
  prefix, a range or a name match. A tenant who has not declared one cannot create a document
  (`409 FIN-AR-CONTROL-MISSING`), a document may not name a different account
  (`422 FIN-AR-CONTROL-INVALID`, enforced again by the database even when the service is
  bypassed), and the declaration cannot move out from under posted documents.
* **Reconciliation means something, and it refuses.** `GET /finance/ar/reconciliation` returns
  `subledger_open`, `ledger_balance`, `difference`, the document counts and `reconciled`. The
  aging endpoint runs that check first and returns `422 FIN-AR-UNRECONCILED` with both figures
  rather than printing a report that ties to nothing. A test proves it by posting a manual journal
  to the control account: the aging report immediately refuses.
* **Open amounts are derived.** A receipt of 400 against a 1150 invoice leaves `750`; the number
  is produced by `fin.apply_ar_allocation()` recomputing `total − Σ allocations`, not by the
  service incrementing a field. Negative control D shows what happens without that trigger: the
  ledger moves to 600 and the subledger stays at 1000, and the two figures no longer agree.
* **Over-allocation, cross-party settlement and self-settlement are refused** by the database
  (`FIN-AR-OVER-ALLOCATED`, `FIN-AR-ALLOCATION-INVALID`), with the service giving the same answers
  first so a caller gets a usable message. Negative control B shows the overshoot becoming
  reachable — an open amount of −4000, i.e. a customer credited money they never paid — the
  moment the guard is dropped.
* **A posted document is history.** Amount, party, dates, currency and accounts are frozen; the
  only field that moves is `open_amount`, and only a recorded allocation moves it
  (`FIN-AR-IMMUTABLE`, `409` over HTTP). No `DELETE` grant exists on a party, a document or an
  allocation, and a guard trigger refuses deletion even for the DDL role. Correction is a credit
  note — which is modelled, tested, and settles without a journal because both sides are already
  booked.
* **A foreign-currency invoice is refused rather than translated** (`FIN-CURRENCY-MISMATCH`),
  checked against the tenant's own `currency` setting in the database as well as in the service.
* **An invoice a machine drafted is not an invoice a machine posted.** An AI actor may create a
  party-less draft (`201`, `status: DRAFT`) and may not post it, settle it, or declare the control
  account (`403 AUTH-AI-DENIED`); a human with only `finance.ar.draft` is refused in exactly the
  same way.
* **Aging is the tenant's arithmetic, not ours.** With edges `{0,31,61,91}`, a 97-day-old invoice
  lands in `91+` and a not-yet-due invoice lands in `0–30`; the report totals and the subledger
  agree to the last decimal.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Full suite on PostgreSQL 16.2 | **424 passed, 0 failed** |
| Unit + API without a database | **314 passed, 110 skipped** |
| Receivables integration on PostgreSQL 16.2 as `app_rw` | **35 passed** |
| All integration suites | **112 passed** (23 core + 19 statements + 11 analytics + 17 notes + 35 receivables + 7 platform) |
| Receivable arithmetic, database-free (`tests/unit/test_ar_maths.py`) | **40 passed** |
| Receivables over HTTP (`tests/api/test_ar_authorisation.py`) | **16 passed** |
| Receivables invariants on PGlite (`rls_ar.test.mjs`) | **41 assertions passed** |
| Receivables negative controls (`rls_ar_control.test.mjs`) | **22 assertions passed, 5 controls** |
| Accounting tests, verbatim (`pytest_accounting.txt`) | **226 passed** |
| Tenant isolation, unchanged (`rls_isolation.test.mjs`) | **46 assertions passed** |
| Migration chain on an empty database | **`0001 → 0007`**, six tables RLS-enabled **and forced**, one policy each, no `DELETE` on party/document/allocation, 10 guard triggers |
| Downgrade guard | `alembic downgrade 0006` refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` |
| ruff / ruff format / mypy strict | clean, 72 files formatted, **39 modules** type-checked |
| Live API smoke | **75 routes** (52 under `/api/v1/finance`) |

Nothing failed at the end of the run. What failed **during** the build is in §8; the interesting
one is a scheduling fault in the SQL itself (a trigger reading a column it had not selected),
which the smoke script caught before a single test was written around it.

## 4. Defects and risks

| ID | Defect | Severity | Notes |
|---|---|---|---|
| D-37 | **The aging report offsets an unapplied credit note in the bucket of the credit note's own due date**, not against the oldest open invoice | Medium | A party with a 100-day-old invoice and a credit note due yesterday shows exposure in `91+` that the credit will settle. The total is right; the bucket is pessimistic. Tenant-visible, no wrong posting |
| D-38 | **Tax is a single document-level amount.** No rate table, no per-line tax, no tax code | Medium (blocking for real invoices) | Deliberate: E05 computes no statutory rate (ADR-0013). A tenant enters the amount; a tax accountant must say whether that is acceptable or whether rates must be modelled before real invoices are issued |
| D-39 | **A draft can be replaced but not deleted**, so an abandoned draft stays in the list forever with its number occupied | Low | `PUT /ar/documents/{id}` replaces a draft's content; there is no delete path at all (by design for posted documents, and a consequence for drafts). A "void draft" state is the obvious fix |
| D-40 | **Subledger-only moves are not period-controlled.** A credit-note set-off inserts an allocation dated in a closed period | Low | It posts nothing, so no ledger entry is created in a closed period — but a closed period's aging still changes. Whether a set-off should be period-locked is an accounting policy question |
| D-41 | **The reconciliation covers exactly one control account per party type** | Medium | A tenant with two receivable ledgers (e.g. intercompany, or trade versus retentions) cannot express that. It is a real limitation of `fin.ar_control`'s primary key, not a bug |
| D-42 | **Changing the control account is refused once documents exist** | Low (operational) | Safe, but the only way out is a migration procedure that does not exist yet. Recorded rather than hidden |
| D-43 | **No dunning, no statements of account, no credit limits, no email delivery** | Medium | Out of scope in the plan (§3.1) and unchanged by the build |
| D-31 | Deactivating an account with history removes it from the statements — **still open** | High | Now worse in principle: a posted invoice on a deactivated control account would vanish from the statements while the subledger still lists it. The aging report's reconciliation check is what catches it |
| D-17 | The chart, the mappings, the cash-flow categories and the note list are **unvalidated by an accountant** — **still open, blocking** | High | E05 adds invoice-shaped data to the same unvalidated mapping layer |
| D-22 | Single currency | Medium | Now enforced twice for documents (service + database) |

## 5. What remains

1. **Owner decisions** (below) — the tax question blocks real invoices, the others shape behaviour.
2. **The rest of `PA-10`**: duplicate detection, contacts, bank details, merge. Receivables works
   with the slice; procurement (`FIN-06`) will want the rest.
3. **Payables** (`FIN-06`/`FIN-07`): the same pattern on the other side, with `fin.ar_control`'s
   `SUPPLIER` row already present and unused.
4. **Aging presentation** (D-37) and **multi-control-account** support (D-41).
5. **0 of 187 modules `PRODUCTION_READY`.** E05 does not change that number, and nothing in this
   document claims otherwise.

## 6. Decisions needing approval

| # | Decision | What E05 did in the meantime |
|---|---|---|
| AR-1 | **Tax on invoices**: entered amount, or computed from a validated rate table? | Entered amount, one per document, with a named tax account. No rate, no code, no jurisdiction |
| AR-2 | **Correction policy**: credit note, or reversal of the invoice? | Credit note. A posted invoice cannot be edited, and no reversal endpoint was added |
| AR-3 | **Payment terms default**: tenant-wide, per party, or both? | Per party, optional; `NULL` means "no standing terms" and the document must then carry a due date. No tenant-wide default exists |
| AR-4 | **Document numbering**: tenant prefix with gaps, or gap-free? | The number is tenant data: the caller supplies it, uniqueness is enforced per document type, gaps are allowed. No sequence, no format in code |
| AR-5 | **Do receipts need a second pair of eyes?** | Not built. Settling requires `finance.ar.settle` (human-only) but any one human with it can post a receipt |
| AR-6 | Does a credit-note set-off belong in a closed period? (D-40) | Permitted, because it posts nothing |

Still outstanding from earlier epics: the required note/disclosure list (D-17), the accountant or
firm name, the fiscal year start, the period re-open policy, the statement captions, the import
scope and the email provider.

## 7. Cost and effort

| Slice | Estimated (plan §9) | Actual |
|---|---|---|
| Party master slice | 0.5 week | 0.5 week |
| AR documents + posting + open items | 1 week | 1.25 week (the posting-through-the-engine seam and `update_document` took longer than planned) |
| Settlements + allocations | 0.5 week | 0.5 week |
| Aging + reconciliation + close step | 0.5 week | 0.5 week (no close step was added — see D-40) |
| Evidence, docs, review record | 0.5 week | 0.75 week (five new harnesses, 91 new tests) |
| **Total** | **2.5–3 weeks ≈ $18k** | **≈ 3.5 weeks ≈ $21k** |

Programme total remains **≈ $580k / 14 months** for v1.0. The overrun is the honest cost of the
decision to post invoices through the existing engine rather than beside it — which is the reason
the reconciliation can be trusted.

## 8. What was wrong on the way here

Recorded because a defect list that only contains hypothetical risks is a marketing document:

1. **`fin.assert_ar_allocation_valid()` read `v_target.control_account_id` after selecting a
   record without that column.** Every allocation failed with a PostgreSQL `UndefinedColumn` until
   the smoke script caught it. Fixed by selecting the column; a test now covers the path
   (integration `test_a_receipt_settles_the_document_and_posts_cash`).
2. **The first draft of the error catalogue used `FIN-AR-PARTY-*` for a code the Python enum called
   `FIN_PARTY_*`**, so two integration tests asserted against a member that did not exist. The
   codes were renamed to `FIN-PARTY-*`, and the service now refuses a supplier or a retired party
   *before* the database has to, with the same code.
3. **The negative controls initially proved nothing.** The first version of
   `rls_ar_control.test.mjs` dropped a guard and then rolled back the effect with a savepoint, so
   the harness reported "the forbidden state is unreachable" — a test of the test. The `apply()`
   helper exists because of that.
4. **`rls_isolation.test.mjs` hard-coded 18 permissions and 11 human-only permissions.** Adding
   seven broke a suite that has nothing to do with receivables. It now derives both counts from
   `40_seed_permissions.sql`.
5. **A posted document is stopped by the immutability guard before the control-account guard is
   ever consulted**, because triggers fire in name order. Two harness assertions were re-pointed
   at a *draft* document to reach the guard they meant to test.

## 9. Evidence index

| File | What it shows |
|---|---|
| `evidence/finance/ar_invariants.txt` | 41 assertions: RLS on six tables, fail-closed reads, cross-tenant refusals, the invoice → receipt → credit-note flow, subledger = ledger at every step, immutability, over-allocation, foreign currency, aging edges |
| `evidence/finance/ar_negative_controls.txt` | 22 assertions across 5 controls: drop each guard and the forbidden state appears, restore it and it is refused again |
| `evidence/finance/integration_ar_documents.txt` | 35 integration tests on native PostgreSQL 16.2 as `app_rw` |
| `evidence/finance/migration_0007.txt` | `alembic upgrade head` on an empty database, RLS/grants/triggers, and the downgrade refusal |
| `evidence/finance/pytest_accounting.txt` | 226 accounting tests, verbatim |
| `evidence/platform/rls_isolation.txt` | 46 assertions, including the derived permission counts (25 permissions, 15 human-only) |
| `evidence/platform/api_smoke.txt` | 75 routes, 52 of them finance |

## 10. Closing note on honesty

E05 does not make the product ready to invoice a real customer. It makes the *mechanics* of
invoicing honest: one posting path, a declared control account, derived open amounts, a
reconciliation that refuses, and a subledger that cannot be edited into agreement. What it cannot
supply is the answer to "is this the right tax, on the right terms, in the right periods" — that is
still an accountant's signature, and it is still missing.
