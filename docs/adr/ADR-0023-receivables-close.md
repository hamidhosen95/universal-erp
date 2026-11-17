# ADR-0023 — The close reconciles both sides of the ledger

**Status:** accepted (epic E14). **Extends:** ADR-0019 (the GR/IR accrual), the E04b close checklist.
**Supersedes:** nothing — it adds a step to a checklist, and the checklist's argument (E09-5) is unchanged.

## Context

E04b introduced the close as a **recorded checklist** — a run, its steps, and then the lock, in one
transaction — and E09 added a fifth step, `GRIR_RECONCILED`, with a decision worth quoting because this ADR
is a direct consequence of it:

> **E09-5** — an open accrual does not block the close. The step **reconciles** the schedule against the
> ledger; it fails on a *difference*, never on a balance.

That is the right rule, and it was applied to exactly one subledger. The close therefore checked that goods
received and not yet invoiced were accounted for, and said nothing at all about **receivables** — the other
population of open items, computed the same way, against a control account declared the same way by
`fin.ar_control`, and already reconciled on demand by `ar.reconciliation()`.

Epic E14 walked a month of order-to-cash and found the asymmetry from inside: the month could be
perfectly wrong — a manual line against `1200`, an unbalanced subledger — and still **close cleanly**, with
`LEDGER_BALANCED` passing because the ledger agreed with *itself*, which is the one thing a control account
exists to check beyond.

A close is the last moment at which a book can be examined before it is locked. Checking one side of it is
not a smaller version of checking both; it is a statement, written into the ledger, that the other side
needed no checking.

## Decision

**`CLOSE_STEPS` gains a sixth step, `AR_RECONCILED`**, computed from the same two figures
`ar.reconciliation()` already returns:

- **`PASSED`** when the subledger and the control account agree, with the balance and the open-document
  count in the step's detail — a step that passes at 10,000 says so, because "reconciled" and "empty" are
  different facts;
- **`FAILED`** on a difference, which sets `run.status = FAILED`, leaves the period **OPEN**, and records
  `FIN_CLOSE_BLOCKED` with the step's detail — the same treatment `GRIR_RECONCILED` gets;
- **`SKIPPED`** when the tenant has declared no customer control account, with the reason in the detail:
  *"no customer control account is declared; receivables are not reconciled"*. A tenant that sells nothing
  has no receivables, and reporting its close as a failure would teach it to ignore the step.

The step is **fifth of six** — after the accrual and before the lock — so the two reconciliations sit
together and a reader of the run can see both sides of the subledger question in one place.

### Why not make it a failure when the book is not empty

Because that is exactly the mistake E09-5 rejected. A tenant with open invoices is a tenant doing
business. The step asks whether the ledger and the subledger **tell the same story**, not whether the story
is short.

### Why not reconcile payables the same way

The payable control account has no equivalent subledger *open-item* computation to compare against: AP
documents are settled through allocations, and the accrual is what E09 chose to reconcile because it is the
number that was otherwise invisible. If E06's control account ever needs a step of its own, it arrives by
this route — a proof epic finding a difference that nothing checks — and not by symmetry for its own sake.

### Why the code, not a migration

`fin.close_step` stores `code` as text with a status check and a `(run_id, code)` uniqueness constraint;
there is no enumeration in the database to widen, and the checklist order is asserted in the reporting
module (`assert [code for code, _, _ in results] == list(CLOSE_STEPS)`), which is the right place for a
guard that is about behaviour rather than shape. So this ADR changes behaviour with no schema change, and a
tenant that closed a period yesterday keeps the five steps it actually ran — history is not rewritten,
which is the same principle the ledger runs on.

## Consequences

- **The close is stricter for a tenant that declares a control account.** A book whose receivables do not
  reconcile can no longer be locked. That is the point, and the failure is *typed and specific*
  (`AR_RECONCILED` with a difference), not a generic refusal.
- **Every tenant that declared a control account but never posted a receivable** passes at 0 against 0 —
  no noise, no false alarm.
- **The P2P month now reports five `PASSED` and one `SKIPPED`**, because that tenant sells nothing. E10's
  delivery record says "all five steps `PASSED`", which was true when it was written; it carries a footnote
  rather than an edit.
- **Two tests changed** as a direct result (`test_statements_and_close.py`, `test_p2p_flow.py`), and both
  changes make the assertion sharper: they used to say "every step passed" and now say which step was
  skipped and why.
- **Widening this checklist is now the obvious way to catch a new class of drift**, and the bar is high: a
  step earns its place by naming two computations that must agree, not by being nice to have.
