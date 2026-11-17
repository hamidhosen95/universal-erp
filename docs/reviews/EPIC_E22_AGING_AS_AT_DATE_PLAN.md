# EPIC E22 — The aging report at a date: open items as they stood, reconciled at that date

**Status: delivered.** Built as written, with two corrections recorded here rather than quietly applied — see
§1.3 and §7. Delivery record: `docs/reviews/EPIC_E22.md`. Evidence:
`evidence/finance/integration_aging_at_a_date.txt`, `evidence/finance/aging_before_e22.txt`.

**What this epic is.** The aging report takes a date and then ignores it in three places. It ages **today's**
open items by a date that may be months in the past, and it refuses to print unless the subledger and the
ledger agree **today** — so a month-end aging can only be issued if nothing has moved since month end, which
is to say almost never. That is **D-83**, open since E05, and it is the last of the reporting surfaces still
answering a question it was not asked.

## 1. The finding

```python
def aging_report(tenant_id, as_of):            # as_of = 31 January
    check = reconciliation(tenant_id)          # ← compares today's open items with today's ledger
    assert_reconciled(...)                     # ← refuses if anything has moved since
    items = _open_items(session, tenant_id)    # ← today's open amounts, aged by January's edges
```

Three consequences, in order of how much they cost:

1. **The report is not as at its own date.** An invoice for 1,000 issued on 5 January and paid on 10 March
   reads **0** in the aging "as at 31 January". A month-end aging issued in mid-March is silently wrong — it
   is a report of today wearing January's date.
2. **It refuses whenever it is needed.** Because the check compares today's figures, any receipt, credit note
   or new invoice after the report date makes the two sides disagree at *that* moment and the report is
   withheld with `FIN-AR-UNRECONCILED`. The one date at which the report always reconciles is the instant
   nothing has happened yet.
3. **The close inherits it, silently.** The close checklist's `AR_RECONCILED` step reconciles "now", so it
   cannot fail for this reason — it passes, and names the present for the month. *(Written first as "closing
   January on 3 February fails"; the measured behaviour is worse and is recorded in §7.1.)* The GR/IR step *one
   line above it* has reconciled `as_of=period.ends_on` since E09-6: the asymmetry is not a design, it is an
   oversight with a precedent sitting next to it.

The data to answer the question properly is already stored: `fin.ar_allocation.allocated_on` is a date, and
the ledger knows its own `entry_date`. Nothing needs to be added — only asked.

## 2. The fix

**Open items as they stood.** A document's open amount at a date is its total minus what was allocated to it
*on or before* that date, for documents dated on or before it:

```sql
d.total_amount - COALESCE(
    (SELECT sum(a.amount) FROM fin.ar_allocation a
      WHERE a.document_id = d.id AND a.allocated_on <= :as_of), 0)
```

**The ledger at the same date.** The control account's balance from posted lines whose entry is dated on or
before `:as_of` — the same rule the statements use (`_load_movements(end=as_of)`).

**One date on both sides.** `reconcile_in_session` gains `as_of`, and the aging report passes its own date to
it, so the report can never again be about two different days.

**The close reconciles the period, not the present.** The `AR_RECONCILED` step passes
`as_of=period.ends_on`, which is what the GR/IR step has done since E09-6. There is no `AP_RECONCILED` step to
change (§7.2).

**Backwards compatible where it must be.** `as_of=None` keeps its old meaning — the whole book — for the
`/reconciliation` route and for any caller that asks about "now". The route gains an optional `as_of` query
parameter; no new route, no new permission, no new error code.

## 3. What the proof must show

| Property | How it is asserted |
|---|---|
| the report shows what was open at its date | an invoice dated 5 January, paid 10 March, reads **1,000** in the aging as at 31 January and **0** in the aging as at 31 December (before it existed) |
| the report issues after the fact | the same January aging, issued after a March receipt, returns 200 with the item open — where it used to be withheld |
| both sides use the same date | the January aging's own reconciliation ties at 31 January: subledger 1,000 = control account 1,000 at that date, while the all-time reconciliation shows 0 |
| a backdated receipt is reflected | a receipt dated 20 January removes the item from the January aging and moves the control balance at 31 January |
| the close reconciles the month | January is closed on a book that has a February receipt, and the `AR_RECONCILED` step reports PASSED |
| the payables side is symmetric | the same four properties for `ap` |
| the old behaviour is kept where it is right | `/reconciliation` with no `as_of` still reports the whole book, and the current-day aging is unchanged |

## 4. Where the proof lives

- `backend/tests/integration/test_aging_as_at_date.py` — the table above, AR and AP, against PostgreSQL 16.2.
- `backend/tests/unit/test_aging_as_of_maths.py` — the as-of arithmetic with no database (the dated identity,
  the credit-note sign, the payable side).
- `backend/tests/api/test_aging_as_of_route.py` — the parameter reaches both services; no parameter is unchanged.
- `evidence/finance/integration_aging_at_a_date.txt` — raw output from `tools/run_pg_integration_checks.sh`.
- `evidence/finance/aging_before_e22.txt` — the same tests on the pre-fix commit, six of seven failing.
- `docs/reviews/EPIC_E22.md`, ADR-0031, `ACCOUNTING_ENGINE.md` §28.

*(The file names were carried as `test_aging_at_a_date.py` / `test_aging_maths.py` when this gate was written;
they were built as above, so the raw output and the docs match the code.)

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E22-1** | Which allocations count at a date | Those **allocated on or before** it (`fin.ar_allocation.allocated_on`, `fin.ap_allocation.allocated_on`), which is the accounting date of the receipt, not when the row was typed. |
| **E22-2** | Which documents exist at a date | Those with `document_date <= as_of` and `status='POSTED'`. A document dated after the report date did not exist. |
| **E22-3** | Which ledger lines count | Posted lines whose entry is dated on or before `as_of` — the statements' own rule. |
| **E22-4** | One date, both sides | `reconcile_in_session(..., as_of=…)`; the aging report always passes its own date. |
| **E22-5** | The default | `as_of=None` means the whole book (today's behaviour), so no existing caller changes meaning. The aging report always supplies a date. |
| **E22-6** | The close | `AR_RECONCILED` reconciles at `period.ends_on`, matching the GR/IR step. *(The checklist has no payables step: D-90, §7.2.)* |
| **E22-7** | Scope | No schema, no migration, no new route, no new error code, no new permission. One optional query parameter on two existing routes. |

## 6. Non-goals, named

Restating a *closed* period's aging from a snapshot table (the product recomputes from the ledger, and now
recomputes correctly). Aging by *transaction* date versus *due* date as a configurable policy (AR ages by due
date, ADR-0017, and that does not move here). Provision for doubtful debts, and any expected-credit-loss
model — a different epic with a different owner.

## 7. Corrections made while building

**7.1 The close did not fail — it passed with the wrong figure.** §1.3 was written from reading the code and
said a February receipt would make January's close *fail*. Measured on `9637b66`, the step **passes** and
reports the whole book (`ledger 6,000 against a subledger of 6,000` for a month ending at 8,000). The refusal
was real, but it was in the aging report (a December posting withheld the November report with
`FIN-AR-UNRECONCILED`). Both halves are fixed; the delivery record states the measured behaviour, and the proof
is the pre-fix run in `evidence/finance/aging_before_e22.txt`.

**7.2 There is no payables step in the close.** E22-6 named an `AP_RECONCILED` step that does not exist. The
checklist reconciles GR/IR and receivables only, so a month can close with `2000` out of step with
`fin.ap_document`. Filed as **D-90** and reported — not patched inside a test or smuggled into this epic, since
adding a step is a decision about the checklist itself.

**7.3 A credit note is two allocation relationships.** The dated derivation must count the allocations that
*spend* a credit note (`source_document_id`), as `fin.apply_subledger_allocation` does, or the subledger reads
low by the credit applied after the report date. Found by the second failing test, not by review.
