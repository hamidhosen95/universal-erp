# EPIC E22 — The aging report at a date

**Delivered 18 November 2026.** Gate: `EPIC_E22_AGING_AS_AT_DATE_PLAN.md` (status: delivered). Decision record:
**ADR-0031** (extends ADR-0004, ADR-0017, ADR-0019). Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md` §28.
Evidence: `evidence/finance/integration_aging_at_a_date.txt`, `evidence/finance/aging_before_e22.txt`.

## What the epic is

The aging report has always taken a date. Until now it used that date for one thing — measuring `due_date`
against it — and then summed **today's** open amounts and refused on **today's** reconciliation. The result was
a month-end report that could only be issued if nothing had moved since month end, and that printed the present
under January's date when it was. **D-83**, open since E05, plus its second half in the close checklist.

## D-83 — the report that answered a different question

```python
def aging_report(tenant_id, as_of):          # as_of = 30 November
    check = reconciliation(tenant_id)        # ← today's open items against today's ledger
    assert_reconciled(check, ...)            # ← withholds the report whenever anything moved since
    items = _open_items(session, tenant_id)  # ← today's open amounts, aged by November's edges
```

Measured, not reasoned about: the seven integration tests of this epic were run against `9637b66` (the commit
before the build) and **six of them fail there** — `evidence/finance/aging_before_e22.txt`. On a book whose
November ended at 8,000 receivable and which had December business in it:

| Question | Before E22 | After |
|---|---|---|
| aging as at 30 November | **6,000** — December's figure wearing November's date | **8,000** |
| payables aging as at 30 November | **2,000** | **3,000** |
| `AR_RECONCILED` at the November close | **PASSED**, detail *"ledger 6,000 against a subledger of 6,000"* | PASSED, detail **8,000** |
| aging as at 30 November after a December posting | **withheld** (`FIN-AR-UNRECONCILED`, difference −400) | printed; December's own report is the one that refuses |
| `reconciliation(as_of=…)` | `TypeError` — the argument did not exist | the date is the report |

The close is the worse half. It did not fail; it reconciled the present and called it the month, and no column
in the checklist said which day it had answered about. The GR/IR step one line above had reconciled
`as_of=period.ends_on` since E09-6 — the asymmetry had a precedent sitting next to it.

## The fix

| Where | Change |
|---|---|
| `ar.py`, `ap.py` — `_allocated_by(as_of)` | the amount allocated to a document **on or before** the date: allocations against it (`document_id`) **and**, for a credit note, the allocations that spend it (`source_document_id`), which is exactly what `fin.apply_subledger_allocation` recomputes from |
| `ar.py`, `ap.py` — `_open_items(..., as_of=)` | `sign × (total − allocated by then)` for documents dated on or before the date; the sign is `open_amount_at_posting`'s (`CASE` per side), so a payable stays negative and a supplier credit positive |
| `ar.py`, `ap.py` — `reconciliation(..., as_of=)`, `reconcile_in_session(..., as_of=)` | both sides from **one** date: the documents' `document_date`, the allocations' `allocated_on`, the ledger's `entry_date`; the open count uses the same dated predicate |
| `ar.py`, `ap.py` — `aging_report` | always passes its own date to both halves |
| `reporting.run_close` | the `AR_RECONCILED` step reconciles `as_of=period.ends_on`, matching GR/IR (the payables step that did not exist was filed as D-90 and is delivered by **E23**) |
| `finance/api.py` | `?as_of=YYYY-MM-DD` on `/ar/reconciliation` and `/ap/reconciliation`; no parameter keeps the whole book |

No schema, no migration, no new route, no new permission, no new error code.

## The proof

`backend/tests/integration/test_aging_as_at_date.py` — **7 tests** against PostgreSQL 16.2 on one book, with
December business done before November is asked about:

| Test | Asserts |
|---|---|
| `test_the_receivable_as_it_stood_on_three_dates` | 10,000 on 27 November, 8,000 on 30 November, 6,000 on 31 December — each reconciled against a plain-SQL read of `1200` at that date; the December credit note is not in the November document count |
| `test_a_december_receipt_does_not_move_novembers_aging` | November prints 8,000 and every bucket current; December prints 6,000, aged from December's date |
| `test_november_closes_although_december_has_already_happened` | `AR_RECONCILED` **PASSED** carrying **8,000**, while the whole book is 6,000; the period closes |
| `test_the_whole_book_is_still_the_whole_book` | `as_of=None` is unchanged: 6,000, 3 documents, 2 open (this test passes on `9637b66` too, deliberately) |
| `test_the_report_refuses_at_the_date_it_was_asked_about` | a 3 December manual posting is invisible to November and still refused by December with `FIN-AR-UNRECONCILED` |
| `test_the_payable_as_it_stood_on_two_dates` | −3,000 at 30 November and −2,000 at 31 December, both reconciled in **ledger sign** |
| `test_a_december_payment_does_not_move_novembers_payable_aging` | 3,000 printed positive at 30 November, 2,000 at 31 December |

`backend/tests/unit/test_aging_as_of_maths.py` — **5 tests** on the algebra and its signs (the dated identity,
the credit-note sign, the payable side, `DEBIT_TYPES`, and that the bucket follows the report date).
`backend/tests/api/test_aging_as_of_route.py` — **3 tests** on the route contract: the parameter reaches both
services, no parameter is still `None`, a malformed date is `422` before any service is asked.

Raw output: `evidence/finance/integration_aging_at_a_date.txt` (from `tools/run_pg_integration_checks.sh`,
whose stage is new in this epic) and `evidence/finance/aging_before_e22.txt` (the same seven tests run on the
pre-fix commit).

## What was learned, and one defect filed

**A sign error is a reconciliation error.** The payables side first came out at **+3,000** against a ledger of
**−3,000**: the dated formula had been written as `total − allocated` on both sides, which is right for a
receivable and wrong for a payable by exactly its own sign. It was caught by the existing AP suite on the first
run and then pinned on paper (`tests/unit/test_aging_as_of_maths.py`). The fix is not a negation at the
comparison — it is the sign `open_amount_at_posting` already gives each document type.

**A credit note is two documents in one.** `fin.apply_subledger_allocation` reduces the *source* credit note's
open amount through `source_document_id`, and the first dated query only summed `document_id` — so November
reconciled at 9,000 against a ledger of 10,000. The dated derivation now mirrors the trigger exactly, rather
than approximating it.

**D-90 — filed, not patched: the close reconciles receivables and not payables.** The checklist has
`GRIR_RECONCILED` and `AR_RECONCILED`; there is no payables step at all, so a month can close with `2000` out
of step with `fin.ap_document`. The payables *report* is dated exactly as the receivable one is, and
`ap.reconciliation(as_of=…)` exists — but adding a step to the checklist is a product decision about the close
(step order, blocking, the tests that assert the exact list), not part of D-83. Reported here with its
evidence; the next epic that touches the close should decide it.

## Not in scope, named

Restating a closed period's aging from a snapshot table (the product recomputes, and now recomputes correctly);
aging by transaction date as a configurable policy (AR ages by due date, ADR-0017, unchanged); provision for
doubtful debts and any expected-credit-loss model.
