# EPIC E23 — What the close does not see: the payables step, and the document nobody finished

**Status: approved to build.** The owner's standing instruction for this phase is *proceed through the upcoming
phases without confirmation*, so this document is the gate and the build proceeds on it. Every decision in §5
is the decision the build makes.

**What this epic is.** The close checklist has grown one step at a time — GR/IR (E09), receivables (E14), the
result (E17) — and each time it grew because someone walked a real month and found a question the checklist did
not ask. This epic asks the question about the checklist itself: **what is in this month that the list does not
look at?** Two answers, both found by reading rather than by a failing test:

* **D-90 — payables are not reconciled at all.** The checklist reconciles the accrual and the receivables
  subledger, and says nothing about `fin.ap_document`. A month can close with `2000` disagreeing with the
  subledger by any amount. Filed last epic (E22) as an observation; nothing implements it.
* **D-91 — a draft document in the month is invisible.** `NO_DRAFT_ENTRIES` counts `fin.journal_entry` rows in
  `DRAFT`; a draft *invoice* or *bill* dated in the month is not an entry yet, so it is not counted. The close
  then locks the month, and the draft can never be posted on its own date — it must be redated into the next
  month, which is a decision the checklist silently made for someone.

## 1. The finding

```python
CLOSE_STEPS = (
    "PERIOD_OPEN", "NO_DRAFT_ENTRIES", "ALL_BALANCES_MAPPED", "LEDGER_BALANCED",
    "GRIR_RECONCILED",   # the accrual
    "AR_RECONCILED",     # receivables — added by E14 for D-74
    # ← nothing here for payables
    "RESULT_TRANSFERRED",
)
```

```python
def _draft_count(session, tenant_id, period):
    return "SELECT count(*) FROM fin.journal_entry WHERE status = 'DRAFT' AND entry_date BETWEEN …"
    #                                                       ↑ and never fin.ar_document / fin.ap_document
```

The two are the same defect wearing different clothes: **the checklist asks about the ledger, and the ledger is
not the only place a month can be unfinished.** A payable is a credit in `2000` and a row in `fin.ap_document`;
a bill in draft is a document with a date and no entry.

Both are also asymmetric in a way this product has already ruled on once: E14 added `AR_RECONCILED` because a
close "that reconciles what the business owes and says nothing about what it is owed is a checklist with a blind
side" (ADR-0023). The mirror image — what it owes — is still missing. E22 then dated the receivable step
(`as_of=period.ends_on`); the payables step does not exist to date.

## 2. The fix

**One rule, both sides.** The AR step's body is factored into a single helper that takes a *side*: declared or
not, reconcile at the period end, and answer with a sentence in one shape. The two steps then differ by three
names and nothing else, so they cannot drift, and a third subledger would be one more line. This is the same
decision the payables schema already made for its guard triggers — one implementation, parameterised by side.

**The payables step.** `AP_RECONCILED` sits immediately after `AR_RECONCILED`. It reconciles `fin.ap_document`
against `2000` **at `period.ends_on`** (E22's rule, not "now"), is `SKIPPED` with a reason when the tenant has
declared no payable control account, `FAILED` — and so blocks the lock — when the two sides disagree.

**The draft step counts documents.** `NO_DRAFT_ENTRIES` keeps its code (a consumer that switches on step codes
must not break for a sharpening) and gains a second count: draft invoices and bills whose `document_date` falls
in the period. The detail names them — `INV-009 (invoice), BILL-3 (bill)` — because a count tells a reviewer
there is work and a name tells them which work. Either count non-zero is `FAILED`.

## 3. What the proof must show

| Property | How it is asserted |
|---|---|
| a month with payables reconciles them | a bill of 5,000 and a payment of 2,000 close November with `AP_RECONCILED` PASSED, "3000" and "difference 0" in the detail (ledger sign: −3,000) |
| a payables disagreement blocks the lock | a manual posting to `2000` makes the step FAILED, the run FAILED and the period still OPEN |
| a tenant with no payables is not failed for it | no declared control → `SKIPPED` with "no payable control account", and the close still closes |
| the step is dated, not "now" | a December payment on the same book leaves the November close reconciling November (E22's rule, on the side that had no step) |
| a draft bill in the month blocks the close | `NO_DRAFT_ENTRIES` FAILED naming `BILL-DRAFT (bill)`; the period stays OPEN; posting it and closing again passes |
| a draft invoice blocks it too | the same on the receivable side |
| a draft dated outside the month does not | a draft dated in December leaves the November close clean |
| one shape for both sides | the two step details are asserted against the same sentence shape, and the helper is shared (a defect in one is a defect in both — proved by the failure path on each side) |

## 4. Where the proof lives

- `backend/tests/integration/test_close_both_sides_and_drafts.py` — the table above, against PostgreSQL 16.2.
- `backend/tests/unit/test_close_steps.py` — the draft summary string: none, one, many, and the truncation at 20
  names, with no database.
- `evidence/finance/integration_close_both_sides.txt` — raw output from `tools/run_pg_integration_checks.sh`
  (new stage).
- The existing walks that assert the exact step list (`test_o2c_flow.py`, `test_p2p_flow.py`,
  `test_statements_and_close.py`) are **corrected** to the eight-step list, not weakened: the assertion stays
  exact, it now names the step that was missing.
- `docs/reviews/EPIC_E23.md`, ADR-0032, `ACCOUNTING_ENGINE.md` §29.

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E23-1** | The payables step | `AP_RECONCILED`, immediately after `AR_RECONCILED`; 8 steps in total |
| **E23-2** | At which date | `period.ends_on` — E22's rule for the receivable step and E09-6's since the accrual step |
| **E23-3** | No declaration | `SKIPPED` with the reason ("no payable control account is declared; payables are not reconciled"), never `PASSED`, and never a failure |
| **E23-4** | One implementation | a shared helper parameterised by side (declaration predicate, reconcile call, wording), so the two steps cannot drift |
| **E23-5** | The draft step | the code `NO_DRAFT_ENTRIES` is kept; it counts draft **documents** dated in the period as well as draft entries, names up to 20 of them, and fails on either |
| **E23-6** | What a draft document is | `fin.ar_document` / `fin.ap_document` with `status = 'DRAFT'` and `document_date` within the period — the date the document *will* post on |
| **E23-7** | Scope | no schema, no migration, no new route, no new permission, no new error code; one step added, one step sharpened |
| **E23-8** | What is *not* being fixed | a draft keyed *after* the close is outside the checklist's knowledge (a checklist sees the month at the moment it is taken); payables **matching** (D-44) and a GR/IR write-off (D-60) are untouched |

## 6. Non-goals, named

Reconciling the *purchase-order* commitment (nothing in the ledger to reconcile it against); a third subledger
step for a module that does not exist; reopening a closed period to fix a stranded draft (ADR-0026 §4 — the
correction is a new entry, and a redated draft is a new document decision, not a rewritten month); and any
change to *what* the draft step blocks — it blocks today and it will keep blocking.

## 7. Corrections made while building

**7.1 `ap.reconcile_in_session` did not exist, and that is the whole defect.** §2 called E23-4 "one rule, both
sides"; building it showed the asymmetry was not stylistic. `ap.reconciliation` opened its own session, so no
checklist step *could* reconcile payables — the missing step was the visible half of an unreachable function.
Extracting `reconcile_in_session` (and having `reconciliation` delegate) is the fix's load-bearing part;
without it the step cannot exist. Recorded in ADR-0032 §Context and §Decision 4.

**7.2 The draft summary needed a character bound, not just a count of names.** E23-5 promised "names up to 20".
Twenty long document numbers produce 688 characters, and `CloseStep.detail` is 500 — the column would have cut
the list mid-name. The summary now stops at 20 names **and** a 380-character budget, with "and N more". Found by
the unit test that was written to bound it, which is now the test that keeps it bounded.

**7.3 The p2p walk's payables balance is nil, and that is real, not vacuous.** The month raises and pays one bill
inside November, so `AP_RECONCILED` reads `ledger 0.0000 against a subledger of 0.0000` there. The assertion says
so explicitly and points at the carrying-balance case (3,000 owed, provable at −3,000) in the new file — the
E09-5 lesson is that a zero must be explained, never assumed good.
