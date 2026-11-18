# EPIC E23 — What the close does not see

**Delivered 18 November 2026.** Gate: `EPIC_E23_CLOSE_BLIND_SPOTS_PLAN.md` (status: delivered). Decision record:
**ADR-0032** (extending ADR-0019, ADR-0023, ADR-0031). Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md` §29.
Evidence: `evidence/finance/integration_close_both_sides.txt`, `evidence/finance/close_before_e23.txt`.

## What the epic is

The close checklist has grown one step at a time — GR/IR (E09), receivables (E14), the period's result (E17) — and
each time it grew because somebody walked a real month and found a question it did not ask. E23 asked the question
about the **checklist itself**: what is in this month that the list does not look at? Two answers, and both were
invisible to every existing test because nothing called them.

## D-90 — payables were never reconciled

`AR_RECONCILED` compared `fin.ar_document` with `1200`. Nothing compared `fin.ap_document` with `2000`, so a month
could close with the payables ledger disagreeing with its own subledger by any amount.

The interesting part is *why* it had never been added: **structural, not editorial.** `ap.reconciliation` opened
its own session, so it could not be called from inside the close's transaction. Receivables has had
`reconcile_in_session` since E05 — which is exactly why the close could reach one side and not the other. An
asymmetry in the shape of the code had become an asymmetry in the control, and no test noticed because no test
could call the missing thing.

E22 had just dated the receivable step (`as_of=period.ends_on`). The payables side had no step to date.

## D-91 — the document nobody finished

`NO_DRAFT_ENTRIES` counted `fin.journal_entry` rows in `DRAFT`. A draft *invoice* or *bill* is not an entry yet: it
carries the date it will post on, has no journal, and was never counted. The month closed over it — and after the
lock it can never post on its own date (`FIN-PERIOD-CLOSED`). Somebody finds it later, redates it, and explains.

## The fix

| Where | Change |
|---|---|
| `reporting.CLOSE_STEPS` | `AP_RECONCILED` added as the eighth step, immediately after `AR_RECONCILED` |
| `reporting.subledger_step` + `SUBLEDGER_STEPS` | **one** implementation for both sides: declared or skipped, reconciled at `period.ends_on`, one sentence shape; the two steps now differ by three names and nothing else |
| `ap.reconcile_in_session` | extracted from `ap.reconciliation`, which now delegates — without it the payables side is unreachable from any checklist (this is the *reason* D-90 existed) |
| `ap.control_declared` | one implementation, asked with the other party type |
| `reporting._draft_documents_in_session`, `draft_summary` | `NO_DRAFT_ENTRIES` counts draft invoices and bills dated in the period, names up to 20 of them within a 380-character budget, and fails on either count; a month with only draft entries prints exactly what it printed before |
| three existing walks | `test_o2c_flow.py`, `test_p2p_flow.py`, `test_statements_and_close.py` — the exact step-list assertions **corrected**, not weakened |

No schema, no migration, no new route, no new permission, no new error code.

## The proof

`backend/tests/integration/test_close_both_sides_and_drafts.py` — **11 tests** against PostgreSQL 16.2 on a tenant
that sells and buys (5,000 billed, 2,000 paid → payable 3,000):

| Test | Asserts |
|---|---|
| `test_a_month_with_payables_reconciles_them` | `AP_RECONCILED` PASSED: `subledger of -3000`, `difference 0`, `1 open document(s)`; and the other steps are what they should be — AR PASSED, GR/IR SKIPPED |
| `test_a_payables_disagreement_blocks_the_lock` | a manual credit of 9 to `2000` → step FAILED (`ledger -3009` against `-3000`, difference 9), run FAILED with `AP_RECONCILED:` as its code, period still `OPEN`, receivables untouched |
| `test_a_tenant_that_owes_nobody_is_not_failed_for_it` | no declared payable control → SKIPPED with its reason, and the close still closes |
| `test_the_payables_step_reconciles_the_month_not_the_present` | a December payment leaves November at −3,000 while the whole book is −2,000 (E22's rule, on the side that had no step) |
| `test_a_draft_bill_in_the_month_blocks_the_close` | FAILED, naming `BILL-DRAFT (bill)`, period `OPEN` |
| `test_posting_the_draft_lets_the_month_close` | the same close passes once the bill is posted, and the payables step now sees the 800 |
| `test_a_draft_invoice_blocks_it_too` | the same on the receivable side |
| `test_both_kinds_are_counted_together_and_named` | one draft entry + two draft documents, both named |
| `test_a_draft_outside_the_month_does_not_block` | a draft dated in December leaves November clean |
| `test_the_checklist_is_eight_steps_and_says_so` | eight steps, payables immediately after receivables |
| `test_a_draft_cannot_be_posted_into_a_closed_month` | why the step blocks: the alternative is a document that can never post |

`backend/tests/unit/test_close_steps.py` — **9 tests** on the checklist's own arithmetic: the eight steps in order,
the two sides described once, the skip vocabulary, and the draft summary's wording, truncation and character
bound.

Measured against `7b0a909`: **9 of the 11 fail** (`evidence/finance/close_before_e23.txt`). The two that pass are
"a draft outside the month does not block" and "a draft cannot be posted into a closed month" — both true before
this epic, and both kept so that the fix cannot regress them.

**1059 tests** pass on PostgreSQL 16.2 (was 1039), **629** without a database (was 620), both gate scripts PASS.

## What was learned

**A blank in a table is not a blank in the product.** Nothing failed for nine epics because the *call was absent*,
not because the call was wrong. The tell was visible all along: `ar.reconcile_in_session` existed and
`ap.reconcile_in_session` did not, and the checklist had exactly the steps the API allowed it to have.

**A test that writes long names finds a real bound.** The draft summary's first implementation showed twenty names
regardless of length: with `DOCUMENT-NUMBER-000`-style numbers that is 688 characters against a 500-character
column, cut mid-name. Counting was not enough; the budget is now characters, and the test that found it is the one
that keeps it.

**A step's code is an interface.** `NO_DRAFT_ENTRIES` kept its code and its sentence for the case it already
handled, and grew a second count. Renaming it to something more accurate would have been tidier and would have
broken every consumer that switches on the code.

## Open, and not touched here

**D-60** (an accrual that will never reverse is reported, never written off — a decision about who may write off),
**D-61** (receipts taken before a declaration are never accrued), **D-73** (`MEMBER` holds no `platform.job.read`),
D-66's `/health/scheduler` half, email transport unproven — and **E07-8 / `ORG-01`** (multi-company, carrying
D-62), which needs an owner decision rather than more code.

Named limit of this epic (ADR-0032 §6): a draft keyed **after** the close is outside the checklist's knowledge —
a checklist reports the month as it stands at the moment it is taken.
