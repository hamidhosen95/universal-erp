# ADR-0031 — A report at a date: open items as they stood, reconciled at that date

**Status:** accepted (epic E22). **Extends:** ADR-0004 (the immutable ledger), ADR-0017 (aging by due date),
ADR-0019 (the close checklist reconciles its sections at the period end). **Amends:** nothing.
**Supersedes:** nothing.

## Context

The aging report has always taken a date. Until now it used it for one thing only — measuring `due_date`
against it — and then summed **today's** open amounts:

```python
def aging_report(tenant_id, as_of):          # as_of = 31 January
    check = reconciliation(tenant_id)        # ← compares today's open items with today's ledger
    assert_reconciled(check, ...)            # ← withholds the report if anything moved since
    items = _open_items(session, tenant_id)  # ← today's open amounts, aged by January's edges
```

An invoice for 1,000 issued on 5 January and paid on 10 March printed **0** in the aging "as at 31 January".
A month-end report issued in mid-March was a report of today wearing January's date, and no column in it said
so. Worse, the report *refused* precisely when it was needed: because the check compared today's figures, any
receipt, credit note or new document after the report date made the two sides disagree at that instant, and
the report was withheld with `FIN-AR-UNRECONCILED`. The one date at which it always reconciled was the instant
nothing had happened yet.

The close inherited the same shape, and the shape was worse than a refusal: `AR_RECONCILED` reconciled *now*,
so the step **passed** while naming the present instead of the month. In the proof book below, November closed
with `AR_RECONCILED PASSED` saying *"ledger 6,000 against a subledger of 6,000"* for a month that ended at
8,000 — two months' business in one figure, and nothing in the checklist saying so. The `GRIR_RECONCILED` step
one line above had reconciled `as_of=period.ends_on` since E09-6: the asymmetry was not a design, it was an
oversight with a precedent sitting next to it. That is **D-83**, open since E05.

The failure was measured before the fix, not reasoned about: the seven integration tests of E22 were run
against `9637b66` and six of them fail there — raw output in `evidence/finance/aging_before_e22.txt`. The
seventh (`as_of=None` is still the whole book) passes on both, which is the point of it.

Nothing needed to be stored. `fin.ar_allocation.allocated_on` and `fin.ap_allocation.allocated_on` are dates —
the accounting date of the settlement, not the moment the row was typed — and the ledger knows its own
`entry_date`. The product already recomputes every figure from those two facts; the report simply was not
asking them about a date.

## Decision

**1. An open amount at a date is `total − allocated by then`, in ledger sign.**
For a document with `document_date <= as_of` and `status = 'POSTED'`, the open amount at `as_of` is its
`total_amount` minus the allocations recorded **on or before** `as_of`, signed the way
`open_amount_at_posting` signs it: a receivable opens positive, a credit note negative; a payable opens
negative, a supplier credit positive. Two allocation relationships count, because
`fin.apply_subledger_allocation` uses two: allocations against the document (`document_id`) and, for a credit
note, the allocations that spend it (`source_document_id`).

**2. The ledger side uses the same date, and the statements' own rule.** Posted lines whose entry is dated on
or before `as_of`. A receivable is never compared with a ledger from a different day.

**3. One date, both sides.** `reconcile_in_session(..., as_of=…)` builds both predicates from one argument, and
`aging_report` always passes its own date. The two halves of a reconciliation cannot describe different days.

**4. `as_of=None` keeps its old meaning: the whole book.** Every existing caller — `/ar/reconciliation` with no
parameter, a caller asking about "now" — behaves exactly as before. The two reconciliation routes gain an
optional `as_of` query parameter; there is no new route, no new permission and no new error code.

**5. The close reconciles the period it is closing.** `AR_RECONCILED` passes `as_of=period.ends_on`, so a
February receipt no longer decides whether January closes.

**6. The sign is the subledger's, not the report's.** The SQL re-states `open_amount_at_posting` per side
rather than negating one side to make the comparison pass. A reconciliation that passes with one side negated
passes with both sides wrong.

## Consequences

* **Positive.** A month-end aging issued weeks later is right, and says on its face which day it is about
  (`AgingReportOut.as_of`). A period can be closed after business in the following period — the normal way
  books are kept — and the checklist reconciles the month it names, with the month's figure in its detail.
* **Positive.** The report refuses where it should: a manual posting to the control account in December is
  invisible to November's aging and still refused by December's.
* **Cost accepted.** The dated query runs a correlated subquery per document instead of summing a maintained
  column. On a book of the size this product serves (thousands of documents) it is a scan of the allocation
  table by `document_id`, indexed; no caching is introduced, because a cached "open at a date" is a second
  truth to keep.
* **Cost accepted.** Two definitions of an open amount now exist — the maintained column (`open_amount`, read
  when no date is given) and the dated derivation. They are proved equal at the last allocation by
  `tests/unit/test_aging_as_of_maths.py`, and the integration suite reconciles both sides at three dates.
* **Known gap, reported and not patched (D-90).** The close checklist reconciles receivables but has no
  payables step at all, so a month can close with `2000` out of step with `fin.ap_document`. Adding a step is a
  product decision about the checklist, not part of this correction; the payables *report* is dated exactly as
  the receivable one is.
* **Risk.** `allocated_on` is a date, not an instant; two allocations on one day are indistinguishable in
  order, which is right — a report is about days.

## Alternatives

* **Snapshot the open items at each close.** Rejected: a second copy of the truth, which is exactly the failure
  this product's schema is built to avoid, and it would answer only for closed periods.
* **Keep "now" and document it.** Rejected: the report's own `as_of` argument then lies, and the close cannot
  reconcile a month before its close.
* **Filter only the allocations, not the documents or the ledger.** Rejected by arithmetic: an invoice dated
  after the report date may still have been paid before it, and the control account would then hold a credit
  the report cannot explain.
* **Negate one side to make the comparison pass.** Rejected: that is how a reconciliation passes while the sign
  convention is broken — the exact mistake this build made once and caught on the payables side.
