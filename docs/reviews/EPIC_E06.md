# Epic E06 — Payables (AP)

| Field | Value |
|---|---|
| Epic | E06 — the other side of the same invariant: payables (`FIN-04`, part of `FIN-07`'s bill entry) |
| Phase | P2 — finance core |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review.** Not `PRODUCTION_READY`, and less so than E05: a payables ledger without three-way matching **records** obligations but does not **control** payments (D-44) |
| Evidence | `evidence/finance/` — `ap_invariants.txt`, `ap_negative_controls.txt`, `subledger_parity.txt`, `integration_ap_documents.txt`, `migration_0008.txt`, `pytest_accounting.txt` |
| Decisions | ADR-0004 (single posting path), ADR-0008 (AI drafts only), ADR-0013 (tenant data, no statutory values in code), ADR-0005 (decimal money) |
| Migrations | `0008_payables` (applies `backend/sql/91_finance_ap.sql`; drops the six per-side E05 guard bodies) |
| Plan | `docs/reviews/EPIC_E06_AP_PLAN.md` (the scope gate, merged as `721242c` through PR #8) |
| Answer that shaped it | **AP-1 = Option B** — two sets of tables, **one implementation per invariant** |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| One implementation, two sides | `backend/sql/91_finance_ap.sql`: six `fin.*_subledger_*` trigger functions, `TG_ARGV[0]` = `'AR'` or `'AP'` | The document, line, allocation and immutability rules exist **once**. Each is attached to both sides' tables and told which side it is looking at. The six E05 per-side bodies are `DROP FUNCTION IF EXISTS`-ed in the same migration |
| Bill and supplier credit | `fin.ap_document` | `BILL` / `CREDIT_NOTE` with a supplier, dates, currency, control account, tax *amount*, computed totals, one journal, one signed open amount, `supplier_reference`. A posted bill is frozen including its reference |
| Bill lines | `fin.ap_line` | Each line must post to an active, postable `EXPENSE` or `ASSET` account of the tenant — never income — and lines stop existing the moment the document is posted |
| Settlement | `fin.ap_allocation` | `PAYMENT` / `CREDIT_NOTE` / `WRITE_OFF` against one bill. A payment debits the control account and credits the account the money left; a write-off debits an expense; a supplier credit set-off posts **nothing** (both documents are already booked). Open amounts are recomputed from the allocations, never typed |
| Withholding (AP-3 = yes) | `ap_allocation.withholding_amount` + `withholding_account_id`, `ap_allocation_withholding_chk` | A payment may withhold tax: `DR` control gross, `CR` bank net, `CR` withholding payable withheld. The bill is settled **gross**. Withholding must be `< amount` and is impossible on a write-off |
| Duplicate detection (AP-2) | `ap_document_supplier_ref_uniq` (partial unique on `(tenant_id, party_id, supplier_reference)` where `status = 'POSTED' and supplier_reference is not null`) + `GET /ap/duplicates` + a pre-post check | The same supplier invoice cannot be posted twice. A draft may share a reference and the duplicate query will still find it; a posted bill cannot omit the reference at all (AP-6) |
| Control account | the **E05** `fin.ar_control` row with `party_type = 'SUPPLIER'`, validated by the existing AR control guards | No table was renamed and no second declaration exists: the payable control account is the `SUPPLIER` row E05 created and left dead. It must be a postable, active `LIABILITY` account, it cannot be shared with the receivable ledger, and it cannot move under posted bills |
| Aging | the **E05** `fin.ar_aging` edges (`{0,31,61,91}`) | One aging vocabulary for both sides. A tenant that changes the edges changes both reports, which is the honest behaviour: the buckets are the tenant's, not the side's |
| Reconciliation | `GET /finance/ap/reconciliation`, `subledger.reconcile()` | `SUM(open_amount)` (negative on a payable) against the control account's `SUM(debit − credit)`, computed by two different queries. A difference is a refusal, and `/ap/aging` will not print while it stands |
| API | 14 new routes (87 in the service, 66 under `/api/v1/finance`) | control (read/declare), buckets (read/set), suppliers, documents (create/list/read/replace/post), allocations, aging, reconciliation, duplicates |
| Guard rails | 11 new `FIN-AP-*` codes | `CONTROL-MISSING`, `CONTROL-INVALID`, `DOCUMENT-UNKNOWN`, `DOCUMENT-NO-TAKEN`, `DOCUMENT-INVALID`, `LINE-INVALID`, `IMMUTABLE`, `OVER-ALLOCATED`, `ALLOCATION-INVALID`, `DUPLICATE-BILL`, `UNRECONCILED`. One invariant, two names: the shared body raises `FIN-AR-*` on the AR trigger and `FIN-AP-*` on the AP trigger |
| Permissions | 5 new (`finance.ap.read/draft/post/pay/manage`) | Drafting is delegable; posting, paying and declaring the control account are human-only (ADR-0008). 30 permissions, 18 human-only |
| Shared arithmetic | `backend/app/finance/subledger.py` | `open_amount_at_posting`, `age`, `reconcile`, `assert_reconciled`, the bucket helpers — pure functions, one copy, imported by both `ar.py` and `ap.py` |

### What diverged from the approved plan (§3.1), and why

| Plan step | Built | Why |
|---|---|---|
| 1. Rename `fin.ar_control` → `fin.subledger_control`, `party_type` → `subledger` (`RECEIVABLE`/`PAYABLE`) | **Not done.** Payables reuse `fin.ar_control` with `party_type = 'SUPPLIER'` | The rename was rejected on review: it rewrites E05's schema, every query, the migration's downgrade path and the E05 harness to buy tidiness, and it removes the ability to say `FIN-AP-CONTROL-*` when the *supplier* row is wrong (which is now done from the row's own `party_type`, see `90_finance_ar.sql`) |
| 2. Rename `fin.ar_aging` → `fin.subledger_aging`, add a `subledger` column | **Not done.** Both sides age with the tenant's one set of edges | Same reason, and stronger: the buckets are tenant configuration, not side configuration. Two rows would let the two aging reports disagree about what "90 days" means |
| 3. Create `fin.ap_document`, `fin.ap_line`, `fin.ap_allocation` | Done as planned | — |
| 4. Replace the nine `ar_*` guard functions with `f(p_subledger text)`, re-declare the AR triggers | Done, but **the argument is not declared**: `RETURNS trigger` functions cannot take arguments, so the side arrives as `TG_ARGV[0]` from `EXECUTE FUNCTION …('AR')`. Trigger names are unchanged (`trg_ar_document_immutable`, …) so the E05 negative controls still drop them by name | PostgreSQL constraint, discovered at the first attempt |
| 5. Destructive downgrade refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`, evidence included | Done | — |

The consequence of steps 1–2 being dropped is the honest one: **not a single E05 test file has a
diff in this branch.** The only changes to E05 artefacts are inside `90_finance_ar.sql` (the guard
bodies moved out and the declaration errors became side-aware). Defect D-41 — one control account
per party type — therefore stands, and the payable declaration is the `SUPPLIER` row rather than a
generalised subledger row.

## 2. What is working

* **A bill posts through the same engine, and the statements see it with no AP-specific code.**
  `POST /finance/ap/documents` with `post: true` writes an ordinary `fin.journal_entry`
  (`source_type = 'AP_DOCUMENT'`): sequenced number, balance guard, period lock, eligibility rules
  unchanged. The integration suite then reads the trial balance and the balance sheet and finds the
  liability where the chart maps it.
* **Partial → final → over-allocation is a chain, not a hope.** 400 against a 1150 bill leaves
  `amount_due = 750`; a second payment settles the rest; the third is refused `422
  FIN-AP-OVER-ALLOCATED` **by the database**, with the service giving the same answer first. This is
  the exact bug class the E05 negative controls found, now proven on the other side.
* **A payment to the wrong supplier is refused.** `FIN-AP-ALLOCATION-INVALID` from the shared
  allocation guard, on the first attempt, whether or not the service is bypassed.
* **The open amount is signed and the API says both numbers.** A payable is negative in the
  subledger (`open_amount = −total`) and positive to a human (`amount_due`). `SUM(open_amount)`
  equals the control account's `SUM(debit − credit)` — a liability — so the reconciliation compares
  like with like instead of comparing a sign convention to a balance.
* **Reconciliation refuses, and it is a `422`, not a warning.** A manual journal to the payable
  control account makes `GET /finance/ap/aging` fail with `FIN-AP-UNRECONCILED` and both figures in
  the payload. Demonstrated in `test_ap_documents.py` and in the PGlite harness.
* **A posted bill is history, twice over.** The service refuses the edit and the database refuses it
  with the service bypassed (`rls_ap_control` drops nothing to prove it — it edits through a raw
  connection). Re-posting is refused (`FIN-AP-DOCUMENT-INVALID`), the reference is immutable after
  posting, and there is no `DELETE` grant on `ap_document` or `ap_allocation`.
* **The parity proof is an oid, not a naming convention.** `rls_subledger_parity.test.mjs` reads
  `pg_trigger` for both sides and asserts each AR trigger and its AP counterpart resolve to the
  **same `pg_proc` oid**, that the side arrives as `TG_ARGV[0]` (decoded from the byte-valued
  `tgargs`), that the six E05 bodies no longer exist, and that the same five violations are refused
  on both sides with side-specific codes. Option B is therefore real, and a future divergence is a
  test failure rather than a code review.
* **The refactor did not move a single E05 assertion, or change an E05 test file.** All 41
  receivable assertions, all 22 negative controls and all 35 receivables integration tests pass
  unmodified — `git diff main -- backend/tests` contains no AR test change at all. The shared body
  raises `FIN-AR-*` on the AR trigger, so the codes are unchanged; the only visible difference is one
  message that lost the word "invoice" (`a line must post to a INCOME account`), because that body
  now serves both sides. A harness checks the code and the refusal, not the prose.
* **Withholding works end to end.** A 1150 bill paid with `withholding_amount = 150` settles the
  bill for the gross and posts `DR` control 1150 / `CR` bank 1000 / `CR` withholding payable 150;
  the withholding account is required (`VALIDATION_FAILED` from the service,
  `FIN-AP-ALLOCATION-INVALID` from the database) and withholding on a write-off is refused on both
  layers. No rate, no jurisdiction, no VDS certificate — see §6 AP-3.
* **A machine may draft a bill and may not post or pay it.** An AI actor gets `201` with `status:
  DRAFT` and `403 AUTH-AI-DENIED` on post, pay and control declaration; a human holding only
  `finance.ap.draft` is refused identically.
* **A foreign-currency bill is refused rather than translated** (`FIN-CURRENCY-MISMATCH`), and a
  bill for another tenant's supplier is refused before the row is written.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Full suite on PostgreSQL 16.2 | **501 passed, 0 failed** (359 unit + API + the 2 database-free integration tests, 142 more integration tests) |
| Database-free | **359 passed, 142 skipped** |
| Payables integration on PostgreSQL 16.2 as `app_rw` | **32 passed** |
| All integration suites | **144 passed** (23 core + 19 statements + 11 analytics + 17 notes + 35 receivables + 32 payables + 7 platform) |
| Payable arithmetic, database-free (`tests/unit/test_ap_maths.py`) | **21 passed** |
| Payables over HTTP (`tests/api/test_ap_authorisation.py`) | **13 passed** |
| Payables invariants on PGlite (`rls_ap.test.mjs`) | **35 assertions passed** |
| Payables negative controls (`rls_ap_control.test.mjs`) | **16 assertions passed, 4 controls** |
| Subledger parity (`rls_subledger_parity.test.mjs`) | **21 assertions passed** |
| Receivables, unchanged (`rls_ar` / `rls_ar_control`) | **41 / 22 assertions passed** |
| Accounting tests, verbatim (`pytest_accounting.txt`) | **271 passed** |
| Tenant isolation, unchanged (`rls_isolation.test.mjs`) | **45 assertions passed** (30 permissions, 18 human-only, both derived) |
| Migration chain on an empty database | **`0001 → 0008`**, three new tables RLS-enabled **and forced**, one policy each, no `DELETE` on `ap_document`/`ap_allocation`, six shared guard bodies with two triggers each |
| Downgrade guard | `alembic downgrade 0007` refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` |
| ruff / ruff format / mypy | clean, 78 files formatted, **41 modules** type-checked |
| Live API smoke | **87 routes**, 66 under `/api/v1/finance` |

Nothing failed at the end of the run. What failed **during** the build is in §8 — including five
harness failures that were all real, and one where the harness was passing for the wrong reason.

## 4. Defects and risks

| ID | Defect | Severity | Notes |
|---|---|---|---|
| D-44 | **No three-way matching and no purchase-order link.** A bill is typed in and paid; nothing checks it against an order or a goods receipt | **High — this is the epic's headline limitation** | The control that stops paying for goods that never arrived lives in procurement (`PRC-07`, `PRC-10`), which does not exist. Until it does, payables records obligations but does not control disbursement. The schema does not pretend otherwise: no `purchase_order_id` column was added |
| D-46 | **A debit note is folded into the credit note.** Supplier-side adjustment is `document_type = 'CREDIT_NOTE'` with a positive total, rather than a separate document type | Low | AP-5 answered "credit note as a new document"; a separate `DEBIT_NOTE` type would have meant two code paths with one behaviour. If an accountant needs the label, it is a value in a `CHECK` constraint, not a redesign |
| D-45 | **No supplier advances / unallocated payments.** Every payment must be applied to a bill | Medium | An advance payment — cash out before the invoice arrives — is refused rather than parked. `ap_allocation.document_id` is `NOT NULL` and the guard requires a posted target. Costed at ~0.5 week if AP-9 says yes |
| D-47 | **Supplier creation needs `finance.party.manage`, not `finance.ap.manage`** — a divergence from the AP-4 answer | Low (policy) | The party master is one table: splitting master data per side would let an AP-only user create a row the customer side could never use, and the fraud risk AP-4 named (the payer creating the supplier) is addressed by the *human-only* half of the answer, which holds. Recorded because it is a deviation, not because it is unsafe |
| D-48 | **Withholding is an amount, not a computation.** No VDS rate table, no certificate, no return | Medium (blocking for real VDS compliance) | AP-3 answered "yes" — the *leg* exists and balances. Whether 5%/7.5% is applied, and whether a challan is produced, is a statutory question (ADR-0013) no code can answer |
| D-49 | **No payment approval / maker-checker.** One human with `finance.ap.pay` can pay any bill, any amount | **High (control)** | AP-8 was left unanswered in the gate and is still unanswered. It needs `PLT-16` (workflow), which does not exist. This is a segregation-of-duties gap, not a bug, and it is the reason "payables implemented" must not be read as "payables controlled" |
| D-50 | **Settlement inside a closed period is permitted.** A payment dated in a closed period posts a journal — refused by the period lock — but a **supplier credit set-off** dated in a closed period inserts an allocation and posts nothing | Low | AP-7 was left unanswered. Parity with D-40, and worse for payables: a payable's open balance for a closed period changes after the period is signed |
| D-40 | Subledger-only moves are not period-controlled (E05, **still open**) | Low | Unchanged; now true on both sides |
| D-42 | Changing the control account is refused once documents exist (E05, **still open**) | Low (operational) | A supplier control account that has bills cannot be moved; there is still no migration procedure |
| D-31 | Deactivating an account with history removes it from the statements (E04, **still open**) | High | Now affects both control accounts |
| D-17 | The chart, mappings, cash-flow categories and note list are **unvalidated by an accountant** — **still open, blocking** | High | Payables lands on the same unvalidated mapping layer |
| D-22 | Single currency | Medium | Enforced twice for bills (service + database) |

## 5. What remains

1. **Owner decisions** — AP-7 and AP-8 are still open (they were open in the gate and are recorded
   above as D-49 and D-50 rather than defaulted), plus the standing AR-1 tax question.
2. **Three-way matching** (D-44) — needs `PRC-07` goods receipt and `PRC-10` invoice matching, i.e.
   procurement, not finance.
3. **Payment runs**: no payment proposal, no batch, no remittance advice, no bank-file export. Each
   payment is one allocation with one journal.
4. **Supplier advances** (D-45) if AP-9 says yes.
5. **`PLT-16` workflow**, without which AP-8 cannot be answered.
6. **0 of 187 modules `PRODUCTION_READY`.** E06 does not change that number and nothing here claims
   otherwise.

## 6. Decisions needing approval

| # | Decision | What E06 did in the meantime |
|---|---|---|
| AP-1 | The mechanism: mirror, one invariant with two tables, or full generalisation | **Answered B** and built: two sets of tables, six shared trigger bodies, proven by oid parity |
| AP-2 | Duplicate bill detection | Built as recommended: partial unique index on posted bills **plus** `GET /ap/duplicates` plus a pre-post check. A draft may share a reference; a posted bill may not |
| AP-3 | Withholding tax on payment | Built: optional `withholding_amount` + account on a `PAYMENT`, gross settlement, no rate table (D-48). **A rate table and a VDS certificate are still a decision** |
| AP-4 | Who may create a supplier | Human-only, but through `finance.party.manage` rather than a new `finance.ap.manage` grant — see D-47 |
| AP-5 | Correction policy: credit note or reversal | Supplier credit note as a new document, set off by allocation, posting nothing |
| AP-6 | Supplier reference required? | Required on a posted bill (`FIN-AP-DOCUMENT-INVALID` when absent), optional on a draft |
| **AP-7** | **Settlement inside a closed period: refuse, or allow with an audited override?** | **Not decided → D-50.** A set-off in a closed period is permitted today because it posts nothing |
| **AP-8** | **Payment approval: one human, or maker-checker above a threshold?** | **Not decided → D-49.** Any one human with `finance.ap.pay` can pay. Needs `PLT-16` |
| AP-9 | Supplier advances | Not built → D-45. Every payment must name a posted bill |

Still outstanding from earlier epics: AR-1 (tax on invoices — **blocking**), AR-2…AR-6, the required
note/disclosure list (D-17), the fiscal year start, the period re-open policy, and localisation
validation.

## 7. Cost and effort

| Slice | Estimated (plan §11) | Actual |
|---|---|---|
| Refactor: `0008`, parameterised guards, `subledger.py`, E05 suites green unmodified | 0.75 week | 0.9 week (the trigger-signature constraint in §8 cost most of it) |
| AP tables, documents, posting, allocations, guards | 1 week | 1 week |
| Duplicate detection, withholding leg, aging, reconciliation | 0.5 week | 0.5 week |
| Evidence (3 PGlite harnesses, integration, migration), docs, review record | 0.75 week | 0.85 week |
| **Total** | **3 weeks ≈ $18k** | **≈ 3.25 weeks ≈ $19.5k** |

Programme total remains **≈ $580k / 14 months** for v1.0. The overrun is one long debugging
afternoon: PostgreSQL will not accept declared arguments on a `RETURNS trigger` function, so the side
had to travel through `EXECUTE FUNCTION fn('AP')` and `TG_ARGV[0]`, and the shared body had to stop
naming columns that only one side's table has.

## 8. What was wrong on the way here

Recorded because the alternative is a marketing document:

1. **`RETURNS trigger` functions cannot take declared arguments.** The first attempt was
   `assert_subledger_document_postable(p_side text)`, which PostgreSQL rejects outright. The side now
   arrives as `TG_ARGV[0]` from `EXECUTE FUNCTION …('AP')`.
2. **A shared body cannot name a column only one side's table has, even in a branch never taken** —
   PostgreSQL resolves the whole function at creation. The supplier-reference check reads
   `to_jsonb(NEW) ->> 'supplier_reference'` instead.
3. **The supplier-reference immutability check was unreachable.** It was placed *after* the
   `OLD.status = 'POSTED'` "nothing else changed → RETURN NEW" early exit, so changing a posted
   bill's reference was silently accepted. The harness caught it on the first run
   (`rls_ap` failure 1 of 5); the check now sits above that branch.
4. **Five `rls_ap` failures on the first run, all real or all the test's fault** — a posted reference
   change accepted; posting without a reference accepted; a draft inserted with `status = 'POSTED'`
   refused earlier than the assertion meant to test; a cross-tenant insert refused by
   `FIN-PARTY-UNKNOWN` rather than RLS (the marker was wrong); and subledger ≠ ledger because
   placeholder journals created inside a savepoint survived the rollback.
5. **`tgargs` is not a string.** PGlite returns it as an object of byte values, so the parity
   harness's first `=== 'AP'` comparison failed six times; a `String.fromCharCode` decoder fixed it.
   The parity assertion is still checking the real mechanism — it now just decodes it properly.
6. **The negative controls were wrong three times, in the same direction.** The baseline was wrong,
   not the guard: over-allocation does **not** break reconciliation (both sides record the same
   overshoot and agree — the overshoot itself is what must be refused); restating a document must
   also set `open_amount` for the drift check to catch it; and the dropped-`apply` drift is
   `subledger = ledger − 250`, not equality. Each was corrected by measuring instead of assuming.
7. **`set role app_rw` without `app.tenant_id` makes every fixture row invisible**, so the first
   run of `rls_ap_control` crashed destructuring `undefined`. The negative controls now run as the
   owner: the guards are the subject there, not RLS.
8. **A test name lied.** `test_an_unreconciled_aging_report_is_a_409_not_a_warning` asserted `422`,
   because `FIN-AP-UNRECONCILED` was mapped to `422` (a report that cannot be produced, not a
   conflict). The name was wrong and was fixed; the code was right.

## 9. Evidence index

| File | What it shows |
|---|---|
| `evidence/finance/ap_invariants.txt` | 35 assertions: RLS and grants on three tables, no-context emptiness, negative open amount, subledger = ledger, every bill/payment/credit-note guard, aging |
| `evidence/finance/ap_negative_controls.txt` | 16 assertions across 4 controls A–D: drop one guard in a transaction, show the forbidden state, roll back, show the refusal return |
| `evidence/finance/subledger_parity.txt` | 21 assertions: same `pg_proc` oid on both sides, side via `TG_ARGV[0]`, the six E05 bodies gone, the same five violations refused with side-specific codes |
| `evidence/finance/integration_ap_documents.txt` | 32 integration tests on native PostgreSQL 16.2 as `app_rw` |
| `evidence/finance/migration_0008.txt` | `0001 → 0008` on an empty database, RLS forced, grants, the 9 trigger rows, the constraint list, and the downgrade refusal |
| `evidence/finance/ar_invariants.txt`, `ar_negative_controls.txt` | Unchanged 41 / 22 — the regression gate for the refactor |
| `evidence/finance/pytest_accounting.txt` | 271 accounting tests, verbatim |
| `evidence/platform/rls_isolation.txt` | 45 assertions, derived permission counts (30 / 18) |
| `evidence/platform/api_smoke.txt` | 87 routes, 66 of them finance |

## 10. Closing note on honesty

E06 answers the question E05 left open — *should the second side be a copy?* — with the only answer
this codebase could afford: no copy, one invariant, two tables, and a test that fails if the two
implementations ever drift apart. That is a real engineering result and it is proven, not asserted.

What it does **not** do is control money leaving the business. A payables ledger without
three-way matching (D-44), without payment approval (D-49) and without a statutory withholding rate
(D-48) is an accurate record of what a company owes. It is not a defence against paying too much, or
paying twice, or paying a supplier somebody invented this morning. Those three sentences belong at
the top of any statement that payables is "done", and they belong to you to decide as AP-7, AP-8 and
AP-9.
