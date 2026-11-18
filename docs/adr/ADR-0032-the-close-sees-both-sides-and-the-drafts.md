# ADR-0032 — The close sees both sides, and the drafts as well as the entries

**Status:** accepted (epic E23). **Extends:** ADR-0019 (the close checklist and its three answers),
ADR-0023 (receivables joined the checklist), ADR-0031 (a report is about the day it names).
**Amends:** nothing. **Supersedes:** nothing.

## Context

The close checklist grew one step at a time, each time because somebody walked a real month and found a
question it did not ask: GR/IR (E09), receivables (E14), the period's result (E17). E23 asked the question
about the checklist itself — *what is in this month that the list does not look at?* — and found two things.

**Payables were not reconciled at all (D-90).** `AR_RECONCILED` compared `fin.ar_document` with `1200` and said
nothing about `fin.ap_document` and `2000`. A month could close with the two sides of the payables ledger
disagreeing by any amount, and the checklist was silent. The reason it had never been added was **structural
rather than editorial**: `ap.reconciliation` opened its own session, so it could not be called from inside the
close's transaction. Receivables has had `reconcile_in_session` since E05 — which is exactly why the close could
reach one side and not the other. An asymmetry in the *shape of the code* had become an asymmetry in the
checklist, and nothing failed because nothing called it.

**A draft document in the month was invisible (D-91).** `NO_DRAFT_ENTRIES` counted `fin.journal_entry` rows in
`DRAFT`. A draft invoice or bill is not an entry yet — it has no journal — so it was never counted, the month
closed over it, and after the lock it could never be posted on its own date (`FIN-PERIOD-CLOSED`). Somebody had
to discover it later and redate it. The step's name promises "no draft entries"; the question a reviewer is
actually asking is "is anything in this month unfinished?".

## Decision

**1. One rule, both sides, described once.** The two subledger steps are produced by a single helper
(`reporting.subledger_step`) parameterised by side through one table (`SUBLEDGER_STEPS`): the party type, the
label and the plural. The steps differ by three names and nothing else. A third subledger is one more entry in
the table; a change to the wording or the date reaches both.

**2. `AP_RECONCILED` is the eighth step**, immediately after `AR_RECONCILED`, and it reconciles
`fin.ap_document` against the declared payable control account **at `period.ends_on`** — E22's rule for the
receivable step, and E09-6's for the accrual step before it.

**3. Skip, never pass, when nothing is declared.** A tenant that has declared no payable control account gets
`SKIPPED` with its reason ("no payable control account is declared; payables are not reconciled"). This is
ADR-0019's three answers, on the side that had none.

**4. `ap.reconcile_in_session` exists.** The check was extracted from `ap.reconciliation`, which now delegates
to it. This is not tidying: without an in-session entry point the step cannot be written at all, and the
payables side stays unreachable from any checklist. Both sides now answer the same question through the same
shape.

**5. `NO_DRAFT_ENTRIES` keeps its code and counts documents too.** Draft invoices and bills whose `document_date`
falls in the period are counted and **named** (`INV-9 (invoice), BILL-3 (bill)`), up to 20 names and a character
budget of 380, with the remainder as "and N more". Either count non-zero is `FAILED`. The code is kept because
a consumer that switches on step codes must not break for a sharpening, and the sentence for a month with only
draft entries is byte-for-byte what it was.

**6. What the checklist can see is a moment.** A document keyed *after* the close is outside its knowledge — the
checklist is taken at a moment and reports the month as it stands then. Naming that limit is part of the
decision, because the alternative (re-checking a closed month forever) is a different product.

## Consequences

* **Positive.** A month with payables is reconciled on both sides before it locks, and a disagreement blocks the
  close with `AP_RECONCILED:` as the run's failure code.
* **Positive.** A draft bill can no longer be locked out of its own month without anybody being told: the step
  names it, the period stays `OPEN`, and posting it lets the same close pass.
* **Positive.** The two steps cannot drift. The asymmetry that survived nine epics is now structurally
  impossible for these two.
* **Cost accepted.** `CLOSE_STEPS` is eight, and every test that asserts the exact list was corrected — not
  weakened: the assertion stays exact and now names the step that was missing. Three walks (`o2c`, `p2p`,
  `statements_and_close`) were corrected this way.
* **Cost accepted.** The draft step does two queries instead of one, inside the close's transaction. It is a
  count and a name list on an indexed predicate; the close is not a hot path.
* **Risk named.** A tenant whose month legitimately contains a draft that will be posted next month is now
  blocked until it redates the draft. That is the intended reading of the step — a document carries the date it
  will post on — and it is what the p2p walk already does with `BILL-LATE`.

## Alternatives

* **A new step code `NO_DRAFT_DOCUMENTS`.** Rejected: it would print two "nothing unfinished" lines about one
  question, and it would leave `NO_DRAFT_ENTRIES` still telling half the truth.
* **Add the payables check by copying the AR block.** Rejected — that is how the two sides drifted in the first
  place. One helper, one table.
* **Reconcile payables only in the report, not in the close.** Rejected: a report that refuses is not a control;
  the checklist is where a month is refused.
* **Let the close pass and record a warning for an unfinished document.** Rejected: ADR-0019's three answers are
  pass, fail and skip, and "warn" would make the lock's meaning ambiguous — which is the failure mode D-84 and
  D-90 already showed is expensive.
